import type { MonitorTabId } from "../types";

export type InputRoute = "builtin" | "monitor" | "nl" | "shell";

export function detectLiveMonitorIntent(input: string): MonitorTabId | null {
  const s = input.trim().toLowerCase();
  if (!s) return null;

  if (
    /^(?:show|view|open|watch|monitor|live|display|check)\s+(?:live\s+|real[- ]?time\s+)?(?:ram|memory)(?:\s+(?:usage|monitor))?$/i.test(s) ||
    s === "ram usage" ||
    s === "live ram" ||
    s === "memory usage"
  ) {
    return "ram";
  }

  if (
    /^(?:show|view|open|watch|monitor|live|display|check)\s+(?:live\s+|real[- ]?time\s+)?(?:cpu|processor)(?:\s+(?:usage|monitor))?$/i.test(s) ||
    s === "cpu usage" ||
    s === "live cpu" ||
    s === "monitor system" ||
    s === "system monitor" ||
    s === "live system"
  ) {
    return "cpu";
  }

  if (
    /^(?:show|view|open|watch|monitor|live|display)\s+(?:live\s+|real[- ]?time\s+)?(?:processes|top\s+processes|tasks|ram\s+processes)(?:\s+monitor)?$/i.test(s) ||
    s === "live processes"
  ) {
    return "processes";
  }

  if (
    /^(?:show|view|open|watch|monitor|live|display|check)\s+(?:live\s+|real[- ]?time\s+)?(?:open\s+)?(?:ports|network|net|traffic|disk)(?:\s+(?:usage|traffic|listeners|monitor))?$/i.test(s) ||
    s === "live ports" ||
    s === "open ports" ||
    s === "live network"
  ) {
    return "ports";
  }

  return null;
}

const POSIX_ABS_PREFIX_RE =
  /^\/(?:bin|usr|etc|var|tmp|opt|home|mnt|dev|proc|sys|root|lib|sbin)\b/i;

const WEB_DEST_RE =
  /\b(?:github|google|youtube|stackoverflow|reddit|chatgpt|claude|vercel|netlify|npm|pypi|http:\/\/|https:\/\/)\b|\.(?:com|org|dev|io|net|ai)\b/i;

