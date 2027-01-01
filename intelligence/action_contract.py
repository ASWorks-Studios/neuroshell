"""Conservative intent checks and typed rendering for the local action registry."""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from core.shell_syntax import quote_argument, shell_name
from intelligence.request_language import normalize_request, unquoted_text

_SLOT = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_NEGATION = re.compile(r"\b(?:do\s+not|don['’]t|never|without|except|but\s+not)\b", re.I)
_EXPLANATION = re.compile(
    r"^(?:explain|describe|why\b|how\s+(?:do|can|would|should|to)\b|what\s+does\b"
    r"|what(?:['’]?s|\s+is)\s+(?!(?:my\b|the\s+(?:current|free|available|system|python|node|git|local|public|ram|memory|disk|cpu)\b"
    r"|free\s+disk|disk\s+space|memory\s+usage|ram\s+usage|cpu\s+usage|system\s+uptime|(?:public|local|my)\s+ip|ip\s+address"
    r"|(?:using|running\s+on|listening\s+on)\s+port"
    r"|(?:using|draining|eating|hogging|consuming|taking(?:\s+up)?)\s+(?:the\s+|my\s+|all\s+)?(?:cpu|ram|memory|disk|storage|space|port)))"
    r"|tell\s+me\s+(?:what\b.+\bdoes\b|how\s+to\b|why\b)|help\s+me\s+understand|write\s+a\s+(?:poem|story))\b",
    re.I,
)
_SAFE_IF_PROBE = re.compile(
    r"^(?:check|test|see|verify)\s+if\s+(?:port\s+\d+|host\s+\S+|\S+\s+port\s+\d+"
    r"|\S+\s+is\s+(?:open|listening|reachable|up|online|alive))\b",
    re.I,
)
_CONDITIONAL = re.compile(r"\b(?:if|unless|when|once|after|before|until|tomorrow|tonight)\b", re.I)
_PREVIEW = re.compile(r"\bdry[ -]run\b|^(?:preview|simulate)\b", re.I)
_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10", "fifteen": "15", "twenty": "20", "thirty": "30",
    "sixty": "60", "ninety": "90", "hundred": "100",
}


def constraint_numbers(text: str) -> set[str]:
    """Extract standalone numeric constraints (digits and number words) in text."""
    surface = unquoted_text(normalize_request(text)).lower()
    nums = set(re.findall(r"\b\d+\b", surface))
    for word, digit in _NUMBER_WORDS.items():
        if re.search(rf"\b{word}\b", surface):
            nums.add(digit)
    return nums


def clarification_reason(query: str) -> str:
    """Return a reason that must survive all automatic fallback routes.

Constraints need a structured plan rather than a nearest-neighbour guess. The
caller can offer a read-only alternative, but cannot silently remove a constraint.
"""
    query = normalize_request(query)
    surface = unquoted_text(query)
    if _NEGATION.search(surface):
        return "This request contains an exclusion. Specify the exact action and targets for review."
    if _EXPLANATION.search(query):
        return "This is an explanation request. Use the explain feature; no command was selected."
    conditional_surface = (
        _SAFE_IF_PROBE.sub(" ", surface, count=1)
        if surface.lower().startswith(("check if ", "test if ", "see if ", "verify if "))
        else surface
    )
    if _CONDITIONAL.search(conditional_surface):
        return "This request has a condition or timing requirement. No command was selected; specify and review those steps first."
    if _PREVIEW.search(surface):
        return "This request asks for a preview or dry run. No execution command was selected; use an explicit tool-specific preview command."
    if re.fullmatch(r"(?:delete|remove|switch|checkout)\s+(?:the\s+)?(?:git\s+)?branch", query, re.I):
        return "Specify the branch name."
    if re.search(r"[\x00\r\n]", query):
        return "Use one request without control characters."
    return ""


def destructive_intent(query: str) -> bool:
    if clarification_reason(query):
        return False
    return bool(re.search(r"\b(?:delete|remove|prune|purge|wipe|discard|reset|kill|terminate|stop|clean|clear|destroy|drop)\b", query, re.I))


def destructive_command(command: str) -> bool:
    """Preserve known destructive effects even if a recipe omitted its flag."""
    return bool(re.search(
        r"\b(?:rm|rmdir|del|remove-item|stop-process|kill|pkill|killall|taskkill|fuser|shutdown|reboot)\b"
        r"|\b(?:format-volume|clear-disk|initialize-disk|remove-partition|clear-recyclebin|diskpart)\b"
        r"|\breg\s+delete\b|\bchmod\s+-R\s+777\s+/"
        r"|\bgit\s+(?:reset\s+--hard|clean\s+-(?:\w*f\w*|-force)|branch\s+-[dD]|checkout\s+--|push\s+(?:-f|--force)(?:\s|$))\b"
        r"|\bgit\s+push\s+\S+\s+\+\S+"
        r"|\bdocker\s+(?:(?:container|image|system|volume|network)\s+prune|rm|rmi|stop)\b"
        r"|\bgh\s+repo\s+delete\b|\bterraform\s+destroy\b|\bfind\b.*\s-delete\b",
        command, re.I))


