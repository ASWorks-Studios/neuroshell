"""
NeuroShell shared execution scope guard.
Prevents accidental scans or attacks against out-of-scope, unauthorized,
or public production targets. Ensures ethical, legal, and responsible operation.
"""

from __future__ import annotations

import copy
import ipaddress
import re
import threading
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class EngagementScope:
    allowed_cidrs: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = field(default_factory=list)
    allowed_ips: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = field(default_factory=set)
    allowed_domains: set[str] = field(default_factory=set)
    strict_mode: bool = True
    enabled: bool = True

    def __post_init__(self):
        # Localhost is always safe by default for local testing
        try:
            self.allowed_ips.add(ipaddress.ip_address("127.0.0.1"))
            self.allowed_ips.add(ipaddress.ip_address("::1"))
            self.allowed_cidrs.append(ipaddress.ip_network("127.0.0.0/8"))
        except Exception:
            pass


class ScopeGuard:
    """
    Validates engagement targets before tool execution.
    Acts as an ethical and legal guardrail.
    """

    _scope: EngagementScope = EngagementScope()
    lock = threading.RLock()
    _revision = 0

    # Regex patterns for detecting target IPs, URLs, and domains inside commands
    _IP_PATTERN = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,3})?(?![\w.])")
    _URL_PATTERN = re.compile(r"(?:https?|ftps?|s?ftp|ssh|wss?|telnet|smb|rdp)://[^\s\"'>]+", re.IGNORECASE)
    _DOMAIN_PATTERN = re.compile(r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b")
    _HOST_PORT_PATTERN = re.compile(r"^([a-zA-Z0-9.-]+):(\d{1,5})$")
    _USER_HOST_PATTERN = re.compile(r"^[a-zA-Z0-9._-]+@([a-zA-Z0-9.-]+)(?::\S*)?$")

    # Command tools that actively target remote hosts
    _TARGETED_TOOLS = {
        "nmap", "masscan", "gobuster", "ffuf", "dirb", "dirsearch",
        "sqlmap", "hydra", "medusa", "nikto", "nuclei", "wpscan",
        "commix", "arpspoof", "bettercap", "responder", "crackmapexec",
        "netexec", "impacket", "msfconsole", "smbclient", "rpcclient",
        "nc", "ncat", "netcat", "socat", "telnet",
    }

    def __init__(self, allowed_targets: list[str] | None = None):
        self._local_scope: EngagementScope | None = None
        if allowed_targets is not None:
            self._local_scope = EngagementScope()
            for t in allowed_targets:
                if not self._add_to_scope(self._local_scope, t):
                    raise ValueError('Invalid configured scope target')
        else:
            self._local_scope = None

    @property
    def current_scope(self) -> EngagementScope:
        with self.lock:
            return copy.deepcopy(self._local_scope if self._local_scope is not None else self._scope)

    @classmethod
    def get_scope(cls) -> EngagementScope:
        with cls.lock:
            return copy.deepcopy(cls._scope)

    @classmethod
    def normalize_target(cls, target: str) -> str:
        if not isinstance(target, str) or not target.strip() or len(target) > 2048:
            raise ValueError('A non-empty target is required')
        if any(ord(c) < 32 or ord(c) == 127 for c in target):
            raise ValueError('Targets cannot contain control characters')
        target = target.strip()
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in target):
            raise ValueError('Targets cannot contain whitespace or control characters')
        if re.match(r"^(?:https?|ftps?|s?ftp|ssh|wss?|telnet|smb|rdp)://", target, re.IGNORECASE):
            parsed = urlsplit(target)
            if not parsed.hostname or parsed.username is not None or parsed.password is not None:
                raise ValueError('Target URLs require a host without credentials')
            _ = parsed.port
            target = parsed.hostname
        if target.startswith('[') and target.endswith(']'):
            target = target[1:-1]
        if '%' in target:
            raise ValueError('Scoped or encoded target expressions are unsupported')
        if '/' in target:
            return str(ipaddress.ip_network(target, strict=False))
        try:
            return str(ipaddress.ip_address(target))
        except ValueError:
            pass
        wildcard = target.startswith('*.')
        domain = (target[2:] if wildcard else target).rstrip('.').encode('idna').decode('ascii').lower()
        label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
        if len(domain) > 253 or not re.fullmatch(rf'{label}(?:\.{label})*', domain) or re.fullmatch(r'[\d.]+', domain):
            raise ValueError('Invalid IP address, CIDR, or hostname')
        return ('*.' if wildcard else '') + domain

    @classmethod
    def snapshot(cls):
        with cls.lock:
            scope = cls._scope
            return {'targets': sorted({str(v) for v in (*scope.allowed_ips, *scope.allowed_cidrs, *scope.allowed_domains)}),
                    'enabled': scope.enabled, 'strict': scope.strict_mode, 'revision': cls._revision}

    @classmethod
    def update_targets(cls, action: str, targets: list[str] | None = None):
        if not isinstance(action, str) or action not in {'add', 'set', 'remove', 'clear', 'reset'}:
            raise ValueError('Unknown scope action')
        targets = [] if targets is None else targets
        if (not isinstance(targets, list) or len(targets) > 256
                or (action in {'add', 'set', 'remove'} and not targets)
                or (action in {'clear', 'reset'} and targets)):
            raise ValueError('Invalid targets for this scope action')
        normalized = {cls.normalize_target(target) for target in targets}
        with cls.lock:
            candidate = EngagementScope() if action == 'reset' else copy.deepcopy(cls._scope)
            if action in {'set', 'clear'}:
                candidate.allowed_ips.clear()
                candidate.allowed_cidrs.clear()
                candidate.allowed_domains.clear()
            if action == 'remove':
                entries = {str(v) for v in (*candidate.allowed_ips, *candidate.allowed_cidrs, *candidate.allowed_domains)}
                if normalized - entries:
                    raise ValueError('A requested target is not explicitly in scope')
                candidate.allowed_ips = {v for v in candidate.allowed_ips if str(v) not in normalized}
                candidate.allowed_cidrs = [v for v in candidate.allowed_cidrs if str(v) not in normalized]
                candidate.allowed_domains -= normalized
            elif action in {'add', 'set'}:
                for target in normalized:
                    cls._insert_target(candidate, target)
            if candidate != cls._scope:
                cls._scope = candidate
                cls._revision += 1
            return cls.snapshot()

    def format_scope_status(self) -> str:
        scope = self.current_scope
        targets = sorted(str(ip) for ip in scope.allowed_ips)
        targets += sorted(str(network) for network in scope.allowed_cidrs)
        targets += sorted(scope.allowed_domains)
        state = "enabled" if scope.enabled else "disabled"
        return f"Scope guard {state}: " + (", ".join(targets) or "no targets authorized")

    @classmethod
    def set_enabled(cls, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError('enabled must be a boolean')
        with cls.lock:
            cls._scope = copy.deepcopy(cls._scope)
            cls._scope.enabled = enabled
            cls._revision += 1

    @classmethod
    def set_strict(cls, strict: bool) -> None:
        if type(strict) is not bool:
            raise ValueError('strict must be a boolean')
        if not strict:
            raise ValueError('Relaxed scope enforcement is no longer supported')
        with cls.lock:
            cls._scope = copy.deepcopy(cls._scope)
            cls._scope.strict_mode = strict
            cls._revision += 1

    @classmethod
    def _add_to_scope(cls, scope_obj: EngagementScope, target: str) -> bool:
        try:
            cls._insert_target(scope_obj, cls.normalize_target(target))
            return True
        except (ValueError, UnicodeError):
            return False

    @classmethod
    def _insert_target(cls, scope_obj: EngagementScope, target: str):
        if "/" in target:
            net = ipaddress.ip_network(target)
            if net not in scope_obj.allowed_cidrs:
                scope_obj.allowed_cidrs.append(net)
        else:
            try:
                scope_obj.allowed_ips.add(ipaddress.ip_address(target))
            except ValueError:
                scope_obj.allowed_domains.add(target)

    @classmethod
    def add_target(cls, target: str) -> bool:
        """Add an IP, CIDR, or domain to authorized engagement scope."""
        try:
            cls.update_targets('add', [target])
            return True
        except (ValueError, UnicodeError):
            return False

    @classmethod
    def remove_target(cls, target: str) -> bool:
        try:
            cls.update_targets('remove', [target])
            return True
        except (ValueError, UnicodeError):
            return False

    @classmethod
    def clear_scope(cls) -> None:
        """Reset scope to default localhost only."""
        cls.update_targets('reset')

    @classmethod
    def _check_in_scope(cls, scope_obj: EngagementScope, target: str) -> bool:
        try:
            target = cls.normalize_target(target)
        except (ValueError, UnicodeError):
            return False
        if target == 'localhost' and target not in scope_obj.allowed_domains:
            target = '127.0.0.1'
        if '/' in target:
            requested = ipaddress.ip_network(target)
            return any(requested.version == network.version
                       and int(network.network_address) <= int(requested.network_address)
                       and int(requested.broadcast_address) <= int(network.broadcast_address)
                       for network in scope_obj.allowed_cidrs)

        # Check domain list
        if target in scope_obj.allowed_domains:
            return True

        # Check subdomains (e.g. *.target.com)
        for dom in scope_obj.allowed_domains:
            if dom.startswith("*.") and target.endswith(dom[1:]):
                return True

        # Check single IP and CIDRs
        try:
            ip = ipaddress.ip_address(target)
            if ip in scope_obj.allowed_ips:
                return True
            for cidr in scope_obj.allowed_cidrs:
                if ip in cidr:
                    return True
        except ValueError:
            pass

        return False

    @classmethod
    def is_in_scope(cls, target: str) -> bool:
        """Check if an IP or host is within authorized scope."""
        return cls._check_in_scope(cls.get_scope(), target)

    def is_target_in_scope(self, target: str) -> tuple[bool, str]:
        """Validate target against active scope (instance or global)."""
        scope_obj = self.current_scope if isinstance(self, ScopeGuard) else ScopeGuard._scope
        if not scope_obj.enabled:
            return True, "Scope guard disabled"
        if ScopeGuard._check_in_scope(scope_obj, target):
            return True, f"Target '{target}' is authorized in scope"
        return False, f"Target '{target}' is not in authorized scope"

    @classmethod
    def extract_targets(cls, command: str) -> list[str]:
        """Extract candidate target hosts and IPs from a command line."""
        found: set[str] = set()

        # Extract URLs first
        for url in cls._URL_PATTERN.findall(command):
            try:
                host = cls.normalize_target(url)
                if host:
                    found.add(host)
            except (ValueError, UnicodeError):
                raise ValueError('Invalid URL target') from None

        # Extract raw IPs
        for ip_match in cls._IP_PATTERN.findall(command):
            # Exclude netmasks or port-like segments
            found.add(ip_match)

        # Extract domains, IPv6 literals, host:port, and user@host tokens
        words = command.split()
        _non_domain_exts = (
            ".py", ".sh", ".txt", ".exe", ".xml", ".json", ".conf", ".md",
            ".yml", ".yaml", ".toml", ".ini", ".cfg", ".log", ".csv", ".js",
            ".ts", ".cpp", ".hpp", ".rs", ".go", ".java", ".css", ".html",
        )
        for w in words:
            clean = w.strip("'\";,()[]{}")
            if not clean or "://" in clean:
                continue
            # Handle user@host or user@host:/path (ssh/scp)
            user_host = cls._USER_HOST_PATTERN.match(clean)
            if user_host:
                host_part = user_host.group(1)
                if cls._IP_PATTERN.fullmatch(host_part) or cls._DOMAIN_PATTERN.fullmatch(host_part) or host_part == "localhost":
                    found.add(cls.normalize_target(host_part))
                continue
            # Distinguish IPv6 literals (>=2 colons, no '=') from benign tokens like
            # nginx:latest, HEAD:README.md, or PATH=/a:/b.
            if ":" in clean and "\\" not in clean:
                hp = cls._HOST_PORT_PATTERN.match(clean)
                if hp:
                    host_part = hp.group(1)
                    if (cls._IP_PATTERN.fullmatch(host_part)
                            or (cls._DOMAIN_PATTERN.fullmatch(host_part) and not host_part.lower().endswith(_non_domain_exts))
                            or host_part == "localhost"):
                        found.add(cls.normalize_target(host_part))
                    continue
                if clean.count(":") >= 2 and "=" not in clean and "/" not in clean:
                    found.add(cls.normalize_target(clean))
                    continue
            if clean in ("localhost", "target.htb", "target.thm"):
                found.add(clean)
            elif cls._DOMAIN_PATTERN.fullmatch(clean) and not clean.lower().endswith(_non_domain_exts):
                found.add(cls.normalize_target(clean))

        return list(found)

    @classmethod
    def _literal_tool_operands(cls, command: str) -> set[str]:
        """Conservatively check positional operands after a recognized tool.

        This is a guard against accidental targeting, not a shell sandbox.
        Only known non-target option values are skipped; ambiguous operands
        must themselves be authorized. Wrappers and tool-specific scripts
        cannot be completely interpreted by a command-line scope check.
        """
        from core.shell_syntax import split_control_arguments
        words = split_control_arguments(command)
        start = next((i for i, word in enumerate(words)
                      if word.replace('\\', '/').rsplit('/', 1)[-1].lower().removesuffix('.exe')
                      in cls._TARGETED_TOOLS), None)
        if start is None:
            raise ValueError('Cannot identify a literal tool invocation')
        tool = words[start].replace('\\', '/').rsplit('/', 1)[-1].lower().removesuffix('.exe')
        # Keep this list tool-specific: the same option can take a target in
        # another program. Unrecognized values are never silently discarded.
        value_options = {
            'nmap': {'-p', '--top-ports', '--max-retries', '--host-timeout',
                     '--min-rate', '--max-rate', '-oN', '-oX', '-oG', '-oA'},
            'gobuster': {'-w', '--wordlist', '-t', '--threads', '-o', '--output',
                         '-x', '--extensions', '-s', '--status-codes', '-b', '--status-codes-blacklist'},
            'ffuf': {'-w', '-t', '-o', '-of', '-mc', '-fc', '-fs', '-fw', '-fl', '-rate', '-timeout'},
            'nuclei': {'-t', '-tags', '-severity', '-o', '-c', '-rl', '-timeout', '-retries'},
            'nikto': {'-p', '-port', '-o', '-output', '-Format', '-Tuning'},
            'sqlmap': {'--level', '--risk', '--threads', '--timeout', '--retries', '--output-dir'},
            'wpscan': {'--enumerate', '-e', '--output', '-o', '--format', '-f', '--max-threads'},
            'masscan': {'-p', '--ports', '--rate', '--max-rate', '-oL', '-oJ', '-oX'},
        }.get(tool, set())
        subcommands = {'dir', 'dns', 'vhost', 'fuzz'} if tool == 'gobuster' else set()
        found: set[str] = set()
        index = start + 1
        while index < len(words):
            word = words[index]
            if index == start + 1 and word in subcommands:
                index += 1
                continue
            if word in value_options:
                index += 2
                if index > len(words):
                    raise ValueError('Missing option value')
                continue
            if not word.startswith('-'):
                found.add(cls.normalize_target(word))
            elif '=' in word and word.split('=', 1)[0] not in value_options:
                found.add(cls.normalize_target(word.split('=', 1)[1]))
            index += 1
        return found

    @classmethod
    def validate_command(cls, command: str) -> tuple[bool, str]:
        """
        Validate whether a command targets authorized systems.
        Returns:
            (is_safe, message)
        """
        scope = cls.get_scope()
        if not scope.enabled:
            return True, "Scope guard disabled"

        # Check if the command uses any targeted network tool (including quote-split obfuscation like nm''ap)
        if not isinstance(command, str) or not command.strip() or len(command) > 10000:
            return False, 'Invalid command for scope validation'
        dequoted = re.sub(r"(?<=\w)['\"]+(?=\w)", "", re.sub(r"['\"]{2,}", "", command))
        tool_used = any(
            re.search(r'''(?i)(?:^|[\s/\\'"])''' + re.escape(t) + r'''(?:\.exe)?['"]?(?=\s|$)''', candidate)
            for candidate in (command, dequoted)
            for t in cls._TARGETED_TOOLS
        )
        if tool_used:
            from core.shell_syntax import has_shell_operators
            if (has_shell_operators(command) or any(c in command for c in ('$', '`', '%', '*', '?'))
                    or re.search(r'\d(?:\.\d+){3}-|\d-\d.*\.', command)
                    or re.search(r'(?i)(?:^|\s)(?:-iL|-iR|--input|--input-file)', command)):
                return False, 'Scope cannot verify computed, ranged, compound, or file-supplied targets'
        try:
            targets = cls.extract_targets(command)
            if tool_used:
                targets = sorted(set(targets) | cls._literal_tool_operands(command))
        except (ValueError, UnicodeError):
            return False, 'Scope cannot verify malformed target syntax'
        if tool_used and not targets and not re.search(r'(?:^|\s)(?:--help|--version|-h|-V)(?:\s|$)', command):
            return False, 'Scope requires an explicit target for this network tool'
        if not targets:
            # No specific host extracted (e.g. "hashcat -m 0 hash.txt")
            return True, "No remote host targeted"

        out_of_scope: list[str] = []
        for tgt in targets:
            if not cls._check_in_scope(scope, tgt):
                out_of_scope.append(tgt)

        if out_of_scope:
            return False, (
                f"[!] SCOPE GUARD VIOLATION: Target(s) {', '.join(out_of_scope)} are NOT in your "
                f"authorized engagement scope. Use 'scope add <target>' to authorize."
            )

        return True, "All targets verified in scope"

    # Alias for API compatibility
    validate_command_string = validate_command
