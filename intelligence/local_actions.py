"""Literal argument handling for deterministic, fully matched local requests."""
from __future__ import annotations

import re

from core.shell_syntax import quote_argument, shell_name

_VALUE = r'''(?:"[^"\r\n]+"|'[^'\r\n]+'|[^\s'";|&<>`$]+)'''
_PLACEHOLDER = re.compile(r"\{(\d+)\}")


def literal_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if not value or any(ord(c) < 32 for c in value) or value.startswith("-"):
        raise ValueError("Specify a literal target, not an option")
    return value


def render_pattern(template: str, groups: tuple[str | None, ...], shell: str) -> str:
    """Fill positional fields once, retaining whitespace and requiring arguments."""
    def replace(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if index >= len(groups):
            raise ValueError("This command requires an additional argument")
        raw_value = groups[index]
        if raw_value is None:
            raise ValueError("This command requires an additional argument")
        value = literal_value(raw_value)
        # Legacy templates sometimes put a field inside shell source or quotes.
        # Only inert text may be inserted there; ordinary argument fields use
        # the actual interpreter's literal quoting.
        prefix = template[:match.start()]
        in_single = prefix.count("'") % 2 == 1
        in_double = prefix.count('"') % 2 == 1
        if in_single or in_double:
            if any(c in value for c in "\"'`$;&|<>%!\r\n"):
                raise ValueError("Argument is unsafe inside this command template")
            if in_double and value.endswith("\\"):
                raise ValueError("Trailing backslash is unsafe inside this command template")
            if "sed " in template and ("/" in value or "\\" in value):
                raise ValueError("Delimiters are unsafe inside sed substitution templates")
            return value
        return quote_argument(value, shell)

    return _PLACEHOLDER.sub(replace, template).strip()


_TOOL_VERSION_RE = re.compile(
    r"^(?:show|check|get|print|display|what(?:'s| is)(?:\s+(?:the|my))?)\s+"
    r"(?:the\s+|my\s+)?(?:installed\s+|current\s+)?"
    r"(?P<tool>c\+\+|cpp|g\+\+|gcc|clang\+\+|clang|java|javac|python3|python|py|"
    r"pip3|pip|nodejs|node|javascript|npm|rustc|rust|golang|go|git|docker|cmake|"
    r"dotnet|powershell|pwsh|ruby|php|kubectl|terraform)"
    r"(?:\s+(?:programming\s+)?(?:language|compiler|runtime|cli|tool))?\s+version"
    r"(?:\s+and\s+(?:path|location))?\??$",
    re.I,
)

_TOOL_VERSION_MAP = {
    "c++": "g++ --version",
    "cpp": "g++ --version",
    "g++": "g++ --version",
    "gcc": "gcc --version",
    "clang": "clang --version",
    "clang++": "clang++ --version",
    "java": "java -version",
    "javac": "javac -version",
    "python": "python --version",
    "python3": "python3 --version",
    "py": "py --version",
    "pip": "pip --version",
    "pip3": "pip3 --version",
    "node": "node --version",
    "nodejs": "node --version",
    "javascript": "node --version",
    "npm": "npm --version",
    "rust": "rustc --version",
    "rustc": "rustc --version",
    "go": "go version",
    "golang": "go version",
    "git": "git --version",
    "docker": "docker --version",
    "cmake": "cmake --version",
    "dotnet": "dotnet --version",
    "ruby": "ruby --version",
    "php": "php --version",
    "kubectl": "kubectl version --client",
    "terraform": "terraform --version",
}


def tool_version_action(query: str, shell: str) -> str | None:
    """Resolve common tool/language version queries locally in sub-millisecond time."""
    cleaned = (query or "").strip()
    match = _TOOL_VERSION_RE.fullmatch(cleaned)
    if not match:
        return None
    tool = match.group("tool").lower()
    dialect = shell_name(shell)
    if tool in {"powershell", "pwsh"}:
        if dialect in {"powershell", "pwsh"}:
            return "$PSVersionTable.PSVersion"
        return "pwsh --version" if tool == "pwsh" else "powershell -NoProfile -Command \"$PSVersionTable.PSVersion\""
    if tool == "python" and dialect in {"powershell", "pwsh"} and "and path" in cleaned.lower():
        return "python --version; (Get-Command python).Source"
    return _TOOL_VERSION_MAP.get(tool)


def file_action(query: str, shell: str) -> str | None:
    """Render basic filesystem requests with exact targets, including spaces."""
    dialect = shell_name(shell)
    if re.fullmatch(
        r"(?:(?:show|display|print|what(?:'s| is))\s+(?:the\s+)?(?:current\s+|present\s+)?(?:working\s+)?(?:directory|dir|folder)|where am i)\??",
        query,
        re.I,
    ):
        return 'Get-Location' if dialect in {'powershell', 'pwsh'} else 'cd' if dialect == 'cmd' else 'pwd'
    patterns = [
        (rf"(?:make|create|new)\s+(?:a\s+)?(?:new\s+)?(?:directory|folder|dir)\s+(?:(?:called|named|name)\s+)?({_VALUE})", "mkdir"),
        (rf"(?:make|create|new)\s+(?:a\s+)?(?:new\s+)?file\s+(?:(?:called|named|name)\s+)?({_VALUE})", "touch"),
        (rf"(?:show|list|view)\s+(?:all\s+)?files?(?:\s+in\s+({_VALUE}))?", "list"),
        (rf"(?:copy|cp)\s+({_VALUE})\s+(?:to\s+)?({_VALUE})", "copy"),
        (rf"(?:move|mv|rename)\s+({_VALUE})\s+(?:to\s+)?({_VALUE})", "move"),
        (rf"(?:delete|remove|rm)\s+(?:the\s+)?(?:file\s+)?({_VALUE})", "delete"),
        (rf"(?:read|display|show|view|open)\s+(?:the\s+)?(?:contents?\s+of\s+)?(?:file\s+)?({_VALUE})", "read"),
    ]
    for pattern, action in patterns:
        match = re.fullmatch(pattern, query, re.I)
        if not match:
            continue
        if action in {"read", "delete"} and match.group(1):
            raw_tok = match.group(1).strip("\"'")
            # Reject natural clauses (`delete branch`, `read readme of repo`, `show status`, `open browser`).
            if not re.search(r"\bfile\b", query, re.I) and not any(ch in raw_tok for ch in (".", "/", "\\")):
                continue
            if action == "delete" and re.search(r"\b(?:branch|repo|repository|container|image|volume|pod|service|folder|directory|dir|bookmark|tag|stash|commit|process)\b", query, re.I):
                continue
        if action in {"copy", "move"} and not re.search(r"\bto\b", query, re.I):
            # When omitting `to`, require both tokens to look like filenames/paths (avoid hijacking English prose).
            g1, g2 = (match.group(1) or "").strip("\"'"), (match.group(2) or "").strip("\"'")
            if not (any(ch in g1 for ch in (".", "/", "\\")) and any(ch in g2 for ch in (".", "/", "\\"))):
                continue
        values = [literal_value(g) if g is not None else "." for g in match.groups()]
        args = [quote_argument(value, dialect) for value in values]
        if dialect in {"powershell", "pwsh"}:
            templates = {
                "mkdir": "New-Item -ItemType Directory -Path {0}",
                "touch": "New-Item -ItemType File -Path {0}",
                "list": "Get-ChildItem -LiteralPath {0}",
                "copy": "Copy-Item -LiteralPath {0} -Destination {1}",
                "move": "Move-Item -LiteralPath {0} -Destination {1}",
                "delete": "Remove-Item -LiteralPath {0}",
                "read": "Get-Content -LiteralPath {0}",
            }
        elif dialect == "cmd":
            templates = {
                "mkdir": "mkdir {0}",
                "touch": "if not exist {0} type nul > {0}",
                "list": "dir {0}",
                "copy": "copy {0} {1}",
                "move": "move {0} {1}",
                "delete": "del {0}",
                "read": "type {0}",
            }
        else:
            templates = {
                "mkdir": "mkdir -- {0}",
                "touch": "touch -- {0}",
                "list": "ls -- {0}",
                "copy": "cp -- {0} {1}",
                "move": "mv -- {0} {1}",
                "delete": "rm -- {0}",
                "read": "cat -- {0}",
            }
        return templates[action].format(*args)
    return None
