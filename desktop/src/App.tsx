import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  Activity,
  Columns2,
  Cpu,
  LayoutGrid,
  Maximize2,
  Network,
  Palette,
  Rows2,
  TerminalSquare,
  ToggleLeft,
  XCircle,
} from "lucide-react";
import { CommandPalette, type PaletteAction } from "./components/CommandPalette";
import { LiveMonitorDrawer } from "./components/LiveMonitorDrawer";
import { ModelSetupToast } from "./components/ModelSetupToast";
import { OutputInspectorModal } from "./components/OutputInspectorModal";
import { SplitContainer } from "./components/SplitContainer";
import { StatusFooter } from "./components/StatusFooter";
import { TitleBar } from "./components/TitleBar";
import { pushTelemetry, setIpcStatus, setModelStatus } from "./stores/telemetryStore";
import type {
  AppSettings,
  IpcStatusResponse,
  ModelBootstrapState,
  MonitorTabId,
  PaneMeta,
  ShellProfile,
  TelemetrySnapshot,
  TerminalTab,
} from "./types";
import {
  collectPaneIds,
  computeLayout,
  equalizeTree,
  findAdjacentPane,
  removeLeafBalanced,
  splitLeafBalanced,
  updateSplitRatio,
} from "./utils/layoutEngine";
import { IS_MAC, fmtShortcut, isPrimaryMod } from "./utils/platform";