export function isBuiltinCommand(rawInput: string): boolean {
  const s = rawInput.trim();
  if (!s) return false;

  // 1. Slash commands (/help, /status, /clear, /theme dark, etc.)
  if (s.startsWith("/")) {
    if (POSIX_ABS_PREFIX_RE.test(s) || /^\/[^/\s]+\//.test(s)) {
      return false;
    }
    return /^\/(?:[a-zA-Z][a-zA-Z0-9_-]*|\?)(?:\s+.*)?$/.test(s);
  }

  // Never hijack shell pipelines/redirections/subshells/vars
  if (/[=|><;&`\\]/.test(s) && !/^download\s+https?:\/\//i.test(s) && !/^dl\s+https?:\/\//i.test(s)) {
    // Allow backslashes on local Windows file paths passed to `run`/`read`/`delete`/`inspect`
    if (!/^(?:run|read|delete|inspect)\s+[^|><;&`]+$/i.test(s)) {
      return false;
    }
  }

  const lower = s.toLowerCase();

  // 2. Exact built-in commands
  if (
    lower === ".." ||
    lower === "..." ||
    lower === "...." ||
    lower === "back" ||
    lower === "go back" ||
    lower === "go back one" ||
    lower === "go back a directory" ||
    lower === "go up" ||
    lower === "go up one" ||
    lower === "go up a directory" ||
    lower === "bookmarks" ||
    lower === "ports" ||
    lower === "specs" ||
    lower === "z" ||
    lower === "goto" ||
    lower === "bm" ||
    lower === "mark" ||
    lower === "bookmark" ||
    lower === "readme"
  ) {
    return true;
  }

  // 3. Web destinations on `go to <site>` / `go to <user> github` belong to NL/browser open, not folder jump
  if (/^(?:go|jump)\s+to\s+/i.test(s) && WEB_DEST_RE.test(s)) {
    return false;
  }

  // 4. Built-in argument commands (jumpers + native NeuroShell tools)
  if (/^(?:z|goto|go\s+to|jump\s+to|mark|bookmark|bm|f|find\s+dir|mk)\s+\S+/i.test(s)) {
    if (/^mk\s+-/i.test(s)) return false;
    if (/[=|><;&`]/.test(s)) return false;
    return true;
  }

  // 5. Native Polyglot Runner, Downloader, README/Markdown, Deleter, Uninstaller, Pager
  if (/^(?:run|download|dl|read|readme|delete|uninstall|inspect)\s+\S+/i.test(s)) {
    // Let plain NL phrases like `download file from https://...` or `delete the folder foo` fall through or match NL cleanly
    if (/^(?:download|dl)\s+(?:the\s+)?(?:file|pdf|doc|document|paper|repo|repository)\s+(?:from|called|named)\b/i.test(s)) return false;
    if (/^(?:delete|remove)\s+(?:the\s+)?(?:folder|directory|file)\s+/i.test(s)) return false;
    if (/^(?:read)\s+(?:the\s+)?contents?\s+/i.test(s)) return false;
    if (/^(?:uninstall)\s+(?:package|the)\s+/i.test(s)) return false;
    if (/^(?:run)\s+(?:the\s+|all\s+)?(?:tests?(?!\.[A-Za-z0-9]+)|pytest|server|dev|npm)\b/i.test(s)) return false;
    if (/[|><;&`]/.test(s)) return false;
    return true;
  }

  return false;
}

const KNOWN_CLI_PREFIXES = new Set([
  "cd", "dir", "ls", "cls", "clear", "pwd", "echo", "cat", "type", "more", "less",
  "rm", "del", "erase", "cp", "copy", "xcopy", "robocopy", "mv", "move", "ren", "rename",
  "mkdir", "md", "rmdir", "rd", "touch", "head", "tail", "wc", "sort", "uniq", "grep",
  "findstr", "find", "where", "which", "whoami", "hostname", "date", "time", "ver",
  "set", "export", "unset", "env", "alias", "unalias", "source", "history", "exit", "quit",
  "git", "gh", "python", "python3", "py", "pip", "pip3", "pytest", "ruff", "mypy", "uv",
  "node", "npm", "npx", "yarn", "pnpm", "bun", "deno", "rustc", "cargo", "rustup",
  "go", "gcc", "g++", "clang", "clang++", "cmake", "ninja", "make", "msbuild",
  "java", "javac", "mvn", "gradle", "dotnet", "docker", "docker-compose", "kubectl",
  "helm", "terraform", "ansible", "ssh", "scp", "sftp", "curl", "wget", "ping",
  "tracert", "traceroute", "ipconfig", "ifconfig", "netstat", "ss", "lsof", "arp",
  "tasklist", "taskkill", "ps", "kill", "pkill", "htop", "top", "df", "du", "free",
  "winget", "choco", "scoop", "apt", "apt-get", "dnf", "yum", "pacman", "brew",
  "systemctl", "service", "journalctl", "wsl", "pwsh", "powershell", "cmd", "bash",
  "zsh", "sh", "vim", "vi", "nvim", "nano", "code", "notepad", "explorer", "start",
  "chcp", "prompt", "help", "man", "attrib", "icacls", "reg", "sc", "netsh", "net",
  "test", "expr", "printf", "read", "chmod", "chown", "ln", "tar", "zip", "unzip",
]);

const PS_CMDLET_PREFIX_RE =
  /^(?:get|set|new|remove|add|clear|copy|move|rename|start|stop|restart|test|invoke|select|where|foreach|sort|group|measure|format|out|enable|disable|install|uninstall|update|compare|resolve|export|import|convertto|convertfrom|write|read|enter|exit|push|pop|split|join)-/i;

const SINGLE_WORD_NL_RE = /^(?:push|pull|stash|sync)$/i;

const NATURAL_QUESTION_OR_INTENT_RE =
  /^(?:show|list|find|search|check|get|create|make|delete|remove|open|compress|extract|zip|unzip|install|uninstall|kill|stop|restart|count|measure|what(?:'s| is)|how\s+(?:do|to|many|much)|which|where\s+(?:is|are)|display|print|monitor|watch|tell\s+me|give\s+me|navigate|switch|clone|push|pull|commit|stage|stash|undo|revert|sync|merge|compile|build\s+and\s+run|download|visit|run)\s+/i;

const GO_CLI_SUBCOMMANDS = new Set([
  "bug", "build", "clean", "doc", "env", "fix", "fmt", "generate", "get",
  "help", "install", "list", "mod", "run", "telemetry", "test", "tool", "version", "vet", "work",
]);

const URL_OR_REPO_NL_PREFIX_RE =
  /^(?:clone|download|fetch|open|show|view|read|go\s+to|visit)\s+/i;

/**
 * Returns true ONLY when the user clearly typed a plain-English request, never for
 * native PowerShell / CMD / Bash / Zsh commands or explicit flags/paths.
 */
export function isPlainEnglishRequest(rawInput: string): boolean {
  const input = rawInput.trim();
  if (!input) return false;

  // Shell control syntax, POSIX absolute/dot paths, flags, variables, assignments -> always raw shell
  if (
    /^[$({\[./\\~"'@!#]/.test(input) ||
    /[=|><;&`\\]/.test(input) ||
    /\s--?[a-zA-Z0-9]/.test(input)
  ) {
    return false;
  }

  // Allow '/' inside HTTP(S) URLs and `owner/repo` ONLY when led by explicit NL verbs
  if (input.includes("/") && !URL_OR_REPO_NL_PREFIX_RE.test(input)) {
    return false;
  }

  if (SINGLE_WORD_NL_RE.test(input)) {
    return true;
  }

  const words = input.split(/\s+/);
  if (words.length < 2) {
    return false;
  }

  const firstRaw = words[0];
  const first = firstRaw.toLowerCase().replace(/\.exe$/i, "");
  const secondLower = (words[1] || "").toLowerCase();

  if (PS_CMDLET_PREFIX_RE.test(firstRaw)) {
    return false;
  }

  // Disambiguate CLI verbs that can also start English requests:
  if (first === "go") {
    if (GO_CLI_SUBCOMMANDS.has(secondLower)) return false;
    return /^(?:go\s+(?:to|back|up|into|inside)|go\s+.*\?)/i.test(input);
  }

  if (first === "kill") {
    const restArePids = words.slice(1).every((w) => /^\d+$/.test(w) || /^%\d+$/.test(w));
    if (restArePids) return false;
    return /^(?:kill|stop)\s+(?:the\s+|all\s+|any\s+|process(?:es)?\s+|server\s+|port\s+)/i.test(input);
  }

  if (first === "make") {
    if (words.length <= 2 && !["a", "an", "the", "directory", "folder", "file"].includes(secondLower)) {
      return false;
    }
    return /^make\s+(?:a|an|the|new)\s+/i.test(input);
  }

  if (first === "find") {
    if (/[*?]/.test(input)) return false;
    return NATURAL_QUESTION_OR_INTENT_RE.test(input);
  }

  if (first === "merge") {
    // Allow `merge dev`? Wait: git users usually type `git merge dev`; bare `merge branch foo` or `merge dev` can route cleanly if no flags/operators
    return /^(?:merge)\s+(?:branch\s+)?[A-Za-z0-9_./-]+$/i.test(input);
  }

  if (KNOWN_CLI_PREFIXES.has(first)) {
    return false;
  }

  if (input.endsWith("?") || NATURAL_QUESTION_OR_INTENT_RE.test(input)) {
    return true;
  }

  return false;
}

export function classifyInput(rawInput: string): InputRoute {
  const s = rawInput.trim();
  if (!s) return "shell";
  if (detectLiveMonitorIntent(s)) return "monitor";
  if (isBuiltinCommand(s)) return "builtin";
  if (isPlainEnglishRequest(s)) return "nl";
  return "shell";
}
