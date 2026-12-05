import React, { useCallback, useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { CommandPalette, type PaletteAction } from "./components/CommandPalette";
import { LiveMonitorDrawer } from "./components/LiveMonitorDrawer";
import { ModelSetupToast } from "./components/ModelSetupToast";
import { OutputInspectorModal } from "./components/OutputInspectorModal";
import { SplitContainer } from "./components/SplitContainer";
import { StatusFooter } from "./components/StatusFooter";
import { TitleBar } from "./components/TitleBar";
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
  removeLeafFromTree,
  splitLeafBalanced,
  updateSplitRatio,
} from "./utils/layoutEngine";

function uid(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

function quoteDroppedPath(rawPath: string, dialect: string, shellId?: string): string {
  const d = (dialect || "powershell").toLowerCase();
  const s = (shellId || "").toLowerCase();
  let pathVal = rawPath;
  if (s === "wsl" || s.startsWith("wsl:")) {
    const m = /^([a-zA-Z]):[\\/](.*)$/.exec(rawPath);
    if (m) {
      pathVal = `/mnt/${m[1].toLowerCase()}/${m[2].replace(/\\/g, "/")}`;
    } else {
      pathVal = rawPath.replace(/\\/g, "/");
    }
  } else if (s === "gitbash") {
    const m = /^([a-zA-Z]):[\\/](.*)$/.exec(rawPath);
    if (m) {
      pathVal = `/${m[1].toLowerCase()}/${m[2].replace(/\\/g, "/")}`;
    } else {
      pathVal = rawPath.replace(/\\/g, "/");
    }
  }
  if (d === "cmd") {
    return /[\s&^()%!|<>]/.test(pathVal) ? `"${pathVal.replace(/"/g, "")}"` : pathVal;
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
  defaultShellId: "powershell",
  aiEnabled: true,
  drawerSide: "right",
  drawerSize: 400,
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
  const [telemetry, setTelemetry] = useState<TelemetrySnapshot | null>(null);
  const [cpuHistory, setCpuHistory] = useState<number[]>([]);
  const [ramHistory, setRamHistory] = useState<number[]>([]);
  const [rxHistory, setRxHistory] = useState<number[]>([]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [monitorTab, setMonitorTab] = useState<MonitorTabId>("ram");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [inspector, setInspector] = useState<{ command: string; output: string } | null>(null);
  const [isMaximized, setIsMaximized] = useState(false);
  const [maxInsetPx, setMaxInsetPx] = useState(8);
  const [focusNonce, setFocusNonce] = useState(0);
  const bumpFocus = useCallback(() => setFocusNonce((n) => n + 1), []);
  const [ipcStatus, setIpcStatus] = useState<IpcStatusResponse>({
    connected: false,
    status: "warming",
    provider: "local",
    model: "Model Loading...",
    edition: "standard",
  });
  const [modelStatus, setModelStatus] = useState<ModelBootstrapState | null>(null);
  const [modelToastMinimized, setModelToastMinimized] = useState(false);
  const [readyFadeVisible, setReadyFadeVisible] = useState(false);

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
        lastCommand: "",
        exited: false,
      };
    },
    []
  );

  // Boot initial profiles, workspace cwd, first tab, telemetry stream & IPC status polling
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
      if (initialSnap) setTelemetry(initialSnap);
      if (status) setIpcStatus(status);
    })();

    const unlistenPromise = listen<TelemetrySnapshot>("telemetry:snapshot", (ev) => {
      const snap = ev.payload;
      setTelemetry(snap);
      setCpuHistory((prev) => [...prev.slice(-59), snap.cpu_total_pct]);
      setRamHistory((prev) => [...prev.slice(-59), snap.ram_pct]);
      setRxHistory((prev) => [...prev.slice(-59), snap.net_rx_bytes_sec]);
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
    void invoke<number>("get_maximized_frame_inset")
      .then((px) => {
        if (mounted && Number.isFinite(px) && px >= 0) setMaxInsetPx(px);
      })
      .catch(() => {});
    void win.isMaximized().then((m) => {
      if (mounted) setIsMaximized(m);
    }).catch(() => {});
    const unlistenResizePromise = win.onResized(() => {
      void win.isMaximized().then((m) => {
        if (mounted) setIsMaximized(m);
      }).catch(() => {});
    });

    const unlistenDropPromise = win.onDragDropEvent((ev) => {
      if (ev.payload.type === "drop" && ev.payload.paths.length > 0) {
        const p = activePaneRef.current;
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
  const activePaneRef = React.useRef<PaneMeta | undefined>(activePane);
  activePaneRef.current = activePane;

  // Throttle Rust telemetry process enumeration when Live Monitor Drawer is collapsed
  useEffect(() => {
    void invoke("telemetry_set_detailed", { enabled: drawerOpen }).catch(() => {});
  }, [drawerOpen]);

  // Persist open tab workspaces across app restarts
  useEffect(() => {
    if (tabs.length === 0) return;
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
  }, [tabs, panes]);
  const activePaneCount = useMemo(
    () => (activeTab ? collectPaneIds(activeTab.root).length : 1),
    [activeTab]
  );

  const handleNewTab = useCallback(
    (shellId?: string) => {
      const chosen = shellId || settings.defaultShellId || profiles[0]?.id || "powershell";
      const cwd = activePane?.cwd || "";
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
    [settings.defaultShellId, profiles, activePane?.cwd, makePaneMeta]
  );

  const handleCloseTab = useCallback(
    (tabId: string) => {
      if (tabs.length <= 1) {
        void getCurrentWindow().close();
        return;
      }
      const idx = tabs.findIndex((t) => t.id === tabId);
      const closing = idx >= 0 ? tabs[idx] : undefined;
      const remaining = tabs.filter((t) => t.id !== tabId);
      setTabs(remaining);
      if (closing) {
        const ids = collectPaneIds(closing.root);
        setPanes((pMap) => {
          const copy = { ...pMap };
          for (const id of ids) delete copy[id];
          return copy;
        });
      }
      if (activeTabId === tabId && remaining.length > 0) {
        const nextTab = remaining[Math.min(Math.max(0, idx), remaining.length - 1)];
        setActiveTabId(nextTab.id);
      }
    },
    [tabs, activeTabId]
  );

  const handleDuplicateTab = useCallback(
    (tabId: string) => {
      const srcTab = tabs.find((t) => t.id === tabId);
      const srcPane = srcTab ? panes[srcTab.activePaneId] : undefined;
      handleNewTab(srcPane?.shellId || settings.defaultShellId);
    },
    [tabs, panes, handleNewTab, settings.defaultShellId]
  );

  const handleCloseOtherTabs = useCallback((keepTabId: string) => {
    setTabs((prev) => {
      const keep = prev.find((t) => t.id === keepTabId);
      if (!keep) return prev;
      const removeIds = prev.filter((t) => t.id !== keepTabId).flatMap((t) => collectPaneIds(t.root));
      setPanes((pMap) => {
        const copy = { ...pMap };
        for (const id of removeIds) delete copy[id];
        return copy;
      });
      setActiveTabId(keep.id);
      return [keep];
    });
  }, []);

  const handleRenameTab = useCallback((tabId: string, name: string) => {
    setTabs((prev) =>
      prev.map((t) => (t.id === tabId ? { ...t, customTitle: name || undefined } : t))
    );
  }, []);

  const handleSplitPane = useCallback(
    (targetPaneId: string, direction: "vertical" | "horizontal") => {
      if (!activeTab) return;
      const srcPane = panes[targetPaneId] || panes[activeTab.activePaneId];
      const meta = makePaneMeta(srcPane?.shellId || settings.defaultShellId, srcPane?.cwd || "", profiles);
      setPanes((prev) => ({ ...prev, [meta.paneId]: meta }));
      setTabs((prev) =>
        prev.map((t) =>
          t.id === activeTab.id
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
    [activeTab, panes, makePaneMeta, settings.defaultShellId, profiles]
  );

  const handleSplit = useCallback(
    (direction: "vertical" | "horizontal") => {
      if (!activeTab) return;
      handleSplitPane(activeTab.activePaneId, direction);
    },
    [activeTab, handleSplitPane]
  );

  const handleClosePane = useCallback(
    (targetPaneId: string) => {
      if (!activeTab) return;
      const ids = collectPaneIds(activeTab.root);
      if (ids.length <= 1) {
        handleCloseTab(activeTab.id);
        return;
      }
      const nextRoot = removeLeafFromTree(activeTab.root, targetPaneId);
      if (!nextRoot) return;
      const nextIds = collectPaneIds(nextRoot);
      const removedIdx = ids.indexOf(targetPaneId);
      const fallbackActive =
        activeTab.activePaneId === targetPaneId
          ? nextIds[Math.min(Math.max(0, removedIdx - 1), nextIds.length - 1)]
          : activeTab.activePaneId;

      setPanes((prev) => {
        const copy = { ...prev };
        delete copy[targetPaneId];
        return copy;
      });
      setTabs((prev) =>
        prev.map((t) =>
          t.id === activeTab.id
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
    [activeTab, handleCloseTab]
  );

  const handleToggleZoom = useCallback(
    (paneId: string) => {
      if (!activeTab) return;
      setTabs((prev) =>
        prev.map((t) =>
          t.id === activeTab.id
            ? { ...t, zoomedPaneId: t.zoomedPaneId === paneId ? null : paneId, activePaneId: paneId }
            : t
        )
      );
    },
    [activeTab]
  );

  const handleEqualizePanes = useCallback(() => {
    if (!activeTab) return;
    setTabs((prev) =>
      prev.map((t) =>
        t.id === activeTab.id ? { ...t, root: equalizeTree(t.root), zoomedPaneId: null } : t
      )
    );
  }, [activeTab]);

  const handleNavigatePane = useCallback(
    (dir: "left" | "right" | "up" | "down") => {
      if (!activeTab || activeTab.zoomedPaneId) return;
      const layout = computeLayout(activeTab.root, null);
      const next = findAdjacentPane(layout.panes, activeTab.activePaneId, dir);
      if (next) {
        setTabs((prev) =>
          prev.map((t) => (t.id === activeTab.id ? { ...t, activePaneId: next } : t))
        );
      }
    },
    [activeTab]
  );

  const handleUpdatePane = useCallback((paneId: string, patch: Partial<PaneMeta>) => {
    setPanes((prev) => (prev[paneId] ? { ...prev, [paneId]: { ...prev[paneId], ...patch } } : prev));
  }, []);

  const handleFocusPane = useCallback(
    (paneId: string) => {
      const owner = tabs.find((t) => collectPaneIds(t.root).includes(paneId));
      if (!owner) return;
      if (owner.id !== activeTabId) {
        setActiveTabId(owner.id);
      }
      if (owner.activePaneId !== paneId) {
        setTabs((prev) =>
          prev.map((t) => (t.id === owner.id ? { ...t, activePaneId: paneId } : t))
        );
      }
    },
    [tabs, activeTabId]
  );

  const openMonitorTab = useCallback((tab: MonitorTabId) => {
    setMonitorTab(tab);
    setDrawerOpen(true);
  }, []);

  // Return keyboard focus smoothly to the active terminal pane whenever modal chrome closes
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
      if (
        (e.ctrlKey && e.shiftKey && !e.altKey && lower === "p") ||
        (e.ctrlKey && !e.shiftKey && lower === "k" && !inAlt) ||
        e.key === "F1"
      ) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (inUiInput || paletteOpen || inspector) {
        return;
      }
      if (
        (e.ctrlKey && e.shiftKey && !e.altKey && lower === "t") ||
        (e.ctrlKey && !e.shiftKey && !e.altKey && lower === "t" && !inAlt)
      ) {
        e.preventDefault();
        handleNewTab();
      } else if (e.ctrlKey && e.key === "Tab" && tabs.length > 1) {
        e.preventDefault();
        const curIdx = tabs.findIndex((t) => t.id === activeTabId);
        const delta = e.shiftKey ? -1 : 1;
        const nextIdx = (curIdx + delta + tabs.length) % tabs.length;
        setActiveTabId(tabs[nextIdx].id);
      } else if (e.ctrlKey && !e.shiftKey && !e.altKey && /^[1-9]$/.test(e.key)) {
        const idx = Number.parseInt(e.key, 10) - 1;
        if (idx < tabs.length) {
          e.preventDefault();
          setActiveTabId(tabs[idx].id);
        }
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "d") {
        e.preventDefault();
        handleSplit("vertical");
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "e") {
        e.preventDefault();
        handleSplit("horizontal");
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "w") {
        e.preventDefault();
        if (activeTab) handleClosePane(activeTab.activePaneId);
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "z") {
        e.preventDefault();
        if (activeTab) handleToggleZoom(activeTab.activePaneId);
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        handleEqualizePanes();
      } else if (e.altKey && e.shiftKey && !e.ctrlKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        handleSplit("vertical");
      } else if (e.altKey && e.shiftKey && !e.ctrlKey && (e.key === "-" || e.key === "_")) {
        e.preventDefault();
        handleSplit("horizontal");
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "m") {
        e.preventDefault();
        setDrawerOpen((v) => !v);
      } else if (e.ctrlKey && e.shiftKey && !e.altKey && lower === "a") {
        e.preventDefault();
        setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled }));
      } else if (e.ctrlKey && !e.shiftKey && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: Math.min(24, s.fontSize + 1) }));
      } else if (e.ctrlKey && !e.shiftKey && e.key === "-") {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: Math.max(10, s.fontSize - 1) }));
      } else if (e.ctrlKey && !e.shiftKey && e.key === "0") {
        e.preventDefault();
        setSettings((s) => ({ ...s, fontSize: 14 }));
      } else if (e.altKey && !e.ctrlKey && e.key === "ArrowLeft") {
        e.preventDefault();
        handleNavigatePane("left");
      } else if (e.altKey && !e.ctrlKey && e.key === "ArrowRight") {
        e.preventDefault();
        handleNavigatePane("right");
      } else if (e.altKey && !e.ctrlKey && e.key === "ArrowUp") {
        e.preventDefault();
        handleNavigatePane("up");
      } else if (e.altKey && !e.ctrlKey && e.key === "ArrowDown") {
        e.preventDefault();
        handleNavigatePane("down");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    tabs,
    activeTab,
    activeTabId,
    paletteOpen,
    inspector,
    handleNewTab,
    handleSplit,
    handleClosePane,
    handleToggleZoom,
    handleEqualizePanes,
    handleNavigatePane,
  ]);

  const paletteActions: PaletteAction[] = useMemo(() => {
    const list: PaletteAction[] = [
      ...profiles.map((p) => ({
        id: `new_${p.id}`,
        label: `New Tab: ${p.name}`,
        run: () => handleNewTab(p.id),
      })),
      { id: "split_v", label: "Split Pane Right", shortcut: "Ctrl+Shift+D", run: () => handleSplit("vertical") },
      { id: "split_h", label: "Split Pane Down", shortcut: "Ctrl+Shift+E", run: () => handleSplit("horizontal") },
      { id: "zoom_pane", label: "Toggle Maximize Active Pane", shortcut: "Ctrl+Shift+Z", run: () => activeTab && handleToggleZoom(activeTab.activePaneId) },
      { id: "eq_panes", label: "Balance Split Panes Evenly", shortcut: "Ctrl+Shift+=", run: handleEqualizePanes },
      { id: "close_pane", label: "Close Active Pane", shortcut: "Ctrl+Shift+W", run: () => activeTab && handleClosePane(activeTab.activePaneId) },
      { id: "mon_ram", label: "Live Monitor: RAM & Top Processes", shortcut: "Ctrl+Shift+M", run: () => openMonitorTab("ram") },
      { id: "mon_cpu", label: "Live Monitor: CPU Per-Core", run: () => openMonitorTab("cpu") },
      { id: "mon_ports", label: "Live Monitor: Open Ports & Network", run: () => openMonitorTab("ports") },
      {
        id: "toggle_ai",
        label: settings.aiEnabled ? "Switch to Pure Raw Terminal Mode" : "Enable Smart AI + Natural Language Mode",
        shortcut: "Ctrl+Shift+A",
        run: () => setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled })),
      },
      { id: "theme_obs", label: "Theme: Obsidian Black", run: () => setSettings((s) => ({ ...s, theme: "obsidian" })) },
      { id: "theme_pitch", label: "Theme: Pure Pitch Black", run: () => setSettings((s) => ({ ...s, theme: "pitch" })) },
      { id: "theme_slate", label: "Theme: Midnight Slate", run: () => setSettings((s) => ({ ...s, theme: "slate" })) },
      { id: "theme_phos", label: "Theme: Classic Phosphor", run: () => setSettings((s) => ({ ...s, theme: "phosphor" })) },
    ];
    return list;
  }, [
    profiles,
    activeTab,
    handleNewTab,
    handleSplit,
    handleToggleZoom,
    handleEqualizePanes,
    handleClosePane,
    openMonitorTab,
    settings.aiEnabled,
  ]);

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
        onSelectTab={(tabId) => {
          setActiveTabId(tabId);
          bumpFocus();
        }}
        onNewTab={handleNewTab}
        onCloseTab={handleCloseTab}
        onDuplicateTab={handleDuplicateTab}
        onCloseOtherTabs={handleCloseOtherTabs}
        onRenameTab={handleRenameTab}
        onSplit={(dir) => {
          handleSplit(dir);
          bumpFocus();
        }}
        onEqualize={() => {
          handleEqualizePanes();
          bumpFocus();
        }}
        onToggleAi={() => {
          setSettings((s) => ({ ...s, aiEnabled: !s.aiEnabled }));
          bumpFocus();
        }}
        onToggleDrawer={() => {
          setDrawerOpen((v) => !v);
          bumpFocus();
        }}
        onUpdateSettings={(patch) => {
          setSettings((s) => ({ ...s, ...patch }));
          bumpFocus();
        }}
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
                  onUpdateRatio={(splitId, ratio) =>
                    setTabs((prev) =>
                      prev.map((t) =>
                        t.id === tab.id ? { ...t, root: updateSplitRatio(t.root, splitId, ratio) } : t
                      )
                    )
                  }
                  onSplitPane={handleSplitPane}
                  onClosePane={handleClosePane}
                  onToggleZoom={handleToggleZoom}
                  onEqualizePanes={handleEqualizePanes}
                  onOpenMonitor={openMonitorTab}
                  onOpenInspector={(command, output) => setInspector({ command, output })}
                  onSetTheme={(theme) => setSettings((s) => ({ ...s, theme }))}
                />
              </div>
            );
          })}
        </div>

        {drawerOpen && (
          <LiveMonitorDrawer
            telemetry={telemetry}
            cpuHistory={cpuHistory}
            ramHistory={ramHistory}
            rxHistory={rxHistory}
            activeTab={monitorTab}
            drawerSide={settings.drawerSide}
            drawerSize={settings.drawerSize}
            onSelectTab={setMonitorTab}
            onToggleDock={() =>
              setSettings((s) => ({
                ...s,
                drawerSide: s.drawerSide === "right" ? "bottom" : "right",
                drawerSize: s.drawerSide === "right" ? 280 : 400,
              }))
            }
            onResizeDrawer={(nextSize) => setSettings((s) => ({ ...s, drawerSize: nextSize }))}
            onClose={() => setDrawerOpen(false)}
          />
        )}
      </div>

      <StatusFooter
        pane={activePane}
        paneCount={activePaneCount}
        telemetry={telemetry}
        cpuHistory={cpuHistory}
        ipcStatus={ipcStatus}
        modelStatus={modelStatus}
        aiEnabled={settings.aiEnabled}
        onEqualizePanes={handleEqualizePanes}
        onOpenMonitor={openMonitorTab}
        onOpenPalette={() => setPaletteOpen(true)}
        onToggleModelToast={() => setModelToastMinimized((v) => !v)}
      />

      <ModelSetupToast
        status={modelStatus}
        minimized={modelToastMinimized}
        readyFadeVisible={readyFadeVisible}
        onMinimize={() => setModelToastMinimized(true)}
        onRetry={() => {
          setModelToastMinimized(false);
          void invoke("retry_model_setup").catch(() => {});
        }}
      />

      {paletteOpen && (
        <CommandPalette actions={paletteActions} onClose={() => { setPaletteOpen(false); bumpFocus(); }} />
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