function uid(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

function quoteDroppedPath(rawPath: string, dialect: string, shellId?: string): string {
  const d = (dialect || "powershell").toLowerCase();
  const s = (shellId || "").toLowerCase();
  let pathVal = rawPath;
  if (s === "wsl" || s.startsWith("wsl:")) {
    const m = /^([a-zA-Z]):[\\/](.*)$/.exec(rawPath);
    pathVal = m ? `/mnt/${m[1].toLowerCase()}/${m[2].replace(/\\/g, "/")}` : rawPath.replace(/\\/g, "/");
  } else if (s === "gitbash") {
    const m = /^([a-zA-Z]):[\\/](.*)$/.exec(rawPath);
    pathVal = m ? `/${m[1].toLowerCase()}/${m[2].replace(/\\/g, "/")}` : rawPath.replace(/\\/g, "/");
  }
  if (d === "cmd") {
    return /[\s&^()%!|<>,;]/.test(pathVal) ? `"${pathVal.replace(/"/g, "")}"` : pathVal;
  }
  if (d === "bash" || d === "zsh" || d === "sh" || d === "fish") {
    return /^[A-Za-z0-9_./:-]+$/.test(pathVal) ? pathVal : `'${pathVal.replace(/'/g, "'\\''")}'`;
  }
  return /^[A-Za-z0-9_./:\\-]+$/.test(pathVal) ? pathVal : `'${pathVal.replace(/'/g, "''")}'`;
}

interface SavedTabEntry {
  shellId: string;
  cwd: string;
  customTitle?: string;
}

const SESSION_KEY = "neuroshell_term_session_v1";

const DEFAULT_SETTINGS: AppSettings = {
  theme: "obsidian",
  fontSize: 14,
  fontFamily: "'Cascadia Code', 'JetBrains Mono', 'Consolas', monospace",
  lineHeight: 1.28,
  cursorStyle: "bar",
  defaultShellId: "powershell",
  aiEnabled: true,
  drawerSide: "right",
  drawerSize: 380,
};

export const App: React.FC = () => {
  const [profiles, setProfiles] = useState<ShellProfile[]>([]);
  const [tabs, setTabs] = useState<TerminalTab[]>([]);
  const [activeTabId, setActiveTabId] = useState<string>("");
  const [panes, setPanes] = useState<Record<string, PaneMeta>>({});
  const [settings, setSettings] = useState<AppSettings>(() => {
    try {
      const saved = localStorage.getItem("neuroshell_term_settings");
      return saved ? { ...DEFAULT_SETTINGS, ...JSON.parse(saved) } : DEFAULT_SETTINGS;
    } catch {
      return DEFAULT_SETTINGS;
    }
  });
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [monitorTab, setMonitorTab] = useState<MonitorTabId>("ram");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [inspector, setInspector] = useState<{ command: string; output: string } | null>(null);
  const [isMaximized, setIsMaximized] = useState(false);
  const [maxInsetPx, setMaxInsetPx] = useState(8);
  const [focusNonce, setFocusNonce] = useState(0);
  const bumpFocus = useCallback(() => setFocusNonce((n) => n + 1), []);
  const [modelToastMinimized, setModelToastMinimized] = useState(false);
  const [readyFadeVisible, setReadyFadeVisible] = useState(false);

  const tabsRef = useRef<TerminalTab[]>(tabs);
  tabsRef.current = tabs;
  const panesRef = useRef<Record<string, PaneMeta>>(panes);
  panesRef.current = panes;
  const activeTabIdRef = useRef<string>(activeTabId);
  activeTabIdRef.current = activeTabId;

  // Sync theme attribute & persisted settings
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", settings.theme);
    try {
      localStorage.setItem("neuroshell_term_settings", JSON.stringify(settings));
    } catch {}
  }, [settings]);

  const makePaneMeta = useCallback(
    (shellId: string, cwd: string, profs: ShellProfile[]): PaneMeta => {
      const p = profs.find((x) => x.id === shellId) || profs[0];
      return {
        paneId: uid("pane"),
        shellId: p?.id || shellId,
        shellName: p?.name || "PowerShell",
        shortBadge: p?.short_badge || "PS",
        dialect: p?.dialect || "powershell",
        cwd,
        gitBranch: "",
        lastExitCode: null,
        lastDurationMs: null,
        hasUnreadActivity: false,
        lastCommand: "",
        exited: false,
      };
    },
    []
  );

  // Boot initial profiles, workspace cwd, telemetry store subscription & IPC status polling
  useEffect(() => {
    let mounted = true;
    void (async () => {
      const [profs, startCwd, initialSnap, status, bootStatus] = await Promise.all([
        invoke<ShellProfile[]>("list_shell_profiles"),
        invoke<string>("get_initial_cwd"),
        invoke<TelemetrySnapshot>("get_telemetry_snapshot").catch(() => null),
        invoke<IpcStatusResponse>("ipc_status").catch(() => null),
        invoke<ModelBootstrapState>("get_model_setup_status").catch(() => null),
      ]);
      if (!mounted) return;
      if (bootStatus) setModelStatus(bootStatus);
      setProfiles(profs);

      let restored = false;
      try {
        const rawSess = localStorage.getItem(SESSION_KEY);
        if (rawSess) {
          const savedTabs: SavedTabEntry[] = JSON.parse(rawSess);
          if (Array.isArray(savedTabs) && savedTabs.length > 0) {
            const nextPanes: Record<string, PaneMeta> = {};
            const nextTabs: TerminalTab[] = [];
            for (const entry of savedTabs.slice(0, 6)) {
              const sid = profs.some((p) => p.id === entry.shellId)
                ? entry.shellId
                : profs.find((p) => p.id === settings.defaultShellId)?.id || profs[0]?.id || "powershell";
              const meta = makePaneMeta(sid, entry.cwd || startCwd, profs);
              const tid = uid("tab");
              nextPanes[meta.paneId] = meta;
              nextTabs.push({
                id: tid,
                title: meta.shellName,
                customTitle: entry.customTitle,
                root: { type: "leaf", paneId: meta.paneId },
                activePaneId: meta.paneId,
                zoomedPaneId: null,
              });
            }
            if (nextTabs.length > 0) {
              setPanes(nextPanes);
              setTabs(nextTabs);
              setActiveTabId(nextTabs[0].id);
              restored = true;
            }
          }
        }
      } catch {}

      if (!restored) {
        const firstId = profs.find((p) => p.id === settings.defaultShellId)?.id || profs[0]?.id || "powershell";
        const meta = makePaneMeta(firstId, startCwd, profs);
        const tabId = uid("tab");
        setPanes({ [meta.paneId]: meta });
        setTabs([
          {
            id: tabId,
            title: meta.shellName,
            root: { type: "leaf", paneId: meta.paneId },
            activePaneId: meta.paneId,
            zoomedPaneId: null,
          },
        ]);
        setActiveTabId(tabId);
      }
      if (initialSnap) pushTelemetry(initialSnap, false);
      if (status) setIpcStatus(status);
    })();

    const unlistenPromise = listen<TelemetrySnapshot>("telemetry:snapshot", (ev) => {
      pushTelemetry(ev.payload, true);
    });

    let readyHideTimer: ReturnType<typeof setTimeout> | null = null;
    const unlistenModelPromise = listen<ModelBootstrapState>("model:status", (ev) => {
      if (!mounted) return;
      const st = ev.payload;
      setModelStatus(st);
      if (st.phase === "error") {
        setModelToastMinimized(false);
      }
      if (st.phase === "ready") {
        void invoke<IpcStatusResponse>("ipc_status")
          .then((ipc) => {
            if (mounted) setIpcStatus(ipc);
          })
          .catch(() => {});
        if (st.is_first_setup) {
          setModelToastMinimized(false);
          setReadyFadeVisible(true);
          if (readyHideTimer) clearTimeout(readyHideTimer);
          readyHideTimer = setTimeout(() => {
            if (mounted) setReadyFadeVisible(false);
          }, 4500);
        }
      }
    });

    const ipcTimer = setInterval(() => {
      void invoke<IpcStatusResponse>("ipc_status")
        .then((st) => {
          if (mounted) setIpcStatus(st);
        })
        .catch(() => {});
    }, 3500);

    const win = getCurrentWindow();
    const refreshInset = () => {
      void invoke<number>("get_maximized_frame_inset")
        .then((px) => {
          if (mounted && Number.isFinite(px) && px >= 0) setMaxInsetPx(px);
        })
        .catch(() => {});
    };
    refreshInset();
    void win.isMaximized().then((m) => {
      if (mounted) setIsMaximized(m);
    }).catch(() => {});
    const unlistenResizePromise = win.onResized(() => {
      refreshInset();
      void win.isMaximized().then((m) => {
        if (mounted) setIsMaximized(m);
      }).catch(() => {});
    });

    const unlistenDropPromise = win.onDragDropEvent((ev) => {
      if (ev.payload.type === "drop" && ev.payload.paths.length > 0) {
        const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
        const p = curTab ? panesRef.current[curTab.activePaneId] : undefined;
        if (p?.sessionId) {
          const formatted = ev.payload.paths.map((fp) => quoteDroppedPath(fp, p.dialect, p.shellId)).join(" ") + " ";
          void invoke("write_pty", { sessionId: p.sessionId, data: formatted });
          bumpFocus();
        }
      }
    });

    return () => {
      mounted = false;
      clearInterval(ipcTimer);
      if (readyHideTimer) clearTimeout(readyHideTimer);
      void unlistenPromise.then((fn) => fn());
      void unlistenModelPromise.then((fn) => fn());
      void unlistenResizePromise.then((fn) => fn());
      void unlistenDropPromise.then((fn) => fn());
    };
  }, []);

  const activeTab = useMemo(() => tabs.find((t) => t.id === activeTabId) || tabs[0], [tabs, activeTabId]);
  const activePane = activeTab ? panes[activeTab.activePaneId] : undefined;

  useEffect(() => {
    void invoke("telemetry_set_detailed", { enabled: drawerOpen }).catch(() => {});
  }, [drawerOpen]);

  // Clear unread badge on active pane when switching tabs
  useEffect(() => {
    if (!activeTab) return;
    const p = panesRef.current[activeTab.activePaneId];
    if (p?.hasUnreadActivity) {
      setPanes((prev) =>
        prev[activeTab.activePaneId]
          ? { ...prev, [activeTab.activePaneId]: { ...prev[activeTab.activePaneId], hasUnreadActivity: false } }
          : prev
      );
    }
  }, [activeTab?.id, activeTab?.activePaneId]);

  // Debounce session persistence (500ms)
  useEffect(() => {
    if (tabs.length === 0) return;
    const timer = window.setTimeout(() => {
      try {
        const payload: SavedTabEntry[] = tabs
          .map((t) => {
            const p = panes[t.activePaneId];
            if (!p) return null;
            return { shellId: p.shellId, cwd: p.cwd, customTitle: t.customTitle };
          })
          .filter(Boolean) as SavedTabEntry[];
        if (payload.length > 0) {
          localStorage.setItem(SESSION_KEY, JSON.stringify(payload));
        }
      } catch {}
    }, 500);
    return () => window.clearTimeout(timer);
  }, [tabs, panes]);

  const activePaneCount = useMemo(
    () => (activeTab ? collectPaneIds(activeTab.root).length : 1),
    [activeTab]
  );

  const handleNewTab = useCallback(
    (shellId?: string) => {
      const chosen = shellId || settings.defaultShellId || profiles[0]?.id || "powershell";
      const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
      const cwd = (curTab && panesRef.current[curTab.activePaneId]?.cwd) || "";
      const meta = makePaneMeta(chosen, cwd, profiles);
      const tabId = uid("tab");
      setPanes((prev) => ({ ...prev, [meta.paneId]: meta }));
      setTabs((prev) => [
        ...prev,
        {
          id: tabId,
          title: meta.shellName,
          root: { type: "leaf", paneId: meta.paneId },
          activePaneId: meta.paneId,
          zoomedPaneId: null,
        },
      ]);
      setActiveTabId(tabId);
    },
    [settings.defaultShellId, profiles, makePaneMeta]
  );

  const handleCloseTab = useCallback((tabId: string) => {
    const curTabs = tabsRef.current;
    if (curTabs.length <= 1) {
      void getCurrentWindow().close();
      return;
    }
    const idx = curTabs.findIndex((t) => t.id === tabId);
    const closing = idx >= 0 ? curTabs[idx] : undefined;
    const remaining = curTabs.filter((t) => t.id !== tabId);
    setTabs(remaining);
    if (closing) {
      const ids = collectPaneIds(closing.root);
      setPanes((pMap) => {
        const copy = { ...pMap };
        for (const id of ids) delete copy[id];
        return copy;
      });
    }
    if (activeTabIdRef.current === tabId && remaining.length > 0) {
      const nextTab = remaining[Math.min(Math.max(0, idx), remaining.length - 1)];
      setActiveTabId(nextTab.id);
    }
  }, []);

  const handleDuplicateTab = useCallback(
    (tabId: string) => {
      const srcTab = tabsRef.current.find((t) => t.id === tabId);
      const srcPane = srcTab ? panesRef.current[srcTab.activePaneId] : undefined;
      handleNewTab(srcPane?.shellId || settings.defaultShellId);
    },
    [handleNewTab, settings.defaultShellId]
  );

  const handleCloseOtherTabs = useCallback((keepTabId: string) => {
    const curTabs = tabsRef.current;
    const keep = curTabs.find((t) => t.id === keepTabId);
    if (!keep) return;
    const removeIds = curTabs.filter((t) => t.id !== keepTabId).flatMap((t) => collectPaneIds(t.root));
    setTabs([keep]);
    setPanes((pMap) => {
      const copy = { ...pMap };
      for (const id of removeIds) delete copy[id];
      return copy;
    });
    setActiveTabId(keep.id);
  }, []);

  const handleRenameTab = useCallback((tabId: string, name: string) => {
    setTabs((prev) =>
      prev.map((t) => (t.id === tabId ? { ...t, customTitle: name || undefined } : t))
    );
  }, []);

  const handleReorderTabs = useCallback((fromIdx: number, toIdx: number) => {
    setTabs((prev) => {
      if (fromIdx < 0 || toIdx < 0 || fromIdx >= prev.length || toIdx >= prev.length || fromIdx === toIdx) {
        return prev;
      }
      const next = [...prev];
      const [moved] = next.splice(fromIdx, 1);
      next.splice(toIdx, 0, moved);
      return next;
    });
  }, []);

  const handleSplitPane = useCallback(
    (targetPaneId: string, direction: "vertical" | "horizontal") => {
      const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
      if (!curTab) return;
      const srcPane = panesRef.current[targetPaneId] || panesRef.current[curTab.activePaneId];
      const meta = makePaneMeta(srcPane?.shellId || settings.defaultShellId, srcPane?.cwd || "", profiles);
      setPanes((prev) => ({ ...prev, [meta.paneId]: meta }));
      setTabs((prev) =>
        prev.map((t) =>
          t.id === curTab.id
            ? {
                ...t,
                root: splitLeafBalanced(t.root, targetPaneId, meta.paneId, direction, uid("split")),
                activePaneId: meta.paneId,
                zoomedPaneId: null,
              }
            : t
        )
      );
    },
    [makePaneMeta, settings.defaultShellId, profiles]
  );

  const handleSplit = useCallback(
    (direction: "vertical" | "horizontal") => {
      const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
      if (!curTab) return;
      handleSplitPane(curTab.activePaneId, direction);
    },
    [handleSplitPane]
  );

  const handleClosePane = useCallback(
    (targetPaneId: string) => {
      const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
      if (!curTab) return;
      const ids = collectPaneIds(curTab.root);
      if (ids.length <= 1) {
        handleCloseTab(curTab.id);
        return;
      }
      const nextRoot = removeLeafBalanced(curTab.root, targetPaneId);
      if (!nextRoot) return;
      const nextIds = collectPaneIds(nextRoot);
      const removedIdx = ids.indexOf(targetPaneId);
      const fallbackActive =
        curTab.activePaneId === targetPaneId
          ? nextIds[Math.min(Math.max(0, removedIdx - 1), nextIds.length - 1)]
          : curTab.activePaneId;

      setPanes((prev) => {
        const copy = { ...prev };
        delete copy[targetPaneId];
        return copy;
      });
      setTabs((prev) =>
        prev.map((t) =>
          t.id === curTab.id
            ? {
                ...t,
                root: nextRoot,
                activePaneId: fallbackActive,
                zoomedPaneId: t.zoomedPaneId === targetPaneId ? null : t.zoomedPaneId,
              }
            : t
        )
      );
    },
    [handleCloseTab]
  );

  const handleToggleZoom = useCallback((paneId: string) => {
    const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
    if (!curTab) return;
    setTabs((prev) =>
      prev.map((t) =>
        t.id === curTab.id
          ? { ...t, zoomedPaneId: t.zoomedPaneId === paneId ? null : paneId, activePaneId: paneId }
          : t
      )
    );
  }, []);

  const handleEqualizePanes = useCallback(() => {
    const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
    if (!curTab) return;
    setTabs((prev) =>
      prev.map((t) =>
        t.id === curTab.id ? { ...t, root: equalizeTree(t.root), zoomedPaneId: null } : t
      )
    );
  }, []);

  const handleNavigatePane = useCallback((dir: "left" | "right" | "up" | "down") => {
    const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current) || tabsRef.current[0];
    if (!curTab || curTab.zoomedPaneId) return;
    const layout = computeLayout(curTab.root, null);
    const next = findAdjacentPane(layout.panes, curTab.activePaneId, dir);
    if (next) {
      setTabs((prev) =>
        prev.map((t) => (t.id === curTab.id ? { ...t, activePaneId: next } : t))
      );
    }
  }, []);

  const handleUpdatePane = useCallback((paneId: string, patch: Partial<PaneMeta>) => {
    setPanes((prev) => (prev[paneId] ? { ...prev, [paneId]: { ...prev[paneId], ...patch } } : prev));
  }, []);

  const handleFocusPane = useCallback((paneId: string) => {
    const owner = tabsRef.current.find((t) => collectPaneIds(t.root).includes(paneId));
    if (!owner) return;
    if (owner.id !== activeTabIdRef.current) {
      setActiveTabId(owner.id);
    }
    if (owner.activePaneId !== paneId) {
      setTabs((prev) =>
        prev.map((t) => (t.id === owner.id ? { ...t, activePaneId: paneId } : t))
      );
    }
  }, []);

  const handleUpdateRatio = useCallback((tabId: string, splitId: string, ratio: number) => {
    setTabs((prev) =>
      prev.map((t) => (t.id === tabId ? { ...t, root: updateSplitRatio(t.root, splitId, ratio) } : t))
    );
  }, []);

  const handleSelectTab = useCallback(
    (tabId: string) => {
      setActiveTabId(tabId);
      bumpFocus();
    },
    [bumpFocus]
  );

  const handleToggleAi = useCallback(() => {
    setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled }));
    bumpFocus();
  }, [bumpFocus]);

  const handleToggleDrawer = useCallback(() => {
    setDrawerOpen((v) => !v);
    bumpFocus();
  }, [bumpFocus]);

  const handleCloseDrawer = useCallback(() => {
    setDrawerOpen(false);
    bumpFocus();
  }, [bumpFocus]);

  const handleUpdateSettings = useCallback(
    (patch: Partial<AppSettings>) => {
      setSettings((s) => ({ ...s, ...patch }));
      bumpFocus();
    },
    [bumpFocus]
  );

  const openMonitorTab = useCallback((tab: MonitorTabId) => {
    setMonitorTab(tab);
    setDrawerOpen(true);
  }, []);

  const handleOpenInspector = useCallback((command: string, output: string) => {
    setInspector({ command, output });
  }, []);

  const handleSetTheme = useCallback((theme: AppSettings["theme"]) => {
    setSettings((s) => ({ ...s, theme }));
  }, []);

  useEffect(() => {
    if (!paletteOpen && !inspector) {
      bumpFocus();
    }
  }, [paletteOpen, inspector, bumpFocus]);

  // Global keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const targetEl = e.target as HTMLElement | null;
      const inUiInput = Boolean(
        targetEl &&
          (targetEl.tagName === "INPUT" || targetEl.tagName === "TEXTAREA" || targetEl.isContentEditable) &&
          !targetEl.classList.contains("xterm-helper-textarea")
      );
      const lower = e.key.toLowerCase();
      const inAlt = document.body.dataset.altScreen === "1";
      const mod = isPrimaryMod(e);
      if (
        (mod && e.shiftKey && !e.altKey && lower === "p") ||
        (mod && !e.shiftKey && !e.altKey && lower === "k" && !inAlt) ||
        e.key === "F1"
      ) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (inUiInput || paletteOpen || inspector) {
        return;
      }
      if (IS_MAC && mod && !e.shiftKey && !e.altKey && lower === "q") {
        e.preventDefault();
        void getCurrentWindow().close();
      } else if (
        (mod && e.shiftKey && !e.altKey && lower === "t") ||
        (mod && !e.shiftKey && !e.altKey && lower === "t" && !inAlt)
      ) {
        e.preventDefault();
        handleNewTab();
      } else if (e.ctrlKey && e.key === "Tab" && tabsRef.current.length > 1) {
        e.preventDefault();
        const curTabs = tabsRef.current;
        const curIdx = curTabs.findIndex((t) => t.id === activeTabIdRef.current);
        const delta = e.shiftKey ? -1 : 1;
        const nextIdx = (curIdx + delta + curTabs.length) % curTabs.length;
        setActiveTabId(curTabs[nextIdx].id);
      } else if (mod && !e.shiftKey && !e.altKey && /^[1-9]$/.test(e.key)) {
        const idx = Number.parseInt(e.key, 10) - 1;
        if (idx < tabsRef.current.length) {
          e.preventDefault();
          setActiveTabId(tabsRef.current[idx].id);
        }
      } else if (mod && e.shiftKey && !e.altKey && lower === "d") {
        e.preventDefault();
        handleSplit("vertical");
      } else if (mod && e.shiftKey && !e.altKey && lower === "e") {
        e.preventDefault();
        handleSplit("horizontal");
      } else if (mod && e.shiftKey && !e.altKey && lower === "w") {
        e.preventDefault();
        const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current);
        if (curTab) handleClosePane(curTab.activePaneId);
      } else if (mod && e.shiftKey && !e.altKey && lower === "z") {
        e.preventDefault();
        const curTab = tabsRef.current.find((t) => t.id === activeTabIdRef.current);
        if (curTab) handleToggleZoom(curTab.activePaneId);
      } else if (mod && e.shiftKey && !e.altKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        handleEqualizePanes();
      } else if (e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        handleSplit("vertical");
      } else if (e.altKey && e.shiftKey && !e.ctrlKey && !e.metaKey && (e.key === "-" || e.key === "_")) {
        e.preventDefault();
        handleSplit("horizontal");
      } else if (mod && e.shiftKey && !e.altKey && lower === "m") {
        e.preventDefault();
        setDrawerOpen((v) => !v);
      } else if (mod && e.shiftKey && !e.altKey && lower === "a") {
        e.preventDefault();
        setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled }));
      } else if (mod && !e.shiftKey && !e.altKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: Math.min(24, s.fontSize + 1) }));
      } else if (mod && !e.shiftKey && !e.altKey && e.key === "-") {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: Math.max(10, s.fontSize - 1) }));
      } else if (mod && !e.shiftKey && !e.altKey && e.key === "0") {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: 14 }));
      } else if (e.altKey && !e.ctrlKey && !e.metaKey && e.key === "ArrowLeft") {
        e.preventDefault();
        handleNavigatePane("left");
      } else if (e.altKey && !e.ctrlKey && !e.metaKey && e.key === "ArrowRight") {
        e.preventDefault();
        handleNavigatePane("right");
      } else if (e.altKey && !e.ctrlKey && !e.metaKey && e.key === "ArrowUp") {
        e.preventDefault();
        handleNavigatePane("up");
      } else if (e.altKey && !e.ctrlKey && !e.metaKey && e.key === "ArrowDown") {
        e.preventDefault();
        handleNavigatePane("down");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    paletteOpen,
    inspector,
    handleNewTab,
    handleSplit,
    handleClosePane,
    handleToggleZoom,
    handleEqualizePanes,
    handleNavigatePane,
  ]);

  const paletteActions: PaletteAction[] = useMemo(
    () => [
      ...profiles.map((p) => ({
        id: `new_${p.id}`,
        category: "Shells",
        label: `New Tab: ${p.name}`,
        icon: <TerminalSquare size={13} />,
        run: () => handleNewTab(p.id),
      })),
      {
        id: "split_v",
        category: "Panes",
        label: "Split Pane Right",
        shortcut: fmtShortcut("Ctrl+Shift+D"),
        icon: <Columns2 size={13} />,
        run: () => handleSplit("vertical"),
      },
      {
        id: "split_h",
        category: "Panes",
        label: "Split Pane Down",
        shortcut: fmtShortcut("Ctrl+Shift+E"),
        icon: <Rows2 size={13} />,
        run: () => handleSplit("horizontal"),
      },
      {
        id: "zoom_pane",
        category: "Panes",
        label: "Toggle Maximize Active Pane",
        shortcut: fmtShortcut("Ctrl+Shift+Z"),
        icon: <Maximize2 size={13} />,
        run: () => {
          const cur = tabsRef.current.find((t) => t.id === activeTabIdRef.current);
          if (cur) handleToggleZoom(cur.activePaneId);
        },
      },
      {
        id: "eq_panes",
        category: "Panes",
        label: "Balance Split Panes Evenly",
        shortcut: fmtShortcut("Ctrl+Shift+="),
        icon: <LayoutGrid size={13} />,
        run: handleEqualizePanes,
      },
      {
        id: "close_pane",
        category: "Panes",
        label: "Close Active Pane",
        shortcut: fmtShortcut("Ctrl+Shift+W"),
        icon: <XCircle size={13} />,
        run: () => {
          const cur = tabsRef.current.find((t) => t.id === activeTabIdRef.current);
          if (cur) handleClosePane(cur.activePaneId);
        },
      },
      {
        id: "mon_ram",
        category: "Monitoring",
        label: "Telemetry: RAM & Top Processes",
        shortcut: fmtShortcut("Ctrl+Shift+M"),
        icon: <Activity size={13} />,
        run: () => openMonitorTab("ram"),
      },
      {
        id: "mon_cpu",
        category: "Monitoring",
        label: "Telemetry: CPU Per-Core",
        icon: <Cpu size={13} />,
        run: () => openMonitorTab("cpu"),
      },
      {
        id: "mon_ports",
        category: "Monitoring",
        label: "Telemetry: Open Ports & Network",
        icon: <Network size={13} />,
        run: () => openMonitorTab("ports"),
      },
      {
        id: "toggle_ai",
        category: "AI",
        label: settings.aiEnabled ? "Switch to Raw Shell Mode" : "Enable Smart AI Mode",
        shortcut: fmtShortcut("Ctrl+Shift+A"),
        icon: <ToggleLeft size={13} />,
        run: () => setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled })),
      },
      {
        id: "theme_obs",
        category: "Appearance",
        label: "Theme: Obsidian",
        icon: <Palette size={13} />,
        run: () => setSettings((s) => ({ ...s, theme: "obsidian" })),
      },
      {
        id: "theme_pitch",
        category: "Appearance",
        label: "Theme: Pitch (OLED)",
        icon: <Palette size={13} />,
        run: () => setSettings((s) => ({ ...s, theme: "pitch" })),
      },
      {
        id: "theme_slate",
        category: "Appearance",
        label: "Theme: Slate",
        icon: <Palette size={13} />,
        run: () => setSettings((s) => ({ ...s, theme: "slate" })),
      },
      {
        id: "theme_phos",
        category: "Appearance",
        label: "Theme: Phosphor",
        icon: <Palette size={13} />,
        run: () => setSettings((s) => ({ ...s, theme: "phosphor" })),
      },
    ],
    [
      profiles,
      handleNewTab,
      handleSplit,
      handleToggleZoom,
      handleEqualizePanes,
      handleClosePane,
      openMonitorTab,
      settings.aiEnabled,
    ]
  );

  return (
    <div
      className={`app-shell ${isMaximized ? "maximized" : ""}`}
      style={
        isMaximized && maxInsetPx > 0
          ? { padding: `${Math.ceil(maxInsetPx / (window.devicePixelRatio || 1))}px` }
          : undefined
      }
    >
      <TitleBar
        tabs={tabs}
        activeTabId={activeTabId}
        panes={panes}
        paneCount={activePaneCount}
        profiles={profiles}
        settings={settings}
        drawerOpen={drawerOpen}
        isMaximized={isMaximized}
        onSelectTab={handleSelectTab}
        onNewTab={handleNewTab}
        onCloseTab={handleCloseTab}
        onDuplicateTab={handleDuplicateTab}
        onCloseOtherTabs={handleCloseOtherTabs}
        onRenameTab={handleRenameTab}
        onReorderTabs={handleReorderTabs}
        onSplit={handleSplit}
        onEqualize={handleEqualizePanes}
        onToggleAi={handleToggleAi}
        onToggleDrawer={handleToggleDrawer}
        onUpdateSettings={handleUpdateSettings}
      />

      <div className={`workspace-body ${settings.drawerSide === "bottom" ? "bottom-drawer" : ""}`}>
        <div className="terminal-stage">
          {tabs.map((tab) => {
            const visible = tab.id === activeTabId;
            return (
              <div
                key={tab.id}
                style={{
                  display: visible ? "flex" : "none",
                  width: "100%",
                  height: "100%",
                }}
              >
                <SplitContainer
                  node={tab.root}
                  panes={panes}
                  activePaneId={tab.activePaneId}
                  zoomedPaneId={tab.zoomedPaneId}
                  isTabVisible={visible}
                  focusNonce={focusNonce}
                  settings={settings}
                  onFocusPane={handleFocusPane}
                  onUpdatePane={handleUpdatePane}
                  onUpdateRatio={(splitId, ratio) => handleUpdateRatio(tab.id, splitId, ratio)}
                  onSplitPane={handleSplitPane}
                  onClosePane={handleClosePane}
                  onToggleZoom={handleToggleZoom}
                  onEqualizePanes={handleEqualizePanes}
                  onOpenMonitor={openMonitorTab}
                  onOpenInspector={handleOpenInspector}
                  onSetTheme={handleSetTheme}
                />
              </div>
            );
          })}
        </div>

        {drawerOpen && (
          <LiveMonitorDrawer
            activeTab={monitorTab}
            drawerSide={settings.drawerSide}
            drawerSize={settings.drawerSize}
            onSelectTab={setMonitorTab}
            onToggleDock={() =>
              setSettings((s) => ({
                ...s,
                drawerSide: s.drawerSide === "right" ? "bottom" : "right",
                drawerSize: s.drawerSide === "right" ? 280 : 380,
              }))
            }
            onResizeDrawer={(nextSize) => setSettings((s) => ({ ...s, drawerSize: nextSize }))}
            onClose={handleCloseDrawer}
          />
        )}
      </div>

      <StatusFooter
        pane={activePane}
        paneCount={activePaneCount}
        aiEnabled={settings.aiEnabled}
        onEqualizePanes={handleEqualizePanes}
        onOpenMonitor={openMonitorTab}
        onOpenPalette={() => setPaletteOpen(true)}
        onToggleModelToast={() => setModelToastMinimized((v) => !v)}
      />

      <ModelSetupToast
        minimized={modelToastMinimized}
        readyFadeVisible={readyFadeVisible}
        onMinimize={() => setModelToastMinimized(true)}
        onRetry={() => {
          setModelToastMinimized(false);
          void invoke("retry_model_setup").catch(() => {});
        }}
      />

      {paletteOpen && (
        <CommandPalette
          actions={paletteActions}
          onClose={() => {
            setPaletteOpen(false);
            bumpFocus();
          }}
        />
      )}

      {inspector && (
        <OutputInspectorModal
          command={inspector.command}
          output={inspector.output}
          onClose={() => setInspector(null)}
        />
      )}
    </div>
  );
};
