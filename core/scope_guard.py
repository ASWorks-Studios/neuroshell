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
    _URL_PATTERN = re.compile(r"(?:https?|ftps?|s?ftp|ssh|wss?|telnet|smb|rdp|rsync)://[^\s\"'>]+", re.IGNORECASE)
    _DOMAIN_PATTERN = re.compile(r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b")
    _HOST_PORT_PATTERN = re.compile(r"^([a-zA-Z0-9.-]+):(\d{1,5})$")
    _USER_HOST_PATTERN = re.compile(r"^[a-zA-Z0-9._-]+@([a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::\S*)?$")
    _HOST_COLON_PATH_PATTERN = re.compile(r"^([a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\]):(\S*)$")
    _SCHEMELESS_HOST_PATH_PATTERN = re.compile(
        r"^(\[[0-9a-fA-F:]+\]|(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}|localhost|(?:\d{1,3}\.){3}\d{1,3})(?::(\d{1,5}))?(/[^\s\"']*)$"
    )

    # Command tools that actively target or transfer data with remote hosts
    _TARGETED_TOOLS = {
        "nmap", "masscan", "gobuster", "ffuf", "dirb", "dirsearch",
        "sqlmap", "hydra", "medusa", "nikto", "nuclei", "wpscan",
        "commix", "arpspoof", "bettercap", "responder", "crackmapexec",
        "netexec", "impacket", "msfconsole", "smbclient", "rpcclient",
        "nc", "ncat", "netcat", "socat", "telnet",
        "curl", "wget", "ssh", "scp", "sftp", "rsync", "ping", "ftp",
        "iwr", "irm", "invoke-webrequest", "invoke-restmethod",
    }

    # Extensions that are real ccTLDs/gTLDs AND common local file extensions.
    # Treat as local files only when they look like file paths (or are used with non-network commands).
    _AMBIGUOUS_CCTLD_EXTS = (
        ".sh", ".rs", ".md", ".py", ".io", ".ai", ".co", ".dev", ".go", ".ts", ".js",
    )
    # Extensions that are strictly local file artifacts (not host TLDs in practice)
    _LOCAL_ONLY_EXTS = (
        ".txt", ".exe", ".xml", ".json", ".conf", ".yml", ".yaml", ".toml",
        ".ini", ".cfg", ".log", ".csv", ".cpp", ".hpp", ".java", ".css",
        ".html", ".bat", ".cmd", ".ps1", ".dll", ".dylib", ".zip", ".tar",
        ".gz", ".png", ".jpg", ".jpeg", ".pdf", ".db", ".sqlite",
    )

    # Tool-specific options whose next argument is a non-target value (e.g. output file, header, wordlist)
    _TOOL_VALUE_OPTIONS: dict[str, set[str]] = {
        "nmap": {"-p", "--top-ports", "--max-retries", "--host-timeout",
                 "--min-rate", "--max-rate", "-oN", "-oX", "-oG", "-oA"},
        "gobuster": {"-w", "--wordlist", "-t", "--threads", "-o", "--output",
                     "-x", "--extensions", "-s", "--status-codes", "-b", "--status-codes-blacklist"},
        "ffuf": {"-w", "-t", "-o", "-of", "-mc", "-fc", "-fs", "-fw", "-fl", "-rate", "-timeout"},
        "nuclei": {"-t", "-tags", "-severity", "-o", "-c", "-rl", "-timeout", "-retries"},
        "nikto": {"-p", "-port", "-o", "-output", "-Format", "-Tuning"},
        "sqlmap": {"--level", "--risk", "--threads", "--timeout", "--retries", "--output-dir"},
        "wpscan": {"--enumerate", "-e", "--output", "-o", "--format", "-f", "--max-threads"},
        "masscan": {"-p", "--ports", "--rate", "--max-rate", "-oL", "-oJ", "-oX"},
        "curl": {"-X", "--request", "-H", "--header", "-d", "--data", "--data-raw",
                 "--data-binary", "--data-urlencode", "-o", "--output", "-u", "--user",
                 "-A", "--user-agent", "-e", "--referer", "-b", "--cookie", "-c",
                 "--cookie-jar", "-m", "--max-time", "--connect-timeout", "-w",
                 "--write-out", "-F", "--form", "--form-string", "--cacert", "--cert",
                 "--key", "-T", "--upload-file", "--max-redirs", "--retry"},
        "wget": {"-O", "--output-document", "-P", "--directory-prefix", "-T", "--timeout",
                 "-t", "--tries", "--header", "--user-agent", "-U", "--post-data",
                 "--method", "--body-data", "--ca-certificate", "-a", "-o", "--limit-rate"},
        "ssh": {"-p", "-i", "-l", "-o", "-F", "-c", "-m", "-b", "-E", "-S", "-w", "-D", "-L", "-R"},
        "sftp": {"-P", "-i", "-o", "-F", "-c", "-b", "-B", "-R", "-S", "-l"},
        "scp": {"-P", "-i", "-o", "-F", "-l", "-c", "-S"},
        "rsync": {"-e", "--rsh", "--bwlimit", "--exclude", "--include", "--port", "--log-file"},
        "ping": {"-c", "-n", "-i", "-W", "-w", "-t", "-s", "-I", "-l", "-S"},
        "nc": {"-p", "-w", "-i", "-s", "-q", "-e", "-c"},
        "ncat": {"-p", "-w", "-i", "-s", "-e", "-c"},
        "netcat": {"-p", "-w", "-i", "-s", "-q", "-e", "-c"},
        "telnet": {"-l", "-b", "-e", "-n"},
        "ftp": {"-P", "-u"},
        "iwr": {"-method", "-outfile", "-headers", "-body", "-contenttype", "-useragent",
                "-timeoutsec", "-credential", "-infile", "-sessionvariable", "-websession",
                "-maximumredirection", "-erroraction", "-outvariable"},
        "irm": {"-method", "-outfile", "-headers", "-body", "-contenttype", "-useragent",
                "-timeoutsec", "-credential", "-infile", "-sessionvariable", "-websession",
                "-maximumredirection", "-erroraction", "-outvariable"},
        "invoke-webrequest": {"-method", "-outfile", "-headers", "-body", "-contenttype", "-useragent",
                              "-timeoutsec", "-credential", "-infile", "-sessionvariable", "-websession",
                              "-maximumredirection", "-erroraction", "-outvariable"},
        "invoke-restmethod": {"-method", "-outfile", "-headers", "-body", "-contenttype", "-useragent",
                              "-timeoutsec", "-credential", "-infile", "-sessionvariable", "-websession",
                              "-maximumredirection", "-erroraction", "-outvariable"},
    }

    @staticmethod
    def _parse_alternative_ipv4(host: str) -> str | None:
        """Decode inet_aton / WHATWG obfuscated IPv4 hostnames (decimal int, hex, octal, short-form).

        Examples:
          2130706433  -> 127.0.0.1
          0x7f000001  -> 127.0.0.1
          0177.0.0.1  -> 127.0.0.1
          127.1       -> 127.0.0.1
        Returns None for invalid values like 999.1.2.3 or non-numeric hostnames.
        """
        if not host or host.startswith(".") or host.endswith("."):
            return None
        parts = host.split(".")
        if not (1 <= len(parts) <= 4):
            return None
        nums: list[int] = []
        for part in parts:
            if not part:
                return None
            lower = part.lower()
            try:
                if lower.startswith("0x"):
                    if len(lower) <= 2 or not re.fullmatch(r"0x[0-9a-f]+", lower):
                        return None
                    val = int(lower, 16)
                elif len(lower) > 1 and lower.startswith("0"):
                    if not re.fullmatch(r"0[0-7]+", lower):
                        return None
                    val = int(lower, 8)
                elif lower.isdigit():
                    val = int(lower, 10)
                else:
                    return None
            except ValueError:
                return None
            nums.append(val)

        # Standard 4-part decimal is already handled by ipaddress.ip_address;
        # enforce inet_aton bounds for 1..4 parts (each prefix part < 256, final part < 256**(5-n))
        for prefix in nums[:-1]:
            if prefix < 0 or prefix > 255:
                return None
        last_limit = 1 << (8 * (5 - len(nums)))
        if nums[-1] < 0 or nums[-1] >= last_limit:
            return None

        addr_int = 0
        for i, val in enumerate(nums[:-1]):
            addr_int |= val << (8 * (3 - i))
        addr_int |= nums[-1]
        return str(ipaddress.IPv4Address(addr_int))

    @staticmethod
    def _normalize_tool_token(token: str) -> str:
        """Normalize an escaped, quoted, or path-qualified executable name for tool detection."""
        tok = token.strip()
        if not tok:
            return ""
        # Strip surrounding/balanced inline quotes
        if tok.count('"') % 2 == 0:
            tok = tok.replace('"', "")
        if tok.count("'") % 2 == 0:
            tok = tok.replace("'", "")
        # Preserve Windows drive/UNC prefix when stripping path, but strip shell escapes inside basename
        # First normalize path separators when it looks like a real path (/usr/bin/curl, C:\Windows\System32\curl.exe)
        if re.match(r"^[A-Za-z]:\\", tok) or tok.startswith("\\\\"):
            base = tok.replace("\\", "/").rsplit("/", 1)[-1]
        elif "/" in tok:
            base = tok.rsplit("/", 1)[-1]
        else:
            # No real directory prefix — strip POSIX backslash, CMD caret, and PS backtick escapes (\curl, c\url, ^c^u^r^l, c`u`r`l)
            base = tok
        base = re.sub(r"[\\`^]+", "", base)
        lower = base.lower()
        for ext in (".exe", ".com", ".bat", ".cmd"):
            if lower.endswith(ext) and len(lower) > len(ext):
                lower = lower[:-len(ext)]
                break
        return lower

    @classmethod
    def _detect_targeted_tool(cls, command: str) -> str | None:
        """Identify a targeted network tool invoked in command (including escaped/quoted/full-path forms)."""
        # Strip inline balanced quotes & shell escapes on whitespace tokens
        for raw in re.split(r"[\s;&|]+", command.strip()):
            if not raw:
                continue
            norm = cls._normalize_tool_token(raw)
            if norm in cls._TARGETED_TOOLS:
                return norm
        # Also check dequoted command with regex fallback for quote-split forms like nm''ap
        dequoted = re.sub(r"(?<=\w)['\"]+(?=\w)", "", re.sub(r"['\"]{2,}", "", command))
        deescaped = re.sub(r"(?:(?<=^)|(?<=[\s;&|]))[\\`^]+(?=[A-Za-z])", "", dequoted)
        deescaped = re.sub(r"(?<=[A-Za-z])[\\`^]+(?=[A-Za-z])", "", deescaped)
        for candidate in (command, dequoted, deescaped):
            for t in cls._TARGETED_TOOLS:
                if re.search(r'''(?i)(?:^|[\s/\\'"`^])''' + re.escape(t) + r'''(?:\.exe)?['"]?(?=\s|$)''', candidate):
                    return t
        return None

    @classmethod
    def _looks_like_local_file_path(cls, token: str) -> bool:
        """Return True if token syntactically represents a local filesystem path rather than a host."""
        if not token:
            return False
        if token.startswith(("./", "../", "/", "~/", ".\\", "..\\", "\\\\")):
            return True
        if re.match(r"^[A-Za-z]:[\\/]", token):
            return True
        if "\\" in token and "://" not in token:
            return True
        # Relative path whose first segment has no dot (e.g. src/main.rs, scripts/deploy.sh)
        if "/" in token and "://" not in token:
            head = token.split("/", 1)[0]
            if head.lower() != "localhost" and "." not in head and not head.startswith("["):
                return True
        return False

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
        if re.match(r"^(?:https?|ftps?|s?ftp|ssh|wss?|telnet|smb|rdp|rsync)://", target, re.IGNORECASE):
            parsed = urlsplit(target)
            if not parsed.hostname or parsed.username is not None or parsed.password is not None:
                raise ValueError('Target URLs require a host without credentials')
            _ = parsed.port
            target = parsed.hostname
            # Decode integer / hex / octal / short-form IPv4 URLs (e.g. http://2130706433/ -> 127.0.0.1)
            alt_ipv4 = cls._parse_alternative_ipv4(target)
            if alt_ipv4 is not None:
                return alt_ipv4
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
    def _extract_host_from_token(cls, token: str, *, tool: str | None = None, allow_port_skip: bool = False) -> str | None:
        """Extract and normalize a single network target from a command operand token.

        Returns None for clear local file paths (or remote-copy local operands).
        Raises ValueError on malformed target syntax when called strictly.
        """
        clean = token.strip("'\";,()")
        if not clean:
            return None
        # URLs (including integer/hex/octal IPv4 URLs like http://2130706433/)
        if cls._URL_PATTERN.fullmatch(clean):
            return cls.normalize_target(clean)
        # Local file path prefixes (./file.sh, ../file.py, /tmp/x, src/main.rs, C:\foo)
        if cls._looks_like_local_file_path(clean):
            return None
        # user@host or user@host:/path (ssh/scp/sftp/rsync)
        user_host = cls._USER_HOST_PATTERN.match(clean)
        if user_host:
            return cls.normalize_target(user_host.group(1))
        # scp / rsync: bare operands without ':' are local filesystem paths
        if tool in {"scp", "rsync"}:
            if ":" not in clean:
                return None
            hc = cls._HOST_COLON_PATH_PATTERN.match(clean)
            if hc:
                return cls.normalize_target(hc.group(1))
            return None
        # CIDR (e.g. 192.0.2.0/24) before scheme-less host/path
        if "/" in clean and "://" not in clean:
            try:
                return str(ipaddress.ip_network(clean, strict=False))
            except ValueError:
                pass
            m_path = cls._SCHEMELESS_HOST_PATH_PATTERN.match(clean)
            if m_path:
                host_part, port_str = m_path.group(1), m_path.group(2)
                if port_str is not None:
                    port_num = int(port_str)
                    if not (1 <= port_num <= 65535):
                        raise ValueError("Invalid port number")
                if host_part.lower().endswith(cls._LOCAL_ONLY_EXTS):
                    return None
                return cls.normalize_target(host_part)
            raise ValueError("Invalid host/path target")
        # host:port (excluding IPv6 with >=2 colons)
        if ":" in clean and clean.count(":") == 1 and "\\" not in clean:
            hp = cls._HOST_PORT_PATTERN.match(clean)
            if hp:
                host_part, port_str = hp.group(1), hp.group(2)
                port_num = int(port_str)
                if not (1 <= port_num <= 65535):
                    raise ValueError("Invalid port number")
                if host_part.lower().endswith(cls._LOCAL_ONLY_EXTS):
                    return None
                return cls.normalize_target(host_part)
        # Alternative numeric IPv4 (2130706433, 0x7f000001, 0177.0.0.1, 127.1)
        if clean.isdigit() and allow_port_skip and 1 <= int(clean) <= 65535:
            return None
        alt_ipv4 = cls._parse_alternative_ipv4(clean)
        if alt_ipv4 is not None:
            return alt_ipv4
        return cls.normalize_target(clean)

    @classmethod
    def extract_targets(cls, command: str) -> list[str]:
        """Extract candidate target hosts and IPs from a command line."""
        found: set[str] = set()
        tool = cls._detect_targeted_tool(command)
        value_opts = cls._TOOL_VALUE_OPTIONS.get(tool or "", set())
        ps_tool = tool in {"iwr", "irm", "invoke-webrequest", "invoke-restmethod"}

        # Extract URLs first (handles http://2130706433/, https://evil.sh/x, IPv6 URLs, etc.)
        for url in cls._URL_PATTERN.findall(command):
            try:
                host = cls.normalize_target(url)
                if host:
                    found.add(host)
            except (ValueError, UnicodeError):
                raise ValueError('Invalid URL target') from None

        # Extract raw IPs
        for ip_match in cls._IP_PATTERN.findall(command):
            found.add(ip_match)

        # Extract domains, IPv6 literals, host:port, scheme-less host/path, and user@host tokens
        words = command.split()
        skip_next = False
        for idx, w in enumerate(words):
            if skip_next:
                skip_next = False
                continue
            clean = w.strip("'\";,()")
            if not clean:
                continue
            # Skip known non-target option values for the detected tool (e.g. curl -o out.sh)
            if tool is not None:
                opt_key = clean.lower() if ps_tool else clean
                if opt_key in value_opts:
                    skip_next = True
                    continue
                if idx == 0 and cls._normalize_tool_token(clean) == tool:
                    continue
            if "://" in clean:
                continue
            # Skip explicit local file paths (./evil.sh, ../app.py, /tmp/x, src/main.rs, C:\foo)
            if cls._looks_like_local_file_path(clean):
                continue
            # Handle user@host or user@host:/path (ssh/scp/sftp/rsync)
            user_host = cls._USER_HOST_PATTERN.match(clean)
            if user_host:
                host_part = user_host.group(1)
                try:
                    found.add(cls.normalize_target(host_part))
                except (ValueError, UnicodeError):
                    pass
                continue
            # Handle scp/rsync host:/path remote operands
            if tool in {"scp", "rsync"} and ":" in clean:
                hc = cls._HOST_COLON_PATH_PATTERN.match(clean)
                if hc:
                    host_part = hc.group(1)
                    try:
                        found.add(cls.normalize_target(host_part))
                    except (ValueError, UnicodeError):
                        pass
                    continue
            # Handle scheme-less host/path (e.g. evil.com/path, evil.sh/install, 192.0.2.1/api)
            if "/" in clean:
                m_path = cls._SCHEMELESS_HOST_PATH_PATTERN.match(clean)
                if m_path:
                    host_part = m_path.group(1)
                    lower_host = host_part.lower()
                    if not lower_host.endswith(cls._LOCAL_ONLY_EXTS):
                        if tool is not None or not lower_host.endswith(cls._AMBIGUOUS_CCTLD_EXTS):
                            try:
                                found.add(cls.normalize_target(host_part))
                            except (ValueError, UnicodeError):
                                pass
                continue
            # Distinguish IPv6 literals (>=2 colons, no '=') and host:port
            if ":" in clean and "\\" not in clean:
                hp = cls._HOST_PORT_PATTERN.match(clean)
                if hp:
                    host_part = hp.group(1)
                    lower_host = host_part.lower()
                    if not lower_host.endswith(cls._LOCAL_ONLY_EXTS) and (
                        cls._IP_PATTERN.fullmatch(host_part)
                        or host_part == "localhost"
                        or (
                            cls._DOMAIN_PATTERN.fullmatch(host_part)
                            and (tool is not None or not lower_host.endswith(cls._AMBIGUOUS_CCTLD_EXTS))
                        )
                    ):
                        try:
                            found.add(cls.normalize_target(host_part))
                        except (ValueError, UnicodeError):
                            pass
                    continue
                if clean.count(":") >= 2 and "=" not in clean and "/" not in clean:
                    try:
                        found.add(cls.normalize_target(clean))
                    except (ValueError, UnicodeError):
                        pass
                    continue
            # Strip outer brackets only after IPv6/host:port handling
            bare = clean.strip("[]{}")
            if not bare:
                continue
            if bare in ("localhost", "target.htb", "target.thm"):
                found.add(bare)
            elif cls._DOMAIN_PATTERN.fullmatch(bare):
                lower_bare = bare.lower()
                if lower_bare.endswith(cls._LOCAL_ONLY_EXTS):
                    continue
                if lower_bare.endswith(cls._AMBIGUOUS_CCTLD_EXTS):
                    # Real ccTLDs (.sh, .rs, .md, .py, .io, .ai, .co, .dev, etc.):
                    # treat as hostnames when passed to network tools (except scp/rsync local files),
                    # and as local files when invoked by non-network commands.
                    if tool is None or tool in {"scp", "rsync"}:
                        continue
                found.add(cls.normalize_target(bare))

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
        start = next(
            (i for i, word in enumerate(words) if cls._normalize_tool_token(word) in cls._TARGETED_TOOLS),
            None,
        )
        if start is None:
            raise ValueError('Cannot identify a literal tool invocation')
        tool = cls._normalize_tool_token(words[start])
        ps_tool = tool in {"iwr", "irm", "invoke-webrequest", "invoke-restmethod"}
        # Keep this list tool-specific: the same option can take a target in
        # another program. Unrecognized values are never silently discarded.
        value_options = cls._TOOL_VALUE_OPTIONS.get(tool, set())
        subcommands = {'dir', 'dns', 'vhost', 'fuzz'} if tool == 'gobuster' else set()
        port_tail_tools = {'nc', 'ncat', 'netcat', 'telnet', 'ftp'}
        found: set[str] = set()
        index = start + 1
        while index < len(words):
            word = words[index]
            if index == start + 1 and word in subcommands:
                index += 1
                continue
            opt_key = word.lower() if ps_tool else word
            if opt_key in value_options:
                index += 2
                if index > len(words):
                    raise ValueError('Missing option value')
                continue
            if ps_tool and opt_key in {'-uri', '-url'}:
                if index + 1 >= len(words):
                    raise ValueError('Missing URI option value')
                tgt = cls._extract_host_from_token(words[index + 1], tool=tool)
                if not tgt:
                    raise ValueError('Invalid URI option value')
                found.add(tgt)
                index += 2
                continue
            if not word.startswith('-'):
                allow_port = (tool in port_tail_tools and bool(found))
                tgt = cls._extract_host_from_token(word, tool=tool, allow_port_skip=allow_port)
                if tgt is not None:
                    found.add(tgt)
                elif tool not in {'scp', 'rsync'} and not allow_port:
                    raise ValueError('Unrecognized non-target operand for network tool')
            elif '=' in word:
                opt_name, opt_val = word.split('=', 1)
                if (opt_name.lower() if ps_tool else opt_name) not in value_options:
                    tgt = cls._extract_host_from_token(opt_val, tool=tool)
                    if tgt is not None:
                        found.add(tgt)
                    else:
                        raise ValueError('Invalid target in option assignment')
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

        # Check if the command uses any targeted network tool (including escaped/quoted/full-path forms)
        if not isinstance(command, str) or not command.strip() or len(command) > 10000:
            return False, 'Invalid command for scope validation'
        tool_name = cls._detect_targeted_tool(command)
        tool_used = tool_name is not None
        if tool_used:
            from core.shell_syntax import has_shell_operators
            file_input_re = r'(?i)(?:^|\s)(?:-iL|-iR|--input|--input-file)'
            if tool_name == 'curl':
                file_input_re = r'(?i)(?:^|\s)(?:-iL|-iR|--input|--input-file|-K|--config)'
            elif tool_name == 'wget':
                file_input_re = r'(?i)(?:^|\s)(?:-iL|-iR|--input|--input-file|-i)'
            if (has_shell_operators(command) or any(c in command for c in ('$', '`', '%', '*', '?'))
                    or re.search(r'\d(?:\.\d+){3}-|\d-\d.*\.', command)
                    or re.search(file_input_re, command)):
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
