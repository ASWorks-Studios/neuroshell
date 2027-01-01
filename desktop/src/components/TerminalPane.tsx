import React, { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { Terminal, type IBufferCell, type IMarker, type ITheme } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { SearchAddon } from "@xterm/addon-search";
import { Unicode11Addon } from "@xterm/addon-unicode11";
import { WebLinksAddon } from "@xterm/addon-web-links";
import { WebglAddon } from "@xterm/addon-webgl";
import "@xterm/xterm/css/xterm.css";
import {
  AlertTriangle,
  ArrowDown,
  Check,
  ChevronDown,
  ChevronUp,
  Columns2,
  Maximize2,
  Minimize2,
  Play,
  RotateCcw,
  Rows2,
  Search,
  Terminal as TerminalIcon,
  X,
} from "lucide-react";
import type {
  AppSettings,
  BuiltinExecResult,
  DiagnoseResponseDto,
  MonitorTabId,
  PaneMeta,
  SpawnedPtyInfo,
  ThemeId,
  TranslateResponseDto,
} from "../types";
import {
  classifyInput,
  detectLiveMonitorIntent,
  isPlainEnglishRequest,
} from "../utils/nlDetector";
import { readClipboardText, writeClipboardText } from "../utils/clipboard";
import { IS_MAC, fmtShortcut, isPrimaryMod } from "../utils/platform";

interface TerminalPaneProps {
  pane: PaneMeta;
  isActive: boolean;
  isSplit: boolean;
  isZoomed: boolean;
  isTabVisible: boolean;
  focusNonce: number;
  settings: AppSettings;
  onFocus: (paneId: string) => void;
  onUpdatePane: (paneId: string, patch: Partial<PaneMeta>) => void;
  onSplitRight: () => void;
  onSplitDown: () => void;
  onClosePane: () => void;
  onToggleZoom: () => void;
  onEqualizePanes: () => void;
  onOpenMonitor: (tab: MonitorTabId) => void;
  onOpenInspector: (command: string, output: string) => void;
  onSetTheme: (theme: ThemeId) => void;
}

const AI_HISTORY_KEY = "neuroshell_ai_bar_history_v1";

function loadAiHistory(): string[] {
  try {
    const raw = localStorage.getItem(AI_HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string").slice(0, 25) : [];
  } catch {
    return [];
  }
}

function saveAiHistory(items: string[]): void {
  try {
    localStorage.setItem(AI_HISTORY_KEY, JSON.stringify(items.slice(0, 25)));
  } catch {}
}

function normalizeHostCwd(rawCwd: string): string {
  const s = rawCwd.trim();
  const msys = /^\/(?:cygdrive\/|mnt\/)?([a-zA-Z])(?:\/(.*))?$/.exec(s);
  if (msys && typeof navigator !== "undefined" && /Windows/i.test(navigator.userAgent)) {
    const drive = msys[1].toUpperCase();
    const tail = (msys[2] || "").replace(/\//g, "\\");
    return tail ? `${drive}:\\${tail}` : `${drive}:\\`;
  }
  return s;
}

function filterNoiseTitle(rawTitle: string): string | undefined {
  const t = rawTitle.trim();
  if (!t) return undefined;
  if (
    /^[a-zA-Z]:\\windows\\system32\\/i.test(t) ||
    /\/(?:cmd|powershell|pwsh)\.exe$/i.test(t) ||
    /^windows powershell/i.test(t) ||
    /^command prompt/i.test(t)
  ) {
    return undefined;
  }
  return t;
}

function isSuggestionGhostCell(cell: IBufferCell): boolean {
  if (cell.isDim()) return true;
  if (cell.isFgPalette() && cell.getFgColor() === 8) return true;
  if (cell.isFgRGB()) {
    const rgb = cell.getFgColor();
    const r = (rgb >> 16) & 0xff;
    const g = (rgb >> 8) & 0xff;
    const b = rgb & 0xff;
    if (Math.abs(r - g) < 18 && Math.abs(g - b) < 18 && r >= 64 && r <= 160) {
      return true;
    }
  }
  return false;
}

const XTERM_THEMES: Record<ThemeId, ITheme> = {
  obsidian: {
    background: "#0a0c10",
    foreground: "#e8edf4",
    cursor: "#34d399",
    cursorAccent: "#0a0c10",
    selectionBackground: "rgba(56, 189, 248, 0.24)",
    black: "#151a22",
    red: "#f87171",
    green: "#34d399",
    yellow: "#fbbf24",
    blue: "#60a5fa",
    magenta: "#c084fc",
    cyan: "#22d3ee",
    white: "#cbd5e1",
    brightBlack: "#64748b",
    brightRed: "#fca5a5",
    brightGreen: "#6ee7b7",
    brightYellow: "#fde68a",
    brightBlue: "#93c5fd",
    brightMagenta: "#d8b4fe",
    brightCyan: "#67e8f9",
    brightWhite: "#f8fafc",
  },
  pitch: {
    background: "#000000",
    foreground: "#f1f5f9",
    cursor: "#38bdf8",
    cursorAccent: "#000000",
    selectionBackground: "rgba(56, 189, 248, 0.26)",
    black: "#111318",
    red: "#fb7185",
    green: "#4ade80",
    yellow: "#fde047",
    blue: "#38bdf8",
    magenta: "#e879f9",
    cyan: "#67e8f9",
    white: "#cbd5e1",
    brightBlack: "#64748b",
    brightRed: "#fda4af",
    brightGreen: "#86efac",
    brightYellow: "#fef08a",
    brightBlue: "#7dd3fc",
    brightMagenta: "#f0abfc",
    brightCyan: "#a5f3fc",
    brightWhite: "#ffffff",
  },
  slate: {
    background: "#0d1117",
    foreground: "#e6edf3",
    cursor: "#58a6ff",
    cursorAccent: "#0d1117",
    selectionBackground: "rgba(88, 166, 255, 0.25)",
    black: "#21262d",
    red: "#f85149",
    green: "#3fb950",
    yellow: "#d29922",
    blue: "#58a6ff",
    magenta: "#bc8cff",
    cyan: "#39c5cf",
    white: "#b1bac4",
    brightBlack: "#6e7681",
    brightRed: "#ffa198",
    brightGreen: "#56d364",
    brightYellow: "#e3b341",
    brightBlue: "#79c0ff",
    brightMagenta: "#d2a8ff",
    brightCyan: "#56d4dd",
    brightWhite: "#f0f6fc",
  },
  phosphor: {
    background: "#050a07",
    foreground: "#dcfce7",
    cursor: "#4ade80",
    cursorAccent: "#050a07",
    selectionBackground: "rgba(74, 222, 128, 0.22)",
    black: "#09140d",
    red: "#f87171",
    green: "#4ade80",
    yellow: "#fbbf24",
    blue: "#38bdf8",
    magenta: "#c084fc",
    cyan: "#5eead4",
    white: "#bbf7d0",
    brightBlack: "#3d6b4d",
    brightRed: "#fca5a5",
    brightGreen: "#86efac",
    brightYellow: "#fde68a",
    brightBlue: "#7dd3fc",
    brightMagenta: "#d8b4fe",
    brightCyan: "#99f6e4",
    brightWhite: "#f0fdf4",
  },
};

const CTRL_ISOLATED_KEYS = new Set(["t", "k", "f", "0", "=", "+"]);

function extractEntitiesFromText(raw: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  const re = /\b([A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9_.-]{1,80})\b/g;
  for (const line of raw.split(/\r?\n/)) {
    if (/(?:oauth_token|ghp_|github_pat_|bearer |password=)/i.test(line)) continue;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line)) !== null) {
      const slug = m[1].replace(/[.,;:)'"]+$/, "");
      const [owner, repo] = slug.split("/");
      if (!owner || !repo || /^\d+$/.test(owner)) continue;
      if (/\.(?:py|ts|tsx|js|cpp|rs|exe)$/i.test(repo)) continue;
      if (
        ["http", "https", "c", "d", "usr", "bin", "etc", "var", "tmp", "src", "core", "tests"].includes(
          owner.toLowerCase()
        )
      ) {
        continue;
      }
      const key = slug.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        out.push(slug);
        if (out.length >= 16) return out;
      }
    }
  }
  return out;
}

