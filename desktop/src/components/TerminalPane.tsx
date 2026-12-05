import React, { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { Terminal } from "@xterm/xterm";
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
  Columns2,
  Maximize2,
  Minimize2,
  Play,
  RotateCcw,
  Rows2,
  Search,
  Sparkles,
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

import type { IBufferCell, IMarker, ITheme } from "@xterm/xterm";

function normalizeHostCwd(rawCwd: string): string {
  const s = rawCwd.trim();
  const msys = /^\/(?:cygdrive\/)?([a-zA-Z])(?:\/(.*))?$/.exec(s);
  if (msys && typeof navigator !== "undefined" && /Windows/i.test(navigator.userAgent)) {
    const drive = msys[1].toUpperCase();
    const tail = (msys[2] || "").replace(/\//g, "\\");
    return tail ? `${drive}:\\${tail}` : `${drive}:\\`;
  }
  return s;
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
    background: "#090A0D",
    foreground: "#E6EDF3",
    cursor: "#22C55E",
    selectionBackground: "rgba(56, 189, 248, 0.25)",
    black: "#161B22",
    red: "#F85149",
    green: "#3FB950",
    yellow: "#D29922",
    blue: "#58A6FF",
    magenta: "#BC8CFF",
    cyan: "#39C5CF",
    white: "#B1BAC4",
    brightBlack: "#6E7681",
    brightRed: "#FFA198",
    brightGreen: "#56D364",
    brightYellow: "#E3B341",
    brightBlue: "#79C0FF",
    brightMagenta: "#D2A8FF",
    brightCyan: "#56D4DD",
    brightWhite: "#F0F6FC",
  },
  pitch: {
    background: "#000000",
    foreground: "#F0F4F8",
    cursor: "#22C55E",
    selectionBackground: "rgba(34, 197, 94, 0.25)",
    black: "#111318",
    red: "#FF5C57",
    green: "#5AF78E",
    yellow: "#F3F99D",
    blue: "#57C7FF",
    magenta: "#FF6AC1",
    cyan: "#9AEDFE",
    white: "#D0D7DE",
    brightBlack: "#686868",
    brightRed: "#FF7B72",
    brightGreen: "#7EE787",
    brightYellow: "#F8E3A1",
    brightBlue: "#79C0FF",
    brightMagenta: "#FF9BCE",
    brightCyan: "#A5F3FC",
    brightWhite: "#FFFFFF",
  },
  slate: {
    background: "#0D1117",
    foreground: "#E6EDF3",
    cursor: "#3FB950",
    selectionBackground: "rgba(88, 166, 255, 0.25)",
    black: "#21262D",
    red: "#F85149",
    green: "#3FB950",
    yellow: "#D29922",
    blue: "#58A6FF",
    magenta: "#BC8CFF",
    cyan: "#39C5CF",
    white: "#B1BAC4",
    brightBlack: "#6E7681",
    brightRed: "#FFA198",
    brightGreen: "#56D364",
    brightYellow: "#E3B341",
    brightBlue: "#79C0FF",
    brightMagenta: "#D2A8FF",
    brightCyan: "#56D4DD",
    brightWhite: "#F0F6FC",
  },
  phosphor: {
    background: "#040805",
    foreground: "#D1FAE5",
    cursor: "#34D399",
    selectionBackground: "rgba(52, 211, 153, 0.22)",
    black: "#08140C",
    red: "#F87171",
    green: "#34D399",
    yellow: "#FBBF24",
    blue: "#38BDF8",
    magenta: "#C084FC",
    cyan: "#2DD4BF",
    white: "#A7F3D0",
    brightBlack: "#3E6B50",
    brightRed: "#FCA5A5",
    brightGreen: "#6EE7B7",
    brightYellow: "#FDE68A",
    brightBlue: "#7DD3FC",
    brightMagenta: "#DDD6FE",
    brightCyan: "#5EEAD4",
    brightWhite: "#ECFDF5",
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
      if (["http", "https", "c", "d", "usr", "bin", "etc", "var", "tmp", "src", "core", "tests"].includes(owner.toLowerCase())) continue;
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

export const TerminalPane: React.FC<TerminalPaneProps> = ({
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
  const sessionIdRef = useRef<string | null>(null);
  const shellIdRef = useRef<string>(pane.shellId);
  const dialectRef = useRef<string>(pane.dialect);
  const cwdRef = useRef<string>(pane.cwd);
  const lastPtySizeRef = useRef<{ cols: number; rows: number }>({ cols: 0, rows: 0 });
  const aiEnabledRef = useRef<boolean>(settings.aiEnabled);
  const onSetThemeRef = useRef(onSetTheme);
  const atPromptRef = useRef<boolean>(true);
  const promptAnchorRef = useRef<{ row: number; col: number } | null>(null);
  const promptMarkerRef = useRef<IMarker | null>(null);
  const cmdGenRef = useRef<number>(0);
  const busyInterceptRef = useRef<boolean>(false);
  const lineBufRef = useRef<string>("");
  const lastCmdRef = useRef<string>("");
  const lastNlQueryRef = useRef<string>("");
  const pendingNlQueryRef = useRef<string>("");

  const [toast, setToast] = useState<string>("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [aiBarOpen, setAiBarOpen] = useState(false);
  const [aiBarQuery, setAiBarQuery] = useState("");
  const [pendingConfirm, setPendingConfirm] = useState<TranslateResponseDto | null>(null);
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
  onSetThemeRef.current = onSetTheme;

  const flashToast = useCallback((msg: string, ms = 2400) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? "" : cur)), ms);
  }, []);

  const refitTerminal = useCallback(() => {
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
    const crNormalized = rawText.replace(/\r\n/g, "\r").replace(/\n/g, "\r");
    const payload = term?.modes.bracketedPasteMode
      ? `\x1b[200~${crNormalized}\x1b[201~`
      : crNormalized;
    await invoke("write_pty", { sessionId: sid, data: payload });
  }, []);

  const handlePasteText = useCallback(
    async (clip: string) => {
      if (!clip) return;
      // Protect against accidental execution of multi-line pastes in raw shell mode
      if (/\r?\n/.test(clip.trimEnd())) {
        setPendingPaste(clip);
        return;
      }
      // Strip a trailing single-line newline so pasting an isolated copied line doesn't auto-submit Enter
      const singleLine = clip.replace(/[\r\n]+$/, "");
      if (!singleLine) return;
      await sendPastePayload(singleLine);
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
      // ConPTY parses \x1b followed immediately by bytes as Alt+<char>; send lone ESC first
      await invoke("write_pty", { sessionId: sid, data: "\x1b" });
      if (cmd) {
        await new Promise((r) => setTimeout(r, 75));
        await invoke("write_pty", { sessionId: sid, data: execute ? `${cmd}\r` : cmd });
      }
      return;
    }

    // PowerShell (PSReadLine Ctrl+U -> RevertLine) & POSIX (Ctrl+E + Ctrl+U) never touch 0x1B
    const clearSeq =
      shellLower === "powershell" || shellLower === "pwsh" || d === "powershell" || d === "pwsh"
        ? "\x15"
        : "\x05\x15";
    const payload = cmd ? `${clearSeq}${execute ? `${cmd}\r` : cmd}` : clearSeq;
    await invoke("write_pty", { sessionId: sid, data: payload });
  };

  const readActivePromptLine = (term: Terminal): string => {
    const markerLine = promptMarkerRef.current && !promptMarkerRef.current.isDisposed ? promptMarkerRef.current.line : -1;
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
    if (res.set_theme) {
      onSetThemeRef.current(res.set_theme);
    }
    if (res.open_monitor_tab) {
      onOpenMonitor(res.open_monitor_tab);
    }

    if (res.cd_command) {
      cmdGenRef.current += 1;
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

    // Always flush built-in output and clear-screen commands THROUGH the ConPTY shell
    // so ConPTY's shadow console cursor never desyncs from xterm.js.
    if (res.pty_command) {
      cmdGenRef.current += 1;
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
      flashToast(`Resolving: "${trimmed}"...`, 2000);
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
        lastCmdRef.current = res.command;
        pendingNlQueryRef.current = trimmed;
        const ms = res.latency_ms > 0 ? `${Math.round(res.latency_ms)}ms` : "Fast";
        flashToast(`✔ ${res.command} · ${ms}`, 2200);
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

  // Focus terminal when pane becomes active, visible, or UI focus restores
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

  // Refit cleanly whenever layout geometry or overlay bars change
  useEffect(() => {
    if (!isTabVisible) return;
    const raf = requestAnimationFrame(() => refitTerminal());
    return () => cancelAnimationFrame(raf);
  }, [isTabVisible, isSplit, isZoomed, pendingConfirm, pendingPaste, explainText, errorFix, pane.exited, refitTerminal]);

  // Apply live theme & font size updates cleanly without resetting shell session
  useEffect(() => {
    const term = termRef.current;
    if (!term) return;
    const th = XTERM_THEMES[settings.theme];
    term.options.theme = th;
    term.options.fontSize = settings.fontSize;
    const raf = requestAnimationFrame(() => refitTerminal());
    return () => cancelAnimationFrame(raf);
  }, [settings.theme, settings.fontSize, refitTerminal]);

  // Keep global alt-screen dataset attribute synced for active pane TUI protection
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

  // Dismiss context menu on outside click
  useEffect(() => {
    if (!ctxMenu) return;
    const close = () => setCtxMenu(null);
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [ctxMenu]);

  // Keyboard shortcuts local to active pane (capture phase so xterm.js cannot swallow Escape / overlays)
  useEffect(() => {
    if (!isActive || !isTabVisible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      const inModal = e.target instanceof Element && Boolean(e.target.closest(".modal-backdrop"));
      if (inModal) return;

      if (e.ctrlKey && e.code === "Space") {
        e.preventDefault();
        e.stopPropagation();
        setAiBarOpen((v) => !v);
      } else if (e.altKey && e.key.toLowerCase() === "y" && errorFix?.auto_fix && document.body.dataset.altScreen !== "1") {
        e.preventDefault();
        e.stopPropagation();
        const fix = errorFix.auto_fix;
        cmdGenRef.current += 1;
        lastCmdRef.current = fix;
        setErrorFix(null);
        void (async () => {
          if (sessionIdRef.current) {
            await invoke("mark_pty_command_start", { sessionId: sessionIdRef.current });
          }
          await writeLineClearedCommand(fix, true);
        })();
        termRef.current?.focus();
      } else if ((e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === "f" && document.body.dataset.altScreen !== "1") || (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "f")) {
        e.preventDefault();
        e.stopPropagation();
        setSearchOpen((v) => !v);
      } else if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "o") {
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
          termRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [isActive, isTabVisible, ctxMenu, pendingPaste, aiBarOpen, pendingConfirm, errorFix, searchOpen, onOpenInspector]);

  // Initialize xterm.js + ConPTY/PTY session once per pane mount
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;
    let disposed = false;
    let unlistenData: (() => void) | null = null;
    let unlistenExit: (() => void) | null = null;

    const th = XTERM_THEMES[settings.theme];
    const term = new Terminal({
      fontFamily: "'Cascadia Code', 'JetBrains Mono', 'Fira Code', 'Consolas', monospace",
      fontSize: settings.fontSize,
      lineHeight: 1.24,
      cursorStyle: "block",
      cursorInactiveStyle: "none",
      cursorBlink: true,
      scrollback: 10000,
      allowProposedApi: true,
      theme: th,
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
    try {
      const webgl = new WebglAddon();
      webgl.onContextLoss(() => {
        try {
          webgl.dispose();
        } catch {}
      });
      term.loadAddon(webgl);
    } catch {
      // Canvas renderer fallback is automatic
    }
    fit.fit();
    term.focus();

    termRef.current = term;
    fitRef.current = fit;
    searchRef.current = search;

    const titleDisp = term.onTitleChange((title) => {
      if (!disposed) {
        onUpdatePane(pane.paneId, { shellTitle: title.trim() || undefined });
      }
    });
    const scrollDisp = term.onScroll(() => {
      if (!disposed) {
        const b = term.buffer.active;
        setScrolledUp(b.viewportY < b.baseY - 2);
      }
    });

    // Capture any native DOM paste events on xterm container/textarea so multi-line guard
    // applies uniformly and xterm never emits a duplicate second paste alongside Ctrl+V.
    let lastKeyPasteAt = 0;
    const onDomPaste = (ev: ClipboardEvent) => {
      ev.preventDefault();
      ev.stopImmediatePropagation();
      if (performance.now() - lastKeyPasteAt < 40) return;
      const text = ev.clipboardData?.getData("text/plain") || "";
      if (text) {
        void handlePasteText(text);
      }
    };
    el.addEventListener("paste", onDomPaste, true);

    // Smart terminal Copy/Paste + prevent UI shortcuts from leaking into ConPTY shell (TUI safe)
    term.attachCustomKeyEventHandler((ev: KeyboardEvent) => {
      if (ev.type !== "keydown") return true;
      const lower = ev.key.toLowerCase();
      const inAlt = term.buffer.active.type === "alternate";

      // Copy selection on Ctrl+C / Ctrl+Shift+C / Ctrl+Insert
      if ((ev.ctrlKey && !ev.altKey && lower === "c") || (ev.ctrlKey && !ev.altKey && ev.key === "Insert")) {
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
              .catch(() => {
                flashToast("Copy failed", 1500);
              });
          }
          return false;
        }
        return true;
      }

      // Paste cleanly on Ctrl+V / Ctrl+Shift+V / Shift+Insert
      if ((ev.ctrlKey && !ev.altKey && lower === "v") || (ev.shiftKey && !ev.ctrlKey && !ev.altKey && ev.key === "Insert")) {
        ev.preventDefault();
        ev.stopPropagation();
        if (!ev.repeat) {
          lastKeyPasteAt = performance.now();
          void pasteIntoPty();
        }
        return false;
      }

      // Scrollback paging via Shift+PageUp / Shift+PageDown
      if (ev.shiftKey && !ev.ctrlKey && !ev.altKey && (ev.key === "PageUp" || ev.key === "PageDown") && !inAlt) {
        term.scrollPages(ev.key === "PageUp" ? -1 : 1);
        return false;
      }

      // Block global & pane UI shortcuts from sending raw control bytes to the shell
      if (ev.key === "F1") return false;
      if (ev.ctrlKey && ev.code === "Space") return false;
      if (ev.ctrlKey && (ev.key === "Tab" || /^[1-9]$/.test(ev.key))) return false;
      // Preserve bare Ctrl+K / Ctrl+F / Ctrl+T when inside vim/nano/htop/fzf alternate screen
      if (ev.ctrlKey && !ev.shiftKey && !ev.altKey && CTRL_ISOLATED_KEYS.has(lower)) {
        if (inAlt && ["k", "f", "t"].includes(lower)) return true;
        return false;
      }
      if (ev.ctrlKey && !ev.shiftKey && !ev.altKey && ev.key === "-") {
        return false;
      }
      if (ev.ctrlKey && ev.shiftKey && !ev.altKey && ["d", "e", "w", "z", "m", "a", "o", "p", "f", "t", "=", "+"].includes(lower)) {
        return false;
      }
      if (ev.altKey && !ev.ctrlKey && (ev.key.startsWith("Arrow") || (lower === "y" && Boolean(errorFixRef.current?.auto_fix) && !inAlt))) {
        return false;
      }
      if (ev.altKey && ev.shiftKey && !ev.ctrlKey && ["-", "_", "=", "+"].includes(ev.key)) {
        return false;
      }
      return true;
    });

    // OSC 133 Shell Integration: exact prompt state, command output isolation & exit code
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
        onUpdatePane(pane.paneId, { lastExitCode: exitCode });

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
          setTimeout(() => {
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

    // OSC 9;9 (Windows PowerShell/CMD/GitBash) & OSC 7 (POSIX/Bash/Zsh) live CWD tracking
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
        if (/^\/[A-Za-z]:/.test(nextCwd)) {
          nextCwd = nextCwd.slice(1).replace(/\//g, "\\");
        } else {
          nextCwd = normalizeHostCwd(nextCwd);
        }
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

    // Direct authentic shell keystroke forwarding + targeted Built-in / Telemetry / NL intercept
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
          atPromptRef.current = false;
          promptAnchorRef.current = null;
          try {
            promptMarkerRef.current?.dispose();
          } catch {}
          promptMarkerRef.current = null;
          lastCmdRef.current = candidate;
          setErrorFix(null);
          void invoke("mark_pty_command_start", { sessionId: sid });
          void invoke("write_pty", { sessionId: sid, data });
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

    // Pre-register PTY event listeners BEFORE spawning so initial prompt & OSC 133;B bytes are never missed
    const preSessionId =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `sess_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

    lastPtySizeRef.current = { cols: term.cols, rows: term.rows };

    void (async () => {
      try {
        unlistenData = await listen<string>(`pty:data:${preSessionId}`, (ev) => {
          if (!disposed) {
            term.write(ev.payload, () => {
              const b = term.buffer.active;
              setScrolledUp(b.viewportY < b.baseY - 2);
            });
          }
        });
        unlistenExit = await listen<number>(`pty:exit:${preSessionId}`, (ev) => {
          if (!disposed) {
            term.writeln(`\r\n\x1b[90m[Process exited with code ${ev.payload}]\x1b[0m`);
            onUpdatePane(pane.paneId, { exited: true, lastExitCode: ev.payload });
          }
        });
        if (disposed) {
          unlistenData();
          unlistenExit();
          return;
        }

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
            if (!disposed && branch) {
              onUpdatePane(pane.paneId, { gitBranch: branch });
            }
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

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      ro.disconnect();
      el.removeEventListener("paste", onDomPaste, true);
      try {
        promptMarkerRef.current?.dispose();
      } catch {}
      promptMarkerRef.current = null;
      titleDisp.dispose();
      scrollDisp.dispose();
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
        // Keep backend's fail-closed `if ($?)` chain if provided; otherwise construct safely
        if (!cmd.includes("if ($?)")) {
          cmd = pendingConfirm.steps
            .map((s) => s.command)
            .reduce((acc, cur) => `${acc}; if ($?) { ${cur} }`);
        }
      } else {
        cmd = pendingConfirm.steps.map((s) => s.command).join(" && ");
      }
    } else {
      // Re-assess user-edited or single-step command via IPC before executing
      try {
        const assess = await invoke<{ allowed?: boolean; risk_level?: string; reason?: string }>("ipc_assess", {
          command: cmd,
          cwd: cwdRef.current,
          shell: dialectRef.current,
        });
        if (assess && (assess.allowed === false || assess.risk_level === "BLOCKED")) {
          flashToast(assess.reason || "Blocked by safety policy.", 3500);
          return;
        }
      } catch {}
    }
    cmdGenRef.current += 1;
    lastCmdRef.current = cmd;
    if (lastNlQueryRef.current) {
      pendingNlQueryRef.current = lastNlQueryRef.current;
    }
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

  return (
    <div
      className={`pane-wrapper ${isSplit ? "pane-split" : ""} ${isActive ? "pane-focused" : ""}`}
      onMouseDown={() => onFocus(pane.paneId)}
      onContextMenu={(e) => {
        e.preventDefault();
        onFocus(pane.paneId);
        const menuW = 215;
        const menuH = 290;
        const x = Math.min(e.clientX, window.innerWidth - menuW - 8);
        const y = Math.min(e.clientY, window.innerHeight - menuH - 8);
        setCtxMenu({ x, y });
      }}
    >
      {/* Split Pane Header — automatically appears when 2+ panes exist or zoomed */}
      {(isSplit || isZoomed) && (
        <div className="pane-header mono">
          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, overflow: "hidden" }}>
            <span
              style={{
                width: 6,
                height: 6,
                borderRadius: "50%",
                background: pane.exited ? "var(--danger)" : isActive ? "var(--accent)" : "var(--text-muted)",
                flexShrink: 0,
              }}
            />
            <span className="tab-badge">{pane.shortBadge}</span>
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={pane.cwd}>
              {shortFolder}
            </span>
            {pane.gitBranch && (
              <span style={{ color: "var(--info)", fontSize: 10.5, flexShrink: 0 }}>
                ({pane.gitBranch})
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
              title="Split Pane Right"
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
              title="Split Pane Down"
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
              title={isZoomed ? "Restore Split Panes (Ctrl+Shift+Z)" : "Maximize Pane (Ctrl+Shift+Z)"}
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
              title="Close Pane (Ctrl+Shift+W)"
            >
              <X size={13} />
            </button>
          </div>
        </div>
      )}

      {/* Non-blocking status pill */}
      {toast && (
        <div className="overlay-pill mono">
          <Sparkles size={12} style={{ color: "var(--accent)" }} />
          <span>{toast}</span>
        </div>
      )}

      {/* Search bar (Ctrl+F) */}
      {searchOpen && (
        <div
          className="overlay-bar"
          style={{
            position: "absolute",
            top: isSplit || isZoomed ? 33 : 8,
            right: 12,
            borderRadius: 6,
            border: "1px solid var(--border-strong)",
            width: 310,
            zIndex: 30,
          }}
        >
          <Search size={13} style={{ color: "var(--text-muted)" }} />
          <input
            autoFocus
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              if (e.target.value) searchRef.current?.findNext(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                if (e.shiftKey) searchRef.current?.findPrevious(searchQuery);
                else searchRef.current?.findNext(searchQuery);
              }
            }}
            placeholder="Find in terminal..."
            className="mono"
            style={{ flex: 1, background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 12 }}
          />
          <button type="button" className="icon-btn" onClick={() => setSearchOpen(false)}>
            <X size={12} />
          </button>
        </div>
      )}

      {/* Floating AI Command Bar (Ctrl+Space) */}
      {aiBarOpen && (
        <div
          className="overlay-bar mono"
          style={{
            position: "absolute",
            bottom: 14,
            left: "50%",
            transform: "translateX(-50%)",
            width: "min(620px, 92%)",
            borderRadius: 7,
            border: "1px solid var(--border-strong)",
            boxShadow: "0 12px 32px rgba(0,0,0,0.7)",
            zIndex: 35,
          }}
        >
          <Sparkles size={13} style={{ color: "var(--accent)", flexShrink: 0 }} />
          <input
            autoFocus
            value={aiBarQuery}
            onChange={(e) => setAiBarQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && aiBarQuery.trim()) {
                const q = aiBarQuery.trim();
                setAiBarQuery("");
                setAiBarOpen(false);
                void submitNaturalLanguage(q, false);
                termRef.current?.focus();
              }
            }}
            placeholder="Ask in plain English or open monitor (e.g. 'show c++ version', 'live ram')..."
            className="mono"
            style={{ flex: 1, background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 12.5 }}
          />
          <button type="button" className="icon-btn" onClick={() => setAiBarOpen(false)}>
            <X size={12} />
          </button>
        </div>
      )}

      {/* Zero-clipping padded outer wrapper + clean inner FitAddon mount */}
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
              setScrolledUp(false);
              termRef.current?.focus();
            }}
            style={{
              position: "absolute",
              right: 14,
              bottom: 12,
              zIndex: 28,
              boxShadow: "0 6px 18px rgba(0,0,0,0.65)",
            }}
          >
            <ArrowDown size={11} /> Jump to bottom
          </button>
        )}
      </div>

      {/* Exited Shell Restart Prompt */}
      {pane.exited && (
        <div className="overlay-bar mono">
          <span style={{ color: "var(--text-secondary)", fontSize: 12 }}>
            Shell exited (code {pane.lastExitCode ?? 0}).
          </span>
          <button
            type="button"
            className="action-chip primary"
            onClick={() => {
              onUpdatePane(pane.paneId, { exited: false, lastExitCode: null });
              resetSessionTracking();
              setRestartNonce((n) => n + 1);
            }}
          >
            <RotateCcw size={11} /> Restart Shell
          </button>
        </div>
      )}

      {/* Multi-line Safe Paste Guard Bar */}
      {pendingPaste !== null && (
        <div className="overlay-bar mono" style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <span style={{ color: "var(--warn)", fontSize: 11.5 }}>
              Multi-line paste ({pendingPaste.split(/\r?\n/).length} lines) — review before sending to shell:
            </span>
            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className="action-chip primary"
                onClick={() => {
                  const p = pendingPaste;
                  setPendingPaste(null);
                  void sendPastePayload(p);
                  termRef.current?.focus();
                }}
              >
                <Check size={11} /> Paste Safely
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
              maxHeight: 68,
              overflow: "auto",
              padding: "4px 6px",
              borderRadius: 4,
              background: "var(--bg-canvas)",
              border: "1px solid var(--border-hairline)",
              color: "var(--text-secondary)",
              fontSize: 11,
            }}
          >
            {pendingPaste.slice(0, 320)}
          </pre>
        </div>
      )}

      {/* Inline Caution / SLM / Clarification / Multi-Step Review Bar */}
      {pendingConfirm && (
        <div className="overlay-bar mono" style={{ flexDirection: "column", alignItems: "stretch", gap: 6 }}>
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
                  <span style={{ color: "var(--warn)" }}>[{st.order}/{pendingConfirm.steps.length} {st.risk_level}]</span>
                  <span style={{ color: "var(--text-primary)" }}>{st.command}</span>
                </div>
              ))}
            </div>
          )}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0, flex: 1 }}>
              <span
                style={{
                  fontSize: 10.5,
                  fontWeight: 700,
                  padding: "2px 6px",
                  borderRadius: 4,
                  background: pendingConfirm.risk_level === "DANGER" ? "var(--danger-dim)" : pendingConfirm.risk_level === "CAUTION" ? "var(--warn-dim)" : "var(--accent-dim)",
                  color: pendingConfirm.risk_level === "DANGER" ? "var(--danger)" : pendingConfirm.risk_level === "CAUTION" ? "var(--warn)" : "var(--accent)",
                }}
              >
                {pendingConfirm.risk_level}
              </span>
              <input
                value={pendingConfirm.command}
                onChange={(e) => setPendingConfirm({ ...pendingConfirm, command: e.target.value, is_multi_step: false })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleRunConfirmed();
                }}
                className="mono"
                style={{
                  flex: 1,
                  minWidth: 160,
                  background: "var(--bg-canvas)",
                  border: "1px solid var(--border-strong)",
                  borderRadius: 4,
                  padding: "3px 8px",
                  color: "var(--text-primary)",
                  fontSize: 12,
                }}
              />
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
              <button
                type="button"
                className="action-chip primary"
                disabled={!pendingConfirm.command.trim()}
                onClick={() => void handleRunConfirmed()}
              >
                <Play size={11} /> Run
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

      {/* Smart Error Fixer Bar */}
      {errorFix && !pendingConfirm && (
        <div className="overlay-bar mono">
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            <AlertTriangle size={14} style={{ color: "var(--warn)", flexShrink: 0 }} />
            <span style={{ color: "var(--text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {errorFix.root_cause}
            </span>
            {errorFix.auto_fix && (
              <code style={{ padding: "2px 6px", borderRadius: 4, background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", color: "var(--accent)" }}>
                {errorFix.auto_fix}
              </code>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            {errorFix.auto_fix && (
              <button
                type="button"
                className="action-chip primary"
                onClick={() => {
                  const fix = errorFix.auto_fix;
                  cmdGenRef.current += 1;
                  lastCmdRef.current = fix;
                  setErrorFix(null);
                  void (async () => {
                    if (sessionIdRef.current) {
                      await invoke("mark_pty_command_start", { sessionId: sessionIdRef.current });
                    }
                    await writeLineClearedCommand(fix, true);
                  })();
                  termRef.current?.focus();
                }}
              >
                <Check size={11} /> Apply Fix (Alt+Y)
              </button>
            )}
            <button type="button" className="icon-btn" onClick={() => setErrorFix(null)}>
              <X size={12} />
            </button>
          </div>
        </div>
      )}

      {/* Native Right-Click Context Menu */}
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
            <span className="tab-badge mono">Ctrl+C</span>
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
            <span className="tab-badge mono">Ctrl+V</span>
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
            <span className="tab-badge mono">Ctrl+Shift+D</span>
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
            <span className="tab-badge mono">Ctrl+Shift+E</span>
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
                <span className="tab-badge mono">Ctrl+Shift+Z</span>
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
                <span className="tab-badge mono">Ctrl+Shift+=</span>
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
            <span className="tab-badge mono">Ctrl+Shift+O</span>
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
              <span className="tab-badge mono">Ctrl+Shift+W</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
};
