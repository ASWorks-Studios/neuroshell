import React, { useEffect, useRef, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  Activity,
  ChevronDown,
  Columns2,
  Copy,
  Cpu,
  LayoutGrid,
  Minus,
  Plus,
  Rows2,
  Settings,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import type { AppSettings, PaneMeta, ShellProfile, TerminalTab, ThemeId } from "../types";

interface TitleBarProps {
  tabs: TerminalTab[];
  activeTabId: string;
  panes: Record<string, PaneMeta>;
  paneCount: number;
  profiles: ShellProfile[];
  settings: AppSettings;
  drawerOpen: boolean;
  onSelectTab: (tabId: string) => void;
  onNewTab: (shellId?: string) => void;
  onCloseTab: (tabId: string) => void;
  onDuplicateTab: (tabId: string) => void;
  onCloseOtherTabs: (tabId: string) => void;
  onRenameTab: (tabId: string, name: string) => void;
  onSplit: (direction: "vertical" | "horizontal") => void;
  onEqualize: () => void;
  onToggleAi: () => void;
  onToggleDrawer: () => void;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}

const THEMES: { id: ThemeId; label: string; swatch: string }[] = [
  { id: "obsidian", label: "Obsidian Black (Default)", swatch: "#090A0D" },
  { id: "pitch", label: "Pure Pitch Black", swatch: "#000000" },
  { id: "slate", label: "Midnight Slate", swatch: "#0D1117" },
  { id: "phosphor", label: "Classic Phosphor", swatch: "#040805" },
];

export const TitleBar: React.FC<TitleBarProps> = ({
  tabs,
  activeTabId,
  panes,
  paneCount,
  profiles,
  settings,
  drawerOpen,
  onSelectTab,
  onNewTab,
  onCloseTab,
  onDuplicateTab,
  onCloseOtherTabs,
  onRenameTab,
  onSplit,
  onEqualize,
  onToggleAi,
  onToggleDrawer,
  onUpdateSettings,
}) => {
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [isMaximized, setIsMaximized] = useState(false);
  const [tabCtx, setTabCtx] = useState<{ tabId: string; x: number; y: number } | null>(null);
  const [editingTabId, setEditingTabId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const menuRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLDivElement>(null);

  const win = getCurrentWindow();

  useEffect(() => {
    void win.isMaximized().then(setIsMaximized).catch(() => {});
    const onResize = () => {
      void win.isMaximized().then(setIsMaximized).catch(() => {});
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setProfileMenuOpen(false);
      }
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false);
      }
      setTabCtx(null);
    };
    window.addEventListener("mousedown", onDocClick);
    return () => window.removeEventListener("mousedown", onDocClick);
  }, []);

  return (
    <header
      className="titlebar"
      data-tauri-drag-region
      onDoubleClick={(e) => {
        if ((e.target as HTMLElement).hasAttribute("data-tauri-drag-region")) {
          void win.toggleMaximize();
        }
      }}
    >
      {/* Architectural inline SVG brand mark matching NeuroShell icon */}
      <div
        data-tauri-drag-region
        style={{ display: "flex", alignItems: "center", gap: 7, paddingRight: 4 }}
        title="NeuroShell Terminal"
      >
        <svg width="18" height="18" viewBox="0 0 512 512" aria-hidden="true">
          <rect x="16" y="16" width="480" height="480" rx="108" fill="#0B0D11" stroke="#252A34" strokeWidth="14" />
          <polygon points="104,160 120,160 136,176 136,352 104,352" fill="#6E7785" />
          <polygon points="164,160 218,160 314,256 218,352 164,352 260,256" fill="#F3F5F8" />
          <rect x="324" y="314" width="84" height="38" rx="4" fill="#22C55E" />
        </svg>
        <span style={{ fontSize: 12, fontWeight: 600, letterSpacing: "-0.01em", color: "var(--text-primary)" }}>
          NeuroShell
        </span>
      </div>

      {/* Tab strip */}
      <div className="titlebar-tabs" data-tauri-drag-region>
        {tabs.map((tab) => {
          const pane = panes[tab.activePaneId];
          const isActive = tab.id === activeTabId;
          const folder = pane?.cwd ? pane.cwd.split(/[\\/]/).filter(Boolean).pop() || pane.cwd : tab.title;
          const dynamicTitle = pane?.shellTitle && !pane.shellTitle.startsWith("Windows PowerShell") ? pane.shellTitle : "";
          const label = tab.customTitle || dynamicTitle || folder || tab.title;
          return (
            <div
              key={tab.id}
              className={`tab-item ${isActive ? "active" : ""}`}
              onClick={() => onSelectTab(tab.id)}
              onAuxClick={(e) => {
                if (e.button === 1) onCloseTab(tab.id);
              }}
              onContextMenu={(e) => {
                e.preventDefault();
                setTabCtx({ tabId: tab.id, x: Math.min(e.clientX, window.innerWidth - 200), y: 36 });
              }}
              title={pane ? `${pane.shellName} — ${pane.cwd}` : label}
            >
              <span className="tab-badge mono">{pane?.shortBadge || "SH"}</span>
              {editingTabId === tab.id ? (
                <input
                  autoFocus
                  value={editDraft}
                  onChange={(e) => setEditDraft(e.target.value)}
                  onBlur={() => {
                    onRenameTab(tab.id, editDraft.trim());
                    setEditingTabId(null);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      onRenameTab(tab.id, editDraft.trim());
                      setEditingTabId(null);
                    } else if (e.key === "Escape") {
                      setEditingTabId(null);
                    }
                  }}
                  onClick={(e) => e.stopPropagation()}
                  style={{
                    width: 96,
                    background: "var(--bg-elevated)",
                    border: "1px solid var(--border-strong)",
                    color: "var(--text-primary)",
                    fontSize: 11.5,
                    borderRadius: 3,
                    padding: "1px 4px",
                  }}
                />
              ) : (
                <span className="tab-title">{label}</span>
              )}
              {pane?.lastExitCode !== null && pane?.lastExitCode !== undefined && pane.lastExitCode !== 0 && (
                <span
                  style={{
                    width: 6,
                    height: 6,
                    borderRadius: "50%",
                    background: "var(--danger)",
                    flexShrink: 0,
                  }}
                />
              )}
              <button
                type="button"
                aria-label="Close tab"
                onClick={(e) => {
                  e.stopPropagation();
                  onCloseTab(tab.id);
                }}
                style={{
                  border: "none",
                  background: "transparent",
                  color: "var(--text-muted)",
                  cursor: "pointer",
                  padding: 0,
                  marginLeft: 2,
                  display: "inline-flex",
                }}
              >
                <X size={12} />
              </button>
            </div>
          );
        })}

        {/* New tab & shell picker */}
        <div ref={menuRef} style={{ position: "relative", display: "flex", alignItems: "center" }}>
          <button
            type="button"
            className="icon-btn"
            onClick={() => onNewTab(settings.defaultShellId)}
            title="New Tab (Ctrl+T)"
          >
            <Plus size={13} />
          </button>
          <button
            type="button"
            className="icon-btn"
            style={{ padding: "0 4px" }}
            onClick={() => setProfileMenuOpen((v) => !v)}
            title="Choose Shell Profile (PowerShell, CMD, WSL, Git Bash)"
          >
            <ChevronDown size={12} />
          </button>

          {profileMenuOpen && (
            <div className="dropdown-menu popover" style={{ top: 30, left: 0 }}>
              <div style={{ padding: "4px 8px", fontSize: 10.5, color: "var(--text-muted)", fontWeight: 600 }}>
                NEW SHELL TAB
              </div>
              {profiles.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="dropdown-item"
                  onClick={() => {
                    onNewTab(p.id);
                    setProfileMenuOpen(false);
                  }}
                >
                  <span>{p.name}</span>
                  <span className="tab-badge mono">{p.short_badge}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Right toolbar & native window buttons */}
      <div style={{ display: "flex", alignItems: "center", gap: 3 }}>
        <button
          type="button"
          className={`icon-btn ${settings.aiEnabled ? "active" : ""}`}
          onClick={onToggleAi}
          title="Toggle Smart AI Natural Language Mode (Ctrl+Shift+A)"
        >
          <Sparkles size={12} />
          <span>{settings.aiEnabled ? "Smart" : "Raw"}</span>
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={() => onSplit("vertical")}
          title="Split Right (Ctrl+Shift+D)"
        >
          <Columns2 size={13} />
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={() => onSplit("horizontal")}
          title="Split Down (Ctrl+Shift+E)"
        >
          <Rows2 size={13} />
        </button>

        {paneCount > 1 && (
          <button
            type="button"
            className="icon-btn"
            onClick={onEqualize}
            title="Balance Split Panes Evenly (Ctrl+Shift+=)"
          >
            <LayoutGrid size={12} />
          </button>
        )}

        <button
          type="button"
          className={`icon-btn ${drawerOpen ? "active" : ""}`}
          onClick={onToggleDrawer}
          title="Real-Time Live System Monitor (Ctrl+Shift+M)"
        >
          <Activity size={12} />
          <span>Live</span>
        </button>

        {/* Settings popover */}
        <div ref={settingsRef} style={{ position: "relative" }}>
          <button
            type="button"
            className="icon-btn"
            onClick={() => setSettingsOpen((v) => !v)}
            title="Terminal Settings"
          >
            <Settings size={13} />
          </button>

          {settingsOpen && (
            <div className="dropdown-menu popover" style={{ top: 30, right: 0, minWidth: 255, padding: 8 }}>
              <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", marginBottom: 6 }}>
                TERMINAL THEME
              </div>
              {THEMES.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className="dropdown-item"
                  onClick={() => onUpdateSettings({ theme: t.id })}
                >
                  <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span
                      style={{
                        width: 12,
                        height: 12,
                        borderRadius: 3,
                        background: t.swatch,
                        border: "1px solid var(--border-strong)",
                      }}
                    />
                    {t.label}
                  </span>
                  {settings.theme === t.id && <span style={{ color: "var(--accent)" }}>✓</span>}
                </button>
              ))}

              <div
                style={{
                  borderTop: "1px solid var(--border-hairline)",
                  marginTop: 6,
                  paddingTop: 6,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  fontSize: 12,
                }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: 6, color: "var(--text-secondary)" }}>
                  <Cpu size={12} /> Font Size
                </span>
                <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <button
                    type="button"
                    className="action-chip"
                    onClick={() => onUpdateSettings({ fontSize: Math.max(10, settings.fontSize - 1) })}
                  >
                    -
                  </button>
                  <span className="mono" style={{ minWidth: 24, textAlign: "center" }}>
                    {settings.fontSize}
                  </span>
                  <button
                    type="button"
                    className="action-chip"
                    onClick={() => onUpdateSettings({ fontSize: Math.min(24, settings.fontSize + 1) })}
                  >
                    +
                  </button>
                </div>
              </div>

              <div
                style={{
                  marginTop: 6,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  fontSize: 12,
                }}
              >
                <span style={{ color: "var(--text-secondary)" }}>Live Monitor Dock</span>
                <div style={{ display: "flex", gap: 4 }}>
                  <button
                    type="button"
                    className={`action-chip ${settings.drawerSide === "right" ? "primary" : ""}`}
                    onClick={() => onUpdateSettings({ drawerSide: "right" })}
                  >
                    Right
                  </button>
                  <button
                    type="button"
                    className={`action-chip ${settings.drawerSide === "bottom" ? "primary" : ""}`}
                    onClick={() => onUpdateSettings({ drawerSide: "bottom" })}
                  >
                    Bottom
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          className="win-btn"
          aria-label="Minimize"
          onClick={() => void win.minimize()}
        >
          <Minus size={14} />
        </button>
        <button
          type="button"
          className="win-btn"
          aria-label={isMaximized ? "Restore" : "Maximize"}
          onClick={() => void win.toggleMaximize()}
        >
          {isMaximized ? <Copy size={11} /> : <Square size={11} />}
        </button>
        <button
          type="button"
          className="win-btn close"
          aria-label="Close"
          onClick={() => void win.close()}
        >
          <X size={14} />
        </button>
      </div>

      {/* Tab Right-Click Menu */}
      {tabCtx && (
        <div
          className="dropdown-menu"
          style={{ left: tabCtx.x, top: tabCtx.y }}
          onMouseDown={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              onDuplicateTab(tabCtx.tabId);
              setTabCtx(null);
            }}
          >
            <span>Duplicate Tab</span>
          </button>
          <button
            type="button"
            className="dropdown-item"
            onClick={() => {
              const t = tabs.find((x) => x.id === tabCtx.tabId);
              setEditDraft(t?.customTitle || t?.title || "");
              setEditingTabId(tabCtx.tabId);
              setTabCtx(null);
            }}
          >
            <span>Rename Tab</span>
          </button>
          {tabs.length > 1 && (
            <button
              type="button"
              className="dropdown-item"
              onClick={() => {
                onCloseOtherTabs(tabCtx.tabId);
                setTabCtx(null);
              }}
            >
              <span>Close Other Tabs</span>
            </button>
          )}
          <button
            type="button"
            className="dropdown-item"
            style={{ color: "var(--danger)" }}
            onClick={() => {
              onCloseTab(tabCtx.tabId);
              setTabCtx(null);
            }}
          >
            <span>Close Tab</span>
          </button>
        </div>
      )}
    </header>
  );
};