export const TerminalPane: React.FC<TerminalPaneProps> = React.memo(({
  pane,
  isActive,
  isSplit,
  isZoomed,
  isTabVisible,
  focusNonce,
  settings,
  onFocus,
  onUpdatePane,
  onSplitRight,
  onSplitDown,
  onClosePane,
  onToggleZoom,
  onEqualizePanes,
  onOpenMonitor,
  onOpenInspector,
  onSetTheme,
}) => {
  const hostRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const searchRef = useRef<SearchAddon | null>(null);
  const webglRef = useRef<WebglAddon | null>(null);
  const sessionIdRef = useRef<string | null>(null);
  const shellIdRef = useRef<string>(pane.shellId);
  const dialectRef = useRef<string>(pane.dialect);
  const cwdRef = useRef<string>(pane.cwd);
  const isTabVisibleRef = useRef<boolean>(isTabVisible);
  const isActiveRef = useRef<boolean>(isActive);
  const scrolledUpRef = useRef<boolean>(false);
  const suppressNextDomPasteRef = useRef<boolean>(false);
  const lastPtySizeRef = useRef<{ cols: number; rows: number }>({ cols: 0, rows: 0 });
  const aiEnabledRef = useRef<boolean>(settings.aiEnabled);
  const onSetThemeRef = useRef(onSetTheme);
  const atPromptRef = useRef<boolean>(true);
  const promptAnchorRef = useRef<{ row: number; col: number } | null>(null);
  const promptMarkerRef = useRef<IMarker | null>(null);
  const cmdGenRef = useRef<number>(0);
  const cmdStartAtRef = useRef<number>(0);
  const busyInterceptRef = useRef<boolean>(false);
  const lineBufRef = useRef<string>("");
  const lastCmdRef = useRef<string>("");
  const lastNlQueryRef = useRef<string>("");
  const pendingNlQueryRef = useRef<string>("");
  const unreadReportedRef = useRef<boolean>(Boolean(pane.hasUnreadActivity));
  const toastTimerRef = useRef<number | null>(null);
  const diagTimerRef = useRef<number | null>(null);

  const [toast, setToast] = useState<string>("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchCase, setSearchCase] = useState(false);
  const [searchRegex, setSearchRegex] = useState(false);
  const [searchMeta, setSearchMeta] = useState<{ index: number; count: number }>({ index: -1, count: 0 });
  const [aiBarOpen, setAiBarOpen] = useState(false);
  const [aiBarQuery, setAiBarQuery] = useState("");
  const [aiHistory, setAiHistory] = useState<string[]>(() => loadAiHistory());
  const [aiHistIdx, setAiHistIdx] = useState<number>(-1);
  const [pendingConfirm, setPendingConfirm] = useState<
    (TranslateResponseDto & { allowUnassessedBypass?: boolean }) | null
  >(null);
  const [pendingPaste, setPendingPaste] = useState<string | null>(null);
  const [scrolledUp, setScrolledUp] = useState(false);
  const [restartNonce, setRestartNonce] = useState(0);
  const [explainText, setExplainText] = useState<string>("");
  const [errorFix, setErrorFix] = useState<DiagnoseResponseDto | null>(null);
  const errorFixRef = useRef<DiagnoseResponseDto | null>(null);
  errorFixRef.current = errorFix;
  const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number } | null>(null);

  aiEnabledRef.current = settings.aiEnabled;
  shellIdRef.current = pane.shellId;
  dialectRef.current = pane.dialect;
  cwdRef.current = pane.cwd;
  isTabVisibleRef.current = isTabVisible;
  isActiveRef.current = isActive;
  onSetThemeRef.current = onSetTheme;
  if (isTabVisible) {
    unreadReportedRef.current = false;
  }

  const flashToast = useCallback((msg: string, ms = 2400) => {
    setToast(msg);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      toastTimerRef.current = null;
      setToast((cur) => (cur === msg ? "" : cur));
    }, ms);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
        toastTimerRef.current = null;
      }
      if (diagTimerRef.current !== null) {
        window.clearTimeout(diagTimerRef.current);
        diagTimerRef.current = null;
      }
    };
  }, []);

  const updateScrolledState = useCallback((term: Terminal) => {
    const b = term.buffer.active;
    const up = b.viewportY < b.baseY - 2;
    if (up !== scrolledUpRef.current) {
      scrolledUpRef.current = up;
      setScrolledUp(up);
    }
  }, []);

  const refitTerminal = useCallback(() => {
    if (!isTabVisibleRef.current) return;
    const term = termRef.current;
    const fit = fitRef.current;
    const el = hostRef.current;
    if (!term || !fit || !el) return;
    if (el.clientWidth < 40 || el.clientHeight < 40) return;
    try {
      fit.fit();
      if (
        sessionIdRef.current &&
        (term.cols !== lastPtySizeRef.current.cols || term.rows !== lastPtySizeRef.current.rows)
      ) {
        lastPtySizeRef.current = { cols: term.cols, rows: term.rows };
        void invoke("resize_pty", {
          sessionId: sessionIdRef.current,
          cols: term.cols,
          rows: term.rows,
        });
      }
    } catch {}
  }, []);

  const sendPastePayload = useCallback(async (rawText: string) => {
    const sid = sessionIdRef.current;
    if (!sid || !rawText) return;
    const term = termRef.current;
    lineBufRef.current = "";
    const sanitized = rawText.replace(/(?:\x1b\[|\x9b)20[01]~/g, "");
    if (!sanitized) return;
    const crNormalized = sanitized.replace(/\r\n/g, "\r").replace(/\n/g, "\r");
    const payload = term?.modes.bracketedPasteMode
      ? `\x1b[200~${crNormalized}\x1b[201~`
      : crNormalized;
    await invoke("write_pty", { sessionId: sid, data: payload });
  }, []);

  const handlePasteText = useCallback(
    async (clip: string) => {
      if (!clip) return;
      const trimmedEnd = clip.replace(/[\r\n]+$/, "");
      const hasControlEscape = /(?:\x1b\[|\x9b)20[01]~/.test(clip);
      if (/[\r\n]/.test(trimmedEnd) || hasControlEscape) {
        setPendingPaste(clip);
        return;
      }
      if (!trimmedEnd) return;
      await sendPastePayload(trimmedEnd);
    },
    [sendPastePayload]
  );

  const pasteIntoPty = useCallback(async () => {
    const sid = sessionIdRef.current;
    if (!sid) return;
    try {
      const clip = await readClipboardText();
      if (!clip) {
        flashToast("Clipboard is empty", 1200);
        return;
      }
      await handlePasteText(clip);
    } catch {
      flashToast("Clipboard access denied", 1800);
    }
  }, [handlePasteText, flashToast]);

  const writeLineClearedCommand = async (cmd: string, execute = true) => {
    const sid = sessionIdRef.current;
    if (!sid) return;
    const shellLower = shellIdRef.current.toLowerCase();
    const d = dialectRef.current.toLowerCase();

    if (shellLower === "cmd" || d === "cmd") {
      await invoke("write_pty", { sessionId: sid, data: "\x1b" });
      if (cmd) {
        await new Promise((r) => setTimeout(r, 75));
        await invoke("write_pty", { sessionId: sid, data: execute ? `${cmd}\r` : cmd });
      }
      return;
    }

    const clearSeq =
      shellLower === "powershell" || shellLower === "pwsh" || d === "powershell" || d === "pwsh"
        ? "\x15"
        : "\x05\x15";
    const payload = cmd ? `${clearSeq}${execute ? `${cmd}\r` : cmd}` : clearSeq;
    await invoke("write_pty", { sessionId: sid, data: payload });
  };

  const readActivePromptLine = (term: Terminal): string => {
    const markerLine =
      promptMarkerRef.current && !promptMarkerRef.current.isDisposed ? promptMarkerRef.current.line : -1;
    const anchor = promptAnchorRef.current;
    const anchorRow = markerLine >= 0 ? markerLine : anchor?.row ?? -1;
    const anchorCol = anchor?.col ?? 0;
    if (anchorRow < 0) return lineBufRef.current.trim();

    const buf = term.buffer.active;
    const cursorAbsRow = buf.baseY + buf.cursorY;
    if (cursorAbsRow < anchorRow || cursorAbsRow - anchorRow > 8) {
      return lineBufRef.current.trim();
    }

    let scanEnd = cursorAbsRow;
    while (scanEnd - anchorRow < 8 && buf.getLine(scanEnd + 1)?.isWrapped) {
      scanEnd += 1;
    }

    const reusable = buf.getNullCell();
    let out = "";
    for (let r = anchorRow; r <= scanEnd; r++) {
      const line = buf.getLine(r);
      if (!line) continue;
      const startCol = r === anchorRow ? anchorCol : 0;
      let rowRaw = "";
      let hitGhost = false;
      for (let c = startCol; c < line.length; c++) {
        const cell = line.getCell(c, reusable);
        if (!cell) break;
        if (r === cursorAbsRow && c >= buf.cursorX && isSuggestionGhostCell(cell)) {
          hitGhost = true;
          break;
        }
        if (cell.getWidth() === 0) continue;
        const ch = cell.getChars();
        rowRaw += ch === "" ? "\0" : ch;
      }
      const nextLineWrapped = r < scanEnd && Boolean(buf.getLine(r + 1)?.isWrapped);
      if (nextLineWrapped && !hitGhost) {
        out += rowRaw.replace(/\0/g, " ");
      } else if (r < scanEnd) {
        out += rowRaw.replace(/\0+$/, "").replace(/\0/g, " ");
      } else {
        out += rowRaw.replace(/[\0 ]+$/, "").replace(/\0/g, " ");
      }
    }
    const trimmed = out.trim();
    return trimmed || lineBufRef.current.trim();
  };

  const resetSessionTracking = useCallback(() => {
    cmdGenRef.current += 1;
    cmdStartAtRef.current = 0;
    atPromptRef.current = true;
    promptAnchorRef.current = null;
    try {
      promptMarkerRef.current?.dispose();
    } catch {}
    promptMarkerRef.current = null;
    busyInterceptRef.current = false;
    lineBufRef.current = "";
    lastCmdRef.current = "";
    lastNlQueryRef.current = "";
    pendingNlQueryRef.current = "";
    setErrorFix(null);
    setPendingConfirm(null);
    setPendingPaste(null);
    setExplainText("");
  }, []);

  const applyBuiltinExecResult = async (res: BuiltinExecResult, displayCmd: string, clearCurrentPrompt: boolean) => {
    const sid = sessionIdRef.current;
    if (!sid) return;
    if (res.set_theme) onSetThemeRef.current(res.set_theme);
    if (res.open_monitor_tab) onOpenMonitor(res.open_monitor_tab);

    if (res.cd_command) {
      cmdGenRef.current += 1;
      cmdStartAtRef.current = performance.now();
      lastCmdRef.current = res.cd_command;
      if (res.new_cwd) {
        cwdRef.current = res.new_cwd;
        onUpdatePane(pane.paneId, { cwd: res.new_cwd });
      }
      setErrorFix(null);
      await invoke("mark_pty_command_start", { sessionId: sid });
      await writeLineClearedCommand(res.cd_command, true);
      return;
    }

    if (res.pty_command) {
      cmdGenRef.current += 1;
      cmdStartAtRef.current = performance.now();
      lastCmdRef.current = displayCmd;
      setErrorFix(null);
      await invoke("mark_pty_command_start", { sessionId: sid });
      await writeLineClearedCommand(res.pty_command, true);
      return;
    }

    if (res.terminal_output) {
      if (clearCurrentPrompt) {
        await writeLineClearedCommand("", false);
        await new Promise((r) => setTimeout(r, 45));
        termRef.current?.write(`\x1b[90m${displayCmd}\x1b[0m\r\n${res.terminal_output}\r\n`);
      } else {
        termRef.current?.write(`\r\n\x1b[90m${displayCmd}\x1b[0m\r\n${res.terminal_output}\r\n`);
      }
      await invoke("write_pty", { sessionId: sid, data: "\r" });
    }
  };

  const executeBuiltinCommand = async (candidate: string, clearCurrentPrompt: boolean) => {
    const sid = sessionIdRef.current;
    if (!sid || !candidate.trim()) return;
    const trimmed = candidate.trim();

    busyInterceptRef.current = true;
    try {
      const res = await invoke<BuiltinExecResult>("execute_builtin", {
        input: trimmed,
        cwd: cwdRef.current,
        shellId: shellIdRef.current,
        sessionId: sid,
      });

      if (!res.handled) {
        if (clearCurrentPrompt) {
          cmdStartAtRef.current = performance.now();
          lastCmdRef.current = trimmed;
          setErrorFix(null);
          await invoke("mark_pty_command_start", { sessionId: sid });
          await invoke("write_pty", { sessionId: sid, data: "\r" });
        } else {
          busyInterceptRef.current = false;
          await submitNaturalLanguage(trimmed, false);
        }
        return;
      }

      await applyBuiltinExecResult(res, trimmed, clearCurrentPrompt);
    } catch (err) {
      flashToast(`Built-in error: ${String(err)}`, 3000);
    } finally {
      busyInterceptRef.current = false;
    }
  };

  const submitNaturalLanguage = async (candidate: string, clearCurrentPrompt: boolean) => {
    const sid = sessionIdRef.current;
    if (!sid || !candidate.trim()) return;
    const trimmed = candidate.trim();

    const route = classifyInput(trimmed);
    if (route === "monitor") {
      const monitorTab = detectLiveMonitorIntent(trimmed);
      if (monitorTab) {
        if (clearCurrentPrompt) await writeLineClearedCommand("", false);
        onOpenMonitor(monitorTab);
        return;
      }
    }
    if (route === "builtin") {
      if (!clearCurrentPrompt && (!atPromptRef.current || termRef.current?.buffer.active.type === "alternate")) {
        flashToast("Shell is busy — finish or press Ctrl+C before running command", 2600);
        return;
      }
      await executeBuiltinCommand(trimmed, clearCurrentPrompt);
      return;
    }

    busyInterceptRef.current = true;
    try {
      if (clearCurrentPrompt) await writeLineClearedCommand("", false);
      flashToast(`Resolving "${trimmed}"…`, 2200);
      lastNlQueryRef.current = trimmed;
      const recentRaw = await invoke<string>("get_pty_recent_output", {
        sessionId: sid,
        maxChars: 4000,
      }).catch(() => "");
      const screenEntities = extractEntitiesFromText(recentRaw);
      const res = await invoke<TranslateResponseDto>("ipc_translate", {
        query: trimmed,
        cwd: cwdRef.current,
        shell: dialectRef.current,
        screenEntities,
      });
      if (res.needs_clarification || (!res.command && res.suggestions && res.suggestions.length > 0)) {
        setPendingConfirm({
          ...res,
          risk_level: "CLARIFY",
          command: res.suggestions?.[0]?.command || "",
          shell: res.shell || dialectRef.current,
        });
        return;
      }
      if (!res.success || !res.command || res.risk_level === "BLOCKED") {
        flashToast(res.explanation || "Unable to translate safely.", 3500);
        return;
      }
      const autoRun =
        res.risk_level === "SAFE" &&
        !res.needs_confirmation &&
        !res.is_destructive &&
        !res.is_multi_step &&
        res.confidence >= 0.9 &&
        atPromptRef.current &&
        termRef.current?.buffer.active.type !== "alternate";

      if (autoRun) {
        cmdGenRef.current += 1;
        cmdStartAtRef.current = performance.now();
        lastCmdRef.current = res.command;
        pendingNlQueryRef.current = trimmed;
        const ms = res.latency_ms > 0 ? `${Math.round(res.latency_ms)}ms` : "fast";
        flashToast(`${res.command} · ${ms}`, 2200);
        await invoke("mark_pty_command_start", { sessionId: sid });
        await writeLineClearedCommand(res.command, true);
      } else {
        setPendingConfirm(res);
      }
    } catch (err) {
      flashToast(`AI Engine error: ${String(err)}`, 3500);
    } finally {
      busyInterceptRef.current = false;
    }
  };

  // Focus terminal when pane becomes active/visible and no floating overlay input is open
  useEffect(() => {
    if (isActive && isTabVisible && termRef.current && !pendingConfirm && !searchOpen && !aiBarOpen) {
      const id = requestAnimationFrame(() => termRef.current?.focus());
      return () => cancelAnimationFrame(id);
    }
  }, [isActive, isTabVisible, focusNonce, pendingConfirm, searchOpen, aiBarOpen]);

  useEffect(() => {
    if (!isActive || !isTabVisible) return;
    const onWinFocus = () => {
      if (!pendingConfirm && !searchOpen && !aiBarOpen) {
        termRef.current?.focus();
      }
    };
    window.addEventListener("focus", onWinFocus);
    return () => window.removeEventListener("focus", onWinFocus);
  }, [isActive, isTabVisible, pendingConfirm, searchOpen, aiBarOpen]);

  // Refit ONLY on genuine geometry changes (never on floating overlay toggles!)
  useEffect(() => {
    if (!isTabVisible) return;
    const raf = requestAnimationFrame(() => refitTerminal());
    return () => cancelAnimationFrame(raf);
  }, [isTabVisible, isSplit, isZoomed, refitTerminal]);

  // Attach WebGL strictly to visible panes (conserves WebGL contexts across many tabs)
  useEffect(() => {
    const term = termRef.current;
    if (!term) return;
    if (isTabVisible) {
      if (!webglRef.current) {
        try {
          const webgl = new WebglAddon();
          webgl.onContextLoss(() => {
            try {
              webgl.dispose();
            } catch {}
            if (webglRef.current === webgl) webglRef.current = null;
          });
          term.loadAddon(webgl);
          webglRef.current = webgl;
        } catch {
          webglRef.current = null;
        }
      }
    } else if (webglRef.current) {
      try {
        webglRef.current.dispose();
      } catch {}
      webglRef.current = null;
    }
  }, [isTabVisible, restartNonce]);

  // Live theme & typography updates with texture atlas refresh
  useEffect(() => {
    const term = termRef.current;
    if (!term) return;
    term.options.theme = XTERM_THEMES[settings.theme];
    term.options.fontSize = settings.fontSize;
    term.options.fontFamily = settings.fontFamily;
    term.options.lineHeight = settings.lineHeight;
    term.options.cursorStyle = settings.cursorStyle;
    try {
      term.clearTextureAtlas();
    } catch {}
    const raf = requestAnimationFrame(() => refitTerminal());
    return () => cancelAnimationFrame(raf);
  }, [settings.theme, settings.fontSize, settings.fontFamily, settings.lineHeight, settings.cursorStyle, refitTerminal]);

  useEffect(() => {
    if (!isActive || !isTabVisible) return;
    const syncAlt = () => {
      const isAlt = termRef.current?.buffer.active.type === "alternate";
      document.body.dataset.altScreen = isAlt ? "1" : "0";
    };
    syncAlt();
    const disp = termRef.current?.buffer.onBufferChange(syncAlt);
    return () => {
      disp?.dispose();
    };
  }, [isActive, isTabVisible, restartNonce]);

  useEffect(() => {
    if (!ctxMenu) return;
    const close = () => setCtxMenu(null);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [ctxMenu]);

  const handleApplyErrorFix = useCallback(
    async (fixDto: DiagnoseResponseDto) => {
      const fix = fixDto.auto_fix?.trim();
      if (!fix || !sessionIdRef.current) return;
      setErrorFix(null);

      if (/[\r\n\0]/.test(fix)) {
        flashToast("Refused auto-fix containing embedded newline/control characters.", 3500);
        return;
      }
      if (!atPromptRef.current || termRef.current?.buffer.active.type === "alternate") {
        flashToast("Shell is busy — finish or Ctrl+C current process before applying fix.", 2600);
        return;
      }

      try {
        const assess = await invoke<{
          allowed?: boolean;
          risk_level?: string;
          needs_confirmation?: boolean;
          is_destructive?: boolean;
          reason?: string;
        }>("ipc_assess", {
          command: fix,
          cwd: cwdRef.current,
          shell: dialectRef.current,
        });

        if (!assess || assess.allowed === false || assess.risk_level === "BLOCKED") {
          flashToast(assess?.reason || "Suggested fix blocked by safety policy.", 3500);
          return;
        }

        const riskLevel = (assess.risk_level || fixDto.risk_level || "CAUTION").toUpperCase();
        const safeToAutoRun =
          riskLevel === "SAFE" && !assess.needs_confirmation && !assess.is_destructive;

        if (!safeToAutoRun) {
          setPendingConfirm({
            success: true,
            command: fix,
            explanation:
              assess.reason ||
              `Suggested fix (${fixDto.root_cause || "error diagnosis"}) requires confirmation before running.`,
            risk_level: riskLevel,
            confidence: fixDto.confidence ?? 0.7,
            source: "error_fix",
            latency_ms: 0,
            needs_confirmation: true,
            is_destructive: Boolean(assess.is_destructive),
            is_multi_step: false,
            steps: [],
            shell: dialectRef.current,
          });
          return;
        }

        cmdGenRef.current += 1;
        cmdStartAtRef.current = performance.now();
        lastCmdRef.current = fix;
        await invoke("mark_pty_command_start", { sessionId: sessionIdRef.current });
        await writeLineClearedCommand(fix, true);
        termRef.current?.focus();
      } catch (err) {
        setPendingConfirm({
          success: true,
          command: fix,
          explanation: `Safety check unavailable (${String(err)}). Review carefully and click Run again to execute unassessed.`,
          risk_level: "CAUTION",
          confidence: fixDto.confidence ?? 0.5,
          source: "error_fix_unassessed",
          latency_ms: 0,
          needs_confirmation: true,
          is_destructive: false,
          is_multi_step: false,
          steps: [],
          shell: dialectRef.current,
          allowUnassessedBypass: true,
        });
      }
    },
    [flashToast]
  );

  // Active-pane keyboard shortcuts
  useEffect(() => {
    if (!isActive || !isTabVisible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      const inModal = e.target instanceof Element && Boolean(e.target.closest(".modal-backdrop"));
      if (inModal) return;

      const mod = isPrimaryMod(e);
      if (e.ctrlKey && e.code === "Space") {
        e.preventDefault();
        e.stopPropagation();
        setAiHistIdx(-1);
        setAiBarOpen((v) => !v);
      } else if (
        e.altKey &&
        e.key.toLowerCase() === "y" &&
        errorFix?.auto_fix &&
        document.body.dataset.altScreen !== "1"
      ) {
        e.preventDefault();
        e.stopPropagation();
        void handleApplyErrorFix(errorFix);
      } else if (
        (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "f" && document.body.dataset.altScreen !== "1") ||
        (mod && e.shiftKey && !e.altKey && e.key.toLowerCase() === "f")
      ) {
        e.preventDefault();
        e.stopPropagation();
        setSearchOpen((v) => !v);
      } else if (mod && e.shiftKey && !e.altKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        e.stopPropagation();
        if (sessionIdRef.current) {
          void invoke<string>("get_pty_recent_output", {
            sessionId: sessionIdRef.current,
            maxChars: 12000,
          }).then((out) => onOpenInspector(lastCmdRef.current || "Recent Output", out));
        }
      } else if (e.key === "Escape") {
        if (ctxMenu) {
          e.preventDefault();
          e.stopPropagation();
          setCtxMenu(null);
          termRef.current?.focus();
        } else if (pendingPaste !== null) {
          e.preventDefault();
          e.stopPropagation();
          setPendingPaste(null);
          termRef.current?.focus();
        } else if (aiBarOpen) {
          e.preventDefault();
          e.stopPropagation();
          setAiBarOpen(false);
          termRef.current?.focus();
        } else if (pendingConfirm) {
          e.preventDefault();
          e.stopPropagation();
          setPendingConfirm(null);
          setExplainText("");
          termRef.current?.focus();
        } else if (errorFix) {
          e.preventDefault();
          e.stopPropagation();
          setErrorFix(null);
          termRef.current?.focus();
        } else if (searchOpen) {
          e.preventDefault();
          e.stopPropagation();
          setSearchOpen(false);
          searchRef.current?.clearDecorations();
          setSearchMeta({ index: -1, count: 0 });
          termRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [
    isActive,
    isTabVisible,
    ctxMenu,
    pendingPaste,
    aiBarOpen,
    pendingConfirm,
    errorFix,
    searchOpen,
    handleApplyErrorFix,
    onOpenInspector,
  ]);

  // Run find whenever search options change
  const runSearch = useCallback(
    (q: string, dir: "next" | "prev", caseSensitive: boolean, regex: boolean) => {
      const addon = searchRef.current;
      if (!addon) return;
      if (!q) {
        addon.clearDecorations();
        setSearchMeta({ index: -1, count: 0 });
        return;
      }
      const opts = {
        caseSensitive,
        regex,
        decorations: {
          matchBackground: "rgba(245, 158, 11, 0.25)",
          matchBorder: "rgba(245, 158, 11, 0.55)",
          matchOverviewRuler: "#f59e0b",
          activeMatchBackground: "rgba(52, 211, 153, 0.45)",
          activeMatchBorder: "#34d399",
          activeMatchColorOverviewRuler: "#34d399",
        },
      };
      if (dir === "prev") addon.findPrevious(q, opts);
      else addon.findNext(q, opts);
    },
    []
  );

  // Initialize xterm.js + PTY session once per pane mount
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    let disposed = false;
    let unlistenData: (() => void) | null = null;
    let unlistenExit: (() => void) | null = null;

    const term = new Terminal({
      fontFamily: settings.fontFamily,
      fontSize: settings.fontSize,
      lineHeight: settings.lineHeight,
      cursorStyle: settings.cursorStyle,
      cursorInactiveStyle: "outline",
      cursorBlink: true,
      scrollback: 10000,
      allowProposedApi: true,
      theme: XTERM_THEMES[settings.theme],
    });

    const fit = new FitAddon();
    const search = new SearchAddon();
    const unicode = new Unicode11Addon();
    const webLinks = new WebLinksAddon((_ev, uri) => {
      void invoke("open_external_url", { url: uri }).catch(() => {});
    });
    term.loadAddon(fit);
    term.loadAddon(search);
    term.loadAddon(unicode);
    term.unicode.activeVersion = "11";
    term.loadAddon(webLinks);
    term.open(el);

    if (isTabVisibleRef.current) {
      try {
        const webgl = new WebglAddon();
        webgl.onContextLoss(() => {
          try {
            webgl.dispose();
          } catch {}
          if (webglRef.current === webgl) webglRef.current = null;
        });
        term.loadAddon(webgl);
        webglRef.current = webgl;
      } catch {
        webglRef.current = null;
      }
      fit.fit();
      term.focus();
    }

    termRef.current = term;
    fitRef.current = fit;
    searchRef.current = search;

    const searchResDisp = search.onDidChangeResults((ev) => {
      if (!disposed) {
        setSearchMeta({ index: ev.resultIndex, count: ev.resultCount });
      }
    });

    const titleDisp = term.onTitleChange((title) => {
      if (!disposed) {
        onUpdatePane(pane.paneId, { shellTitle: filterNoiseTitle(title) });
      }
    });
    const scrollDisp = term.onScroll(() => {
      if (!disposed) updateScrolledState(term);
    });

    const onDomPaste = (ev: ClipboardEvent) => {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      if (suppressNextDomPasteRef.current) {
        suppressNextDomPasteRef.current = false;
        return;
      }
      const text = ev.clipboardData?.getData("text/plain") || "";
      if (text) {
        void handlePasteText(text);
      }
    };
    el.addEventListener("paste", onDomPaste, true);

    term.attachCustomKeyEventHandler((ev: KeyboardEvent) => {
      if (ev.type !== "keydown") return true;
      const lower = ev.key.toLowerCase();
      const inAlt = term.buffer.active.type === "alternate";

      const mod = isPrimaryMod(ev);

      if (IS_MAC) {
        if (ev.metaKey && !ev.ctrlKey && !ev.altKey && lower === "c") {
          ev.preventDefault();
          ev.stopPropagation();
          if (ev.repeat) return false;
          const sel = term.getSelection();
          if (sel) {
            void writeClipboardText(sel)
              .then(() => {
                term.clearSelection();
                flashToast("Copied to clipboard", 1300);
              })
              .catch(() => flashToast("Copy failed", 1500));
          }
          return false;
        }
        if (ev.metaKey && !ev.ctrlKey && !ev.altKey && lower === "v") {
          ev.preventDefault();
          ev.stopPropagation();
          if (!ev.repeat) {
            suppressNextDomPasteRef.current = true;
            requestAnimationFrame(() => {
              suppressNextDomPasteRef.current = false;
            });
            void pasteIntoPty();
          }
          return false;
        }
      } else {
        if (
          (ev.ctrlKey && !ev.altKey && lower === "c") ||
          (ev.ctrlKey && !ev.altKey && ev.key === "Insert")
        ) {
          if (term.hasSelection() || ev.shiftKey || ev.key === "Insert") {
            ev.preventDefault();
            ev.stopPropagation();
            if (ev.repeat) return false;
            const sel = term.getSelection();
            if (sel) {
              void writeClipboardText(sel)
                .then(() => {
                  term.clearSelection();
                  flashToast("Copied to clipboard", 1300);
                })
                .catch(() => flashToast("Copy failed", 1500));
            }
            return false;
          }
          return true;
        }

        if (
          (ev.ctrlKey && !ev.altKey && lower === "v") ||
          (ev.shiftKey && !ev.ctrlKey && !ev.altKey && ev.key === "Insert")
        ) {
          ev.preventDefault();
          ev.stopPropagation();
          if (!ev.repeat) {
            suppressNextDomPasteRef.current = true;
            requestAnimationFrame(() => {
              suppressNextDomPasteRef.current = false;
            });
            void pasteIntoPty();
          }
          return false;
        }
      }

      if (ev.shiftKey && !ev.ctrlKey && !ev.metaKey && !ev.altKey && (ev.key === "PageUp" || ev.key === "PageDown") && !inAlt) {
        term.scrollPages(ev.key === "PageUp" ? -1 : 1);
        return false;
      }

      if (ev.key === "F1") return false;
      if (ev.ctrlKey && ev.code === "Space") return false;
      if (ev.ctrlKey && ev.key === "Tab") return false;
      if (mod && /^[1-9]$/.test(ev.key)) return false;
      if (IS_MAC && mod && !ev.shiftKey && !ev.altKey && lower === "q") return false;
      if (mod && !ev.shiftKey && !ev.altKey && CTRL_ISOLATED_KEYS.has(lower)) {
        if (inAlt && ["k", "f", "t"].includes(lower)) return true;
        return false;
      }
      if (mod && !ev.shiftKey && !ev.altKey && ev.key === "-") return false;
      if (
        mod &&
        ev.shiftKey &&
        !ev.altKey &&
        ["d", "e", "w", "z", "m", "a", "o", "p", "f", "t", "=", "+"].includes(lower)
      ) {
        return false;
      }
      if (
        ev.altKey &&
        !ev.ctrlKey &&
        !ev.metaKey &&
        (ev.key.startsWith("Arrow") || (lower === "y" && Boolean(errorFixRef.current?.auto_fix) && !inAlt))
      ) {
        return false;
      }
      if (ev.altKey && ev.shiftKey && !ev.ctrlKey && !ev.metaKey && ["-", "_", "=", "+"].includes(ev.key)) {
        return false;
      }
      return true;
    });

    // OSC 133 Shell Integration + Duration Tracking
    term.parser.registerOscHandler(133, (payload) => {
      const parts = payload.split(";");
      const kind = parts[0];
      if (kind === "A") {
        atPromptRef.current = true;
      } else if (kind === "B") {
        atPromptRef.current = true;
        const buf = term.buffer.active;
        try {
          promptMarkerRef.current?.dispose();
        } catch {}
        promptMarkerRef.current = term.registerMarker(0) || null;
        promptAnchorRef.current = { row: buf.baseY + buf.cursorY, col: buf.cursorX };
      } else if (kind === "C") {
        atPromptRef.current = false;
        cmdStartAtRef.current = performance.now();
        promptAnchorRef.current = null;
        try {
          promptMarkerRef.current?.dispose();
        } catch {}
        promptMarkerRef.current = null;
        setErrorFix(null);
        if (sessionIdRef.current) {
          void invoke("mark_pty_command_start", { sessionId: sessionIdRef.current });
        }
      } else if (kind === "D") {
        atPromptRef.current = true;
        const rawCode = parts[1] !== undefined && parts[1] !== "" ? Number.parseInt(parts[1], 10) : 0;
        const exitCode = Number.isFinite(rawCode) ? rawCode : 0;
        const durationMs =
          cmdStartAtRef.current > 0 ? Math.max(0, Math.round(performance.now() - cmdStartAtRef.current)) : null;
        cmdStartAtRef.current = 0;
        onUpdatePane(pane.paneId, { lastExitCode: exitCode, lastDurationMs: durationMs });

        const failedCmd = lastCmdRef.current;
        const diagGen = cmdGenRef.current;
        const origNl = pendingNlQueryRef.current;
        pendingNlQueryRef.current = "";
        if (origNl && failedCmd) {
          void invoke("ipc_record_translation", {
            query: origNl,
            command: failedCmd,
            cwd: cwdRef.current,
            shell: dialectRef.current,
            exitCode,
          });
        }

        if (exitCode !== 0 && failedCmd && sessionIdRef.current && aiEnabledRef.current) {
          const sid = sessionIdRef.current;
          const activeShell = dialectRef.current;
          const activeCwd = cwdRef.current;
          if (diagTimerRef.current !== null) window.clearTimeout(diagTimerRef.current);
          diagTimerRef.current = window.setTimeout(() => {
            diagTimerRef.current = null;
            if (disposed || cmdGenRef.current !== diagGen) return;
            void invoke<string>("get_pty_recent_output", { sessionId: sid, maxChars: 2400 })
              .then((recent) => {
                if (disposed || cmdGenRef.current !== diagGen) return null;
                return invoke<DiagnoseResponseDto>("ipc_diagnose_error", {
                  command: failedCmd,
                  output: recent,
                  exitCode,
                  cwd: activeCwd,
                  shell: activeShell,
                });
              })
              .then((diag) => {
                if (disposed || !diag || cmdGenRef.current !== diagGen) return;
                if (diag.success && (diag.auto_fix || diag.root_cause)) {
                  setErrorFix(diag);
                }
              })
              .catch(() => {});
          }, 90);
        }
      }
      return true;
    });

    term.parser.registerOscHandler(9, (payload) => {
      if (payload.startsWith("9;")) {
        const nextCwd = normalizeHostCwd(payload.slice(2));
        if (nextCwd) {
          cwdRef.current = nextCwd;
          onUpdatePane(pane.paneId, { cwd: nextCwd });
          void invoke<string>("get_git_branch", { cwd: nextCwd })
            .then((branch) => {
              if (!disposed) onUpdatePane(pane.paneId, { gitBranch: branch });
            })
            .catch(() => {});
        }
      }
      return true;
    });

    term.parser.registerOscHandler(7, (payload) => {
      const m = /^file:\/\/[^/]*(.+)$/i.exec(payload.trim());
      if (m) {
        let nextCwd = decodeURIComponent(m[1]);
        nextCwd = /^\/[A-Za-z]:/.test(nextCwd)
          ? nextCwd.slice(1).replace(/\//g, "\\")
          : normalizeHostCwd(nextCwd);
        cwdRef.current = nextCwd;
        onUpdatePane(pane.paneId, { cwd: nextCwd });
        void invoke<string>("get_git_branch", { cwd: nextCwd })
          .then((branch) => {
            if (!disposed) onUpdatePane(pane.paneId, { gitBranch: branch });
          })
          .catch(() => {});
      }
      return true;
    });

    term.onData((data) => {
      const sid = sessionIdRef.current;
      if (!sid) return;

      const isAltScreen = term.buffer.active.type === "alternate";
      if (atPromptRef.current && !isAltScreen) {
        if (data === "\r") {
          if (busyInterceptRef.current) return;
          const candidate = readActivePromptLine(term);
          lineBufRef.current = "";

          const route = classifyInput(candidate);
          if (route === "monitor") {
            const tab = detectLiveMonitorIntent(candidate);
            if (tab) {
              void writeLineClearedCommand("", false).then(() => onOpenMonitor(tab));
              return;
            }
          }
          if (route === "builtin") {
            void executeBuiltinCommand(candidate, true);
            return;
          }
          if (aiEnabledRef.current && route === "nl" && candidate) {
            void submitNaturalLanguage(candidate, true);
            return;
          }

          cmdGenRef.current += 1;
          cmdStartAtRef.current = performance.now();
          atPromptRef.current = false;
          promptAnchorRef.current = null;
          try {
            promptMarkerRef.current?.dispose();
          } catch {}
          promptMarkerRef.current = null;
          lastCmdRef.current = candidate;
          setErrorFix(null);
          // Await marker clear before sending CR so fast errors never lose output capture
          void invoke("mark_pty_command_start", { sessionId: sid }).finally(() => {
            void invoke("write_pty", { sessionId: sid, data });
          });
          return;
        }

        if (data === "\x03" || data === "\x15" || data === "\x1b" || data === "\t" || data.startsWith("\x1b[")) {
          lineBufRef.current = "";
        } else if (data === "\x7f" || data === "\b") {
          lineBufRef.current = lineBufRef.current.slice(0, -1);
        } else if (!data.includes("\x1b") && !data.includes("\r") && !data.includes("\n")) {
          if (data.length > 1 && isPlainEnglishRequest(data)) {
            lineBufRef.current += data;
          } else if (data.length > 64) {
            lineBufRef.current = "";
          } else {
            lineBufRef.current += data;
          }
        }
      }

      void invoke("write_pty", { sessionId: sid, data });
    });

    const preSessionId =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `sess_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

    lastPtySizeRef.current = { cols: term.cols, rows: term.rows };

    void (async () => {
      try {
        const dFn = await listen<string>(`pty:data:${preSessionId}`, (ev) => {
          if (disposed) return;
          if (!isTabVisibleRef.current && !unreadReportedRef.current) {
            unreadReportedRef.current = true;
            onUpdatePane(pane.paneId, { hasUnreadActivity: true });
          }
          term.write(ev.payload, () => {
            if (!disposed) updateScrolledState(term);
          });
        });
        if (disposed) {
          dFn();
          return;
        }
        unlistenData = dFn;

        const eFn = await listen<number>(`pty:exit:${preSessionId}`, (ev) => {
          if (!disposed) {
            term.writeln(`\r\n\x1b[90m[Process exited with code ${ev.payload}]\x1b[0m`);
            onUpdatePane(pane.paneId, { exited: true, lastExitCode: ev.payload });
          }
        });
        if (disposed) {
          eFn();
          unlistenData();
          unlistenData = null;
          return;
        }
        unlistenExit = eFn;

        const info = await invoke<SpawnedPtyInfo>("spawn_pty", {
          shellId: pane.shellId,
          cwd: pane.cwd || null,
          cols: term.cols,
          rows: term.rows,
          sessionId: preSessionId,
        });
        if (disposed) {
          void invoke("kill_pty", { sessionId: info.session_id });
          return;
        }
        sessionIdRef.current = info.session_id;
        shellIdRef.current = info.shell_id;
        dialectRef.current = info.dialect;
        cwdRef.current = info.cwd;
        onUpdatePane(pane.paneId, {
          sessionId: info.session_id,
          shellName: info.shell_name,
          dialect: info.dialect,
          shortBadge: info.short_badge,
          cwd: info.cwd,
          exited: false,
        });

        void invoke<string>("get_git_branch", { cwd: info.cwd })
          .then((branch) => {
            if (!disposed && branch) onUpdatePane(pane.paneId, { gitBranch: branch });
          })
          .catch(() => {});
      } catch (err) {
        if (!disposed) {
          term.writeln(`\x1b[31mFailed to spawn shell: ${String(err)}\x1b[0m`);
        }
      }
    })();

    let rafId = 0;
    const ro = new ResizeObserver(() => {
      if (disposed) return;
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => refitTerminal());
    });
    ro.observe(el);

    const onWinResize = () => {
      if (disposed) return;
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => refitTerminal());
    };
    window.addEventListener("resize", onWinResize);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      if (diagTimerRef.current !== null) {
        window.clearTimeout(diagTimerRef.current);
        diagTimerRef.current = null;
      }
      ro.disconnect();
      window.removeEventListener("resize", onWinResize);
      el.removeEventListener("paste", onDomPaste, true);
      try {
        promptMarkerRef.current?.dispose();
      } catch {}
      promptMarkerRef.current = null;
      searchResDisp.dispose();
      titleDisp.dispose();
      scrollDisp.dispose();
      if (webglRef.current) {
        try {
          webglRef.current.dispose();
        } catch {}
        webglRef.current = null;
      }
      if (unlistenData) unlistenData();
      if (unlistenExit) unlistenExit();
      if (sessionIdRef.current) {
        void invoke("kill_pty", { sessionId: sessionIdRef.current });
        sessionIdRef.current = null;
      }
      term.dispose();
    };
  }, [restartNonce]);

  const handleRunConfirmed = async () => {
    if (!pendingConfirm || !sessionIdRef.current) return;
    const rawCmd = pendingConfirm.command.trim();
    if (!rawCmd) {
      flashToast("Enter a command or click Cancel.", 2000);
      return;
    }
    if (!atPromptRef.current || termRef.current?.buffer.active.type === "alternate") {
      flashToast("Shell is busy — finish or Ctrl+C current process before running.", 2600);
      return;
    }
    let cmd = rawCmd;
    if (pendingConfirm.is_multi_step && pendingConfirm.steps.length >= 2) {
      const d = dialectRef.current.toLowerCase();
      if (d === "powershell" || d === "pwsh") {
        if (!cmd.includes("if ($?)")) {
          cmd = pendingConfirm.steps
            .map((s) => s.command)
            .reduce((acc, cur) => `${acc}; if ($?) { ${cur} }`);
        }
      } else {
        cmd = pendingConfirm.steps.map((s) => s.command).join(" && ");
      }
    }
    try {
      const assess = await invoke<{ allowed?: boolean; risk_level?: string; reason?: string }>("ipc_assess", {
        command: cmd,
        cwd: cwdRef.current,
        shell: dialectRef.current,
      });
      if (!assess || assess.allowed === false || assess.risk_level === "BLOCKED") {
        flashToast(assess?.reason || "Blocked by safety policy.", 3500);
        return;
      }
    } catch (err) {
      if (!pendingConfirm.allowUnassessedBypass) {
        setPendingConfirm({
          ...pendingConfirm,
          command: cmd,
          risk_level: "CAUTION",
          needs_confirmation: true,
          explanation: `Safety check failed (${String(err)}). Command is UNASSESSED — review carefully and click Run again to proceed.`,
          allowUnassessedBypass: true,
        });
        flashToast("Safety check unavailable — confirm again to run unassessed.", 3500);
        return;
      }
    }
    cmdGenRef.current += 1;
    cmdStartAtRef.current = performance.now();
    lastCmdRef.current = cmd;
    if (lastNlQueryRef.current) pendingNlQueryRef.current = lastNlQueryRef.current;
    setPendingConfirm(null);
    setExplainText("");
    if (cmd.startsWith("/") || classifyInput(cmd) === "builtin") {
      try {
        const bi = await invoke<BuiltinExecResult>("execute_builtin", {
          input: cmd,
          cwd: cwdRef.current,
          shellId: shellIdRef.current,
          sessionId: sessionIdRef.current,
        });
        if (bi.handled) {
          await applyBuiltinExecResult(bi, cmd, false);
          termRef.current?.focus();
          return;
        }
      } catch {}
    }
    await invoke("mark_pty_command_start", { sessionId: sessionIdRef.current });
    await writeLineClearedCommand(cmd, true);
    termRef.current?.focus();
  };

  const handleExplain = async () => {
    if (!pendingConfirm || !pendingConfirm.command.trim()) return;
    try {
      const expl = await invoke<string>("ipc_explain", {
        command: pendingConfirm.command,
        shell: pendingConfirm.shell || dialectRef.current,
      });
      setExplainText(expl);
    } catch (e) {
      setExplainText(String(e));
    }
  };

  const shortFolder = pane.cwd ? pane.cwd.split(/[\\/]/).filter(Boolean).pop() || pane.cwd : "~";
  const riskUpper = (pendingConfirm?.risk_level || "CAUTION").toUpperCase();
  const isDanger = riskUpper === "DANGER";
  const isCaution = riskUpper === "CAUTION";
  const isClarify = riskUpper === "CLARIFY";

  const pasteLines = pendingPaste ? pendingPaste.split(/\r\n|\r|\n/) : [];
  const pastePreview = pendingPaste ? pasteLines.slice(0, 5).join("\n").slice(0, 320) : "";
  const hiddenPasteLines = Math.max(0, pasteLines.length - 5);

  return (
    <div
      className={`pane-wrapper ${isSplit ? "pane-split" : ""} ${isActive ? "pane-focused" : ""}`}
      onMouseDown={() => onFocus(pane.paneId)}
      onContextMenu={(e) => {
        e.preventDefault();
        onFocus(pane.paneId);
        const menuW = 220;
        const menuH = 290;
        setCtxMenu({
          x: Math.min(e.clientX, window.innerWidth - menuW - 8),
          y: Math.min(e.clientY, window.innerHeight - menuH - 8),
        });
      }}
    >
      {/* Split Pane Header */}
      {(isSplit || isZoomed) && (
        <div className="pane-header mono">
          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, overflow: "hidden" }}>
            <span
              className="tab-status-dot"
              style={{
                background: pane.exited ? "var(--danger)" : isActive ? "var(--accent)" : "var(--text-muted)",
              }}
            />
            <span className="tab-badge">{pane.shortBadge}</span>
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={pane.cwd}>
              {shortFolder}
            </span>
            {pane.gitBranch && (
              <span style={{ color: "var(--info)", fontSize: 10.5, flexShrink: 0 }}>
                {pane.gitBranch}
              </span>
            )}
            {pane.lastExitCode !== null && pane.lastExitCode !== 0 && (
              <span style={{ color: "var(--danger)", fontSize: 10, flexShrink: 0 }}>
                exit {pane.lastExitCode}
              </span>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 2, flexShrink: 0 }}>
            <button
              type="button"
              className="pane-hdr-btn"
              onClick={(e) => {
                e.stopPropagation();
                onSplitRight();
              }}
              title="Split Right"
            >
              <Columns2 size={12} />
            </button>
            <button
              type="button"
              className="pane-hdr-btn"
              onClick={(e) => {
                e.stopPropagation();
                onSplitDown();
              }}
              title="Split Down"
            >
              <Rows2 size={12} />
            </button>
            <button
              type="button"
              className="pane-hdr-btn"
              onClick={(e) => {
                e.stopPropagation();
                onToggleZoom();
              }}
              title={isZoomed ? `Restore Panes (${fmtShortcut("Ctrl+Shift+Z")})` : `Maximize Pane (${fmtShortcut("Ctrl+Shift+Z")})`}
            >
              {isZoomed ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
            </button>
            <button
              type="button"
              className="pane-hdr-btn close"
              onClick={(e) => {
                e.stopPropagation();
                onClosePane();
              }}
              title={`Close Pane (${fmtShortcut("Ctrl+Shift+W")})`}
            >
              <X size={13} />
            </button>
          </div>
        </div>
      )}

      {/* Non-blocking status pill */}
      {toast && (
        <div className="overlay-pill mono">
          <span className="tab-status-dot" style={{ background: "var(--accent)" }} />
          <span>{toast}</span>
        </div>
      )}

      {/* Enhanced Floating Search Bar (Ctrl+F) */}
      {searchOpen && (
        <div
          className="floating-search-bar"
          style={{ top: isSplit || isZoomed ? 34 : 10 }}
        >
          <Search size={12} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
          <input
            autoFocus
            value={searchQuery}
            onChange={(e) => {
              const q = e.target.value;
              setSearchQuery(q);
              runSearch(q, "next", searchCase, searchRegex);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                runSearch(searchQuery, e.shiftKey ? "prev" : "next", searchCase, searchRegex);
              }
            }}
            placeholder="Find in terminal…"
            className="mono"
            style={{
              flex: 1,
              minWidth: 100,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text-primary)",
              fontSize: 12,
            }}
          />
          {searchQuery && (
            <span className="mono tabular" style={{ fontSize: 10, color: "var(--text-muted)", flexShrink: 0 }}>
              {searchMeta.count > 0 ? `${searchMeta.index + 1}/${searchMeta.count}` : "0/0"}
            </span>
          )}
          <button
            type="button"
            className={`pane-hdr-btn mono ${searchCase ? "active" : ""}`}
            style={{
              fontSize: 10,
              fontWeight: 600,
              color: searchCase ? "var(--accent)" : undefined,
              background: searchCase ? "var(--accent-dim)" : undefined,
            }}
            title="Match Case"
            onClick={() => {
              const next = !searchCase;
              setSearchCase(next);
              runSearch(searchQuery, "next", next, searchRegex);
            }}
          >
            Aa
          </button>
          <button
            type="button"
            className={`pane-hdr-btn mono ${searchRegex ? "active" : ""}`}
            style={{
              fontSize: 10,
              fontWeight: 600,
              color: searchRegex ? "var(--accent)" : undefined,
              background: searchRegex ? "var(--accent-dim)" : undefined,
            }}
            title="Use Regular Expression"
            onClick={() => {
              const next = !searchRegex;
              setSearchRegex(next);
              runSearch(searchQuery, "next", searchCase, next);
            }}
          >
            .*
          </button>
          <button
            type="button"
            className="pane-hdr-btn"
            title="Previous match (Shift+Enter)"
            onClick={() => runSearch(searchQuery, "prev", searchCase, searchRegex)}
          >
            <ChevronUp size={13} />
          </button>
          <button
            type="button"
            className="pane-hdr-btn"
            title="Next match (Enter)"
            onClick={() => runSearch(searchQuery, "next", searchCase, searchRegex)}
          >
            <ChevronDown size={13} />
          </button>
          <button
            type="button"
            className="pane-hdr-btn"
            title="Close (Esc)"
            onClick={() => {
              setSearchOpen(false);
              searchRef.current?.clearDecorations();
              setSearchMeta({ index: -1, count: 0 });
              termRef.current?.focus();
            }}
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Floating AI Command Bar (Ctrl+Space) with 25-item History */}
      {aiBarOpen && (
        <div className="floating-ai-bar mono">
          <TerminalIcon size={13} style={{ color: "var(--accent)", flexShrink: 0 }} />
          <input
            autoFocus
            value={aiBarQuery}
            onChange={(e) => {
              setAiBarQuery(e.target.value);
              setAiHistIdx(-1);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowUp" && aiHistory.length > 0) {
                e.preventDefault();
                const nextIdx = Math.min(aiHistory.length - 1, aiHistIdx + 1);
                setAiHistIdx(nextIdx);
                setAiBarQuery(aiHistory[nextIdx]);
              } else if (e.key === "ArrowDown" && aiHistIdx >= 0) {
                e.preventDefault();
                const nextIdx = aiHistIdx - 1;
                setAiHistIdx(nextIdx);
                setAiBarQuery(nextIdx >= 0 ? aiHistory[nextIdx] : "");
              } else if (e.key === "Enter" && aiBarQuery.trim()) {
                const q = aiBarQuery.trim();
                const updated = [q, ...aiHistory.filter((item) => item !== q)].slice(0, 25);
                setAiHistory(updated);
                saveAiHistory(updated);
                setAiHistIdx(-1);
                setAiBarQuery("");
                setAiBarOpen(false);
                void submitNaturalLanguage(q, false);
                termRef.current?.focus();
              }
            }}
            placeholder="Describe a command in plain English… (↑↓ history)"
            className="mono"
            style={{
              flex: 1,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text-primary)",
              fontSize: 12.5,
            }}
          />
          <span className="tab-badge">↵</span>
          <button
            type="button"
            className="pane-hdr-btn"
            onClick={() => {
              setAiBarOpen(false);
              termRef.current?.focus();
            }}
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Zero-clipping padded outer wrapper */}
      <div
        className="xterm-stage"
        style={{ position: "relative" }}
        onMouseDown={() => {
          requestAnimationFrame(() => termRef.current?.focus());
        }}
      >
        <div ref={hostRef} className="xterm-mount" />
        {scrolledUp && (
          <button
            type="button"
            className="action-chip"
            onClick={() => {
              termRef.current?.scrollToBottom();
              scrolledUpRef.current = false;
              setScrolledUp(false);
              termRef.current?.focus();
            }}
            style={{
              position: "absolute",
              right: 16,
              bottom: 14,
              zIndex: 28,
              boxShadow: "var(--shadow-float)",
            }}
          >
            <ArrowDown size={11} /> Jump to bottom
          </button>
        )}
      </div>

      {/* Zero-Reflow Floating Exited Shell Banner */}
      {pane.exited && (
        <div className="floating-sheet mono" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
          <span style={{ color: "var(--text-secondary)", fontSize: 12 }}>
            Shell exited with code {pane.lastExitCode ?? 0}.
          </span>
          <button
            type="button"
            className="action-chip primary"
            onClick={() => {
              onUpdatePane(pane.paneId, { exited: false, lastExitCode: null, lastDurationMs: null });
              resetSessionTracking();
              setRestartNonce((n) => n + 1);
            }}
          >
            <RotateCcw size={11} /> Restart Shell
          </button>
        </div>
      )}

      {/* Zero-Reflow Floating Multi-Line Paste Guard */}
      {pendingPaste !== null && (
        <div className="floating-sheet is-caution mono">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <span style={{ color: "var(--warn)", fontSize: 11.5, display: "flex", alignItems: "center", gap: 6 }}>
              <AlertTriangle size={13} />
              Review multi-line paste ({pasteLines.length} lines)
            </span>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="action-chip warn-solid"
                onClick={() => {
                  const p = pendingPaste.replace(/[\r\n]+$/, "");
                  setPendingPaste(null);
                  void sendPastePayload(p);
                  termRef.current?.focus();
                }}
              >
                <Check size={11} /> Paste (no trailing ↵)
              </button>
              <button
                type="button"
                className="action-chip"
                onClick={() => {
                  const p = pendingPaste;
                  setPendingPaste(null);
                  void sendPastePayload(p);
                  termRef.current?.focus();
                }}
              >
                Paste As-Is
              </button>
              <button
                type="button"
                className="action-chip"
                onClick={() => {
                  setPendingPaste(null);
                  termRef.current?.focus();
                }}
              >
                Cancel
              </button>
            </div>
          </div>
          <pre
            className="mono"
            style={{
              margin: 0,
              maxHeight: 84,
              overflow: "auto",
              padding: "6px 8px",
              borderRadius: 6,
              background: "var(--bg-canvas)",
              border: "1px solid var(--border-hairline)",
              color: "var(--text-secondary)",
              fontSize: 11,
            }}
          >
            {pastePreview}
            {hiddenPasteLines > 0 ? `\n… + ${hiddenPasteLines} hidden lines` : ""}
          </pre>
        </div>
      )}

      {/* Zero-Reflow Floating Safety / Clarification / Multi-Step Review Sheet */}
      {pendingConfirm && (
        <div
          className={`floating-sheet mono ${
            isDanger ? "is-danger" : isCaution ? "is-caution" : isClarify ? "is-clarify" : ""
          }`}
        >
          {pendingConfirm.suggestions && pendingConfirm.suggestions.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6, fontSize: 11 }}>
              <span style={{ color: "var(--info)" }}>Suggestions:</span>
              {pendingConfirm.suggestions.map((sg) => (
                <button
                  key={`${sg.label}_${sg.command}`}
                  type="button"
                  className="action-chip"
                  onClick={() =>
                    setPendingConfirm({
                      ...pendingConfirm,
                      command: sg.command,
                      is_multi_step: false,
                    })
                  }
                >
                  {sg.label}
                </button>
              ))}
            </div>
          )}

          {pendingConfirm.is_multi_step && pendingConfirm.steps.length >= 2 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 11, color: "var(--text-secondary)" }}>
              {pendingConfirm.steps.map((st) => (
                <div key={st.order} style={{ display: "flex", gap: 8 }}>
                  <span style={{ color: st.risk_level === "DANGER" ? "var(--danger)" : "var(--warn)" }}>
                    [{st.order}/{pendingConfirm.steps.length} {st.risk_level}]
                  </span>
                  <span style={{ color: "var(--text-primary)" }}>{st.command}</span>
                </div>
              ))}
            </div>
          )}

          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
              <span
                className={`risk-badge ${
                  isDanger ? "danger" : isCaution ? "caution" : isClarify ? "clarify" : "safe"
                }`}
              >
                {riskUpper}
              </span>
              <input
                autoFocus
                value={pendingConfirm.command}
                onChange={(e) =>
                  setPendingConfirm({
                    ...pendingConfirm,
                    command: e.target.value,
                    is_multi_step: false,
                    allowUnassessedBypass: false,
                  })
                }
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void handleRunConfirmed();
                  }
                }}
                className="mono"
                style={{
                  flex: 1,
                  minWidth: 160,
                  background: "var(--bg-canvas)",
                  border: "1px solid var(--border-strong)",
                  borderRadius: 6,
                  padding: "4px 8px",
                  color: "var(--text-primary)",
                  fontSize: 12,
                }}
              />
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
              <button
                type="button"
                className={`action-chip ${
                  isDanger ? "danger-solid" : isCaution ? "warn-solid" : isClarify ? "info-solid" : "primary"
                }`}
                disabled={!pendingConfirm.command.trim()}
                onClick={() => void handleRunConfirmed()}
              >
                <Play size={11} /> {isDanger ? "Run (Risky)" : "Run"}
              </button>
              <button
                type="button"
                className="action-chip"
                disabled={!pendingConfirm.command.trim()}
                onClick={() => void handleExplain()}
              >
                Explain
              </button>
              <button
                type="button"
                className="action-chip"
                onClick={() => {
                  setPendingConfirm(null);
                  setExplainText("");
                  termRef.current?.focus();
                }}
              >
                Cancel
              </button>
            </div>
          </div>

          {pendingConfirm.explanation && (
            <div style={{ fontSize: 11.5, color: "var(--text-secondary)", paddingLeft: 2 }}>
              {pendingConfirm.explanation}
            </div>
          )}
          {explainText && (
            <div style={{ fontSize: 11.5, color: "var(--info)", paddingLeft: 2 }}>
              {explainText}
            </div>
          )}
        </div>
      )}

      {/* Zero-Reflow Floating Error Fixer Sheet */}
      {errorFix && !pendingConfirm && (
        <div className="floating-sheet is-caution mono" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
            <AlertTriangle size={13} style={{ color: "var(--warn)", flexShrink: 0 }} />
            <span style={{ color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {errorFix.root_cause}
            </span>
            {errorFix.auto_fix && (
              <code
                style={{
                  padding: "2px 7px",
                  borderRadius: 5,
                  background: "var(--bg-canvas)",
                  border: "1px solid var(--border-hairline)",
                  color: "var(--accent)",
                  flexShrink: 0,
                }}
              >
                {errorFix.auto_fix}
              </code>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            {errorFix.auto_fix && (
              <button
                type="button"
                className="action-chip primary"
                onClick={() => void handleApplyErrorFix(errorFix)}
              >
                <Check size={11} /> Apply Fix ({fmtShortcut("Alt+Y")})
              </button>
            )}
            <button
              type="button"
              className="pane-hdr-btn"
              onClick={() => {
                setErrorFix(null);
                termRef.current?.focus();
              }}
            >
              <X size={12} />
            </button>
          </div>
        </div>
      )}

      {/* Right-Click Context Menu */}
      {ctxMenu && (
        <div
          className="dropdown-menu"
          style={{ left: ctxMenu.x, top: ctxMenu.y }}
          onMouseDown={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              const sel = termRef.current?.getSelection();
              if (sel) {
                void writeClipboardText(sel)
                  .then(() => {
                    termRef.current?.clearSelection();
                    flashToast("Copied to clipboard", 1300);
                  })
                  .catch(() => flashToast("Copy failed", 1500));
              }
              setCtxMenu(null);
              termRef.current?.focus();
            }}
          >
            <span>Copy</span>
            <span className="tab-badge mono">{fmtShortcut("Ctrl+C")}</span>
          </button>
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              setCtxMenu(null);
              termRef.current?.focus();
              void pasteIntoPty();
            }}
          >
            <span>Paste</span>
            <span className="tab-badge mono">{fmtShortcut("Ctrl+V")}</span>
          </button>
          <div style={{ borderTop: "1px solid var(--border-hairline)", margin: "4px 0" }} />
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              setCtxMenu(null);
              onSplitRight();
            }}
          >
            <span>Split Right</span>
            <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+D")}</span>
          </button>
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              setCtxMenu(null);
              onSplitDown();
            }}
          >
            <span>Split Down</span>
            <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+E")}</span>
          </button>
          {isSplit && (
            <>
              <button
                type="button"
                className="dropdown-item"
                onClick={() => {
                  setCtxMenu(null);
                  onToggleZoom();
                }}
              >
                <span>{isZoomed ? "Restore Panes" : "Maximize Pane"}</span>
                <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+Z")}</span>
              </button>
              <button
                type="button"
                className="dropdown-item"
                onClick={() => {
                  setCtxMenu(null);
                  onEqualizePanes();
                }}
              >
                <span>Balance Split Sizes</span>
                <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+=")}</span>
              </button>
            </>
          )}
          <div style={{ borderTop: "1px solid var(--border-hairline)", margin: "4px 0" }} />
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              setCtxMenu(null);
              if (sessionIdRef.current) {
                void invoke<string>("get_pty_recent_output", {
                  sessionId: sessionIdRef.current,
                  maxChars: 12000,
                }).then((out) => onOpenInspector(lastCmdRef.current || "Recent Output", out));
              }
            }}
          >
            <span>Inspect Last Output</span>
            <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+O")}</span>
          </button>
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              setCtxMenu(null);
              if (sessionIdRef.current && atPromptRef.current && termRef.current?.buffer.active.type !== "alternate") {
                const sidLower = shellIdRef.current.toLowerCase();
                const clr =
                  sidLower === "powershell" || sidLower === "pwsh"
                    ? "Clear-Host"
                    : sidLower === "cmd"
                      ? "cls"
                      : "clear";
                void writeLineClearedCommand(clr, true);
              } else {
                termRef.current?.clear();
              }
              termRef.current?.focus();
            }}
          >
            <span>Clear Terminal</span>
          </button>
          {isSplit && (
            <button
              type="button"
              className="dropdown-item"
              style={{ color: "var(--danger)" }}
              onClick={() => {
                setCtxMenu(null);
                onClosePane();
              }}
            >
              <span>Close Pane</span>
              <span className="tab-badge mono">{fmtShortcut("Ctrl+Shift+W")}</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
});
