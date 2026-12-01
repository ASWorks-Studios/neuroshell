"""Shell dialect utilities shared by translation and execution.

The selected interpreter, rather than the host OS, determines quoting and
control flow. These helpers render trusted syntax and literal arguments only.
"""
from __future__ import annotations

import os
import re
import shlex


def split_control_arguments(text: str) -> list[str]:
    """Split internal command arguments without expanding or consuming backslashes.

    Shell command bodies must stay intact and must not use this parser. Both
    quote styles group paths with spaces; Windows separators remain literal.
    """
    lexer = shlex.shlex(text, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = ""
    return list(lexer)


def shell_name(shell: str | None, os_name: str | None = None) -> str:
    if not shell:
        return "powershell" if (os_name == "Windows" or (os_name is None and os.name == "nt")) else "bash"
    name = shell.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.removesuffix(".exe")


def quote_argument(value: str, shell: str) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        raise ValueError("Argument contains control characters")
    dialect = shell_name(shell)
    if dialect in {"powershell", "pwsh"}:
        # Windows PowerShell 5.1 strips embedded double quotes when forwarding
        # single-quoted arguments to native executables, enabling argv splitting.
        if '"' in value:
            raise ValueError("Argument containing double quotes cannot be safely represented in PowerShell")
        if re.fullmatch(r"[A-Za-z0-9_./:\\-]+", value):
            return value
        if value.endswith("\\"):
            raise ValueError("Whitespace-containing argument ending with backslash cannot be safely represented in PowerShell")
        return "'" + value.replace("'", "''") + "'"
    if dialect == "cmd":
        # Percent and delayed expansion occur even within quoted CMD arguments.
        if any(c in value for c in '%!"\r\n'):
            raise ValueError("Argument cannot be represented literally in CMD")
        if re.fullmatch(r"[A-Za-z0-9_./:\\-]+", value):
            return value
        # Double trailing backslashes so MSVC CommandLineToArgvW does not treat \" as an escaped quote.
        trailing = len(value) - len(value.rstrip("\\"))
        return '"' + value + ("\\" * trailing) + '"'
    if dialect not in {"sh", "bash", "zsh", "fish", "dash", "ksh"}:
        raise ValueError(f"Unsupported shell dialect: {dialect}")
    return shlex.quote(value)


def chain_commands(commands: list[str], shell: str) -> str:
    """Run each subsequent step only if its predecessor succeeds without killing interactive shells."""
    if not commands or any(not isinstance(c, str) or not c.strip() for c in commands):
        raise ValueError("A command chain must contain non-empty strings")
    if shell_name(shell) in {"powershell", "pwsh"}:
        # Nest with `if ($?)` so failing early skips remaining steps while preserving
        # $LASTEXITCODE/$? cleanly and never terminating the interactive PTY shell via `exit`.
        chained = commands[-1]
        for cmd in reversed(commands[:-1]):
            chained = f"{cmd}; if ($?) {{ {chained} }}"
        return chained
    return " && ".join(commands)


def mask_single_quoted_literals(command: str, shell: str) -> str:
    """Hide non-expanding literals for substitution checks, preserving offsets.

    Double-quoted text remains visible because it can evaluate substitutions.
    CMD uses different quoting and is deliberately left untouched.
    """
    dialect = shell_name(shell)
    if dialect not in {'powershell', 'pwsh', 'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish'}:
        return command
    powershell = dialect in {'powershell', 'pwsh'}
    supports_ansi_c = dialect in {'bash', 'zsh', 'ksh'}
    escape = '`' if powershell else '\\'
    result = list(command)
    quote = ''
    index = 0
    ansi_literal = False
    prev_was_unescaped_dollar = False
    while index < len(command):
        character = command[index]
        if quote == "'":
            result[index] = ' '
            if character == "'":
                if powershell and index + 1 < len(command) and command[index + 1] == "'":
                    index += 1
                    result[index] = ' '
                else:
                    quote = ''
                    ansi_literal = False
            elif ansi_literal and character == '\\' and index + 1 < len(command):
                index += 1
                result[index] = ' '
            prev_was_unescaped_dollar = False
        elif character == escape and index + 1 < len(command):
            index += 1
            prev_was_unescaped_dollar = False
        elif quote == '"':
            if character == '"':
                if powershell and index + 1 < len(command) and command[index + 1] == '"':
                    index += 1
                else:
                    quote = ''
            prev_was_unescaped_dollar = False
        elif character == "'":
            quote = character
            ansi_literal = supports_ansi_c and prev_was_unescaped_dollar
            result[index] = ' '
            prev_was_unescaped_dollar = False
        elif character == '"':
            quote = character
            prev_was_unescaped_dollar = False
        else:
            prev_was_unescaped_dollar = (character == '$')
        index += 1
    # An incomplete literal is not evidence that its contents are safe.
    return command if quote else ''.join(result)


def has_shell_operators(command: str, shell: str | None = None) -> bool:
    """Detect syntax that must be left to the interpreter, outside literals."""
    dialect = shell_name(shell) if shell else None
    is_powershell = dialect in {'powershell', 'pwsh'} if dialect else True
    is_cmd = dialect == 'cmd'
    quote = ""
    escaped = False
    for character in command:
        if escaped:
            escaped = False
            continue
        if is_powershell and character == "`" and quote != "'":
            escaped = True
            continue
        if not is_powershell and not is_cmd and character == "\\" and quote != "'":
            escaped = True
            continue
        if is_cmd and character == "^" and not quote:
            escaped = True
            continue
        if quote:
            if character == quote:
                quote = ""
            continue
        if character == '"' or (character == "'" and not is_cmd):
            quote = character
        elif character in ";&|<>\r\n":
            return True
    return False
