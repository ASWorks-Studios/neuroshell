# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell Help System
Interactive tutorial and contextual help with smart hints.
"""

from dataclasses import dataclass


@dataclass
class HelpEntry:
    """A help topic."""
    topic: str
    title: str
    content: str
    examples: list[str]


class HelpSystem:
    """Contextual help and smart hints."""

    TOPICS = {
        "translate": HelpEntry(
            topic="translate",
            title="Natural Language Translation (Dual-Engine v2)",
            content="Type in plain English and NeuroShell converts it 100% offline.\n"
                    "Tier-1 BGE-Small INT8 ONNX matches 314 actions across 5 ecosystems in ~5ms,\n"
                    "while Tier-2 Qwen2.5-Coder-0.5B handles open-ended requests and 2-4 step plans.\n"
                    "Use [y] Run, [e] Edit, [x] Explain, or [n] Cancel to review proposals safely.",
            examples=[
                '"show top 7 cpu processes" -> Get-Process / ps sorted by CPU',
                '"compress folder logs into backup.tar.gz" -> tar -czf backup.tar.gz logs',
                '"create directory logs and check git status" -> Safe 2-step plan',
            ],
        ),
        "fix": HelpEntry(
            topic="fix",
            title="Smart Error Shield & Fixer LoRA",
            content="When a command fails, type 'fix' and NeuroShell diagnoses the error\n"
                    "locally using fast pattern classifiers and the 0ms hot-swap Fixer LoRA.\n"
                    "All suggested repairs are screened by the Safety Shield before confirmation.",
            examples=[
                'Type "fix" after any error',
                'Type "fix last error" for explicit fix request',
            ],
        ),
        "safety": HelpEntry(
            topic="safety",
            title="4-Layer Safety System",
            content="Every command (including edited [e] commands and multi-step plans) passes 4 safety checks:\n"
                    "1. Pattern matching (instant): blocks rm -rf /, format C:, fork bombs\n"
                    "2. Pipe & subshell analysis: flags unsafe redirections and chaining\n"
                    "3. Blast-radius preview: counts affected files/MB before deletion\n"
                    "4. RBAC Policy & Argument Fidelity: preserves exact counts/paths and enforces scope",
            examples=[
                'rm -rf / -> BLOCKED',
                'rm file.txt -> CAUTION: File deletion [y/e/x/n]',
                'ls -la -> SAFE',
            ],
        ),
        "explain": HelpEntry(
            topic="explain",
            title="Offline Command Explainer (Explainer LoRA)",
            content="Press [x] at any interactive review prompt or use 'explain: <command>'\n"
                    "to get an offline breakdown of flags and risks via the 0ms Explainer LoRA.",
            examples=[
                'Press [x] on [y] Run [e] Edit [x] Explain [n] Cancel',
                'explain: tar -xzf archive.tar.gz',
                'explain: chmod 755 script.sh',
            ],
        ),
        "undo": HelpEntry(
            topic="undo",
            title="Undo / Rollback",
            content="Type 'undo' to restore files modified by the last command.\n"
                    "NeuroShell takes snapshots before destructive operations.",
            examples=[
                'Type "undo" after accidentally deleting a file',
            ],
        ),
        "search": HelpEntry(
            topic="search",
            title="Semantic Search & Personal Cache",
            content="Search command history via SQLite FTS5 (Ctrl+R) or by meaning.\n"
                    "Verified safe translations are stored in your Personal Semantic Cache\n"
                    "using 384-d BGE-Small vectors with strict number and filename guards.",
            examples=[
                'Press Ctrl+R for instant FTS5 fuzzy history search',
                'search: "cleaning up disk space"',
            ],
        ),
        "dashboard": HelpEntry(
            topic="dashboard",
            title="Dashboard (F2)",
            content="Press F2 to open the dashboard showing:\n"
                    "• Session stats and uptime\n"
                    "• Feedback accuracy (accept/reject rates)\n"
                    "• Provenance breakdown (LLM vs cached vs pattern)\n"
                    "• Pipeline traces",
            examples=["Press F2"],
        ),
        "policy": HelpEntry(
            topic="policy",
            title="Safety Policy Profiles & Roles",
            content="NeuroShell supports policy profiles and user roles for production governance.\n"
                    "Profiles: dev, staging, production\n"
                    "Roles: admin, developer, operator, viewer\n"
                    "Use policy commands to inspect and update active safety context at runtime.\n"
                    "Safety audit logs can be exported to JSON/CSV and include hash-chain metadata.",
            examples=[
                'policy',
                'policy profile production',
                'policy role operator',
                'policy audit export',
                'policy audit export ./audit.csv',
                'policy audit verify ./audit.csv',
                'help safety',
            ],
        ),
        "plugins": HelpEntry(
            topic="plugins",
            title="Legacy Python Plugins Retired",
            content="In-process Python plugins and /plugins are retired.\n"
                    "No plugin code is loaded; files and trust records are preserved.\n"
                    "Use explicit reviewed project commands. The separate WASM runtime\n"
                    "is not enabled by these commands and is not production-qualified.",
            examples=['help plugins'],
        ),
        "deploy": HelpEntry(
            topic="deploy",
            title="Deployment Promotion & Rollback",
            content="NeuroShell supports staged deployment metadata with release verification.\n"
                    "Use promote for signature-verified releases, rollback for fast recovery,\n"
                    "drift checks to validate runtime config integrity, and canary rollout auto-rollback\n"
                    "based on SLO budget burn. Trusted key allowlist is required for verified promotion.",
            examples=[
                'deploy status',
                'deploy key add ./keys/release-public.pem',
                'deploy key list',
                'deploy promote production 4.1.0 ./deploy/profiles/production.toml ./dist/release-manifest.json ./dist/SHA256SUMS ./keys/release-public.pem',
                'deploy canary production 4.1.0 ./deploy/profiles/production.toml ./dist/release-manifest.json ./dist/SHA256SUMS ./keys/release-public.pem 1.0',
                'deploy rollback',
                'deploy drift ./deploy/profiles/production.toml',
                'deploy audit export ./deploy_audit.json',
                'deploy audit verify ./deploy_audit.json',
            ],
        ),
        "browser": HelpEntry(
            topic="browser",
            title="Browser Access & Automation",
            content="NeuroShell now supports production browser workflows.\n"
                    "Use lightweight fetch/extract for web intelligence and optional\n"
                    "Playwright-powered screenshot automation for deterministic capture.",
            examples=[
                'browser status',
                'browser open https://example.com',
                'browser fetch https://example.com',
                'browser extract https://example.com',
                'browser screenshot https://example.com ./artifacts/home.png',
                'pip install playwright && playwright install chromium',
            ],
        ),
        "github": HelpEntry(
            topic="github",
            title="GitHub API-Style Operations",
            content="NeuroShell can manage PRs and issues via GitHub CLI (gh) with auth checks.\n"
                    "This extends beyond plain git so you can inspect and automate repository collaboration.",
            examples=[
                'github status',
                'github repo set owner/repo',
                'github repo current',
                'github repo --repo owner/repo',
                'github pr list open',
                'github pr view 42 --repo owner/repo',
                'github pr create "Release 4.1" "Production release notes" --base main --head release/4.1 --repo owner/repo',
                'github issue list open --repo owner/repo',
                'github issue create "Bug: crash" "Steps to reproduce..." --repo owner/repo',
                'gh auth login',
            ],
        ),
    }

    def __init__(self, config):
        self.config = config
        self._shown_hints: set = set()

    def get_help(self, topic: str = "") -> str:
        """Get help on a topic, or show all topics."""
        if not topic:
            lines = ["📖 NeuroShell Help Topics:\n"]
            for key, entry in self.TOPICS.items():
                lines.append(f"  help {key:<12} → {entry.title}")
            lines.append("\n  Type 'help <topic>' for details")
            return "\n".join(lines)

        entry = self.TOPICS.get(topic.lower())
        if not entry:
            return f"❓ Unknown topic: '{topic}'. Type 'help' to see all topics."

        lines = [f"\n📖 {entry.title}", "─" * 40, entry.content, "\nExamples:"]
        for ex in entry.examples:
            lines.append(f"  {ex}")
        return "\n".join(lines)

    def get_hint(self, context: str) -> str | None:
        """Get a contextual hint based on current situation."""
        if not self.config.hints_enabled:
            return None

        hints = {
            "first_error": '💡 Tip: Type "fix" to auto-fix that error',
            "first_nl": "💡 Tip: I can translate natural language → shell commands",
            "first_danger": "💡 Tip: I block dangerous commands automatically. Type 'help safety'",
            "first_policy": "💡 Tip: Use 'policy' to view active safety profile and role",
            "long_output": "💡 Tip: Press F2 to see the dashboard",
        }

        hint = hints.get(context)
        if hint and context not in self._shown_hints:
            self._shown_hints.add(context)
            return hint
        return None


class OnboardingTutorial:
    """Interactive first-time tutorial."""

    STEPS = [
        {
            "title": "Welcome to NeuroShell!",
            "content": "I am your local-first terminal. I understand PowerShell, CMD, Bash, Zsh, Git + gh, and plain English 100% offline.",
            "prompt": "Try typing: show top 5 cpu processes",
        },
        {
            "title": "Review & Safety First",
            "content": "Every command passes the 4-layer Safety Shield. Use [y] Run, [e] Edit, [x] Explain, or [n] Cancel before mutating disk.",
            "prompt": "Try typing: rm -rf /   (don't worry, I'll block it!)",
        },
        {
            "title": "Smart Error Shield",
            "content": "When a command fails, NeuroShell analyzes stderr locally with pattern diagnostics and the 0ms Fixer LoRA.",
            "prompt": "Try running a command that fails, then type: fix",
        },
        {
            "title": "Offline Command Explanation",
            "content": "Press [x] during interactive review or type 'explain: <cmd>' for an instant local breakdown of flags and risks.",
            "prompt": "Try typing: explain: tar -xzf archive.tar.gz",
        },
        {
            "title": "You're Ready!",
            "content": "Type '/help' anytime to see shortcuts, or '/status' for diagnostics.\n"
                       "Type 'undo' to rollback recorded file mutations.\n"
                       "Safe commands you approve are remembered in your Personal Semantic Cache!",
            "prompt": "",
        },
    ]

    def __init__(self):
        self._current_step = 0
        self._completed = False

    @property
    def is_completed(self) -> bool:
        return self._completed

    def get_current_step(self) -> dict | None:
        if self._current_step >= len(self.STEPS):
            self._completed = True
            return None
        return self.STEPS[self._current_step]

    def advance(self):
        self._current_step += 1
        if self._current_step >= len(self.STEPS):
            self._completed = True

    def skip(self):
        self._completed = True
