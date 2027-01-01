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
    is_fish = dialect == 'fish'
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
            elif (
                character == '\\'
                and index + 1 < len(command)
                and (ansi_literal or (is_fish and command[index + 1] in ("'", "\\")))
            ):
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
    dialect = shell_name(shell)
    is_powershell = dialect in {'powershell', 'pwsh'}
    is_cmd = dialect == 'cmd'
    is_fish = dialect == 'fish'
    supports_ansi_c = dialect in {'bash', 'zsh', 'ksh'}
    quote = ""
    ansi_literal = False
    prev_was_unescaped_dollar = False
    escaped = False
    index = 0
    length = len(command)
    while index < length:
        character = command[index]
        if escaped:
            escaped = False
            prev_was_unescaped_dollar = False
            index += 1
            continue
        if quote == "'":
            if character == "'":
                if is_powershell and index + 1 < length and command[index + 1] == "'":
                    index += 2
                    continue
                quote = ""
                ansi_literal = False
            elif (
                character == "\\"
                and index + 1 < length
                and (ansi_literal or (is_fish and command[index + 1] in ("'", "\\")))
            ):
                index += 2
                continue
            prev_was_unescaped_dollar = False
            index += 1
            continue

        # Outside single quotes (unquoted or inside double quotes)
        if is_powershell and character == "`":
            escaped = True
            prev_was_unescaped_dollar = False
            index += 1
            continue
        if not is_powershell and not is_cmd and character == "\\":
            escaped = True
            prev_was_unescaped_dollar = False
            index += 1
            continue
        if is_cmd and character == "^" and not quote:
            escaped = True
            prev_was_unescaped_dollar = False
            index += 1
            continue

        # Command substitution: $(...) in POSIX/PowerShell and `...` in POSIX (even inside double quotes)
        if not is_cmd:
            if character == "$" and index + 1 < length and command[index + 1] == "(":
                return True
            if not is_powershell and character == "`":
                return True

        if quote == '"':
            if character == '"':
                if is_powershell and index + 1 < length and command[index + 1] == '"':
                    index += 2
                    continue
                quote = ""
            prev_was_unescaped_dollar = False
            index += 1
            continue

        if character == '"':
            quote = '"'
            prev_was_unescaped_dollar = False
        elif character == "'" and not is_cmd:
            quote = "'"
            ansi_literal = supports_ansi_c and prev_was_unescaped_dollar
            prev_was_unescaped_dollar = False
        elif character in ";&|<>\r\n":
            return True
        else:
            prev_was_unescaped_dollar = (character == "$")
        index += 1

    # Treat unclosed quotes or dangling escape conservatively as unsafe/requiring shell
    return bool(quote or escaped)
