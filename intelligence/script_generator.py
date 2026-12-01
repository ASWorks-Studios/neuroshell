# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Shell Script Generator
Converts natural language descriptions into .sh or .ps1 scripts.
Includes error handling, comments, and platform awareness.
"""

import os
import time
from dataclasses import dataclass
from pathlib import Path

from core.shell_syntax import quote_argument


@dataclass
class ScriptResult:
    """Generated script result."""
    filename: str
    content: str
    language: str  # "bash" or "powershell"
    description: str = ""
    saved_path: str = ""
    line_count: int = 0

    def display(self) -> str:
        lines = [
            f"\n📜 Generated Script: {self.filename}",
            f"   Language: {self.language} | {self.line_count} lines",
            "",
            self.content,
        ]
        if self.saved_path:
            lines.append(f"\n💾 Saved to: {self.saved_path}")
        return "\n".join(lines)


class ScriptGenerator:
    """Generate shell scripts from natural language."""

    def __init__(self, llm_client=None):
        self.llm = llm_client
        self.is_windows = os.name == "nt"

    def generate(self, description: str, filename: str = None) -> ScriptResult:
        """Generate a script from a natural language description."""
        lang = "powershell" if self.is_windows else "bash"
        ext = ".ps1" if self.is_windows else ".sh"

        if not filename:
            # Generate filename from description
            safe_name = "".join(c if c.isalnum() or c == "_" else "_" for c in description[:30].lower())
            filename = f"{safe_name}{ext}"

        if self.llm:
            return self._generate_with_llm(description, filename, lang)
        else:
            return self._generate_offline(description, filename, lang)

    def _generate_with_llm(self, description: str, filename: str, lang: str) -> ScriptResult:
        """Use LLM to generate a script."""
        system_prompt = (
            f"You are a {lang} script generator. Generate a complete, working {lang} script.\n"
            "Include:\n"
            "- A header comment with description and date\n"
            "- Error handling (set -e for bash, $ErrorActionPreference for PowerShell)\n"
            "- Helpful comments for each section\n"
            "- Input validation where needed\n"
            f"Respond with ONLY the {lang} script code, no markdown fences."
        )

        response = self.llm.generate(
            f"Generate a {lang} script that: {description}",
            system_prompt
        )

        if response.success:
            content = response.text.strip()
            # Remove markdown fences if present
            if content.startswith("```"):
                content = content.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

            return ScriptResult(
                filename=filename,
                content=content,
                language=lang,
                description=description,
                line_count=content.count("\n") + 1,
            )

        return self._generate_offline(description, filename, lang)

    def _generate_offline(self, description: str, filename: str, lang: str) -> ScriptResult:
        """Generate a basic script template without LLM."""
        if lang == "powershell":
            content = self._ps1_template(description)
        else:
            content = self._bash_template(description)

        return ScriptResult(
            filename=filename,
            content=content,
            language=lang,
            description=description,
            line_count=content.count("\n") + 1,
        )

    def save(self, script: ScriptResult, directory: str = None) -> str:
        """Save the generated script to disk."""
        directory = directory or os.getcwd()
        if (not script.filename or script.filename in {'.', '..'} or
                any(c in script.filename for c in '/\\\x00\r\n:')):
            raise ValueError('Script filename must be a single filename without path components')
        filepath = str(Path(directory).resolve() / script.filename)

        # Never overwrite an existing script or follow a pre-existing symlink.
        # Windows PowerShell 5.1 treats BOM-less scripts as the active ANSI code
        # page. A UTF-8 BOM also remains supported by PowerShell 7 on all hosts.
        encoding = 'utf-8-sig' if script.language == 'powershell' else 'utf-8'
        with open(filepath, "x", encoding=encoding, newline="\n") as f:
            f.write(script.content)

        # Make executable on Unix
        if not self.is_windows:
            os.chmod(filepath, 0o755)

        script.saved_path = filepath
        return filepath

    def _bash_template(self, description: str) -> str:
        description = ' '.join(description.splitlines())
        literal = quote_argument('Starting: ' + description, 'bash')
        return (
            f"#!/bin/bash\n"
            f"# {description}\n"
            f"# Generated by NeuroShell on {time.strftime('%Y-%m-%d %H:%M')}\n"
            f"\n"
            f"set -euo pipefail\n"
            f"IFS=$'\\n\\t'\n"
            f"\n"
            f"printf '%s\\n' {literal}\n"
            f"\n"
            f"# TODO: Add your commands here\n"
            f"# Example:\n"
            f"# command_1\n"
            f"# command_2\n"
            f"\n"
            f'echo "✅ Done!"\n'
        )

    def _ps1_template(self, description: str) -> str:
        description = ' '.join(description.splitlines())
        literal = quote_argument('Starting: ' + description, 'powershell')
        return (
            f"# {description}\n"
            f"# Generated by NeuroShell on {time.strftime('%Y-%m-%d %H:%M')}\n"
            f"\n"
            f'$ErrorActionPreference = "Stop"\n'
            f'[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n'
            f'$OutputEncoding = [Console]::OutputEncoding\n'
            f"\n"
            f'Write-Host {literal} -ForegroundColor Cyan\n'
            f"\n"
            f"# TODO: Add your commands here\n"
            f"# Example:\n"
            f"# command_1\n"
            f"# command_2\n"
            f"\n"
            f'Write-Host "✅ Done!" -ForegroundColor Green\n'
        )