def request_constraint_reason(query: str, canonical: str, template: str, slots: dict[str, str]) -> str:
    """Reject retrieval that drops an explicit target, scope, tool or format.

    This is a conservative retrieval guard, not a general semantic parser. A
    generative planner may handle richer requests through its own reviewed plan.
    """
    required = set(_SLOT.findall(template))
    canonical_low = canonical.casefold()
    for key in {"dir", "file", "branch", "container", "user", "repo", "count", "ext", "pkg"} & slots.keys():
        if key in required:
            continue
        val = slots[key].casefold().strip()
        if not val:
            continue
        # Use token/boundary matching so e.g. ext='py' NEVER falsely matches 'python'.
        if key == "ext":
            ext_pat = rf"(?<![A-Za-z0-9_])\.?{re.escape(val.lstrip('.'))}(?![A-Za-z0-9_])"
            if not re.search(ext_pat, canonical_low):
                return f"The retrieved action does not preserve the requested {key}."
        elif not re.search(rf"(?<![A-Za-z0-9_]){re.escape(val)}(?![A-Za-z0-9_])", canonical_low):
            return f"The retrieved action does not preserve the requested {key}."
    for match in re.finditer(
        r"\b(?:in|under|within|for|from)\s+(?:the\s+)?(?:project|directory|folder|file|user|namespace|container)\s+\S+",
        query, re.I,
    ):
        if match.group().casefold() not in canonical.casefold():
            return "The retrieved action does not support this scope."
    # An explicit tool is an execution constraint, even if two tools have similar
    # descriptions in the embedding space (for example npm and pip).
    tools = {"python", "pip", "npm", "pnpm", "yarn", "bun", "uv", "docker", "podman"}
    requested = set(re.findall(r"\w+", query.casefold())) & tools
    supported = set(re.findall(r"\w+", (canonical + " " + template).casefold()))
    if requested - supported:
        return "The retrieved action uses a different tool."
    for match in re.finditer(r"\b(?:as|in|output(?:\s+as)?)\s+(json|csv|yaml|xml)\b", query, re.I):
        if match.group(1).casefold() not in supported:
            return "The retrieved action does not support the requested output format."
    if re.search(r"\b(?:only|at\s+most|at\s+least)\b", query, re.I) and not re.search(
        r"\b(?:only|at\s+most|at\s+least)\b", canonical, re.I
    ):
        return "The retrieved action does not establish the requested restriction."
    return ""


def render_slots(template: str, slots: dict[str, str], windows: bool = False, *, shell: str | None = None) -> str:
    """Render required fields; never invent a target or interpolate shell code.

Registry placeholders embedded within a token (e.g. ``{out}.tar.gz``) remain
valid with POSIX/PowerShell single-quoted argument fragments. Values inside an
already quoted token must use the conservative character set.
"""
    dialect = shell_name(shell, "Windows" if windows else "Linux")
    required = set(_SLOT.findall(template))
    missing = required - slots.keys()
    if missing:
        raise ValueError("Missing required arguments: " + ", ".join(sorted(missing)))
    checked: dict[str, str] = {}
    for key in required:
        value = str(slots[key])
        if not value or any(ord(c) < 32 for c in value) or value.startswith("-"):
            raise ValueError(f"Invalid {key}")
        if any(c in value for c in ";&|`$<>\"'"):
            raise ValueError(f"Shell syntax is not permitted in {key}")
        if dialect == "cmd" and any(c in value for c in "%!"):
            raise ValueError(f"CMD expansion is not permitted in {key}")
        if key in {"port", "lport", "sport"}:
            if not value.isdecimal() or not 1 <= int(value) <= 65535:
                raise ValueError(f"Invalid {key}")
        if key == "subnet":
            ipaddress.ip_network(value, strict=False)
        if key in {"ip", "lhost"}:
            ipaddress.ip_address(value)
        if key == "url":
            url = urlsplit(value)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username:
                raise ValueError("Invalid URL")
        if key == "branch" and (".." in value or "@{" in value or value.endswith(".lock")):
            raise ValueError("Invalid branch")
        checked[key] = value

    # Only fuse simple dot-extension suffixes (e.g. `{out}.exe`, `{out}.tar.gz`) outside quotes
    # so adjacent slots or delimiter paths (e.g. `sed 's/{old}/{new}/g'`) are always checked individually.
    suffix_pattern = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}((?:\.[A-Za-z0-9_]+)*)")

    def replace(match: re.Match[str]) -> str:
        value = checked[match.group(1)]
        suffix = match.group(2) or ""
        prefix = template[:match.start()]
        in_single = prefix.count("'") % 2 == 1
        in_double = prefix.count('"') % 2 == 1
        if in_single or in_double:
            if in_double and value.endswith("\\"):
                raise ValueError(f"Trailing backslash is not permitted inside quoted {match.group(1)}")
            if re.search(r"\bsed\b", template) and re.search(r"s/", prefix) and ("/" in value or "\\" in value):
                raise ValueError(f"Delimiter characters are not permitted inside sed {match.group(1)}")
            return value + suffix
        return quote_argument(value + suffix, dialect)

    return suffix_pattern.sub(replace, template)
