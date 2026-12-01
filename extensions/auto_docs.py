# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Auto-Documentation Generator
Generates markdown docs from command history, patterns, and session logs.
"""

import os
import tempfile
import time

from config import NEUROSHELL_DIR

DOCS_DIR = NEUROSHELL_DIR / "docs"


def _scrub(text: str) -> str:
    try:
        from intelligence.pii_scrubber import scrub
        return scrub(text)
    except Exception:
        return text


class AutoDocsGenerator:
    """Generates documentation from user's command patterns and history."""

    def __init__(self, history_store, pattern_learner):
        self.history = history_store
        self.patterns = pattern_learner
        DOCS_DIR.mkdir(parents=True, exist_ok=True)

    def generate_cheatsheet(self, cwd: str = "", limit: int = 50) -> str:
        """Generate a command cheatsheet from frequent commands."""
        frequent = self.history.get_frequent(limit)
        if not frequent:
            return "No command history yet."

        lines = [
            "# NeuroShell Command Cheatsheet",
            f"_Generated: {time.strftime('%Y-%m-%d %H:%M')}_\n",
        ]

        # Group by category (first word of command)
        categories: dict[str, list] = {}
        for cmd, count in frequent:
            parts = (cmd or "").strip().split()
            if not parts:
                continue
            first_word = parts[0]
            safe_cmd = _scrub(cmd)
            if first_word not in categories:
                categories[first_word] = []
            categories[first_word].append((safe_cmd, count))

        for category, cmds in sorted(categories.items()):
            lines.append(f"\n## {category}")
            lines.append("| Command | Uses |")
            lines.append("|---------|------|")
            for cmd, count in sorted(cmds, key=lambda x: x[1], reverse=True):
                lines.append(f"| `{cmd}` | {count} |")

        return "\n".join(lines)

    def generate_workflow_doc(self) -> str:
        """Generate workflow documentation from learned patterns."""
        if self.patterns is None:
            return "No patterns detected yet. Keep using NeuroShell!"
        self.patterns.learn_from_history()
        patterns = self.patterns.get_patterns(min_frequency=2)

        if not patterns:
            return "No patterns detected yet. Keep using NeuroShell!"

        lines = [
            "# Detected Workflows",
            f"_Generated: {time.strftime('%Y-%m-%d %H:%M')}_\n",
        ]

        # Sequence patterns
        sequences = [p for p in patterns if p.pattern_type == "sequence"]
        if sequences:
            lines.append("\n## Common Command Sequences\n")
            for i, p in enumerate(sequences[:20], 1):
                lines.append(f"{i}. `{_scrub(str(p.data['first']))}` → `{_scrub(str(p.data['then']))}` ({p.frequency}x)")

        # Directory patterns
        dir_patterns = [p for p in patterns if p.pattern_type == "directory"]
        if dir_patterns:
            lines.append("\n## Directory-Specific Commands\n")
            current_dir = ""
            for p in dir_patterns[:20]:
                d = p.data.get("cwd", "")
                if d != current_dir:
                    lines.append(f"\n### `{d}`")
                    current_dir = d
                lines.append(f"- `{_scrub(str(p.data['command']))}` ({p.frequency}x)")

        return "\n".join(lines)

    def generate_error_playbook(self) -> str:
        """Generate error fix playbook from cached solutions."""
        fixes = self.history.get_all_fixes()
        if not fixes:
            return "No error fixes recorded yet."

        lines = [
            "# Error Fix Playbook",
            f"_Generated: {time.strftime('%Y-%m-%d %H:%M')}_\n",
        ]

        for fix in fixes[:30]:
            lines.append("\n### Error Pattern")
            lines.append(f"**Error:** `{_scrub(str(fix.get('error_preview', '')[:100]))}`")
            lines.append(f"**Fix:** `{_scrub(str(fix.get('fix_command', '')))}`")
            lines.append(f"**Source:** {fix.get('source', '')} | **Successes:** {fix.get('success_count', 0)}")
            lines.append("---")

        return "\n".join(lines)

    def save_doc(self, content: str, filename: str) -> str:
        """Save generated documentation atomically inside DOCS_DIR (blocks traversal/symlinks)."""
        if not isinstance(filename, str) or not filename.strip() or "/" in filename or "\\" in filename or ".." in filename:
            raise ValueError(f"Invalid documentation filename: {filename!r}")
        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        base = DOCS_DIR.resolve()
        candidate = DOCS_DIR / filename
        if candidate.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink: {filename!r}")
        resolved = candidate.resolve()
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"Documentation path escapes docs directory: {filename!r}") from exc

        fd, tmp_path = tempfile.mkstemp(dir=str(DOCS_DIR), prefix="doc_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(_scrub(content))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, str(candidate))
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        return str(candidate)

    def generate_all(self) -> dict[str, str]:
        """Generate all docs and return file paths."""
        docs = {}

        cheatsheet = self.generate_cheatsheet()
        docs["cheatsheet"] = self.save_doc(cheatsheet, "cheatsheet.md")

        workflows = self.generate_workflow_doc()
        docs["workflows"] = self.save_doc(workflows, "workflows.md")

        playbook = self.generate_error_playbook()
        docs["error_playbook"] = self.save_doc(playbook, "error_playbook.md")

        return docs
