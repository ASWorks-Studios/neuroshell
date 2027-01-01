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

  // Never hijack shell pipelines/redirections/subshells/vars unless matched explicitly
  if (/[=|><;&`\\]/.test(s)) {
    const isUrlDl = /^(?:download|dl)\s+https?:\/\/\S+(?:\s+\S+)?$/i.test(s) && !/[|><;`]/.test(s);
    const isWinNav = /^(?:z|goto|go\s+to|jump\s+to|mark|bookmark|bm|f|find\s+dir|mk)\s+[^|><;&`]+$/i.test(s);
    const isWinFileBuiltIn = /^(?:run|read|delete|inspect)\s+[^|><;&`]+$/i.test(s);
    if (!isUrlDl && !isWinNav && !isWinFileBuiltIn) {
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
    lower === "readme" ||
    lower === "download" ||
    lower === "dl" ||
    lower === "read" ||
    lower === "delete" ||
    lower === "uninstall" ||
    lower === "inspect" ||
    lower === "github"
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

  // 5. Native Polyglot Runner, Downloader, README/Markdown, Deleter, Uninstaller, Pager, GitHub navigator
  if (/^(?:github\s+(?:repos?|orgs?|org-repos|readme|status)(?:\s|$)|(?:run|download|dl|read|readme|delete|uninstall|inspect)\s+\S+)/i.test(s)) {
    const isUrlDl = /^(?:download|dl)\s+https?:\/\/\S+(?:\s+\S+)?$/i.test(s) && !/[|><;`]/.test(s);
    if (!isUrlDl && /[|><;&`]/.test(s)) return false;

    // Never hijack bash/zsh `read -p ...` builtin or PowerShell `-flags`
    if (/^read\s+-/i.test(s)) return false;
    // Plain NL phrases belong to the translator/SLM, not built-in argparse wrappers
    if (/^(?:download|dl)\s+(?:the\s+)?(?:file|pdf|doc|document|paper|repo|repository|all\s+packages|requirements)\b/i.test(s)) return false;
    if (/^(?:download|dl)\s+\S+\s+from\s+/i.test(s)) return false;
    if (/^(?:delete|remove)\s+(?:the\s+|all\s+)?(?:folder|directory|file|logs?)\b/i.test(s)) return false;
    if (/^read\s+(?:the\s+)?(?:contents?\b|last\b|first\b|readme\b|lines?\b)/i.test(s)) return false;
    if (/^uninstall\s+(?:the\s+)?(?:package|app|program|software)\b/i.test(s)) return false;
    if (/^run\s+(?:the\s+|all\s+)?(?:tests?(?!\.[A-Za-z0-9]+)|pytest|npm|cargo|docker|python|python3|py|node)\b/i.test(s)) return false;
    // For `run <phrase>`, route to built-in only when first token is a quoted path or filename with extension (or 1-token path)
    if (/^run\s+/i.test(s)) {
      const argRest = s.replace(/^run\s+/i, "").trim();
      const firstTok = argRest.split(/\s+/)[0] || "";
      const looksLikeSource =
        /^["'].+\.[A-Za-z0-9]+["']/.test(argRest) ||
        /\.[A-Za-z0-9]{1,8}$/.test(firstTok) ||
        /^(?:server|dev)\.[A-Za-z0-9]+/i.test(firstTok);
      if (!looksLikeSource) return false;
    }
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
  "zsh", "sh", "vim", "vi", "nvim", "nano", "code", "notepad", "explorer",
  "chcp", "prompt", "help", "man", "attrib", "icacls", "reg", "sc", "netsh", "net",
  "test", "expr", "printf", "chmod", "chown", "ln", "tar",
]);

const PS_CMDLET_PREFIX_RE =
  /^(?:get|set|new|remove|add|clear|copy|move|rename|start|stop|restart|test|invoke|select|where|foreach|sort|group|measure|format|out|enable|disable|install|uninstall|update|compare|resolve|export|import|convertto|convertfrom|write|read|enter|exit|push|pop|split|join)-/i;

const SINGLE_WORD_NL_RE = /^(?:push|pull|stash)$/i;

const NATURAL_QUESTION_OR_INTENT_RE =
  /^(?:show|list|find|search|check|get|create|make|delete|remove|open|compress|extract|zip|unzip|install|uninstall|kill|stop|restart|count|measure|explain|calculate|copy|move|rename|what(?:'s| is)|how\s+(?:do|to|many|much)|which|where\s+(?:is|are)|display|print|monitor|watch|tell\s+me|give\s+me|navigate|switch|clone|push|pull|commit|stage|stash|undo|revert|sync|merge|compile|build\s+and\s+run|download|visit|run|read|start)\s+/i;

const GO_CLI_SUBCOMMANDS = new Set([
  "bug", "build", "clean", "doc", "env", "fix", "fmt", "generate", "get",
  "help", "install", "list", "mod", "run", "telemetry", "test", "tool", "version", "vet", "work",
]);

const URL_OR_REPO_NL_PREFIX_RE =
  /^(?:clone|download|fetch|open|show|view|read|go\s+to|visit|count|delete|remove|compress|zip|unzip|extract|compile|find|search|list)\s+/i;

const SIZE_COMPARE_RE =
  /(?:>|<|>=|<=)\s*\d+\s*(?:b|kb|mb|gb|tb|bytes?|kilobytes?|megabytes?|gigabytes?)\b/i;

const RAW_CMD_EXCLUDED_RE =
  /^(?:start\s+\/[a-zA-Z]|watch\s+(?:-[a-zA-Z0-9]+\s+)?(?:ls|ps|df|du|free|nvidia-smi|docker|kubectl|git|curl|cat|tail|ss|netstat)\b|unzip\s+\S+\.zip$)/i;

/**
 * Returns true ONLY when the user clearly typed a plain-English request, never for
 * native PowerShell / CMD / Bash / Zsh commands or explicit flags/paths.
 */
export function isPlainEnglishRequest(rawInput: string): boolean {
  const input = rawInput.trim();
  if (!input) return false;

  if (RAW_CMD_EXCLUDED_RE.test(input)) {
    return false;
  }

  // Shell control syntax, POSIX absolute/dot paths, flags, variables, assignments -> always raw shell
  // Allow size comparison phrases like "find files > 50MB" without rejecting as shell redirection.
  const strippedSizeCompare = input.replace(SIZE_COMPARE_RE, " larger than size ");
  const isClearQuestion = /^(?:what(?:'s| is)|how\s+(?:do|to)|explain|why\s+does)\s+.*\?$/i.test(input);
  if (
    /^[$({\[./\\~"'@!#]/.test(input) ||
    /[=|><;&`]/.test(strippedSizeCompare) ||
    (!isClearQuestion && /\s--?[a-zA-Z0-9]/.test(input))
  ) {
    return false;
  }

  // Allow '/' or '\' ONLY when led by explicit NL verbs or clear questions
  if ((input.includes("/") || input.includes("\\")) && !URL_OR_REPO_NL_PREFIX_RE.test(input) && !isClearQuestion) {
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
    if (/[*?]/.test(input) || /^find\s+\S+\s+-/.test(input)) return false;
    return NATURAL_QUESTION_OR_INTENT_RE.test(input);
  }

  if (first === "copy" || first === "move" || first === "rename") {
    // Keep simple 2-arg raw commands like `copy a.txt b.txt` in shell; route English phrases to NL.
    return /^(?:copy|move|rename)\s+(?:all|every|the|my)\s+/i.test(input) ||
      /\b(?:files?|folders?|directories|matching|older|larger)\b/i.test(input);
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
