# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell NL → Command Translator — Production Grade
Multi-step translation with disambiguation, context-aware prompt building,
confidence calibration, learn-from-feedback integration, and
advanced smart-open resolution (folders, apps, URLs, system shortcuts).
"""

import base64
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from core.shell_syntax import chain_commands, quote_argument, shell_name
from intelligence.action_contract import clarification_reason, destructive_command
from intelligence.local_actions import file_action, literal_value, render_pattern, tool_version_action
from intelligence.project_graph import WorkspaceProjectGraph
from intelligence.request_language import normalize_request, unquoted_text
from intelligence.sanitizer import LLMSanitizer  # type: ignore
from observability.provenance import ProvenanceSource, ProvenanceTag  # type: ignore

# ═══════════════════════════════════════════════════════════
# Data Models
# ═══════════════════════════════════════════════════════════

@dataclass
class TranslationStep:
    """A single step in a multi-step translation."""
    command: str
    explanation: str
    is_destructive: bool = False
    order: int = 0
    depends_on: list[int] = field(default_factory=list)
    condition: str = ""    # "on_success", "on_failure", "always"


@dataclass
class TranslationResult:
    """Comprehensive translation result."""
    command: str
    confidence: float
    explanation: str
    is_destructive: bool = False
    alternatives: list[str] = field(default_factory=list)
    provenance: ProvenanceTag | None = None
    steps: list[TranslationStep] = field(default_factory=list)
    is_multi_step: bool = False
    disambiguation: list[dict] = field(default_factory=list)
    needs_disambiguation: bool = False
    source: str = "llm"

    @property
    def has_command(self) -> bool:
        return bool(self.command)

    @property
    def is_high_confidence(self) -> bool:
        return self.confidence >= 0.8


# ═══════════════════════════════════════════════════════════
# Common Command Patterns (for fast local translation)
# ═══════════════════════════════════════════════════════════

def _get_internal_cmd(script_name: str, arg: str) -> str:
    import os
    import sys
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        script_path = os.path.join(sys._MEIPASS, "intelligence", script_name)
    else:
        # Use absolute path based on this file's location to be independent of cwd
        base_dir = os.path.dirname(os.path.abspath(__file__))
        script_path = os.path.join(base_dir, script_name)
    python_exe = sys.executable or "python"
    return f'"{python_exe}" "{script_path}" {arg}'

def _get_telemetry_cmd(arg: str) -> str:
    return _get_internal_cmd("ui_telemetry.py", arg)

def _get_deep_search_cmd(arg: str) -> str:
    return _get_internal_cmd("deep_search.py", arg)


LOCAL_PATTERNS = {
    # Cockpit UI Mission Commands
    # ═══════════════════════════════════════════════════════════
    r"show dashboard": _get_telemetry_cmd("dashboard"),
    r"monitor performance": _get_telemetry_cmd("performance"),
    r"search system": _get_telemetry_cmd("search"),
    r"toggle theme": _get_telemetry_cmd("theme"),
    r"run safety check": _get_telemetry_cmd("safety"),
    r"deploy status": _get_telemetry_cmd("deploy"),
    r"start beginner guide": _get_telemetry_cmd("guide"),
    r"show deployment graph": _get_telemetry_cmd("graph"),
    r"deploy now": _get_telemetry_cmd("deploy_now"),

    # File operations — flexible natural language
    r"(?:show|list|view|ls)\s+(?:all\s+)?files?(?:\s+in\s+(.+))?": "ls {0}",
    r"(?:make|create|new)\s+(?:a\s+)?(?:new\s+)?(?:directory|folder|dir)\s+(?:(?:called|name|named|with\s+name)\s+)?(\S+)": "mkdir {0}",
    r"(?:new|create|make)\s+(?:a\s+)?(?:new\s+)?folder\s+(\S+)": "mkdir {0}",
    r"(?:make|create|new)\s+(?:a\s+)?(?:new\s+)?(?:file)\s+(?:(?:called|name|named)\s+)?(\S+)": "touch {0}",
    r"(?:delete|remove|rm)\s+(?:the\s+)?(?:file|directory|folder)?\s*(\S+)": "rm {0}",
    r"(?:copy|cp)\s+(\S+)\s+(?:to\s+)?(\S+)": "cp {0} {1}",
    r"(?:move|mv|rename)\s+(\S+)\s+(?:to\s+)?(\S+)": "mv {0} {1}",
    r"(?:show|display|cat|read|view|open)\s+(?:the\s+)?(?:contents?\s+of\s+)?(?:file\s+)?(\S+\.\S+)": "cat {0}",
    r"(?:find|search|locate)\s+(?:files?\s+)?(?:named?\s+)?(\S+)": "find . -name '*{0}*'",
    r"(?:count|how many)\s+(?:lines?\s+in)\s+(\S+)": "wc -l {0}",
    r"(?:show|what(?:'s| is)|where\s+am\s+i)\s*(?:the\s+)?(?:current\s+)?(?:directory|dir|pwd|location|path)?": "pwd",
    r"go\s+(?:back|up)(?:\s+one)?(?:\s+(?:directory|folder|level))?": "cd ..",
    r"(?:go|change|cd|navigate)\s+(?:to\s+)?(?:directory\s+)?(\S+)": "cd {0}",
    r"switch\s+(?:to\s+)?directory\s+(\S+)": "cd {0}",
    r"(?:show|view)\s+(?:the\s+)?(?:size|sizes)\s+(?:of\s+)?(?:all\s+)?(?:files?|folders?|directories)": "du -sh *",
    r"(?:show|view)\s+(?:folder\s+)?(?:tree|structure)": "tree",
    r"(?:compress|zip)\s+(\S+)": "zip -r {0}.zip {0}",
    r"(?:extract|unzip)\s+(\S+)": "unzip {0}",
    r"(?:compare|diff)\s+(\S+)\s+(?:and|with|vs)\s+(\S+)": "diff {0} {1}",


    r"(?:write|echo|put)\s+['\"](.+?)['\"]\s+(?:to|in|into)\s+(\S+)": "echo '{0}' > {1}",
    r"(?:append|add)\s+['\"](.+?)['\"]\s+(?:to|in|into)\s+(\S+)": "echo '{0}' >> {1}",
    r"(?:empty|truncate|clear)\s+(?:the\s+)?(?:file\s+)?(\S+\.\S+)": ": > {0}",
    r"(?:head|first)\s+(\d+)\s+(?:lines?\s+(?:of|in|from)\s+)?(\S+)": "head -n {0} {1}",
    r"(?:tail|last)\s+(\d+)\s+(?:lines?\s+(?:of|in|from)\s+)?(\S+)": "tail -n {0} {1}",

    # Git operations
    r"(?:what(?:'s| is)|show|check)\s+(?:the\s+)?(?:git\s+)?status": "git status",
    r"(?:show|list)\s+(?:all\s+)?(?:git\s+)?branches": "git branch -a",
    r"(?:create|make|new)\s+(?:a\s+)?(?:new\s+)?branch\s+(?:(?:called|named|name)\s+)?(\S+)": "git checkout -b {0}",
    r"(?:switch|checkout)\s+(?:to\s+)?(?:branch\s+)?(\S+)": "git checkout {0}",
    r"(?:commit|save)\s+(?:all|everything)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]": 'git add -A && git commit -m "{0}"',
    r"(?:commit\s+and\s+push|save\s+and\s+push)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]": 'git add -A && git commit -m "{0}" && git push',
    r"(?:commit|save)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]": 'git commit -m "{0}"',
    r"(?:commit|save)\s+(?:all|everything)(?:\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"])": 'git add -A && git commit -m "{0}"',
    r"(?:push|upload)\s+(?:to\s+)?(?:remote|origin|github)?": "git push",
    r"(?:push|upload)\s+to\s+(\S+)": "git push origin {0}",
    r"(?:git\s+)?(?:pull|fetch)(?:\s+(?:from\s+)?(?:remote|origin))?": "git pull",
    r"(?:pull|fetch)\s+from\s+(\S+)": "git pull origin {0}",
    r"(?:update|sync)\s+(?:git\s+)?(?:repo(?:sitory)?|branch|code)(?:\s+from\s+(?:remote|origin))?": "git pull",
    r"(?:sync|synchronize)\s+(?:with\s+)?(?:remote|origin|upstream|github)": "git pull --rebase && git push",
    r"(?:show|view)\s+(?:recent\s+)?(?:git\s+)?(?:log|history|commits)": "git log --oneline -10",
    r"(?:stash|save)\s+(?:my\s+)?changes": "git stash",
    r"(?:pop|restore)\s+(?:stashed?\s+)?changes": "git stash pop",
    r"(?:add|stage)\s+all\s+(?:files?|changes)": "git add -A",
    r"(?:add|stage)\s+(\S+)": "git add {0}",
    r"(?:undo|reverse)\s+(?:the\s+)?(?:last\s+)?commit\s+and\s+discard": "git reset --hard HEAD~1",
    r"(?:undo|reverse)\s+(?:the\s+)?(?:last\s+)?commit": "git reset --soft HEAD~1",
    r"(?:revert)\s+(?:the\s+)?(?:last\s+)?commit": "git revert --no-edit HEAD",
    r"(?:revert)\s+commit\s+(\S+)": "git revert --no-edit {0}",
    r"(?:show|view)\s+(?:git\s+)?diff": "git diff",
    r"(?:discard|reset)\s+(?:all\s+)?unstaged\s+changes": "git checkout -- .",
    r"(?:discard|revert)\s+(?:all\s+)?changes": "git restore --staged . && git restore . && git clean -fd",
    r"(?:clone|git clone)\s+(https?://\S+)": "git clone -- {0}",
    r"(?:clone|git clone)\s+([\w.-]+/[\w.-]+)": "git clone -- https://github.com/{0}.git",
    r"(?:clone)\s+(\S+)": "git clone -- {0}",
    r"(?:delete|remove)\s+(?:local\s+)?branch\s+(\S+)": "git branch -D {0}",
    r"(?:delete|remove)\s+remote\s+branch\s+(\S+)": "git push origin --delete {0}",
    r"(?:delete|remove)\s+(?:github\s+)?repo(?:sitory)?\s+([\w.-]+/[\w.-]+)": "gh repo delete {0} --yes",
    r"(?:delete|remove)\s+(?:github\s+)?repo(?:sitory)?\s+(\S+)": "gh repo delete {0} --yes",
    r"(?:merge)\s+(?:branch\s+)?(\S+)": "git merge {0}",
    r"(?:show|list)\s+(?:git\s+)?(?:remote|remotes)": "git remote -v",
    r"(?:show|list)\s+(?:git\s+)?tags?": "git tag",
    r"(?:what|which)\s+branch\s+(?:am i|is this)(?:\s+on)?": "git branch --show-current",
    r"(?:show|list)\s+(?:git\s+)?(?:changed|modified)\s+files?": "git diff --name-only",
    r"(?:blame|who\s+(?:changed|edited|wrote))\s+(\S+)": "git blame {0}",

    # System operations
    r"(?:show|what)\s+(?:is\s+)?(?:free\s+)?(?:disk\s+)?space": "df -h",
    r"(?:show|what)\s+(?:is\s+)?memory\s+usage": "free -h",
    r"(?:who\s+am\s+i|current\s+user|whoami)": "whoami",
    r"(?:what(?:'s| is)|show)\s+(?:the\s+)?(?:system\s+)?(?:date|time)": "date",
    r"(?:show|list)\s+(?:running\s+)?processes": "ps aux",
    r"(?:kill|stop)\s+process\s+(\d+)": "kill {0}",
    r"(?:find|show)\s+(?:my\s+)?(?:ip|IP)\s+(?:address)?": "ip addr show",
    r"(?:check|test)\s+(?:internet|network|connectivity)\s*(?:connection)?": "ping -c 4 8.8.8.8",
    r"(?:show|what)\s+(?:is\s+)?(?:system\s+)?uptime": "uptime",
    r"(?:show|list)\s+(?:all\s+)?environment\s+variables?": "env",
    r"(?:clear|cls)(?:\s+(?:the\s+)?(?:screen|terminal|console))?": "clear",
    r"(?:show|what)\s+(?:is\s+)?(?:my\s+)?hostname": "hostname",
    r"(?:restart|reboot)\s+(?:the\s+)?(?:computer|system|pc|machine)": "shutdown -r",
    r"(?:shutdown|turn off|power off)\s+(?:the\s+)?(?:computer|system|pc|machine)": "shutdown -s",

    # Package management
    r"(?:pip\s+)?install\s+(?:package\s+)?(\S+)(?:\s+(?:with|using)\s+pip)?": "pip install {0}",
    r"(?:pip\s+)?uninstall\s+(?:package\s+)?(\S+)": "pip uninstall {0}",
    r"(?:list|show)\s+(?:installed\s+)?(?:pip\s+)?packages": "pip list",
    r"(?:update|upgrade)\s+(?:all\s+)?(?:pip\s+)?packages?": "pip install --upgrade pip",
    r"(?:install|add)\s+(\S+)\s+(?:with|using)\s+npm": "npm install {0}",
    r"npm\s+install\s+(\S+)": "npm install {0}",
    r"(?:list|show)\s+npm\s+packages": "npm list",
    r"(?:run|start)\s+(?:npm\s+)?(?:dev|development)\s+(?:server)?": "npm run dev",
    r"(?:run|start)\s+(?:the\s+)?(?:server|app|application)": "npm start",
    r"(?:build|compile)\s+(?:the\s+)?(?:project|app)": "npm run build",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:node|npm)\s+project": "npm init -y",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:react)\s+(?:app|project)(?:\s+(?:called|named)\s+(\S+))?": "npx create-react-app {0}",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:vite)\s+(?:app|project)": "npm create vite@latest",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:next\.?js?)\s+(?:app|project)": "npx create-next-app@latest",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:python|pip)\s+(?:virtual\s+)?(?:env|environment|venv)": "python -m venv .venv",
    r"(?:activate)\s+(?:the\s+)?(?:virtual\s+)?(?:env|environment|venv)": ".venv\\Scripts\\activate",

    # Docker
    r"(?:list|show)\s+(?:running\s+)?(?:docker\s+)?containers?": "docker ps",
    r"(?:list|show)\s+(?:all\s+)?(?:docker\s+)?images?": "docker images",
    r"(?:stop|halt)\s+(?:docker\s+)?container\s+(\S+)": "docker stop {0}",
    r"(?:start|run)\s+(?:docker\s+)?container\s+(\S+)": "docker start {0}",
    r"(?:remove|delete)\s+(?:docker\s+)?container\s+(\S+)": "docker rm {0}",
    r"(?:remove|delete)\s+(?:docker\s+)?image\s+(\S+)": "docker rmi {0}",
    r"(?:show|view)\s+(?:docker\s+)?logs?\s+(?:for\s+)?(\S+)": "docker logs {0}",
    r"docker\s+compose\s+up": "docker compose up -d",
    r"docker\s+compose\s+down": "docker compose down",

    # Python operations
    r"run\s+(?:the\s+)?(?:python\s+)?(?:script\s+)?(\S+\.py)": "python {0}",
    r"run\s+(?:the\s+)?(?:tests?|pytest)": "python -m pytest",
    r"(?:check|show|what(?:'s| is))\s+(?:the\s+)?python\s+version": "python --version",
    r"(?:check|show|what(?:'s| is))\s+(?:the\s+)?node\s+version": "node --version",
    r"(?:run|start)\s+(?:flask|django)\s+(?:server|app)": "python -m flask run",
    r"(?:format|lint)\s+(?:the\s+)?(?:code|python)": "python -m black .",
    r"(?:freeze|export)\s+(?:pip\s+)?(?:requirements|deps|dependencies)": "pip freeze > requirements.txt",
    r"install\s+(?:from\s+)?requirements": "pip install -r requirements.txt",
    # Polyglot script shortcuts handled deterministically in _try_local_dynamic_patterns
    r"(?:compile\s+and\s+run|build\s+and\s+run)\s+(\S+\.py)": "python {0}",

    # Network
    r"(?:ping)\s+(\S+)": "ping {0}",
    r"(?:trace(?:route)?|tracert)\s+(\S+)": "traceroute {0}",
    r"(?:lookup|resolve|nslookup)\s+(?:dns\s+)?(?:for\s+)?(\S+)": "nslookup {0}",
    r"(?:show|list)\s+(?:open\s+)?(?:network\s+)?ports": "netstat -tulpn",
    r"(?:wget|curl)\s+(\S+)": "curl -O {0}",
    r"(?:check|test)\s+(?:if\s+)?(?:port\s+)?(\d+)\s+(?:is\s+)?(?:open|listening)": "netstat -an | grep {0}",

    # Miscellaneous
    r"(?:show|view)\s+(?:system\s+)?(?:info|information)": "uname -a",
    r"(?:what|which)\s+(?:shell|terminal)\s+(?:am i using|is this)": "echo $SHELL",
    r"(?:make|set)\s+(\S+)\s+(?:executable|runnable)": "chmod +x {0}",
    r"(?:show|what)\s+(?:is\s+)?(?:the\s+)?(?:weather)": "curl wttr.in",
    r"(?:calculate|calc|math)\s+([\d\s\+\-\*\/\(\)\.\%\^]+)": "python -c \"print({0})\"",

    # ── Permissions & ownership ──
    r"(?:change|set)\s+(?:permissions?\s+(?:of\s+)?)?(\S+)\s+(?:to\s+)?(\d{3})": "chmod {1} {0}",
    r"(?:change|set)\s+owner\s+(?:of\s+)?(\S+)\s+(?:to\s+)?(\S+)": "chown {1} {0}",
    r"(?:change|set)\s+group\s+(?:of\s+)?(\S+)\s+(?:to\s+)?(\S+)": "chgrp {1} {0}",

    # ── Archives & compression ──
    r"(?:create|make)\s+(?:a\s+)?tar(?:ball)?\s+(?:of\s+)?(\S+)": "tar -czf {0}.tar.gz -- {0}",
    r"(?:extract|untar)\s+(\S+\.tar\.gz)": "tar -xzf {0}",
    r"(?:extract|untar)\s+(\S+\.tar\.bz2)": "tar -xjf {0}",
    r"(?:extract|untar)\s+(\S+\.tar)": "tar -xf {0}",
    r"(?:create|make)\s+(?:a\s+)?zip\s+(?:of\s+)?(\S+)": "zip -r {0}.zip {0}",
    r"(?:extract|unzip)\s+(\S+\.zip)": "unzip {0}",

    # ── SSH & Remote ──
    r"(?:ssh|connect)\s+(?:to\s+)?(\S+@\S+)": "ssh {0}",
    r"(?:copy|scp|transfer)\s+(\S+)\s+(?:to\s+)?(?:remote\s+)?(\S+@\S+:\S+)": "scp {0} {1}",
    r"(?:copy|scp)\s+(?:from\s+)?(?:remote\s+)?(\S+@\S+:\S+)\s+(?:to\s+)?(\S+)": "scp {0} {1}",
    r"(?:generate|create)\s+(?:ssh\s+)?key(?:pair)?": "ssh-keygen -t ed25519",

    # ── Cron & scheduling ──
    r"(?:show|list|view)\s+(?:my\s+)?(?:cron\s+)?(?:jobs|crontab|scheduled\s+tasks?)": "crontab -l",
    r"(?:edit)\s+(?:my\s+)?(?:cron\s+)?(?:jobs|crontab)": "crontab -e",

    # ── Text & data processing ──
    r"(?:sort)\s+(?:the\s+)?(?:file\s+)?(\S+)": "sort {0}",
    r"(?:sort)\s+(\S+)\s+(?:uniquely|unique)": "sort -u {0}",
    r"(?:remove|delete)\s+(?:duplicate|dup)\s+(?:lines?\s+)?(?:in|from)\s+(\S+)": "sort -u {0}",
    r"(?:count)\s+(?:words?\s+in)\s+(\S+)": "wc -w {0}",
    r"(?:replace|substitute)\s+['\"](.+?)['\"]\s+(?:with)\s+['\"](.+?)['\"]\s+(?:in)\s+(\S+)": "sed -i 's/{0}/{1}/g' {2}",
    r"(?:show|print)\s+(?:line\s+)?(\d+)\s+(?:of|from|in)\s+(\S+)": "sed -n '{0}p' {1}",
    r"(?:reverse|tac)\s+(?:the\s+)?(?:file\s+)?(\S+)": "tac {0}",
    r"(?:show|print)\s+(?:unique|distinct)\s+(?:lines?\s+)?(?:in|from)\s+(\S+)": "sort -u {0}",
    r"(?:cut|extract)\s+(?:column|field)\s+(\d+)\s+(?:from|in|of)\s+(\S+)": "cut -f{0} {1}",

    # ── Disk & storage ──
    r"(?:check|show)\s+(?:disk\s+)?(?:usage|size)\s+(?:of\s+)?(\S+)": "du -sh {0}",
    r"(?:show|find)\s+(?:top|largest|biggest)\s+(\d+)\s+files?": "find . -type f -exec du -h {{}} + | sort -rh | head -n {0}",
    r"(?:show|find)\s+(?:files?\s+)?(?:larger|bigger)\s+(?:than)\s+(\S+)": "find . -size +{0} -type f",
    r"(?:show|check)\s+(?:inode|inodes)\s+(?:usage)?": "df -i",

    # ── User & session ──
    r"(?:show|who)\s+(?:is\s+)?(?:logged\s+in|online)": "who",
    r"(?:show|view)\s+(?:login\s+)?history": "last",
    r"(?:add|create)\s+(?:a\s+)?(?:new\s+)?user\s+(\S+)": "sudo useradd {0}",
    r"(?:delete|remove)\s+user\s+(\S+)": "sudo userdel {0}",
    r"(?:change|set|reset)\s+password\s+(?:for\s+)?(\S+)": "sudo passwd {0}",

    # ── Hardware & performance ──
    r"(?:show|check)\s+(?:cpu|processor)\s+(?:info|details?)": "lscpu",
    r"(?:show|check)\s+(?:gpu|graphics)\s+(?:info|details?)": "lspci | grep -i vga",
    r"(?:show|check)\s+(?:usb)\s+(?:devices?)": "lsusb",
    r"(?:show|check)\s+(?:pci)\s+(?:devices?)": "lspci",
    r"(?:show|check)\s+(?:block\s+)?(?:devices?|disks?)": "lsblk",
    r"(?:show|check)\s+(?:hardware)\s+(?:info|details?)": "lshw",

    # ── Kubernetes ──
    r"(?:show|list|get)\s+(?:all\s+)?(?:k8s\s+|kube\s+)?pods?": "kubectl get pods",
    r"(?:show|list|get)\s+(?:all\s+)?(?:k8s\s+|kube\s+)?services?": "kubectl get svc",
    r"(?:show|list|get)\s+(?:all\s+)?(?:k8s\s+|kube\s+)?(?:deployments?|deploys?)": "kubectl get deployments",
    r"(?:show|list|get)\s+(?:all\s+)?(?:k8s\s+|kube\s+)?(?:namespaces?|ns)": "kubectl get ns",
    r"(?:show|view)\s+(?:k8s\s+|kube\s+)?(?:pod\s+)?logs?\s+(?:for\s+)?(\S+)": "kubectl logs {0}",
    r"(?:describe)\s+(?:k8s\s+|kube\s+)?pod\s+(\S+)": "kubectl describe pod {0}",
    r"(?:exec|shell)\s+(?:into\s+)?(?:k8s\s+|kube\s+)?pod\s+(\S+)": "kubectl exec -it {0} -- /bin/sh",

    # ── Terraform ──
    r"(?:terraform|tf)\s+(?:init|initialize)": "terraform init",
    r"(?:terraform|tf)\s+(?:plan|preview)": "terraform plan",
    r"(?:terraform|tf)\s+(?:apply)": "terraform apply",
    r"(?:terraform|tf)\s+(?:destroy)": "terraform destroy",
    r"(?:terraform|tf)\s+(?:show|state)": "terraform show",

    # ── Security & forensics ──
    r"(?:hash|checksum|sha256)\s+(?:of\s+)?(\S+)": "sha256sum {0}",
    r"(?:md5)\s+(?:of\s+)?(\S+)": "md5sum {0}",
    r"(?:encrypt)\s+(?:file\s+)?(\S+)": "openssl enc -aes-256-cbc -salt -in {0} -out {0}.enc",
    r"(?:decrypt)\s+(?:file\s+)?(\S+)": "openssl enc -aes-256-cbc -d -in {0} -out {0}.dec",
    r"(?:check|verify)\s+(?:ssl|tls)\s+(?:cert(?:ificate)?\s+)?(?:for\s+)?(\S+)": "openssl s_client -connect {0}:443 -servername {0} 2>/dev/null | openssl x509 -noout -dates -subject",
    r"(?:create|generate)\s+(?:self[- ]?signed\s+)?(?:ssl\s+)?cert(?:ificate)?": "openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes",
    r"(?:find)\s+(?:all\s+)?(?:world[- ]?writable|777)\s+files?": "find / -type f -perm -o+w 2>/dev/null",
    r"(?:find)\s+(?:all\s+)?suid\s+files?": "find / -perm -4000 -type f 2>/dev/null",
    r"(?:show|find)\s+(?:failed|bad)\s+(?:login|ssh)\s+attempts?": "grep -i 'failed' /var/log/auth.log | tail -20",
    r"(?:show|list)\s+(?:all\s+)?(?:listening)\s+(?:ports?|sockets?)": "ss -tulpn",
    r"(?:monitor|watch)\s+(?:network\s+)?(?:traffic|packets?)(?:\s+on\s+(\S+))?": "tcpdump -i {0}",
    r"(?:show|check)\s+(?:file\s+)?(?:permissions?|perms?)\s+(?:of\s+)?(\S+)": "ls -la {0}",

    # ── Database operations ──
    r"(?:show|list)\s+(?:all\s+)?(?:mysql\s+)?databases?": "mysql -e 'SHOW DATABASES;'",
    r"(?:show|list)\s+(?:all\s+)?(?:mysql\s+)?tables?\s+(?:in\s+)?(\S+)": "mysql -e 'USE {0}; SHOW TABLES;'",
    r"(?:show|list)\s+(?:all\s+)?(?:postgres|pg)\s+databases?": "psql -l",
    r"(?:show|list)\s+(?:all\s+)?(?:postgres|pg)\s+tables?": "psql -c '\\dt'",
    r"(?:check|show)\s+(?:postgres|pg|mysql|db)\s+(?:database\s+)?size": "psql -c \"SELECT pg_database.datname, pg_size_pretty(pg_database_size(pg_database.datname)) FROM pg_database;\"",
    r"(?:dump|backup)\s+(?:database\s+)?(\S+)\s+(?:to\s+)?(\S+)": "pg_dump {0} > {1}",
    r"(?:restore)\s+(?:database\s+)?(\S+)\s+(?:from\s+)?(\S+)": "psql {0} < {1}",
    r"(?:show|list)\s+(?:redis)\s+keys?": "redis-cli KEYS '*'",
    r"(?:show|check)\s+(?:redis)\s+(?:info|status)": "redis-cli INFO",
    r"(?:show|list)\s+(?:mongo(?:db)?\s+)?(?:databases?|collections?)": "mongosh --eval 'show dbs'",

    # ── AWS CLI ──
    r"(?:list|show)\s+(?:all\s+)?(?:aws\s+)?s3\s+buckets?": "aws s3 ls",
    r"(?:list|show)\s+(?:aws\s+)?s3\s+(?:contents?\s+of\s+)?(\S+)": "aws s3 ls s3://{0}",
    r"(?:upload|copy)\s+(\S+)\s+(?:to\s+)?(?:aws\s+)?s3[:/]+(\S+)": "aws s3 cp {0} s3://{1}",
    r"(?:download|copy)\s+(?:from\s+)?(?:aws\s+)?s3[:/]+(\S+)\s+(?:to\s+)?(\S+)": "aws s3 cp s3://{0} {1}",
    r"(?:list|show)\s+(?:all\s+)?(?:aws\s+)?ec2\s+instances?": "aws ec2 describe-instances --query 'Reservations[*].Instances[*].[InstanceId,State.Name,InstanceType]' --output table",
    r"(?:list|show)\s+(?:all\s+)?(?:aws\s+)?lambda\s+functions?": "aws lambda list-functions --query 'Functions[*].FunctionName' --output table",
    r"(?:show|check)\s+(?:aws\s+)?(?:iam\s+)?(?:who am i|identity|caller)": "aws sts get-caller-identity",

    # ── Performance & monitoring ──
    r"(?:monitor|watch)\s+(?:cpu|system)\s+(?:usage\s+)?(?:in\s+)?(?:real[- ]?time|live)": "top",
    r"(?:monitor|watch)\s+(?:disk\s+)?(?:io|i/o)\s+(?:in\s+)?(?:real[- ]?time|live)?": "iostat -x 1",
    r"(?:monitor|watch)\s+(?:network\s+)?(?:io|bandwidth|traffic)": "iftop",
    r"(?:show|check)\s+(?:system\s+)?load\s+(?:average)?": "uptime",
    r"(?:benchmark|test)\s+(?:disk\s+)?(?:speed|io|performance)": "dd if=/dev/zero of=testfile bs=1M count=1024 oflag=direct 2>&1; rm -f testfile",
    r"(?:show|list)\s+(?:all\s+)?(?:open\s+)?files?\s+(?:by|for)\s+(?:process\s+)?(\S+)": "lsof -p {0}",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:minutes?|mins?)": "find . -mmin -{0} -type f",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:hours?)": "find . -mmin -$(( {0} * 60 )) -type f",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:days?)": "find . -mtime -{0} -type f",
    r"(?:count)\s+(?:files?\s+in)\s+(\S+)": "find {0} -type f | wc -l",

    # ── Advanced Docker ──
    r"(?:show|list)\s+(?:all\s+)?(?:docker\s+)?(?:networks?)": "docker network ls",
    r"(?:show|list)\s+(?:all\s+)?(?:docker\s+)?volumes?": "docker volume ls",
    r"(?:show|check)\s+(?:docker\s+)?(?:container\s+)?(?:resource\s+)?(?:usage|stats)": "docker stats --no-stream",
    r"(?:inspect)\s+(?:docker\s+)?(?:container\s+)?(\S+)": "docker inspect {0}",
    r"(?:exec|enter|shell)\s+(?:into\s+)?(?:docker\s+)?(?:container\s+)?(\S+)": "docker exec -it {0} /bin/sh",
    r"(?:build)\s+(?:docker\s+)?image\s+(?:from\s+)?(?:dockerfile)?(?:\s+(?:tagged?|named?)\s+(\S+))?": "docker build -t {0} .",
    r"(?:push)\s+(?:docker\s+)?image\s+(\S+)": "docker push {0}",
    r"(?:pull)\s+(?:docker\s+)?image\s+(\S+)": "docker pull {0}",
    r"(?:prune|clean)\s+(?:all\s+)?(?:docker\s+)?(?:unused\s+)?(?:images?|containers?|volumes?)": "docker system prune -f",
    r"(?:show|view)\s+(?:docker\s+)?(?:compose\s+)?(?:running\s+)?(?:services?)": "docker compose ps",

    # ── Log analysis ──
    r"(?:show|tail|follow)\s+(?:the\s+)?(?:last\s+)?(\d+)\s+(?:lines?\s+)?(?:of\s+)?(?:log\s+)?(\S+)": "tail -n {0} {1}",
    r"(?:follow|watch|tail)\s+(?:log\s+)?(\S+)\s+(?:in\s+)?(?:real[- ]?time|live)": "tail -f {0}",
    r"(?:search|find|grep)\s+(?:for\s+)?(?:errors?|failures?)\s+(?:in\s+)?(\S+)": "grep -i 'error\\|fail\\|exception' {0} | tail -20",
    r"(?:count)\s+(?:errors?\s+)?(?:in\s+)?(?:log\s+)?(\S+)": "grep -ci 'error\\|fail\\|exception' {0}",
    r"(?:show|analyze)\s+(?:access\s+)?(?:log\s+)?(?:top\s+)?(?:ips?|visitors?)(?:\s+in\s+(\S+))?": "awk '{print $1}' {0} | sort | uniq -c | sort -rn | head -20",

    # ── Backup & rsync ──
    r"(?:rsync|sync)\s+(\S+)\s+(?:to\s+)?(\S+)": "rsync -avz --progress {0} {1}",
    r"(?:backup)\s+(\S+)\s+(?:to\s+)?(\S+)": "rsync -avz --progress {0} {1}",
    r"(?:mirror|clone)\s+(?:directory\s+)?(\S+)\s+(?:to\s+)?(\S+)": "rsync -avz --delete {0}/ {1}/",

    # ── Advanced git ──
    r"(?:show|find)\s+(?:who\s+)?(?:last\s+)?(?:modified|changed|edited)\s+(\S+)": "git log -1 --format='%an %ad' -- {0}",
    r"(?:show|list)\s+(?:all\s+)?(?:git\s+)?(?:conflicts?|merge\s+conflicts?)": "git diff --name-only --diff-filter=U",
    r"(?:squash|combine)\s+(?:last\s+)?(\d+)\s+commits?": "git rebase -i HEAD~{0}",
    r"(?:show|view)\s+(?:git\s+)?(?:commit\s+)?(?:graph|tree)": "git log --oneline --graph --all --decorate",
    r"(?:cherry[- ]?pick)\s+(?:commit\s+)?(\S+)": "git cherry-pick {0}",
    r"(?:show|list)\s+(?:git\s+)?stash(?:es)?": "git stash list",
    r"(?:rebase)\s+(?:onto\s+)?(\S+)": "git rebase {0}",
    r"(?:show|view)\s+(?:git\s+)?(?:file\s+)?history\s+(?:of\s+)?(\S+)": "git log --follow -p -- {0}",

    # ── Process management ──
    r"(?:show|find)\s+(?:process(?:es)?\s+)?(?:using|on)\s+port\s+(\d+)": "lsof -i :{0}",
    r"(?:show)\s+(?:top|highest)\s+(\d+)\s+(?:cpu|memory|ram)\s+(?:consuming\s+)?processes?": "ps aux --sort=-%cpu | head -n {0}",
    r"(?:run)\s+(\S+)\s+(?:in\s+)?(?:the\s+)?background": "nohup {0} &",
    r"(?:show|list)\s+(?:all\s+)?(?:background\s+)?jobs": "jobs -l",
}

# Windows-specific pattern overrides
WINDOWS_OVERRIDES = {
    # File operations
    r"(?:show|list|view)\s+(?:all\s+)?files?": "Get-ChildItem",
    r"(?:delete|remove|rm)\s+(?:the\s+)?(?:file|directory|folder)?\s*(\S+)": "Remove-Item -LiteralPath {0}",
    r"deep\s+(?:find|search)\s+(?:for\s+)?(?:files?\s+)?(?:named?\s+)?([^\s;&|]+)": _get_deep_search_cmd('"{0}"'),
    r"(?:find|search|locate)\s+(?:for\s+)?(?:files?\s+)?(?:named?\s+)?([^\s;&|]+)": 'cmd /d /c dir /s /b "*{0}*"',
    r"(?:deep\s+)?(?:search|grep|find)\s+(?:for\s+)?['\"](.+?)['\"]\s+(?:in\s+)?(?:all\s+)?files?": 'findstr /s /i "{0}" *',
    r"(?:deep\s+)?(?:search|find)\s+(?:in\s+)?(?:explorer|file explorer|windows)\s+(?:for\s+)?(.+)": 'explorer "search-ms:query={0}"',
    r"(?:deep\s+)?(?:search|grep|find)\s+(?:for\s+)?(.+?)\s+(?:in\s+)?(?:explorer|file explorer|windows)": 'explorer "search-ms:query={0}"',
    r"(?:show|view)\s+(?:the\s+)?(?:size|sizes)\s+(?:of\s+)?(?:all\s+)?(?:files?|folders?|directories)": "Get-ChildItem -Recurse",
    r"(?:compare|diff)\s+(\S+)\s+(?:and|with|vs)\s+(\S+)": "fc.exe {0} {1}",
    r"(?:clear|cls)(?:\s+(?:the\s+)?(?:screen|terminal|console))?": "cls",

    # System
    r"(?:show|what(?:'s|\s+is))\s+(?:is\s+)?(?:the\s+)?(?:free\s+)?(?:disk\s+)?space": "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID, VolumeName, @{N='Free(GB)';E={[math]::Round($_.FreeSpace/1GB,2)}}, @{N='Used(GB)';E={[math]::Round(($_.Size-$_.FreeSpace)/1GB,2)}}, @{N='Total(GB)';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize",
    r"(?:show|what(?:'s|\s+is))\s+(?:is\s+)?(?:the\s+)?memory\s+usage": "Get-CimInstance Win32_OperatingSystem | Select-Object @{N='TotalGB';E={[math]::Round($_.TotalVisibleMemorySize/1MB,2)}}, @{N='FreeGB';E={[math]::Round($_.FreePhysicalMemory/1MB,2)}} | Format-Table -AutoSize",
    r"(?:find|show|get|what(?:'s|\s+is))\s+(?:is\s+)?(?:the\s+)?(?:(?:my|mine|this)\s+)?(?:(?:device|laptop|pc|computer|machine|local)\s+)*(?:ip|IP)(?:\s+address)?": "ipconfig",
    r"(?:check|test)\s+(?:the\s+)?(?:internet|network|connectivity)(?:\s+connection)?": "ping -n 4 8.8.8.8",
    r"(?:show|list)\s+(?:all\s+)?(?:running\s+)?processes": "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 25 Name, Id, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize",
    r"(?:kill|stop)\s+process\s+(\d+)": "taskkill /PID {0} /F",
    r"(?:show|list)\s+(?:all\s+)?environment\s+variables?": "set",
    r"(?:update|upgrade)\s+windows(?:\s+system)?": "winget upgrade --all",
    r"(?:show|view)\s+(?:system\s+)?(?:info|information)": "systeminfo",
    r"(?:restart|reboot)\s+(?:the\s+)?(?:computer|system|pc|machine)": "shutdown /r /t 5",
    r"(?:shutdown|turn off|power off)\s+(?:the\s+)?(?:computer|system|pc|machine)": "shutdown /s /t 5",

    # WiFi & Network
    r"(?:show|list|view)\s+(?:all\s+)?(?:saved\s+)?wifi(?:s)?\s+(?:passwords?|keys?)": _get_telemetry_cmd("wifi"),
    r"(?:show|list)\s+(?:all\s+)?(?:saved\s+)?wifi(?:s)?\s+(?:profiles?|networks?)": "netsh wlan show profiles",
    r"(?:show|get)\s+wifi\s+password\s+(?:for\s+)?(\S+)": 'netsh wlan show profile name="{0}" key=clear',
    r"(?:connect)\s+(?:to\s+)?wifi\s+(\S+)": 'netsh wlan connect name="{0}"',
    r"(?:disconnect)\s+wifi": "netsh wlan disconnect",
    r"(?:show|list)\s+(?:open\s+)?(?:network\s+)?ports": "Get-NetTCPConnection -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess | Sort-Object LocalPort | Format-Table -AutoSize",
    r"(?:check|test)\s+(?:if\s+)?(?:port\s+)?(\d+)\s+(?:is\s+)?(?:open|listening)": "netstat -an | findstr {0}",
    r"(?:trace(?:route)?|tracert)\s+(\S+)": "tracert {0}",
    r"(?:flush|clear)\s+(?:dns|DNS)\s+(?:cache)?": "ipconfig /flushdns",
    r"(?:show|view)\s+(?:dns|DNS)\s+(?:cache)": "ipconfig /displaydns",
    r"(?:release|renew)\s+(?:ip|IP)\s+(?:address)?": "ipconfig /release && ipconfig /renew",
    r"(?:show|view)\s+(?:network\s+)?(?:adapters?|interfaces?)": "ipconfig /all",
    r"(?:show|check)\s+(?:network\s+)?(?:speed|bandwidth)": "Get-NetAdapter | Select-Object Name, Status, LinkSpeed | Format-Table -AutoSize",

    # Services & Startup
    r"(?:show|list)\s+(?:all\s+)?(?:running\s+)?services?": "Get-Service | Format-Table Name, DisplayName, Status -AutoSize",
    r"(?:start)\s+service\s+(\S+)": "Start-Service {0}",
    r"(?:stop)\s+service\s+(\S+)": "Stop-Service {0}",
    r"(?:restart)\s+service\s+(\S+)": "Restart-Service {0}",
    r"(?:show|list)\s+(?:startup|autostart)\s+(?:programs?|apps?)": "Get-CimInstance Win32_StartupCommand | Select-Object Name, Command, Location | Format-Table -AutoSize",
    r"(?:check|show)\s+(?:startup|boot)\s+(?:time|speed)": "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime",

    # Disk & Storage
    r"(?:show|check)\s+(?:disk|drive)\s+(?:health|smart)": "Get-CimInstance Win32_DiskDrive | Select-Object Model, Status, Size | Format-Table -AutoSize",
    r"(?:show|list)\s+(?:all\s+)?(?:drives?|disks?|volumes?)": "Get-CimInstance Win32_LogicalDisk | Select-Object DeviceID, Description, @{N='Free(GB)';E={[math]::Round($_.FreeSpace/1GB,2)}}, @{N='Total(GB)';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize",
    r"(?:empty|clear)\s+(?:the\s+)?(?:recycle\s+bin|trash)": "Clear-RecycleBin -Force",
    r"(?:show|find)\s+(?:the\s+)?(?:large|big|largest|biggest)\s+files?": "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 20 Name, @{N='Size(MB)';E={[math]::Round($_.Length/1MB,2)}}, DirectoryName | Format-Table -AutoSize",

    # User & Security
    r"(?:show|list)\s+(?:all\s+)?users?": "net user",
    r"(?:show|view)\s+(?:current\s+)?user\s+(?:info|details)": "whoami /all",
    r"(?:show|view)\s+(?:user\s+)?groups?": "whoami /groups",
    r"(?:lock)\s+(?:the\s+)?(?:screen|computer|pc)": "rundll32.exe user32.dll,LockWorkStation",
    r"(?:show|check)\s+(?:firewall|fw)\s+(?:status|rules?)": "netsh advfirewall show allprofiles",

    # Installed software
    r"(?:show|list)\s+(?:all\s+)?(?:installed\s+)?(?:programs?|software|apps?)": "Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* | Where-Object {$_.DisplayName} | Select-Object DisplayName, DisplayVersion, Publisher | Sort-Object DisplayName | Format-Table -AutoSize",
    r"(?:install)\s+(\S+)\s+(?:with|using)\s+winget": "winget install {0}",
    r"(?:uninstall|remove)\s+(\S+)\s+(?:with|using)\s+winget": "winget uninstall {0}",
    r"(?:search|find)\s+(\S+)\s+(?:in|on|with)\s+winget": "winget search {0}",

    # Battery & Power
    r"(?:show|check)\s+(?:battery|power)\s+(?:status|level|info)": "Get-CimInstance Win32_Battery | Select-Object EstimatedChargeRemaining, BatteryStatus | Format-Table -AutoSize",
    r"(?:generate|create)\s+battery\s+(?:report|health)": "powercfg /batteryreport",
    r"(?:show|check)\s+(?:power|energy)\s+(?:plan|scheme)": "powercfg /list",

    # Screen & Display
    r"(?:take\s+(?:a\s+)?)?screenshot": "snippingtool",
    r"(?:show|check)\s+(?:screen\s+)?resolution": "Get-CimInstance Win32_VideoController | Select-Object Name, CurrentHorizontalResolution, CurrentVerticalResolution | Format-Table -AutoSize",

    # Task & Process management
    r"(?:show|find|which)\s+(?:process|app|program)\s+(?:is\s+)?(?:using|on)\s+(?:port\s+)?(\d+)": "Get-NetTCPConnection -LocalPort {0} | Select-Object LocalAddress, LocalPort, State, OwningProcess | Format-Table -AutoSize",
    r"(?:kill|stop|end)\s+(?:the\s+)?process\s+(\d+)": "taskkill /PID {0} /F",
    r"(?:kill|stop|end)\s+(?:the\s+)?(?:app|program|process)\s+(\S+)": "taskkill /IM {0} /F",
    r"(?:show|check)\s+cpu\s+usage": "Get-Process | Sort-Object CPU -Descending | Select-Object -First 10 Name, Id, @{N='CPU(s)';E={[math]::Round($_.CPU,2)}}, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table -AutoSize",
    r"(?:show|check)\s+ram\s+usage": "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10 Name, Id, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}}, @{N='CPU(s)';E={[math]::Round($_.CPU,2)}} | Format-Table -AutoSize",

    # Virtual Env
    r"(?:activate)\s+(?:the\s+)?(?:virtual\s+)?(?:env|environment|venv)": ".venv\\Scripts\\activate",
    r"(?:create|init)\s+(?:a\s+)?(?:new\s+)?(?:python|pip)\s+(?:virtual\s+)?(?:env|environment|venv)": "python -m venv .venv",

    # Clipboard
    r"(?:show|paste|view)\s+clipboard(?:\s+content)?": "Get-Clipboard",

    # ── Security & hashing (Windows) ──
    r"(?:hash|checksum|sha256)\s+(?:of\s+)?(\S+)": "certutil -hashfile {0} SHA256",
    r"(?:md5)\s+(?:of\s+)?(\S+)": "certutil -hashfile {0} MD5",
    r"(?:check|verify)\s+(?:ssl|tls)\s+(?:cert(?:ificate)?\s+)?(?:for\s+)?(\S+)": "$r=[Net.HttpWebRequest]::Create('https://{0}');$r.GetResponse()|Out-Null;$c=$r.ServicePoint.Certificate;$c.Subject;$c.GetExpirationDateString()",
    r"(?:show|list)\s+(?:all\s+)?(?:installed\s+)?certificates?": "Get-ChildItem Cert:\\LocalMachine\\My | Format-Table Subject, NotAfter, Thumbprint -AutoSize",
    r"(?:show|check)\s+(?:file\s+)?(?:permissions?|perms?|acl)\s+(?:of\s+)?(\S+)": "Get-Acl {0} | Format-List",
    r"(?:find)\s+(?:all\s+)?(?:world[- ]?writable|everyone)\s+files?": "Get-ChildItem -Recurse -ErrorAction SilentlyContinue | Get-Acl | Where-Object {$_.AccessToString -match 'Everyone'} | Select-Object Path | Format-Table -AutoSize",

    # ── Event logs ── (Get-WinEvent works on both PowerShell 5.1 & pwsh 7)
    r"(?:show|view)\s+(?:system\s+)?(?:event\s+)?logs?": "Get-WinEvent -LogName System -MaxEvents 20 | Format-Table TimeCreated, LevelDisplayName, ProviderName, Message -Wrap",
    r"(?:show|view)\s+(?:security\s+)?(?:event\s+)?(?:audit\s+)?logs?": "Get-WinEvent -LogName Security -MaxEvents 20 | Format-Table TimeCreated, LevelDisplayName, Message -Wrap",
    r"(?:show|find)\s+(?:failed|bad)\s+(?:login|logon)\s+attempts?": "Get-WinEvent -FilterHashtable @{LogName='Security';Id=4625} -MaxEvents 20 | Format-Table TimeCreated, Message -Wrap",
    r"(?:show|view)\s+(?:application\s+)?error\s+logs?": "Get-WinEvent -FilterHashtable @{LogName='Application';Level=2} -MaxEvents 20 | Format-Table TimeCreated, ProviderName, Message -Wrap",

    # ── Scheduled tasks ──
    r"(?:show|list)\s+(?:all\s+)?scheduled\s+tasks?": "schtasks /query /fo TABLE",
    r"(?:show|list)\s+(?:my\s+)?(?:cron\s+)?(?:jobs|crontab|scheduled\s+tasks?)": "schtasks /query /fo TABLE",
    r"(?:create)\s+scheduled\s+task\s+(\S+)\s+(?:to\s+)?run\s+(\S+)": 'schtasks /create /tn "{0}" /tr "{1}" /sc daily',
    r"(?:delete|remove)\s+scheduled\s+task\s+(\S+)": 'schtasks /delete /tn "{0}" /f',

    # ── Registry ──
    r"(?:show|query)\s+(?:registry|reg)\s+(\S+)": "reg query {0}",

    # ── Advanced monitoring (Windows) ──
    r"(?:monitor|watch)\s+(?:cpu|system)\s+(?:usage\s+)?(?:in\s+)?(?:real[- ]?time|live)": "while($true){Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 Name, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,2)}}, @{N='CPU(s)';E={[math]::Round($_.CPU,2)}} | Format-Table -AutoSize; Start-Sleep 2; Clear-Host}",
    r"(?:show|list|get)\s+(?:the\s+)?(?:top|highest)\s+(\d+)\s+(?:memory|ram)\s+(?:consuming\s+)?processes?": "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First {0} Name, Id, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,2)}}, @{N='CPU(s)';E={[math]::Round($_.CPU,2)}} | Format-Table -AutoSize",
    r"(?:show|list|get)\s+(?:the\s+)?(?:top|highest)\s+(\d+)\s+cpu\s+(?:consuming\s+)?processes?": "Get-Process | Sort-Object CPU -Descending | Select-Object -First {0} Name, Id, @{N='CPU(s)';E={[math]::Round($_.CPU,2)}}, @{N='Memory(MB)';E={[math]::Round($_.WorkingSet64/1MB,2)}} | Format-Table -AutoSize",
    r"(?:monitor|watch)\s+(?:disk\s+)?(?:io|i/o)\s+(?:in\s+)?(?:real[- ]?time|live)?": "Get-Counter '\\PhysicalDisk(*)\\Disk Reads/sec','\\PhysicalDisk(*)\\Disk Writes/sec' -SampleInterval 1 -MaxSamples 5",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:days?)": "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object {$_.LastWriteTime -gt (Get-Date).AddDays(-{0})} | Select-Object FullName, LastWriteTime | Format-Table -AutoSize",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:hours?)": "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object {$_.LastWriteTime -gt (Get-Date).AddHours(-{0})} | Select-Object FullName, LastWriteTime | Format-Table -AutoSize",
    r"(?:count)\s+(?:files?\s+in)\s+(\S+)": "(Get-ChildItem -Path {0} -Recurse -File).Count",
    r"(?:show|check)\s+(?:system\s+)?load\s+(?:average)?": "Get-Counter '\\Processor(_Total)\\% Processor Time' -SampleInterval 1 -MaxSamples 3",
    r"(?:benchmark|test)\s+(?:disk\s+)?(?:speed|io|performance)": "$f='disktest.tmp';$sw=[Diagnostics.Stopwatch]::StartNew();[IO.File]::WriteAllBytes($f,(New-Object byte[] 104857600));$sw.Stop();$mb=100/$sw.Elapsed.TotalSeconds;Remove-Item $f;Write-Host ('Write speed: ' + [math]::Round($mb,1) + ' MB/s')",

    # ── Windows-specific open ──
    r"(?:open)\s+(?:file\s+)?(?:explorer|manager)": "explorer .",
    r"(?:open)\s+(?:control\s+)?panel": "control",
    r"(?:open)\s+(?:device\s+)?manager": "devmgmt.msc",
    r"(?:open)\s+(?:task\s+)?manager": "taskmgr",
    r"(?:open)\s+(?:registry\s+)?editor": "regedit",
    r"(?:open)\s+(?:disk\s+)?management": "diskmgmt.msc",

    # ── Hardware, text, archives & logs (Windows native) ──
    r"(?:show|check)\s+(?:cpu|processor)\s+(?:info|details?)": "Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed | Format-Table -AutoSize",
    r"(?:show|check)\s+(?:gpu|graphics)\s+(?:info|details?)": "Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, AdapterRAM | Format-Table -AutoSize",
    r"(?:show|check)\s+(?:usb)\s+(?:devices?)": "Get-PnpDevice -Class USB -PresentOnly | Select-Object FriendlyName, Status | Format-Table -AutoSize",
    r"(?:show|check)\s+(?:block\s+)?(?:devices?|disks?)": "Get-Disk | Select-Object Number, FriendlyName, OperationalStatus, @{N='Size(GB)';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize",
    r"(?:show|check)\s+(?:hardware)\s+(?:info|details?)": "Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model, TotalPhysicalMemory, NumberOfLogicalProcessors | Format-Table -AutoSize",
    r"(?:show|list)\s+(?:all\s+)?(?:listening)\s+(?:ports?|sockets?)": "Get-NetTCPConnection -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess | Sort-Object LocalPort | Format-Table -AutoSize",
    r"(?:count|how many)\s+(?:lines?\s+in)\s+(\S+)": "(Get-Content -LiteralPath {0} | Measure-Object -Line).Lines",
    r"(?:count)\s+(?:words?\s+in)\s+(\S+)": "(Get-Content -LiteralPath {0} | Measure-Object -Word).Words",
    r"(?:check|show)\s+(?:disk\s+)?(?:usage|size)\s+(?:of\s+)?(\S+)": "[math]::Round(((Get-ChildItem -LiteralPath {0} -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum / 1MB), 2)",
    r"(?:show|find)\s+(?:top|largest|biggest)\s+(\d+)\s+files?": "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First {0} Name, @{N='Size(MB)';E={[math]::Round($_.Length/1MB,2)}}, DirectoryName | Format-Table -AutoSize",
    r"(?:show|find)\s+(?:files?\s+)?(?:modified|changed)\s+(?:in\s+)?(?:the\s+)?(?:last\s+)?(\d+)\s+(?:minutes?|mins?)": "Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | Where-Object {$_.LastWriteTime -gt (Get-Date).AddMinutes(-{0})} | Select-Object FullName, LastWriteTime | Format-Table -AutoSize",
    r"(?:search|find|grep)\s+(?:for\s+)?(?:errors?|failures?)\s+(?:in\s+)?(\S+)": "Select-String -Path {0} -Pattern 'error|fail|exception' | Select-Object -Last 20",
    r"(?:count)\s+(?:errors?\s+)?(?:in\s+)?(?:log\s+)?(\S+)": "(Select-String -Path {0} -Pattern 'error|fail|exception').Count",
    r"(?:empty|truncate|clear)\s+(?:the\s+)?(?:file\s+)?(\S+\.\S+)": "Clear-Content -Path {0}",
    r"(?:head|first)\s+(\d+)\s+(?:lines?\s+(?:of|in|from)\s+)?(\S+)": "Get-Content -LiteralPath {1} -TotalCount {0}",
    r"(?:tail|last)\s+(\d+)\s+(?:lines?\s+(?:of|in|from)\s+)?(\S+)": "Get-Content -LiteralPath {1} -Tail {0}",
    r"(?:show|tail|follow)\s+(?:the\s+)?(?:last\s+)?(\d+)\s+(?:lines?\s+)?(?:of\s+)?(?:log\s+)?(\S+)": "Get-Content -LiteralPath {1} -Tail {0}",
    r"(?:follow|watch|tail)\s+(?:log\s+)?(\S+)\s+(?:in\s+)?(?:real[- ]?time|live)": "Get-Content -LiteralPath {0} -Wait",
}

LINUX_OVERRIDES = {
    # File operations
    r"(?:show|list|view)\s+(?:all\s+)?files?": "ls -la",
    r"(?:deep\s+)?(?:find|search|locate)\s+(?:for\s+)?files?\s+(?:named|called)\s+(\S+)": 'find . -name "*{0}*"',
    r"(?:deep\s+)?(?:find|search|locate)\s+(?:named|called)\s+(\S+)": 'find . -name "*{0}*"',
    r"(?:deep\s+)?(?:search|grep|find)\s+(?:for\s+)?['\"](.+?)['\"]\s+(?:in\s+)?(?:all\s+)?files?": 'grep -rn "{0}" .',
    r"(?:show|view)\s+(?:the\s+)?(?:size|sizes)\s+(?:of\s+)?(?:all\s+)?(?:files?|folders?|directories)": "du -sh *",
    r"(?:compare|diff)\s+(\S+)\s+(?:and|with|vs)\s+(\S+)": "diff -u {0} {1}",
    r"(?:clear|cls)\s+(?:the\s+)?(?:screen|terminal|console)": "clear",

    # System
    r"(?:show|what)\s+(?:is\s+)?(?:free\s+)?(?:disk\s+)?space": "df -h",
    r"(?:show|what)\s+(?:is\s+)?memory\s+usage": "free -m",
    r"(?:find|show)\s+(?:my\s+)?(?:ip|IP)\s+(?:address)?": "ip a",
    r"(?:show|list)\s+(?:running\s+)?processes": "ps aux",
    r"(?:kill|stop)\s+process\s+(\d+)": "kill -9 {0}",
    r"(?:show|list)\s+(?:all\s+)?environment\s+variables?": "env",
    r"(?:update|upgrade)\s+(?:the\s+)?system": "sudo apt update && sudo apt upgrade -y",
    r"(?:show|view)\s+(?:system\s+)?(?:info|information)": "uname -a",
    r"(?:restart|reboot)\s+(?:the\s+)?(?:computer|system|pc|machine)": "sudo reboot",
    r"(?:shutdown|turn off|power off)\s+(?:the\s+)?(?:computer|system|pc|machine)": "sudo shutdown -h now",

    # ── Systemd services ──
    r"(?:show|list)\s+(?:all\s+)?(?:running\s+)?services?": "systemctl list-units --type=service --state=running",
    r"(?:start)\s+service\s+(\S+)": "sudo systemctl start {0}",
    r"(?:stop)\s+service\s+(\S+)": "sudo systemctl stop {0}",
    r"(?:restart)\s+service\s+(\S+)": "sudo systemctl restart {0}",
    r"(?:status|check)\s+(?:of\s+)?service\s+(\S+)": "systemctl status {0}",
    r"(?:enable)\s+service\s+(\S+)": "sudo systemctl enable {0}",
    r"(?:disable)\s+service\s+(\S+)": "sudo systemctl disable {0}",

    # ── Journal / logs ──
    r"(?:show|view)\s+(?:system\s+)?(?:logs?|journal)": "journalctl -xe --no-pager | tail -50",
    r"(?:show|view)\s+(?:logs?\s+)?(?:for\s+)?service\s+(\S+)": "journalctl -u {0} --no-pager | tail -30",
    r"(?:follow|tail)\s+(?:system\s+)?(?:logs?|journal)": "journalctl -f",

    # ── Firewall (ufw) ──
    r"(?:show|check)\s+(?:firewall|fw|ufw)\s+(?:status|rules?)": "sudo ufw status verbose",
    r"(?:allow|open)\s+(?:port\s+)?(\d+)": "sudo ufw allow {0}",
    r"(?:deny|block|close)\s+(?:port\s+)?(\d+)": "sudo ufw deny {0}",
    r"(?:enable)\s+(?:the\s+)?firewall": "sudo ufw enable",
    r"(?:disable)\s+(?:the\s+)?firewall": "sudo ufw disable",

    # ── Package managers ──
    r"(?:install)\s+(\S+)\s+(?:with|using)\s+apt": "sudo apt install -y {0}",
    r"(?:remove|uninstall)\s+(\S+)\s+(?:with|using)\s+apt": "sudo apt remove {0}",
    r"(?:search|find)\s+(\S+)\s+(?:in|on|with)\s+apt": "apt search {0}",
    r"(?:install)\s+(\S+)\s+(?:with|using)\s+(?:dnf|yum)": "sudo dnf install -y {0}",
    r"(?:install)\s+(\S+)\s+(?:with|using)\s+pacman": "sudo pacman -S {0}",

    # ── Hardware ──
    r"(?:show|check)\s+(?:cpu|processor)\s+(?:info|details?)": "lscpu",
    r"(?:show|check)\s+(?:hardware)\s+(?:info|details?)": "sudo lshw -short",
    r"(?:show|check)\s+(?:battery|power)\s+(?:status|level|info)": "upower -i /org/freedesktop/UPower/devices/battery_BAT0",

    # ── Network ──
    r"(?:show|list)\s+(?:open\s+)?(?:network\s+)?ports": "ss -tulpn",
    r"(?:flush|clear)\s+(?:dns|DNS)\s+(?:cache)?": "sudo systemd-resolve --flush-caches",
    r"(?:show|view)\s+(?:network\s+)?(?:adapters?|interfaces?)": "ip link show",

    # Virtual Env
    r"(?:activate)\s+(?:the\s+)?(?:virtual\s+)?(?:env|environment|venv)": "source .venv/bin/activate",

    # Clipboard
    r"(?:copy|save)\s+(?:output|result)\s+(?:to\s+)?clipboard": "| xclip -sel clip",
    r"(?:show|paste|view)\s+clipboard(?:\s+content)?": "xclip -sel clip -o",
}

MACOS_OVERRIDES = {
    # Files & processes
    r"(?:show|list|view)\s+(?:all\s+)?files?": "ls -la",
    r"(?:show|list)\s+(?:running\s+)?processes": "ps aux",
    r"(?:compare|diff)\s+(\S+)\s+(?:and|with|vs)\s+(\S+)": "diff -u {0} {1}",
    r"(?:clear|cls)\s+(?:the\s+)?(?:screen|terminal|console)": "clear",
    r"(?:show|list)\s+(?:all\s+)?(?:listening)\s+(?:ports?|sockets?)": "lsof -i -P -n | grep LISTEN",
    r"(?:show|check)\s+(?:gpu|graphics)\s+(?:info|details?)": "system_profiler SPDisplaysDataType",
    r"(?:show|check)\s+(?:pci)\s+(?:devices?)": "system_profiler SPPCIDataType",
    r"(?:show|check)\s+(?:block\s+)?(?:devices?|disks?)": "diskutil list",
    r"(?:hash|checksum|sha256)\s+(?:of\s+)?(\S+)": "shasum -a 256 {0}",
    r"(?:md5)\s+(?:of\s+)?(\S+)": "md5 {0}",
    r"(?:show)\s+(?:top|highest)\s+(\d+)\s+(?:cpu|memory|ram)\s+(?:consuming\s+)?processes?": "ps aux -r | head -n {0}",

    # System
    r"(?:show|what)\s+(?:is\s+)?(?:free\s+)?(?:disk\s+)?space": "df -h",
    r"(?:show|what)\s+(?:is\s+)?memory\s+usage": "vm_stat",
    r"(?:find|show)\s+(?:my\s+)?(?:ip|IP)\s+(?:address)?": "ifconfig",
    r"(?:update|upgrade)\s+(?:the\s+)?system": "brew update && brew upgrade",
    r"(?:show|view)\s+(?:system\s+)?(?:info|information)": "system_profiler SPSoftwareDataType",
    r"(?:restart|reboot)\s+(?:the\s+)?(?:computer|system|pc|machine)": "sudo shutdown -r now",
    r"(?:shutdown|turn off|power off)\s+(?:the\s+)?(?:computer|system|pc|machine)": "sudo shutdown -h now",

    # ── Homebrew ──
    r"(?:install)\s+(\S+)\s+(?:with|using)\s+(?:brew|homebrew)": "brew install {0}",
    r"(?:remove|uninstall)\s+(\S+)\s+(?:with|using)\s+(?:brew|homebrew)": "brew uninstall {0}",
    r"(?:search|find)\s+(\S+)\s+(?:in|on|with)\s+(?:brew|homebrew)": "brew search {0}",
    r"(?:list|show)\s+(?:installed\s+)?(?:brew|homebrew)\s+packages?": "brew list",
    r"(?:show|list)\s+(?:outdated|upgradable)\s+(?:brew\s+)?packages?": "brew outdated",
    r"(?:cleanup)\s+(?:brew|homebrew)": "brew cleanup",

    # ── Services (launchctl) ──
    r"(?:show|list)\s+(?:all\s+)?(?:running\s+)?services?": "launchctl list",
    r"(?:start)\s+service\s+(\S+)": "launchctl start {0}",
    r"(?:stop)\s+service\s+(\S+)": "launchctl stop {0}",

    # ── Hardware & battery ──
    r"(?:show|check)\s+(?:cpu|processor)\s+(?:info|details?)": "sysctl -n machdep.cpu.brand_string",
    r"(?:show|check)\s+(?:hardware)\s+(?:info|details?)": "system_profiler SPHardwareDataType",
    r"(?:show|check)\s+(?:battery|power)\s+(?:status|level|info)": "pmset -g batt",
    r"(?:show|check)\s+(?:usb)\s+(?:devices?)": "system_profiler SPUSBDataType",

    # ── Network ──
    r"(?:show|list)\s+(?:open\s+)?(?:network\s+)?ports": "lsof -i -P -n | grep LISTEN",
    r"(?:show|view)\s+(?:network\s+)?(?:adapters?|interfaces?)": "ifconfig",
    r"(?:show|list)\s+(?:all\s+)?(?:saved\s+)?wifi(?:s)?\s+(?:networks?|profiles?)": "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport -s",

    # ── Spotlight search ──
    r"(?:deep\s+)?(?:find|search|locate)\s+(?:for\s+)?(?:files?\s+)?(?:named?\s+)?(.+)": 'mdfind -name "{0}"',

    # ── Open/launch ──
    r"(?:open)\s+(?:finder|file\s+manager)": "open .",
    r"(?:open)\s+(\S+)\s+(?:in|with)\s+(\S+)": "open -a {1} {0}",

    # DNS
    r"(?:flush|clear)\s+(?:dns|DNS)\s+(?:cache)?": "sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder",

    # ── Firewall ──
    r"(?:show|check)\s+(?:firewall|fw)\s+(?:status|rules?)": "sudo /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate",
    r"(?:enable)\s+(?:the\s+)?firewall": "sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate on",
    r"(?:disable)\s+(?:the\s+)?firewall": "sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate off",

    # Virtual Env
    r"(?:activate)\s+(?:the\s+)?(?:virtual\s+)?(?:env|environment|venv)": "source .venv/bin/activate",

    # Clipboard
    r"(?:copy|save)\s+(?:output|result)\s+(?:to\s+)?clipboard": "| pbcopy",
    r"(?:show|paste|view)\s+clipboard(?:\s+content)?": "pbpaste",

    # ── Screen & display ──
    r"(?:take\s+(?:a\s+)?)?screenshot": "screencapture ~/Desktop/screenshot.png",
    r"(?:show|check)\s+(?:screen\s+)?resolution": "system_profiler SPDisplaysDataType | grep Resolution",
    r"(?:lock)\s+(?:the\s+)?(?:screen|computer)": "pmset displaysleepnow",

    # ── Disk ──
    r"(?:show|list)\s+(?:all\s+)?(?:drives?|disks?|volumes?)": "diskutil list",
    r"(?:eject)\s+(\S+)": "diskutil eject {0}",
    r"(?:empty|clear)\s+(?:the\s+)?(?:trash|bin)": "rm -rf ~/.Trash/*",
}


# Precompiled local pattern tables per OS to avoid recompiling ~230 regexes on every request.
_COMPILED_LOCAL_PATTERNS: dict[str, list[tuple[str, re.Pattern[str], str]]] = {}

_WINDOWS_INCOMPATIBLE_LOCAL_TEMPLATE = re.compile(
    r"(?:^|[|;&]\s*)(?:lscpu|lspci|lsusb|lsblk|lshw|ss\s+|df\s+|free\s+|ps\s+aux|"
    r"cat\s+|pwd$|wc\s+-|du\s+-|find\s+[./]|grep\s+|awk\s+|sed\s+|tac\s+|cut\s+-|chmod\s+|"
    r"chown\s+|chgrp\s+|crontab\s+|sudo\s+|who$|last$|zip\s+|unzip\s+|cp\s+|mv\s+|ls\s+|"
    r"sha256sum\b|md5sum\b|ifconfig\b|ip\s+|uname\b|lsof\s+|rsync\s+|nohup\s+|"
    r"jobs\s+|iostat\b|iftop\b|dd\s+if=|tcpdump\b|tail\s+-|head\s+-|touch\s+|"
    r"rm\s+-|ls\s+-|kill\s+-9|netstat\s+-tulpn|sort\s+-u|diff\s+|"
    r":\s*>|uptime$|echo\s+\$SHELL|clear$)",
    re.I,
)

_DARWIN_INCOMPATIBLE_LOCAL_TEMPLATE = re.compile(
    r"(?:^|[|;&]\s*)(?:lscpu|lspci|lsusb|lsblk|lshw|ss\s+|free\s+|tac\s+|"
    r"sha256sum\b|md5sum\b|ip\s+|sudo\s+useradd|sudo\s+userdel|sudo\s+passwd|"
    r"netstat\s+-tulpn|iostat\s+-x|iftop\b)|--sort=-%|/var/log/auth\.log",
    re.I,
)


def _get_compiled_local_patterns(os_name: str) -> list[tuple[str, re.Pattern[str], str]]:
    cached = _COMPILED_LOCAL_PATTERNS.get(os_name)
    if cached is not None:
        return cached
    overrides: dict[str, str] = {}
    if os_name == "Windows":
        overrides = WINDOWS_OVERRIDES
    elif os_name == "Linux":
        overrides = LINUX_OVERRIDES
    elif os_name == "Darwin":
        overrides = MACOS_OVERRIDES
    merged: dict[str, str] = dict(overrides)
    for pat, tpl in LOCAL_PATTERNS.items():
        if pat in merged:
            continue
        if os_name == "Windows" and _WINDOWS_INCOMPATIBLE_LOCAL_TEMPLATE.search(tpl):
            continue
        if os_name == "Darwin" and _DARWIN_INCOMPATIBLE_LOCAL_TEMPLATE.search(tpl):
            continue
        merged[pat] = tpl
    compiled = [(pat, re.compile(pat + r"$", re.IGNORECASE), tpl) for pat, tpl in merged.items()]
    _COMPILED_LOCAL_PATTERNS[os_name] = compiled
    return compiled


# ═══════════════════════════════════════════════════════════
# Translator — Production Engine
# ═══════════════════════════════════════════════════════════

class Translator:
    """
    Production-grade NL → command translator.

    Features:
    - Local pattern matching for common commands (~250+ patterns)
    - OS-aware translations (Linux vs Windows)
    - Multi-step command generation
    - Disambiguation for ambiguous requests
    - History-aware caching (successful translations reused)
    - Context-aware prompt building (git, project, env info)
    - Confidence calibration
    - Learn-from-feedback integration
    """

    CONFIDENCE_LOCAL = 0.90    # Pattern-matched locally
    CONFIDENCE_CACHED = 0.95   # From successful history
    CONFIDENCE_LLM = 0.80     # LLM-generated (default)
    CONFIDENCE_MULTI = 0.75   # Multi-step
    _UNSAFE_LOCAL_ARG = re.compile(r"[;&|`$><\n\r]")

    def __init__(self, llm_client, context_manager, history_store):
        self.llm = llm_client
        self.context = context_manager
        self.history = history_store
        self._feedback_corrections: dict[str, str] = {}  # user_input → corrected_cmd
        self._sanitizer = LLMSanitizer()
        self._smart_open = None  # Lazy-loaded to avoid startup cost
        self.swarm = None  # Lazy-loaded swarm orchestrator
        self._phrase_dict = None  # Lazy-loaded 2500+ offline phrase dictionary
        self._native_engine = None  # Lazy-loaded 100% on-device Native AI Core
        self._personal_cache: Any = None
        self._last_command: str = ""
        self._last_exit_code: int = 0
        self._screen_entities: list[str] = []

    def _correction_key(self, query: str) -> str:
        import os
        directory = getattr(self.context, "working_directory", None) or os.getcwd()
        shell = getattr(getattr(self.context, "config", None), "default_shell", "")
        return f"{directory}\0{shell}\0{query.strip()}"

    def _shell(self) -> str:
        selected = getattr(getattr(self.context, "config", None), "default_shell", None)
        return shell_name(selected if isinstance(selected, str) else None, platform.system())

    def for_directory(self, directory: str, *, shell: str | None = None, screen_entities: list[str] | None = None):
        """Bind a request to its caller's cwd without changing process-global state."""
        import copy

        from core.context import ContextManager
        clone = copy.copy(self)
        config = copy.copy(self.context.config)
        if shell is not None:
            config.default_shell = shell
        clone.context = ContextManager(config)
        clone.context.working_directory = directory
        # Share cached SmartOpenEngine & PersonalSemanticCache across directory-scoped clones
        # so Windows Registry App Paths scans & SQLite WAL connections stay warm.
        if self._smart_open is None:
            try:
                from intelligence.smart_open import SmartOpenEngine
                self._smart_open = SmartOpenEngine()
            except Exception:
                self._smart_open = None
        clone._smart_open = self._smart_open
        if self._personal_cache is None:
            try:
                from intelligence.personal_cache import PersonalSemanticCache
                self._personal_cache = PersonalSemanticCache()
            except Exception:
                self._personal_cache = None
        clone._personal_cache = self._personal_cache
        if isinstance(screen_entities, list):
            clone._screen_entities = [
                str(item).strip()[:120]
                for item in screen_entities[:32]
                if isinstance(item, str) and item.strip()
            ]
        return clone

    def translate(self, user_input: str, entities: dict[str, Any] | None = None) -> TranslationResult:
        """
        Translate natural language to shell command(s).

        Exact corrections, workspace actions and local syntax precede approximate
        retrieval. Unsupported requests abstain. Generative backends and cloud
        fallback are retired; embeddings are never retried as JSON generation.
        """
        user_input_clean = normalize_request(user_input)
        from core.retired_features import is_retired_request, retirement_message
        if is_retired_request(user_input_clean):
            return TranslationResult(command="", confidence=0, explanation=retirement_message(user_input_clean), source="retired")
        if not user_input_clean:
            return TranslationResult(command="", confidence=0, explanation="Empty input")
        reason = clarification_reason(user_input_clean)
        # An unquoted pronoun is not a literal filesystem/process target. Match
        # whole whitespace-delimited words, not components of ./it or this.txt.
        # Keep this ahead of corrections, cached results and fuzzy open paths.
        surface = unquoted_text(user_input_clean)
        if (not reason and re.match(
                r"^(?:delete|remove|erase|wipe|copy|move|rename|read|open|run|execute|stop|kill|terminate)\b",
                surface, re.I) and re.search(r"(?<!\S)(?:it|this|that|these|those|them|there)(?!\S)", surface, re.I)):
            reason = "Specify the exact target instead of a pronoun. Quote a filename if that is its literal name."
        if reason:
            return TranslationResult(command="", confidence=0, explanation=reason,
                                     needs_disambiguation=True, source="clarification")

        # 1. Check if user previously corrected this
        correction_key = self._correction_key(user_input_clean)
        if correction_key in self._feedback_corrections:
            corrected = self._feedback_corrections[correction_key]
            return TranslationResult(
                command=corrected,
                confidence=self.CONFIDENCE_CACHED,
                explanation="Using your previous correction",
                is_destructive=destructive_command(corrected),
                source="feedback",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.CACHED,
                    confidence=self.CONFIDENCE_CACHED,
                    detail="feedback correction",
                    latency_ms=0.1,
                ),
            )

        # 2. Check history for exact NL match
        cached = self._check_history_cache(user_input_clean)
        if cached:
            return cached

        # Supported exact syntax must not be overridden by approximate retrieval.
        # Resolve fully matched workspace requests before generic tool defaults.
        try:
            repo_cmd = WorkspaceProjectGraph.resolve_action(user_input_clean, getattr(self.context, "working_directory", None), shell=self._shell())
            if repo_cmd:
                manifest = WorkspaceProjectGraph.get_manifest(getattr(self.context, "working_directory", None))
                return TranslationResult(
                    command=repo_cmd,
                    confidence=0.92,
                    explanation=f"Resolved via workspace manifest ({manifest.summary()})",
                    is_destructive=destructive_command(repo_cmd),
                    source="project_graph",
                    provenance=ProvenanceTag(
                        source=ProvenanceSource.LOCAL,
                        confidence=0.92,
                        detail="workspace manifest resolution",
                        latency_ms=0.5,
                    ),
                )
        except Exception:
            pass
        grounded = self._try_grounded_workflow_intent(user_input_clean)
        if grounded is not None:
            return grounded
        smart = self._try_smart_open(user_input_clean)
        if smart and smart.confidence >= .90:
            return smart
        local = self._try_local_patterns(user_input_clean)
        if local:
            return local

        # 3. Multi-step detection
        if self._is_multi_step(user_input_clean):
            return self._translate_multi_step(user_input_clean, entities)
        try:
            from editions.standard.dev_patterns import translate_dev_intent
            dev_cmd = translate_dev_intent(user_input_clean, shell=self._shell())
            if dev_cmd:
                # Never leak non-shell `run <file>` or `compile <file>` stubs into raw shells
                if dev_cmd.startswith(("run ", "compile ")):
                    target_file = dev_cmd.split(" ", 1)[1].strip()
                    dev_cmd = self._python_feature("operations.code_runner", [target_file])
                return TranslationResult(
                    command=dev_cmd,
                    confidence=0.98,
                    explanation=f"Developer intent translation: {dev_cmd}",
                    is_destructive=destructive_command(dev_cmd),
                    source="dev_intent",
                    provenance=ProvenanceTag(
                        source=ProvenanceSource.LOCAL,
                        confidence=0.98,
                        detail="developer intent pattern",
                        latency_ms=0.1,
                    ),
                )
        except Exception:
            pass

        # Exact phrase lookup is deterministic and does not need neural inference.
        phrase_match = self._try_phrase_dictionary(user_input_clean)
        if phrase_match and phrase_match.confidence >= 0.85:
            return phrase_match

        # 3.9 High-confidence Native Neural Core (BGE-Small INT8 ONNX vector match)
        native_match = self._try_native_engine(user_input_clean)
        if native_match and native_match.needs_disambiguation:
            return native_match
        if native_match and native_match.confidence >= 0.85:
            return native_match

        if self._local_only():
            if native_match and native_match.confidence >= 0.75:
                return native_match
            learned = self._try_personal_cache(user_input_clean)
            if learned is not None:
                return learned
            slm_result = self._try_local_slm(user_input_clean)
            if slm_result is not None and (slm_result.needs_disambiguation or slm_result.command):
                return slm_result
            status = self._native_engine.get_status() if self._native_engine is not None else {}
            explanation = ('No supported local action matches this request. Use /help for supported '
                           'commands or enter an explicit shell command. Cloud agents are retired.'
                           if status.get('ready') else
                           'The local model is not ready. Built-in commands still work; use /status '
                           'to check the model installation.')
            return TranslationResult('', 0, explanation, source='local_unresolved')

        # 4. AI MODEL TRANSLATION (Primary Cloud / SLM Intelligence)
        # Dynamically synthesizes tailored commands based on context, OS, language, and tools
        llm_result = None
        if hasattr(self, "llm") and self.llm:
            try:
                llm_result = self._llm_translate(user_input_clean, entities)
                if llm_result and llm_result.needs_disambiguation:
                    return llm_result
                if llm_result and llm_result.command and llm_result.confidence > 0.0:
                    return llm_result
            except Exception:
                pass

        # Reuse the retrieval already performed; do not repeat local resolution.
        if native_match and native_match.confidence >= 0.75:
            return native_match

        # 5.5 Return LLM result if available even with lower confidence
        if llm_result:
            return llm_result

        return TranslationResult(
            command="",
            confidence=0.0,
            explanation="Unable to resolve intent. Please try rephrasing.",
            provenance=ProvenanceTag(
                source=ProvenanceSource.FALLBACK,
                confidence=0.0,
            ),
        )

    def _try_native_engine(self, user_input: str) -> TranslationResult | None:
        """Query the on-device neural core and measure inference latency."""
        if self._UNSAFE_LOCAL_ARG.search(user_input):
            return None
        try:
            if not self._native_engine:
                from intelligence.native_engine import get_native_engine
                self._native_engine = get_native_engine()

            started = time.perf_counter()
            match = self._native_engine.translate(user_input, shell=self._shell())
            if match and match.command:
                # Disambiguation guard: net_get_public_ip must never trigger for local network/wifi device discovery
                if match.action_id == "net_get_public_ip" and any(w in user_input.lower() for w in ("network", "wifi", "lan", "devices", "hosts", "connected", "other", "all")):
                    return None

                sanitized = self._sanitizer.sanitize(match.command, source="native_ai")
                if not sanitized.is_safe:
                    return TranslationResult(command="", confidence=0,
                                             explanation="; ".join(sanitized.warnings),
                                             source="rejected", needs_disambiguation=True)
                cmd = sanitized.command
                return TranslationResult(
                    command=cmd,
                    confidence=float(match.confidence),
                    explanation=match.explanation or f"Native Neural Core: {match.action_id}",
                    is_destructive=match.is_destructive,
                    source="native_ai",
                    provenance=ProvenanceTag(
                        source=ProvenanceSource.LOCAL,
                        confidence=float(match.confidence),
                        detail=f"native_neural_core:{match.action_id}",
                        latency_ms=(time.perf_counter() - started) * 1000,
                    ),
                )
        except Exception:
            pass
        return None

    def _get_personal_cache(self):
        if self._personal_cache is not None:
            return self._personal_cache
        from pathlib import Path
        db_path = getattr(self.history, "db_path", None)
        if not isinstance(db_path, (str, Path)):
            return None
        from intelligence.personal_cache import PersonalSemanticCache
        self._personal_cache = PersonalSemanticCache(db_path)
        return self._personal_cache

    def _try_personal_cache(self, user_input: str) -> TranslationResult | None:
        if self._UNSAFE_LOCAL_ARG.search(user_input):
            return None
        cache = self._get_personal_cache()
        if cache is None:
            return None
        try:
            started = time.perf_counter()
            embed_fn = getattr(self._native_engine, "embed_text", None) if self._native_engine is not None else None
            hit = cache.lookup(user_input, self._shell(), embed_fn=embed_fn)
            if not hit:
                return None
            cmd, conf, kind = hit
            sanitized = self._sanitizer.sanitize(cmd, source="personal_cache")
            if not sanitized.is_safe:
                return None
            is_dest = destructive_command(sanitized.command)
            final_conf = min(conf, 0.88) if is_dest else conf
            return TranslationResult(
                command=sanitized.command,
                confidence=final_conf,
                explanation=f"Matched personal learned cache ({kind})",
                is_destructive=is_dest,
                source="personal_cache",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.CACHED,
                    confidence=final_conf,
                    detail=kind,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                ),
            )
        except Exception:
            return None

    def record_successful_translation(self, query: str, command: str, *, shell: str | None = None) -> bool:
        """Persist a verified exit-0 translation into personal semantic cache."""
        cache = self._get_personal_cache()
        if cache is None:
            return False
        target_shell = shell or self._shell()
        embed_fn = getattr(self._native_engine, "embed_text", None) if self._native_engine is not None else None
        return cache.record(query, target_shell, command, embed_fn=embed_fn)

    def set_last_execution(self, command: str, exit_code: int) -> None:
        self._last_command = command or ""
        self._last_exit_code = int(exit_code)

    def _slm_allowed_for_request(self, user_input: str) -> bool:
        if os.environ.get("NEUROSHELL_DISABLE_SLM", "").strip().lower() in {"1", "true", "yes"}:
            return False
        if self._UNSAFE_LOCAL_ARG.search(user_input):
            return False
        llm_cfg = getattr(getattr(self.context, "config", None), "llm", None)
        if llm_cfg is not None and not getattr(llm_cfg, "slm_enabled", True):
            return False
        if self._native_engine is None:
            try:
                from intelligence.native_engine import get_native_engine
                self._native_engine = get_native_engine()
            except Exception:
                return False
        if not type(self._native_engine).__module__.startswith("intelligence.native_engine"):
            return False
        if not (self._native_engine.get_status() or {}).get("ready"):
            return False
        return True

    def _try_local_slm(self, user_input: str) -> TranslationResult | None:
        """Tier-2 Qwen2.5-Coder-0.5B fallback with Tier-1 BGE RAG + Workspace Snapshot."""
        if not self._slm_allowed_for_request(user_input):
            return None
        try:
            from intelligence.local_slm import get_local_slm
            from intelligence.workspace_snapshot import build_workspace_context

            slm = get_local_slm()
            if not slm.is_available():
                return None
            shell = self._shell()
            rag_examples: list[tuple[str, str]] = []
            if self._native_engine is not None and hasattr(self._native_engine, "retrieve_top_k"):
                try:
                    rag_examples = self._native_engine.retrieve_top_k(user_input, shell=shell, k=2)
                except Exception:
                    rag_examples = []

            ws_ctx = build_workspace_context(
                getattr(self.context, "working_directory", None),
                last_command=getattr(self, "_last_command", ""),
                last_exit_code=getattr(self, "_last_exit_code", 0),
            )

            res = slm.translate_command(
                user_input,
                shell=shell,
                os_name=platform.system(),
                rag_examples=rag_examples,
                workspace_context=ws_ctx,
            )
            if res is None:
                return None
            if res.needs_clarification or not res.command:
                return TranslationResult(
                    command="",
                    confidence=0.0,
                    explanation=res.explanation or "Please provide explicit targets or arguments.",
                    source="local_slm_clarification",
                    needs_disambiguation=True,
                )

            from intelligence.sanitizer import (
                detect_hallucinated_placeholders,
                find_ungrounded_entities,
            )

            sanitized = self._sanitizer.sanitize(res.command, source="local_slm")
            if not sanitized.is_safe:
                return TranslationResult(
                    command="",
                    confidence=0.0,
                    explanation="; ".join(sanitized.warnings),
                    source="rejected",
                    needs_disambiguation=True,
                )
            cmd = sanitized.command

            placeholder = detect_hallucinated_placeholders(cmd, user_input)
            if placeholder:
                return self._clarify_ungrounded(
                    user_input,
                    f"Blocked invented placeholder '{placeholder}'. Please specify an exact repository or target.",
                )

            grounded_tokens = self._collect_grounded_tokens()
            ungrounded = find_ungrounded_entities(cmd, user_input, grounded_tokens)
            if ungrounded:
                rewritten = self._rewrite_ungrounded_repo_command(cmd, ungrounded, user_input)
                if rewritten is not None:
                    cmd = rewritten
                else:
                    return self._clarify_ungrounded(
                        user_input,
                        f"Refusing unverified target '{ungrounded[0]}'. Pick a verified target or type owner/repo.",
                    )

            return TranslationResult(
                command=cmd,
                confidence=0.86,
                explanation=res.explanation or "Translated locally by NeuroShell Coder 0.5B.",
                is_destructive=destructive_command(cmd),
                source="local_slm",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.LOCAL,
                    confidence=0.86,
                    detail="local_slm:qwen2.5-coder-0.5b",
                    latency_ms=res.latency_ms,
                ),
            )
        except Exception:
            return None

    def _try_phrase_dictionary(self, user_input: str) -> TranslationResult | None:
        """Query the 2,554+ offline phrase TF-IDF vector index (<0.5ms)."""
        if self._UNSAFE_LOCAL_ARG.search(user_input):
            return None
        try:
            if not self._phrase_dict:
                from intelligence.phrase_dictionary import get_phrase_dictionary
                self._phrase_dict = get_phrase_dictionary()

            started = time.perf_counter()
            match = self._phrase_dict.translate(user_input, threshold=0.85, exact_only=True, shell=self._shell())
            if match and match.get("command"):
                return TranslationResult(
                    command=match["command"],
                    confidence=float(match.get("confidence", 0.88)),
                    explanation=f"Matched offline phrase: '{match.get('english', '')}'",
                    is_destructive=destructive_command(match["command"]),
                    source="offline-dictionary",
                    provenance=ProvenanceTag(
                        source=ProvenanceSource.LOCAL,
                        confidence=float(match.get("confidence", 0.88)),
                        detail="2500+ offline phrase dictionary",
                        latency_ms=(time.perf_counter() - started) * 1000,
                    ),
                )
        except Exception:
            pass
        return None

    def translate_with_disambiguation(self, user_input: str, entities: dict[str, Any] | None = None) -> TranslationResult:
        """Translate with disambiguation when ambiguous."""
        result = self.translate(user_input, entities)

        if result.has_command and result.is_high_confidence:
            return result

        # If low confidence, provide disambiguation options
        if result.has_command and not result.is_high_confidence:
            disambiguations = self._generate_disambiguations(user_input, result)
            result.disambiguation = disambiguations
            result.needs_disambiguation = len(disambiguations) > 1
            return result

        return result

    def learn_correction(self, original_input: str, corrected_command: str):
        """Learn from user correction for future translations."""
        self._feedback_corrections[self._correction_key(original_input)] = corrected_command

    def _get_smart_open_engine(self) -> Any | None:
        """Lazy-load SmartOpenEngine when path or app resolution is needed."""
        if self._smart_open is None:
            try:
                from intelligence.smart_open import SmartOpenEngine
                self._smart_open = SmartOpenEngine()
                self._smart_open.working_directory = getattr(self.context, "working_directory", None)
            except ImportError:
                return None
        return self._smart_open

    def _try_smart_open(self, user_input: str) -> TranslationResult | None:
        """Attempt to route through the SmartOpen Engine for URLs, apps, drives, and power commands."""
        engine = self._get_smart_open_engine()
        if engine is None:
            return None

        result = engine.try_resolve(user_input, shell=self._shell())
        if result:
            return TranslationResult(
                command=result.command,
                confidence=result.confidence,
                explanation=result.explanation,
                source="smart_open",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.PATTERN,
                    confidence=result.confidence,
                    detail=f"smart_open:{result.target_type}",
                    latency_ms=0.1
                )
            )
        return None

    # ═══════════════════════════════════════════════════════
    # Local Pattern Matching
    # ═══════════════════════════════════════════════════════

    def _try_content_search(self, query: str, dialect: str) -> TranslationResult | None:
        """Resolve literal content searches, never reinterpret file metadata as text.

        The legacy find-X-in-Y rule treated size/type/sort constraints as words
        to grep. Unsupported filename/metadata requests must stop before neural
        retrieval, and content searches must use the selected shell's syntax.
        """
        def rejected(reason: str) -> TranslationResult:
            return TranslationResult("", 0, reason, needs_disambiguation=True, source="clarification")

        target = r'''(?P<target>"[^"\r\n]+"|'[^'\r\n]+'|[^\s'"\r\n]+)'''
        match = re.fullmatch(
            r"(?:find|search|grep)\s+(?:for\s+)?(?P<term>.+?)\s+in\s+" + target,
            query, re.I,
        )
        if match:
            term, directory = match["term"], match["target"]
            if directory.lower() in {"file", "files"}:
                directory = "."
        else:
            match = re.fullmatch(
                r"(?:(?:search|grep)\s+(?:for\s+)?(?P<term>.+?)\s+(?:in\s+)?(?:all\s+)?files?"
                r"|find\s+(?:for\s+)?(?P<term_find>.+?)\s+in\s+(?:all\s+)?files?)",
                query, re.I,
            )
            if not match:
                # Never hijack metadata/time/package queries (`find files modified in the last 3 hours`,
                # `search python in winget`, `find *.py in src`) — let local/Tier-1/SLM resolve them.
                if re.search(
                    r"\bin\s+(?:the\s+)?(?:last|past|previous)\s+\d+\s*(?:s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?|w|weeks?)\b"
                    r"|\bin\s+(?:winget|choco|scoop|apt|brew|pip|npm|cargo|docker|git|github)\b"
                    r"|\b(?:find|search)\s+\*?\.[a-z0-9]{1,6}\s+in\b"
                    r"|\bfiles?\s+(?:modified|changed|created|updated|accessed)\s+in\b",
                    query,
                    re.I,
                ):
                    return None
                if re.match(r"(?:find|search|grep)\s+.+\s+in\s+", query, re.I):
                    return rejected("Specify one literal search directory; quote a directory containing spaces.")
                return None
            term, directory = (match["term"] if match["term"] is not None else match["term_find"]), "."
        if directory.lower() in {"files", "all files"}:
            directory = "."
        if re.fullmatch(r"(?:(?:the|this)\s+)?(?:(?:current|working)\s+)?(?:folder|directory)", directory, re.I):
            directory = "."

        # Only a quoted term or an explicit text marker can make words such as
        # "largest files" literal content. Otherwise preserve their constraints.
        explicit = re.match(r"(?:text|string|word|phrase|literal)\s+", term, re.I)
        if explicit:
            term = term[explicit.end():]
        term_surface = unquoted_text(term)
        # Bare "find X in Y" does not establish whether X names a file or
        # denotes file contents. Require a text marker or quoted search term;
        # never silently reinterpret filename/glob requests as recursive grep.
        ambiguous_find = re.match(r"find\b", query, re.I) and term_surface.strip()
        filename_term = re.search(r"[*?]|\S+\.[A-Za-z0-9]+\b", term_surface)
        if not explicit and (ambiguous_find or filename_term):
            return rejected("Specify whether to find filenames or search file contents; quote a literal text term or use 'find text'.")
        if not explicit and re.search(
            r"\b(?:files?|filenames?|folders?|directories|named|names?|extensions?|"
            r"largest|biggest|smallest|larger|bigger|smaller|size|sizes|sorted|sort|"
            r"newest|oldest|latest|recent|modified|created|older|newer|duplicates?|"
            r"megabytes?|kilobytes?|gigabytes?|bytes?|[kmgt]b)\b",
            term_surface, re.I,
        ):
            return rejected("This asks for filenames or file properties, not file contents. Specify an explicit supported file search or filter; no command was selected.")
        if self._has_unsafe_local_chars(query):
            return rejected("Use literal search text and one directory, without shell control syntax.")
        try:
            term = literal_value(term)
            directory = literal_value(directory)
            if any(char in directory for char in "*?"):
                return rejected("Specify a literal directory, not a wildcard.")
            needle = quote_argument(term, dialect)
            path = quote_argument(directory, dialect)
            if dialect in {"powershell", "pwsh"}:
                command = (f"Get-ChildItem -LiteralPath {path} -File -Recurse | "
                           f"Select-String -SimpleMatch -Pattern {needle}")
            elif dialect == "cmd":
                # findstr needs /C: for a single literal phrase. quote_argument
                # above rejects CMD expansion/quote characters even in literals.
                tree = directory.rstrip("/\\") + "\\*"
                command = (f'if exist "{tree}" (findstr /S /P /L /C:"{term}" "{tree}") '
                           f'else (findstr /P /L /C:"{term}" "{directory}")')
            else:
                command = f"grep -r -F -- {needle} {path}"
        except ValueError as exc:
            return rejected(str(exc))
        return TranslationResult(command, self.CONFIDENCE_LOCAL,
                                 "Search literal text in file contents", source="local")

    def _try_local_patterns(self, user_input: str) -> TranslationResult | None:
        """Try to match against known patterns locally."""
        import platform as plat
        os_name = plat.system()
        dialect = self._shell()
        # A Bash session on Windows requires Bash syntax; a PowerShell session on
        # Unix requires PowerShell syntax. Never mutate the shared model to do it.
        if dialect in {"powershell", "pwsh", "cmd"}:
            os_name = "Windows"
        elif dialect == "zsh":
            os_name = "Darwin"
        elif os_name == "Windows":
            os_name = "Linux"

        def rejected(reason):
            return TranslationResult("", 0, str(reason), needs_disambiguation=True, source="clarification")

        if re.fullmatch(r"(?:install|uninstall)\s+(?:package\s+)?\S+", user_input, re.I) and not re.fullmatch(
            r"install\s+requirements", user_input, re.I
        ):
            return rejected("Specify the package manager, for example 'install requests using pip' or 'install react using npm'.")

        if re.fullmatch(r"(?:commit|save)\s+(?:all|everything)", user_input, re.I):
            return rejected("Specify a commit message, for example 'commit all with message \"update\"'.")

        # These aliases describe the session cwd, not a directory literally
        # named "the current folder". Quoted names still remain literal paths.
        if re.fullmatch(
            r"(?:show|list|view)\s+(?:all\s+)?files?\s+(?:here|in\s+(?:here|\.|(?:(?:the|this)\s+)?"
            r"(?:(?:current|working)\s+)?(?:folder|directory)))", user_input, re.I
        ):
            user_input = "list files"

        search = self._try_content_search(user_input, dialect)
        if search is not None:
            return search

        try:
            command = file_action(user_input, dialect) or tool_version_action(user_input, dialect)
        except ValueError as exc:
            return rejected(exc)
        if command:
            return TranslationResult(
                command,
                self.CONFIDENCE_LOCAL,
                "Instant local action",
                source="local",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.PATTERN,
                    confidence=self.CONFIDENCE_LOCAL,
                    detail="local action",
                    latency_ms=0.1,
                ),
            )

        if re.match(r"(?:show|list|view)\s+(?:all\s+)?files?\s+in\s+", user_input, re.I):
            return rejected("Quote a directory containing spaces. Sorting and filtering need an explicit supported request.")

        # Precompiled LOCAL_PATTERNS + OS_OVERRIDES (overrides take precedence)
        compiled_patterns = _get_compiled_local_patterns(os_name)

        def _resolve_match(m, p_str, tpl):
            try:
                if any(self._has_unsafe_local_chars(g) for g in m.groups() if g):
                    return rejected("Use literal arguments without shell control syntax.")
                allow_leading_dash = p_str.startswith("(?:calculate|calc|math)")
                if not allow_leading_dash and any(g.lstrip().startswith("-") for g in m.groups() if g):
                    return rejected("Positional arguments must not start with '-' (option injection blocked).")
                command = render_pattern(tpl, m.groups(), dialect)
            except ValueError as exc:
                return rejected(exc)
            if dialect in {"powershell", "pwsh"}:
                if command.startswith('"') and (
                    "ui_telemetry.py" in command or "deep_search.py" in command
                ):
                    command = f"& {command}"
                # These CMD builtins have conflicting aliases or are absent in PS.
                command = {
                    "set": "Get-ChildItem Env:",
                    "cls": "Clear-Host",
                    "wmic logicaldisk get size,freespace,caption": (
                        "Get-CimInstance Win32_LogicalDisk | Select-Object DeviceID,Size,FreeSpace"
                    ),
                }.get(command, command)
                # Append .exe to bare process names in taskkill /IM
                m_tk = re.fullmatch(r"taskkill\s+/IM\s+([^\s/]+)\s+/F", command, re.I)
                if m_tk and "." not in m_tk.group(1):
                    command = f"taskkill /IM {m_tk.group(1)}.exe /F"
                # Trusted local templates use && for success dependencies. Quoted
                # arguments containing control characters were rejected above.
                if " && " in command and " && " in tpl:
                    command = chain_commands(command.split(" && "), dialect)
            elif dialect == "cmd" and command.startswith("Remove-Item -LiteralPath "):
                command = "del " + command[len("Remove-Item -LiteralPath "):]
            elif dialect == "cmd":
                m_tk = re.fullmatch(r"taskkill\s+/IM\s+([^\s/]+)\s+/F", command, re.I)
                if m_tk and "." not in m_tk.group(1):
                    command = f"taskkill /IM {m_tk.group(1)}.exe /F"
                if command.startswith((
                    "Get-", "Set-", "Start-", "Stop-", "Restart-", "Clear-",
                    "Remove-", "Compress-", "Expand-", "Test-", "Select-",
                    "(Get-", "(Select-", "while(", "$", "[math]::",
                )):
                    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
                    command = f"powershell -NoProfile -EncodedCommand {encoded}"
            return TranslationResult(
                command=command,
                confidence=self.CONFIDENCE_LOCAL,
                is_destructive=destructive_command(command),
                explanation=f"Matched pattern: {str(p_str)[:50]}",
                source="local",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.PATTERN,
                    confidence=self.CONFIDENCE_LOCAL,
                    detail="local pattern match",
                    latency_ms=0.1,
                ),
            )

        # Pass 1: Exact matches (highest priority)
        for pattern, compiled, template in compiled_patterns:
            match = compiled.match(user_input)
            if match:
                return _resolve_match(match, pattern, template)

        # Pass 2 removed: Prefix matching overrides complex natural language queries.
        # By removing this, incomplete/complex sentences naturally fall through to the LLM.

        is_windows = os_name == "Windows"
        dynamic = self._try_local_dynamic_patterns(user_input, is_windows)
        if dynamic:
            return TranslationResult(
                command=dynamic,
                confidence=self.CONFIDENCE_LOCAL,
                is_destructive=destructive_command(dynamic),
                explanation="Matched dynamic local pattern",
                source="local",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.PATTERN,
                    confidence=self.CONFIDENCE_LOCAL,
                    detail="dynamic local pattern match",
                    latency_ms=0.1,
                ),
            )

        return None



    def _try_local_dynamic_patterns(self, user_input: str, is_windows: bool) -> str | None:
        """Handle dynamic local patterns with argument-safe command rendering."""
        dialect = self._shell()
        is_ps = is_windows and dialect in {"powershell", "pwsh"}
        patterns: list[tuple[str, Callable[..., str | None]]] = [
            (r"(?:show|list|view)\s+(?:all\s+)?files?(?:\s+in\s+(.+))?", lambda g: self._build_cmd(["Get-ChildItem", "-LiteralPath", g[0].strip()] if (is_ps and g and g[0]) else ["Get-ChildItem"] if is_ps else ["dir" if is_windows else "ls", g[0].strip()] if g and g[0] else ["dir" if is_windows else "ls"])),
            (r"(?:make|create)\s+(?:a\s+)?(?:directory|folder|dir)\s+(?:(?:called|name|named)\s+)?(\S+)", lambda g: self._build_cmd(["New-Item", "-ItemType", "Directory", "-Path", g[0]] if is_ps else ["mkdir", g[0]])),
            (r"(?:delete|remove)\s+(?:the\s+)?(?:file|directory|folder)\s+(\S+)", lambda g: self._build_cmd(["Remove-Item", "-LiteralPath", g[0]] if is_ps else ["del", g[0]] if is_windows else ["rm", g[0]])),
            # Windows folder copy / move with well-known source and destination roots.
            # Accept both "from desktop folder to downloads folder" and
            # "from desktop to downloads folder" phrasing.
            (r"(?:create|make)\s+(?:a\s+|an\s+)?(?:copy|backup)\s+of\s+(?:the\s+)?(.+?)\s+(?:folder|directory)\s+from\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s+(?:to|into)\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s*$", lambda g: self._build_windows_folder_copy_command(g[0].strip(), g[1].strip(), g[2].strip()) if is_windows else None),
            (r"(?:copy|backup)\s+(?:the\s+)?(.+?)\s+(?:folder|directory)\s+from\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s+(?:to|into)\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s*$", lambda g: self._build_windows_folder_copy_command(g[0].strip(), g[1].strip(), g[2].strip()) if is_windows else None),
            (r"(?:move|transfer)\s+(?:the\s+)?(.+?)\s+(?:folder|directory)\s+from\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s+(?:to|into)\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s*$", lambda g: self._build_windows_folder_move_command(g[0].strip(), g[1].strip(), g[2].strip()) if is_windows else None),
            # Folder copy / backup — "create a copy of X folder in Y", "backup X to Y", "copy X folder to Y"
            (r"(?:create\s+(?:a\s+|an\s+)?(?:copy|backup)\s+of\s+(?:the\s+)?(.+?)\s+(?:folder\s+)?(?:in|to|into)\s+(?:the\s+)?(.+?)(?:\s+folder)?)\s*$", lambda g: self._build_cmd(["Copy-Item", "-LiteralPath", g[0].strip(), "-Destination", g[1].strip(), "-Recurse", "-Force"] if is_ps else ["robocopy", g[0].strip(), g[1].strip(), "/E", "/DCOPY:T"]) if is_windows else self._build_cmd(["cp", "-r", g[0].strip(), g[1].strip()])),
            (r"(?:copy|backup)\s+(?:the\s+)?(.+?)\s+(?:folder|directory)\s+(?:in|to|into)\s+(?:the\s+)?(.+?)(?:\s+(?:folder|directory))?\s*$", lambda g: self._build_cmd(["Copy-Item", "-LiteralPath", g[0].strip(), "-Destination", g[1].strip(), "-Recurse", "-Force"] if is_ps else ["robocopy", g[0].strip(), g[1].strip(), "/E", "/DCOPY:T"]) if is_windows else self._build_cmd(["cp", "-r", g[0].strip(), g[1].strip()])),
            (r"(?:copy|cp)\s+(\S+)\s+(?:to\s+)?(\S+)", lambda g: self._build_cmd(["Copy-Item", "-LiteralPath", g[0], "-Destination", g[1]] if is_ps else ["copy", g[0], g[1]] if is_windows else ["cp", g[0], g[1]])),
            (r"(?:move|mv|rename)\s+(\S+)\s+(?:to\s+)?(\S+)", lambda g: self._build_cmd(["Move-Item", "-LiteralPath", g[0], "-Destination", g[1]] if is_ps else ["move", g[0], g[1]] if is_windows else ["mv", g[0], g[1]])),
            (r"(?:show|display|cat|view)\s+(?:the\s+)?(?:contents?\s+of\s+)?(\S+)", lambda g: self._build_cmd(["Get-Content", "-LiteralPath", g[0]] if is_ps else ["type", g[0]] if is_windows else ["cat", g[0]])),
            (r"(?:find|search|locate)\s+(?:files?\s+)?(?:named?\s+)?(\S+)", lambda g: self._build_cmd(["Get-ChildItem", "-Recurse", "-Filter", f"*{g[0]}*"] if is_ps else ["dir", "/s", "/b", f"*{g[0]}*"]) if is_windows else self._build_cmd(["find", ".", "-name", f"*{g[0]}*"])),
            (r"(?:count|how many)\s+(?:lines?\s+in)\s+(\S+)", lambda g: f"(Get-Content -LiteralPath {self._powershell_literal(g[0])} | Measure-Object -Line).Lines" if is_ps else self._build_cmd(["wc", "-l", g[0]])),
            # Polyglot Code Execution (all 17+ languages via operations.code_runner)
            (r"(?:compile\s+and\s+run|build\s+and\s+run|run|execute|compile|start)\s+(?:(?:my|the)\s+)?(?:script\s+)?(?:\"([^\"]+\.(?:py|cpp|cc|cxx|c|java|rs|go|ts|tsx|js|mjs|cs|kt|dart|rb|php|lua|swift|zig|sh|ps1|bat|cmd))\"|'([^']+\.(?:py|cpp|cc|cxx|c|java|rs|go|ts|tsx|js|mjs|cs|kt|dart|rb|php|lua|swift|zig|sh|ps1|bat|cmd))'|([A-Za-z0-9_.\-/\\]+\.(?:py|cpp|cc|cxx|c|java|rs|go|ts|tsx|js|mjs|cs|kt|dart|rb|php|lua|swift|zig|sh|ps1|bat|cmd)))\s*$", lambda g: self._python_feature("operations.code_runner", [next((v for v in g if v), "")])),
            (r"(?:go|change|cd|navigate)\s+(?:to\s+)?(?:directory\s+)?(\S+)", lambda g: self._build_cmd(["cd", g[0]])),
            (r"(?:create|make)\s+(?:a\s+)?(?:new\s+)?branch\s+(?:called\s+)?(\S+)", lambda g: self._build_cmd(["git", "checkout", "-b", g[0]])),
            (r"(?:switch|checkout)\s+(?:to\s+)?(?:branch\s+)?(\S+)", lambda g: self._build_cmd(["git", "checkout", g[0]])),
            (r"(?:commit|save)\s+(?:all|everything)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]", lambda g: chain_commands([self._build_cmd(["git", "add", "-A"]), self._build_cmd(["git", "commit", "-m", g[0]])], dialect)),
            (r"(?:commit\s+and\s+push|save\s+and\s+push)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]", lambda g: chain_commands([self._build_cmd(["git", "add", "-A"]), self._build_cmd(["git", "commit", "-m", g[0]]), "git push"], dialect)),
            (r"(?:commit|save)\s+(?:with\s+)?(?:message\s+)?['\"](.+)['\"]", lambda g: self._build_cmd(["git", "commit", "-m", g[0]])),
            (r"(?:commit|save)\s+(?:all\s+)?changes\s*$", lambda g: chain_commands([self._build_cmd(["git", "add", "-A"]), "git commit"], dialect)),
            (r"push\s*$", lambda g: "git push"),
            (r"stage\s+all(?:\s+(?:files?|changes))?\s*$", lambda g: "git add -A"),
            (r"(?:kill|stop|end)\s+(?:the\s+)?process\s+(\d+)", lambda g: self._build_cmd(["taskkill", "/PID", g[0], "/F"]) if is_windows else self._build_cmd(["kill", g[0]])),
            (r"(?:kill|stop|end)\s+(?:the\s+)?process\s+([A-Za-z0-9_.-]+)", lambda g: self._build_cmd(["taskkill", "/IM", g[0] if "." in g[0] else f"{g[0]}.exe", "/F"]) if is_windows else self._build_cmd(["pkill", g[0]])),
            (r"(?:create|make)\s+(?:a\s+)?tar(?:ball)?\s+(?:of\s+)?(?:\"([^\"]+)\"|'([^']+)'|(\S+))", lambda g: (lambda target: self._build_cmd(["tar", "-czf", f"{target}.tar.gz", "--", target]))(next((v for v in g if v), ""))),
            (r"install\s+(?:package\s+)?(\S+)(?:\s+(?:with|using)\s+pip)?", lambda g: self._build_cmd(["pip", "install", g[0]])),
            (r"uninstall\s+(?:package\s+)?(\S+)", lambda g: self._build_cmd(["pip", "uninstall", g[0]])),
            (r"(?:stop|halt)\s+(?:docker\s+)?container\s+(\S+)", lambda g: self._build_cmd(["docker", "stop", g[0]])),
            (r"(?:start|run)\s+(?:docker\s+)?container\s+(\S+)", lambda g: self._build_cmd(["docker", "start", g[0]])),
            # GitHub clone with owner/repo shorthand
            (r"(?:clone|git\s+clone)\s+([\w.-]+/[\w.-]+)", lambda g: self._build_cmd(["git", "clone", "--", f"https://github.com/{g[0]}.git"])),
            # GitHub clone with full URL
            (r"(?:clone|git\s+clone)\s+(https?://\S+)", lambda g: self._build_cmd(["git", "clone", "--", g[0]])),
            # GitHub profile dynamic resolution
            (r"(?:show|open|view|display)\s+(?:mine|my)\s+github\s+profile\s*$", lambda g: self._build_github_profile_cmd(is_windows)),
            # GitHub organizations discovery (`show my github orgs`, `list my organizations`)
            (r"(?:show|list|view|display|get)\s+(?:all\s+)?(?:(?:my|mine)\s+)?(?:github\s+)?(?:orgs|organizations|organisations)\s*$", lambda g: self._python_feature("operations.github_access", ["orgs"]) if self._has_gh() else "gh org list"),
            # GitHub organization repositories only (`show my org repos`, `list organization repositories`)
            (r"(?:show|list|view|display|get)\s+(?:all\s+)?(?:(?:my|mine)\s+)?(?:github\s+)?(?:org|organization|organisation)\s+repos(?:itories)?\s*$", lambda g: self._build_github_repos_cmd(is_windows, orgs_only=True)),
            # Specific org/user repos (`show repos in ASWorks-Studios`, `list repos for asworks`)
            (r"(?:show|list|view|display|get)\s+(?:all\s+)?(?:github\s+)?repos(?:itories)?\s+(?:in|of|for|under|from)\s+(?:(?:my|the)\s+)?(?:(?:github\s+)?(?:org|organization|organisation)\s+)?([A-Za-z0-9][A-Za-z0-9_.\-\s]{0,60}?)\s*$", lambda g: self._build_github_repos_cmd(is_windows, owner=g[0]) if g[0].lower() not in {"github", "all", "my", "mine"} else self._build_github_repos_cmd(is_windows)),
            # Casual `<owner> repos` (`show asworks repos`, `list abneeshsingh21 github repos`)
            (r"(?:show|list|view|display|get)\s+(?:(?:my|mine|the)\s+)?([A-Za-z0-9][A-Za-z0-9_.\-]{1,40})\s+(?:github\s+)?repos(?:itories)?\s*$", lambda g: self._build_github_repos_cmd(is_windows, owner=g[0]) if g[0].lower() not in {"my", "mine", "all", "github", "local", "git", "remote", "org", "organization", "organisation"} else self._build_github_repos_cmd(is_windows, orgs_only=g[0].lower() in {"org", "organization", "organisation"})),
            # All GitHub repos across personal + orgs (`show my all github repos`, `show all my repos`, `show github repos`)
            (r"(?:show|list|view|display|get)\s+(?:(?:all|my|mine|personal|and|github|repos?|repositories)\s+)*repos(?:itories)?\s*$", lambda g: self._build_github_repos_cmd(is_windows)),
            # GitHub README lookup across personal & orgs (`read readme of neuroshell`, `show readme for owner/repo`)
            (r"(?:show|read|view|display|open)\s+(?:the\s+)?readme\s+(?:of|for|in)\s+([A-Za-z0-9_.\-/]+)\s*$", lambda g: self._python_feature("operations.github_access", ["readme", g[0]])),
            # GitHub PRs
            (r"(?:show|list|view)\s+(?:mine|my)\s+(?:prs|pull\s+requests)\s*$", lambda g: "gh pr list" if self._has_gh() else None),
            # GitHub Issues
            (r"(?:show|list|view)\s+(?:mine|my)\s+issues\s*$", lambda g: "gh issue list" if self._has_gh() else None),
            # Install GitHub CLI
            (r"(?:install|setup|get)\s+(?:the\s+)?(?:github\s+cli|gh\s+cli|gh)\s*$", lambda g: self._get_gh_install_cmd()),
            # Universal Downloader (URL, File, PDF, Doc, Repo, App)
            (r"(?:download|fetch)\s+(?:the\s+)?(?:file\s+|pdf\s+|doc\s+|document\s+)?(?:from\s+)?(https?://\S+)(?:\s+(?:to|into)\s+(\S+))?\s*$", lambda g: self._python_feature("operations.downloader", [g[0]] + ([g[1]] if len(g) > 1 and g[1] else []))),
            (r"(?:download|fetch|get)\s+(?:the\s+)?(?:paper|research\s+paper|pdf|doc|document)\s+['\"]?(.+?)['\"]?\s*$", lambda g: self._python_feature("operations.downloader", ["paper", g[0]])),
            (r"(?:download|clone)\s+(?:the\s+)?(?:git\s+|github\s+)?repo(?:sitory)?\s+(?:from\s+)?([\w.-]+/[\w.-]+|https?://\S+)\s*$", lambda g: self._python_feature("operations.downloader", [g[0]])),
            (r"(?:download|clone)\s+(?:the\s+)?(?:repo|repository)\s+['\"]?(.+?)['\"]?\s*$", lambda g: self._python_feature("operations.downloader", ["repo", g[0]])),
            (r"(?:download|fetch)\s+(?:the\s+)?(?:app\s+|application\s+|tool\s+|program\s+)([A-Za-z0-9_\-\.\s]+?)\s*$", lambda g: self._python_feature("operations.downloader", [g[0].strip()])),
            (r"(?:download)\s+(?:the\s+)?(?:app\s+|application\s+|tool\s+|program\s+)?([A-Za-z0-9_\-\.]+)\s*$", lambda g: self._python_feature("operations.downloader", [g[0]])),
            # Universal Web Scraper (Clean Text, Tables, Links, Multi-Site, Web Search)
            # Universal Harvester (Scrape + Bulk Download / Tables / Search Discovery)
        ]

        for pattern, builder in patterns:
            match = re.match(pattern + r"$", user_input, re.IGNORECASE)
            if not match:
                continue

            groups = tuple((g or "").strip() for g in match.groups())
            if any(self._has_unsafe_local_chars(g) for g in groups if g):
                continue
            is_commit_msg = pattern.startswith("(?:commit")
            if not is_commit_msg and any(g.startswith("-") for g in groups if g):
                continue

            try:
                command = builder(groups)
            except Exception:
                continue

            if command:
                return command.strip()

        return None

    def _collect_grounded_tokens(self) -> set[str]:
        from intelligence.workspace_snapshot import read_local_identities
        cwd = getattr(self.context, "working_directory", None)
        ids = read_local_identities(cwd)
        tokens: set[str] = set()
        if ids.get("gh_user"):
            tokens.add(ids["gh_user"])
        for s in self._screen_entities:
            tokens.add(s)
            if "/" in s:
                tokens.add(s.split("/", 1)[0])
                tokens.add(s.split("/", 1)[1])
        for r in ids.get("git_remotes", []):
            tokens.add(r)
            if "/" in r:
                tokens.add(r.split("/", 1)[0])
        for b in ids.get("git_branches", []):
            tokens.add(b)
        for h in ids.get("ssh_hosts", []):
            tokens.add(h)
        return tokens

    def _resolve_github_repo(self, raw_target: str) -> tuple[str | None, list[dict[str, str]]]:
        from intelligence.workspace_snapshot import read_local_identities
        target = (raw_target or "").strip().strip("\"'")
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", target):
            return target, []
        if target:
            t_low = target.lower()
            for slug in self._screen_entities:
                if "/" in slug and slug.split("/", 1)[1].lower() == t_low:
                    return slug, []
            ids = read_local_identities(getattr(self.context, "working_directory", None))
            if ids.get("gh_user"):
                return f"{ids['gh_user']}/{target}", []
        suggestions = [
            {"label": slug, "command": f"gh repo view {slug}"}
            for slug in self._screen_entities[:6]
            if "/" in slug
        ]
        return None, suggestions

    def _rewrite_ungrounded_repo_command(self, cmd: str, ungrounded: list[str], user_input: str) -> str | None:
        target = ungrounded[0]
        if "/" in target:
            repo_name = target.split("/", 1)[1]
            resolved, _ = self._resolve_github_repo(repo_name)
            if resolved:
                if "clone" in cmd.lower():
                    return f"gh repo clone {resolved}" if self._has_gh() else f"git clone https://github.com/{resolved}.git"
                if "view" in cmd.lower() or "readme" in user_input.lower():
                    return f"gh repo view {resolved}"
        return None

    def _clarify_ungrounded(self, user_input: str, explanation: str) -> TranslationResult:
        suggestions = [
            {"label": slug, "command": f"gh repo view {slug}"}
            for slug in self._screen_entities[:6]
            if "/" in slug
        ]
        if "clone" in user_input.lower():
            suggestions = [
                {"label": f"clone {slug}", "command": f"gh repo clone {slug}" if self._has_gh() else f"git clone https://github.com/{slug}.git"}
                for slug in self._screen_entities[:6]
                if "/" in slug
            ]
        return TranslationResult(
            command="",
            confidence=0.0,
            explanation=explanation,
            needs_disambiguation=True,
            disambiguation=suggestions,
            source="clarification",
        )

    def _try_grounded_workflow_intent(self, user_input: str) -> TranslationResult | None:
        from pathlib import Path
        dialect = self._shell()
        cwd = getattr(self.context, "working_directory", None)

        def ok(cmd: str, expl: str, conf: float = 0.96) -> TranslationResult:
            return TranslationResult(
                command=cmd,
                confidence=conf,
                explanation=expl,
                is_destructive=destructive_command(cmd),
                source="local",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.PATTERN,
                    confidence=conf,
                    detail="grounded workflow resolver",
                    latency_ms=0.2,
                ),
            )

        # Math expression fast path: convert caret `^` to Python exponent `**` (so 2^10 == 1024, not XOR 8)
        math_m = re.fullmatch(r"(?:calculate|calc|math)\s+([\d\s+\-*/().%^]+)", user_input, re.I)
        if math_m:
            expr = math_m.group(1).strip().replace("^", "**")
            if re.fullmatch(r"[\d\s+\-*/().%]+", expr):
                return ok(f'python -c "print({expr})"', f"Calculate {math_m.group(1).strip()}")

        # PowerShell database restore using pipeline instead of reserved `<` redirection
        if dialect in {"powershell", "pwsh"}:
            pg_rest = re.fullmatch(r"restore\s+(?:database\s+)?([A-Za-z0-9_.-]+)\s+(?:from\s+)?([A-Za-z0-9_.:\\/\"'-]+)", user_input, re.I)
            if pg_rest:
                db, src = pg_rest.group(1), pg_rest.group(2).strip("\"'")
                return ok(f"Get-Content -Raw -LiteralPath {quote_argument(src, dialect)} | psql {db}", f"Restore database {db} from {src}")
            if re.fullmatch(r"(?:activate|enable)\s+(?:the\s+)?(?:python\s+)?(?:venv|virtual\s*env(?:ironment)?)", user_input, re.I):
                return ok(
                    "if (Test-Path .venv\\Scripts\\Activate.ps1) { . .venv\\Scripts\\Activate.ps1 } elseif (Test-Path venv\\Scripts\\Activate.ps1) { . venv\\Scripts\\Activate.ps1 } else { Write-Host 'No .venv/venv found' }",
                    "Activate local Python virtual environment",
                )

        # 1. Exact Top-N largest files (accept both "top 5 largest files" and "5 largest files")
        top_m = re.fullmatch(
            r"(?:show|find|list|get)\s+(?:the\s+)?(?:(?:top|largest|biggest)\s+(\d+)(?:\s+(?:largest|biggest))?|(\d+)\s+(?:largest|biggest))\s+files?",
            user_input,
            re.I,
        )
        if top_m:
            n = max(1, min(200, int(top_m.group(1) or top_m.group(2))))
            if dialect in {"powershell", "pwsh"}:
                cmd = (
                    f"Get-ChildItem -Recurse -File -ErrorAction SilentlyContinue | "
                    f"Sort-Object Length -Descending | Select-Object -First {n} Name, "
                    f"@{{N='Size(MB)';E={{[math]::Round($_.Length/1MB,2)}}}}, DirectoryName | Format-Table -AutoSize"
                )
            elif dialect == "cmd":
                cmd = f'powershell -NoProfile -Command "Get-ChildItem -Recurse -File | Sort-Object Length -Descending | Select-Object -First {n} Name, Length | Format-Table -AutoSize"'
            else:
                cmd = f"find . -type f -exec du -h {{}} + | sort -rh | head -n {n}"
            return ok(cmd, f"Show top {n} largest files")

        # 2. Switch git branch cleanly instead of `cd <branch>` when inside git repo or matching branch
        sw_m = re.fullmatch(r"(?:switch|checkout)\s+(?:to\s+)?(?:branch\s+)?([A-Za-z0-9_./-]+)", user_input, re.I)
        if sw_m and not re.search(r"\b(?:directory|folder|dir)\b", user_input, re.I):
            target = sw_m.group(1)
            if self._has_unsafe_local_chars(target):
                return self._clarify_ungrounded(user_input, "Invalid branch name.")
            is_local_subdir = bool(cwd and (Path(cwd) / target).is_dir())
            in_git = bool(cwd and any((p / ".git").exists() for p in (Path(cwd), *Path(cwd).parents)))
            if in_git or not is_local_subdir:
                cmd = self._build_cmd(["git", "checkout", target])
                return ok(cmd, f"Switch git branch to '{target}'")

        # 3. GitHub user / organization page in browser ("go to torvalds github", "open asworks github")
        gh_prof = re.fullmatch(
            r"(?:go\s+to|open|visit)\s+([A-Za-z0-9_-]+)(?:'s)?\s+github(?:\s+profile)?",
            user_input,
            re.I,
        )
        if gh_prof and gh_prof.group(1).lower() not in {
            "my", "mine", "all", "our", "org", "orgs", "organization", "organizations", "company",
        }:
            raw_owner = gh_prof.group(1)
            owner = raw_owner
            try:
                from operations.github_access import GitHubIdentityResolver
                gh_id = GitHubIdentityResolver.resolve_nonblocking(getattr(self.context, "working_directory", None))
                resolved_owner = GitHubIdentityResolver.resolve_owner(raw_owner, identity=gh_id)
                if resolved_owner:
                    owner = resolved_owner
            except Exception:
                pass
            url = f"https://github.com/{owner}"
            q = quote_argument(url, dialect)
            if dialect in {"powershell", "pwsh"}:
                cmd = f"Start-Process {q}"
            elif dialect == "cmd":
                cmd = f'start "" {q}'
            elif platform.system() == "Windows":
                cmd = f"explorer.exe {q}"
            elif platform.system() == "Darwin":
                cmd = f"open {q}"
            else:
                cmd = f"xdg-open {q}"
            return ok(cmd, f"Open GitHub page https://github.com/{owner}")

        gh_repo_web = re.fullmatch(
            r"(?:go\s+to|open|visit)\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s+(?:on\s+)?github",
            user_input,
            re.I,
        )
        if gh_repo_web:
            slug = gh_repo_web.group(1)
            return ok(f"gh repo view {slug} --web", f"Open {slug} on GitHub")

        # 4. GitHub README / local README viewer
        rm_m = re.fullmatch(
            r"(?:open|show|view|read|display)\s+(?:me\s+)?(?:the\s+)?(?:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|[A-Za-z0-9_.-]+)\s+)?readme"
            r"(?:\s+(?:of|for)\s+(?:repo(?:sitory)?\s+)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+|[A-Za-z0-9_.-]+))?"
            r"(?:\s+in\s+(?:the\s+)?(?P<browser>browser|web))?\??",
            user_input,
            re.I,
        )
        if rm_m:
            target = (rm_m.group(1) or rm_m.group(2) or "").strip()
            in_browser = bool(rm_m.group("browser"))
            if not target:
                if cwd and (Path(cwd) / "README.md").is_file() and not in_browser:
                    return ok(self._python_feature("ui.markdown_renderer", ["README.md"]), "Render workspace README.md")
                return self._clarify_ungrounded(user_input, "Specify a repository (e.g. 'open EPL readme' or 'gh repo view owner/repo').")
            t_low = target.lower()
            screen_slug = next(
                (s for s in self._screen_entities if "/" in s and s.split("/", 1)[1].lower() == t_low),
                None,
            )
            if "/" in target or screen_slug:
                resolved_slug = target if "/" in target else screen_slug
                flags = " --web" if in_browser else ""
                return ok(f"gh repo view {resolved_slug}{flags}", f"View README for {resolved_slug}")
            args = ["readme", target] + (["--web"] if in_browser else [])
            return ok(
                self._python_feature("operations.github_access", args),
                f"Fetch README for '{target}' across GitHub personal account and organizations",
            )

        # 5. Grounded bare repo clone ("clone zero-desktop")
        bare_clone = re.fullmatch(r"(?:clone|git\s+clone)\s+([A-Za-z0-9_.-]+)", user_input, re.I)
        if bare_clone:
            target = bare_clone.group(1)
            resolved, suggestions = self._resolve_github_repo(target)
            if resolved:
                cmd = f"gh repo clone {resolved}" if self._has_gh() else f"git clone https://github.com/{resolved}.git"
                return ok(cmd, f"Clone grounded repository {resolved}")
            return TranslationResult(
                command="",
                confidence=0.0,
                explanation=f"Repository '{target}' needs owner/repo format (e.g. owner/{target}).",
                needs_disambiguation=True,
                disambiguation=[
                    {"label": f"clone {s['label']}", "command": f"gh repo clone {s['label']}"}
                    for s in suggestions
                ],
                source="clarification",
            )

        return None

    @staticmethod
    def _has_gh() -> bool:
        try:
            from operations.github_access import get_cached_github_identity
            return get_cached_github_identity().cli_installed
        except Exception:
            return bool(shutil.which("gh"))

    def _python_feature(self, module: str, arguments: list[str]) -> str:
        from core.python_runtime import module_command
        return module_command(module, arguments, self._shell())

    @staticmethod
    def _validate_http_url(url: str) -> str:
        """Ensure an interpolated external URL is strictly HTTP(S) without shell metacharacters."""
        from urllib.parse import urlsplit
        candidate = (url or "").strip()
        if not candidate or any(c in candidate for c in "\"'`;&|$<>!\r\n\t "):
            return "https://github.com"
        parsed = urlsplit(candidate)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            return "https://github.com"
        return candidate

    def _build_github_profile_cmd(self, is_windows: bool) -> str:
        try:
            from operations.github_access import get_cached_github_identity
            gh_id = get_cached_github_identity()
            url = self._validate_http_url(gh_id.profile_url or "https://github.com")
        except Exception:
            url = "https://github.com"

        dialect = self._shell()
        quoted_url = quote_argument(url, dialect)
        if dialect in {"powershell", "pwsh"}:
            return f"Start-Process {quoted_url}"
        if is_windows or dialect == "cmd":
            return f'start "" {quoted_url}'
        if platform.system() == "Darwin":
            return f"open {quoted_url}"
        return f"xdg-open {quoted_url}"

    def _build_github_repos_cmd(self, is_windows: bool, owner: str | None = None, *, orgs_only: bool = False) -> str:
        from operations.github_access import GitHubIdentityResolver, get_cached_github_identity

        dialect = self._shell()
        try:
            gh_id = get_cached_github_identity()
        except Exception:
            gh_id = None

        if owner:
            resolved = GitHubIdentityResolver.resolve_owner(owner, gh_id) if gh_id else owner.strip()
            if gh_id is None or gh_id.cli_installed:
                return self._build_cmd(["gh", "repo", "list", resolved, "--limit", "30"])
            is_org = bool(gh_id and any(o.lower() == resolved.lower() for o in gh_id.organizations))
            url = (
                f"https://github.com/orgs/{resolved}/repositories"
                if is_org
                else f"https://github.com/{resolved}?tab=repositories"
            )
            quoted_url = quote_argument(url, dialect)
            if dialect in {"powershell", "pwsh"}:
                return f"Start-Process {quoted_url}"
            if is_windows or dialect == "cmd":
                return f'start "" {quoted_url}'
            if platform.system() == "Darwin":
                return f"open {quoted_url}"
            return f"xdg-open {quoted_url}"

        if orgs_only:
            if gh_id is None or gh_id.cli_installed:
                return self._python_feature("operations.github_access", ["repos", "--orgs"])
            if gh_id.organizations:
                url = f"https://github.com/orgs/{gh_id.organizations[0]}/repositories"
                quoted_url = quote_argument(url, dialect)
                return f"Start-Process {quoted_url}" if dialect in {"powershell", "pwsh"} else self._build_github_profile_cmd(is_windows)

        if gh_id is not None:
            if gh_id.cli_installed:
                if getattr(gh_id, "organizations", None):
                    return self._python_feature("operations.github_access", ["repos"])
                return "gh repo list --limit 15"
            if gh_id.profile_url:
                base_url = self._validate_http_url(gh_id.profile_url)
                url = f"{base_url}?tab=repositories"
                quoted_url = quote_argument(url, dialect)
                if dialect in {"powershell", "pwsh"}:
                    return f"Start-Process {quoted_url}"
                if is_windows or dialect == "cmd":
                    return f'start "" {quoted_url}'
                if platform.system() == "Darwin":
                    return f"open {quoted_url}"
                return f"xdg-open {quoted_url}"
        return "gh repo list --limit 15"

    @staticmethod
    def _get_gh_install_cmd() -> str:
        try:
            from operations.github_access import get_github_install_command
            return get_github_install_command()
        except Exception:
            return "winget install --id GitHub.cli --accept-source-agreements --accept-package-agreements"

    def _build_windows_folder_copy_command(self, source_name: str, source_base: str, dest_base: str) -> str | None:
        """Build a safe Windows folder copy command for resolved source/destination roots."""
        return self._build_windows_folder_transfer_command(source_name, source_base, dest_base, move=False)

    def _build_windows_folder_move_command(self, source_name: str, source_base: str, dest_base: str) -> str | None:
        """Build a safe Windows folder move command for resolved source/destination roots."""
        return self._build_windows_folder_transfer_command(source_name, source_base, dest_base, move=True)

    def _build_windows_folder_transfer_command(self, source_name: str, source_base: str, dest_base: str, move: bool = False) -> str | None:
        """Resolve well-known folder roots and generate a quoted PowerShell copy/move command."""
        engine = self._get_smart_open_engine()
        if engine is None:
            return None

        source_root = engine._resolve_folder(source_base)
        dest_root = engine._resolve_folder(dest_base)
        if not source_root or not dest_root:
            return None

        cleaned_name = re.sub(r'\s+(?:folder|directory|dir)$', '', source_name.strip(), flags=re.IGNORECASE)
        source_path = engine._search_dir_for(source_root, cleaned_name.lower())
        if not source_path:
            candidate = os.path.join(source_root, cleaned_name)
            if os.path.isdir(candidate):
                source_path = candidate
            else:
                source_path = engine._fuzzy_find_folder(cleaned_name.lower(), search_root=source_root)

        if not source_path:
            return None

        verb = "Move-Item" if move else "Copy-Item"
        source_literal = self._powershell_literal(source_path)
        dest_literal = self._powershell_literal(os.path.abspath(dest_root))
        extra_args = "-Force" if move else "-Recurse -Force"
        return self._build_cmd([
            "powershell",
            "-NoProfile",
            "-Command",
            f"{verb} -LiteralPath {source_literal} -Destination {dest_literal} {extra_args}",
        ])

    @staticmethod
    def _powershell_literal(value: str) -> str:
        """Quote a PowerShell literal string using single-quote escaping."""
        return "'" + value.replace("'", "''") + "'"

    def _build_cmd(self, parts: list[str]) -> str:
        """Build a shell command from parts with safe argument escaping."""
        if not parts:
            return ""

        executable = parts[0]
        remaining: list[str] = list(parts[1:])  # type: ignore[index]
        args: list[str] = [self._escape_local_arg(p) for p in remaining if p is not None and p != ""]
        return " ".join([executable, *args]).strip()

    def _escape_local_arg(self, value: str) -> str:
        """Escape local command argument using the active shell dialect."""
        if re.match(r"^[A-Za-z0-9._/\\:-]+$", value):
            return value

        dialect = self._shell()
        try:
            return quote_argument(value, dialect)
        except ValueError:
            if dialect in {"powershell", "pwsh"}:
                return self._powershell_literal(value)
            if os.name == "nt" and dialect == "cmd":
                return subprocess.list2cmdline([value])
            return shlex.quote(value)

    def _has_unsafe_local_chars(self, value: str) -> bool:
        """Return True when an input segment contains shell control characters."""
        return bool(self._UNSAFE_LOCAL_ARG.search(value))

    # ═══════════════════════════════════════════════════════
    # Multi-step Translation
    # ═══════════════════════════════════════════════════════

    def _is_multi_step(self, user_input: str) -> bool:
        """Detect if input requires multiple commands."""
        return bool(re.search(r"\b(?:and\s+then|after\s+that|followed\s+by)\b|[,;]\s*(?:next|finally)\b", user_input, re.I))

    def _local_only(self) -> bool:
        return True

    def _translate_multi_step(self, user_input: str, entities: dict[str, Any] | None = None) -> TranslationResult:
        """Translate a multi-step request into 2-4 verified sequential commands when SLM is active."""
        abstention = TranslationResult(
            "",
            0,
            "Multi-step generation is not supported by the local embedding model. "
            "Run each explicit command separately. No steps were selected.",
            needs_disambiguation=True,
            source="clarification",
        )
        if self._local_only():
            if not self._slm_allowed_for_request(user_input):
                return abstention
            try:
                from intelligence.local_slm import get_local_slm
                from intelligence.workspace_snapshot import build_workspace_context

                slm = get_local_slm()
                if not slm.is_available():
                    return abstention
                ws_ctx = build_workspace_context(
                    getattr(self.context, "working_directory", None),
                    last_command=getattr(self, "_last_command", ""),
                    last_exit_code=getattr(self, "_last_exit_code", 0),
                )
                plan = slm.plan_steps(
                    user_input,
                    shell=self._shell(),
                    os_name=platform.system(),
                    workspace_context=ws_ctx,
                    max_steps=4,
                )
            except Exception:
                return abstention

            if plan is None or plan.needs_clarification or not (2 <= len(plan.steps) <= 4):
                return abstention

            steps: list[TranslationStep] = []
            for idx, st in enumerate(plan.steps, start=1):
                sanitized = self._sanitizer.sanitize(st.command, source="local_slm_multi")
                if not sanitized.is_safe:
                    return TranslationResult(
                        "", 0, "Plan rejected: " + "; ".join(sanitized.warnings),
                        needs_disambiguation=True, source="rejected",
                    )
                steps.append(TranslationStep(
                    command=sanitized.command,
                    explanation=st.explanation,
                    is_destructive=destructive_command(sanitized.command),
                    order=idx,
                    condition="on_success",
                ))
            try:
                combined = chain_commands([s.command for s in steps], self._shell())
            except ValueError:
                return abstention
            checked = self._sanitizer.sanitize(combined, source="local_slm_multi")
            if not checked.is_safe:
                return TranslationResult(
                    "", 0, "Plan rejected: " + "; ".join(checked.warnings),
                    needs_disambiguation=True, source="rejected",
                )
            return TranslationResult(
                command=combined,
                confidence=0.84,
                explanation=plan.explanation or f"Multi-step plan ({len(steps)} steps)",
                is_multi_step=True,
                is_destructive=any(s.is_destructive for s in steps),
                steps=steps,
                source="local_slm_multi",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.LOCAL,
                    confidence=0.84,
                    detail="local_slm:planner",
                    latency_ms=plan.latency_ms,
                ),
            )
        from core.context import ContextManager
        ctx_summary = (self.context.get_translation_summary() if isinstance(self.context, ContextManager)
                       else self.context.get_context_summary())

        prompt = f"""Translate this multi-step request into individual shell commands.
Context: {ctx_summary}
Request: {user_input}

Return JSON:
{{
    "steps": [
        {{"command": "cmd1", "explanation": "what it does", "order": 1}},
        {{"command": "cmd2", "explanation": "what it does", "order": 2}}
    ],
    "confidence": 0.8
}}"""

        def reject(reason):
            return TranslationResult("", 0, reason, needs_disambiguation=True, source="clarification")

        if self.llm is None:
            return reject("This multi-step request needs a configured command planner.")
        try:
            result = self.llm.generate_json(prompt, "You are a shell command translator. Return JSON only.")
        except Exception:
            return reject("The command planner is unavailable. No steps were selected.")

        if isinstance(result, list):
            result = next((item for item in result if isinstance(item, dict)), {})
        if not isinstance(result, dict):
            return reject("The command planner did not return a valid plan.")

        steps_data = result.get("steps", [])
        if not isinstance(steps_data, list) or not 1 <= len(steps_data) <= 20:
            return reject("A plan must contain between 1 and 20 valid steps.")
        steps = []
        previous_order = -1
        for i, data in enumerate(steps_data):
            if not isinstance(data, dict) or not isinstance(data.get("command"), str):
                return reject("Every plan step must contain a command string.")
            order = data.get("order", i)
            if type(order) is not int or order <= previous_order:
                return reject("Plan steps must be in increasing execution order.")
            previous_order = order
            if data.get("condition", "on_success") != "on_success" or data.get("depends_on"):
                return reject("Conditional or branching plans require explicit step-by-step review.")
            sanitized = self._sanitizer.sanitize(data["command"], source="llm_multi")
            if not sanitized.is_safe:
                return reject("Plan rejected: " + "; ".join(sanitized.warnings))
            steps.append(TranslationStep(
                command=sanitized.command,
                explanation=str(data.get("explanation", "")), order=order, condition="on_success",
                is_destructive=bool(data.get("is_destructive")) or destructive_command(sanitized.command),
            ))

        combined = chain_commands([s.command for s in steps], self._shell())
        checked = self._sanitizer.sanitize(combined, source="llm_multi")
        if not checked.is_safe:
            return reject("Plan rejected: " + "; ".join(checked.warnings))
        try:
            confidence = float(result.get("confidence", self.CONFIDENCE_MULTI))
        except (ValueError, TypeError):
            return reject("The plan returned an invalid confidence score.")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            return reject("The plan returned an invalid confidence score.")

        input_preview: str = str(user_input)[:50]  # type: ignore[index]
        return TranslationResult(
            command=combined,
            confidence=confidence,
            explanation=f"Multi-step: {len(steps)} commands",
            is_multi_step=True,
            is_destructive=any(s.is_destructive for s in steps),
            steps=steps,
            source="llm_multi",
            provenance=ProvenanceTag(
                source=ProvenanceSource.LLM,
                confidence=confidence,
                detail=f"multi-step from: '{input_preview}'",
            ),
        )

    # ═══════════════════════════════════════════════════════
    # LLM Translation
    # ═══════════════════════════════════════════════════════

    def _llm_translate(self, user_input: str, entities: dict[str, Any] | None = None) -> TranslationResult:
        """Use LLM for command translation."""
        from core.context import ContextManager
        ctx_summary = (self.context.get_translation_summary() if isinstance(self.context, ContextManager)
                       else self.context.get_context_summary())
        recent = self.history.get_recent(5)
        history_str = "\n".join(f"  {r.command}" for r in recent)

        entity_hint = ""
        if isinstance(entities, dict) and entities:
            parts = []
            for etype, values in entities.items():
                if values:
                    entry: str = f"{etype}: {', '.join(str(v) for v in values)}"
                    parts.append(entry)  # type: ignore[arg-type]
            if parts:
                entity_hint = f"\n\nExtracted entities: {'; '.join(parts)}"

        from llm.prompts import translate_prompt  # type: ignore
        system, user = translate_prompt(user_input + entity_hint, ctx_summary, history_str)

        start = time.time()
        result = self.llm.generate_json(user, system)
        latency = (time.time() - start) * 1000

        if not result:
            return TranslationResult(
                command="",
                confidence=0.0,
                explanation="The configured provider returned no usable command. Check /status or try a more specific request.",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.FALLBACK,
                    confidence=0.0,
                    latency_ms=latency,
                ),
            )

        if isinstance(result, list):
            result = next((item for item in result if isinstance(item, dict)), {})
        if not isinstance(result, dict):
            result = {}

        command = result.get("command", "")
        try:
            confidence = float(result.get("confidence", 0.5))
        except (ValueError, TypeError):
            confidence = float("nan")
        if not isinstance(command, str) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            return TranslationResult("", 0, "The model returned an invalid command or confidence score.",
                                     needs_disambiguation=True, source="sanitizer_blocked")
        explanation = result.get("explanation", "")
        is_destructive = bool(result.get("is_destructive", False)) or destructive_command(command)
        alternatives = result.get("alternatives", [])
        if not isinstance(alternatives, list):
            alternatives = []

        # ── Post-LLM Sanitization Gate ──
        sanitized = self._sanitizer.sanitize(command, source="llm")
        if not sanitized.is_safe:
            return TranslationResult(
                command="",
                confidence=0.0,
                explanation=f"LLM command blocked by sanitizer: {'; '.join(sanitized.warnings)}",
                is_destructive=True,
                source="sanitizer_blocked",
                needs_disambiguation=True,
                provenance=ProvenanceTag(
                    source=ProvenanceSource.FALLBACK,
                    confidence=0.0,
                    detail="blocked by LLM sanitizer",
                    latency_ms=latency,
                ),
            )
        if sanitized.was_modified:
            command = sanitized.command

        return TranslationResult(
            command=sanitized.command,
            confidence=confidence,
            explanation=explanation,
            is_destructive=is_destructive,
            alternatives=alternatives,
            source="llm",
            provenance=ProvenanceTag(
                source=ProvenanceSource.LLM,
                confidence=confidence,
                latency_ms=latency,
            ),
        )

    # ═══════════════════════════════════════════════════════
    # Swarm Translation
    # ═══════════════════════════════════════════════════════

    def _swarm_translate(self, user_input: str) -> TranslationResult:
        """Route complex intentions through the Swarm Orchestrator."""
        start = time.time()

        if self.swarm is None:
            try:
                try:
                    from intelligence.swarm import SwarmOrchestrator
                except ImportError:
                    from neuroshell.intelligence.swarm import SwarmOrchestrator
                self.swarm = SwarmOrchestrator(self.llm, self.context)
            except Exception:
                pass

        if self.swarm is None:
            return self._llm_translate(user_input, None)

        # Fire Swarm Pipeline
        swarm_res = self.swarm.route_task(user_input)
        latency = (time.time() - start) * 1000

        # Sanitize result
        sanitized = self._sanitizer.sanitize(swarm_res.final_command, source="swarm")
        if not sanitized.is_safe or not swarm_res.is_safe:
            return TranslationResult(
                command="",
                confidence=0.0,
                explanation=swarm_res.explanation + f" [Sanitizer block: {'; '.join(sanitized.warnings)}]",
                is_destructive=True,
                source="swarm_blocked",
                provenance=ProvenanceTag(
                    source=ProvenanceSource.FALLBACK,
                    confidence=0.0,
                    latency_ms=latency,
                )
            )

        return TranslationResult(
            command=sanitized.command,
            confidence=0.95, # High confidence because Verified
            explanation=f"Swarm Executed [{', '.join(swarm_res.agents_used)}]:\n" + swarm_res.explanation,
            is_destructive=True, # Complex operations are treated as destructive by default
            source="swarm",
            provenance=ProvenanceTag(
                source=ProvenanceSource.LLM,
                confidence=0.95,
                latency_ms=latency,
                detail="multi-agent verification",
            )
        )

    # ═══════════════════════════════════════════════════════
    # Disambiguation
    # ═══════════════════════════════════════════════════════

    def _generate_disambiguations(self, user_input: str, result: TranslationResult) -> list[dict]:
        """Generate disambiguation options for ambiguous requests."""
        options = [{"command": result.command, "description": result.explanation}]

        if result.alternatives:
            alts: list[str] = list(result.alternatives)[:3]  # type: ignore[index]
            for alt in alts:
                options.append({"command": alt, "description": f"Alternative: {alt}"})

        return options

    # ═══════════════════════════════════════════════════════
    # History Cache
    # ═══════════════════════════════════════════════════════

    def _check_history_cache(self, user_input: str) -> TranslationResult | None:
        """Check if we've translated this exact input before."""
        try:
            import os
            directory = getattr(self.context, "working_directory", None) or os.getcwd()
            shell = getattr(getattr(self.context, "config", None), "default_shell", "")
            records = self.history.search_commands(user_input, limit=5)
            # Only fall back to recent scan when FTS5 punctuation/operators could miss an exact match
            if not any(r.original_nl == user_input for r in records) and re.search(r"[^A-Za-z0-9\s]", user_input):
                records = self.history.get_recent(limit=30)
            for record in records:
                if (record.original_nl == user_input and record.cwd == directory and record.shell == shell):
                    if record.exit_code == 0:
                        return TranslationResult(
                            command=record.command,
                            confidence=self.CONFIDENCE_CACHED,
                            explanation="Previously translated successfully",
                            is_destructive=destructive_command(record.command),
                            source="cached",
                            provenance=ProvenanceTag(
                                source=ProvenanceSource.CACHED,
                                confidence=self.CONFIDENCE_CACHED,
                                detail="exact NL match from history",
                                latency_ms=0.1,
                            ),
                        )
        except Exception:
            pass
        return None
