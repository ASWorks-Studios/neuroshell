import React, { useEffect, useRef, useState } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import {
  Activity,
  ChevronDown,
  Columns2,
  LayoutGrid,
  PanelBottom,
  PanelRight,
  Plus,
  Rows2,
  SlidersHorizontal,
  Type,
  X,
} from "lucide-react";
import type { AppSettings, PaneMeta, ShellProfile, TerminalTab, ThemeId } from "../types";
import { IS_MAC, fmtShortcut } from "../utils/platform";

interface TitleBarProps {
  tabs: TerminalTab[];
  activeTabId: string;
  panes: Record<string, PaneMeta>;
  paneCount: number;
  profiles: ShellProfile[];
  settings: AppSettings;
  drawerOpen: boolean;
  isMaximized: boolean;
  onSelectTab: (tabId: string) => void;
  onNewTab: (shellId?: string) => void;
  onCloseTab: (tabId: string) => void;
  onDuplicateTab: (tabId: string) => void;
  onCloseOtherTabs: (tabId: string) => void;
  onRenameTab: (tabId: string, name: string) => void;
  onReorderTabs: (fromIdx: number, toIdx: number) => void;
  onSplit: (direction: "vertical" | "horizontal") => void;
  onEqualize: () => void;
  onToggleAi: () => void;
  onToggleDrawer: () => void;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}

const THEMES: { id: ThemeId; label: string; bg: string; accent: string }[] = [
  { id: "obsidian", label: "Obsidian", bg: "#0a0c10", accent: "#34d399" },
  { id: "pitch", label: "Pitch", bg: "#000000", accent: "#38bdf8" },
  { id: "slate", label: "Slate", bg: "#0d1117", accent: "#58a6ff" },
  { id: "phosphor", label: "Phosphor", bg: "#050a07", accent: "#4ade80" },
];

const FONT_FAMILIES = [
  { label: "Cascadia Code", value: "'Cascadia Code', 'JetBrains Mono', 'Consolas', monospace" },
  { label: "JetBrains Mono", value: "'JetBrains Mono', 'Cascadia Code', 'Consolas', monospace" },
  { label: "Consolas", value: "'Consolas', 'Cascadia Code', monospace" },
];

function cleanDynamicTitle(rawTitle?: string): string {
  if (!rawTitle) return "";
  const t = rawTitle.trim();
  if (!t) return "";
  if (
    /^windows powershell/i.test(t) ||
    /^command prompt/i.test(t) ||
    /^administrator:\s*(?:windows powershell|command prompt)/i.test(t) ||
    /^[a-zA-Z]:\\windows\\system32\\/i.test(t) ||
    /\/(?:cmd|powershell|pwsh)\.exe$/i.test(t)
  ) {
    return "";
  }
  return t;
}

export const TitleBar: React.FC<TitleBarProps> = React.memo(({
  tabs,
  activeTabId,
  panes,
  paneCount,
  profiles,
  settings,
  drawerOpen,
  isMaximized,
  onSelectTab,
  onNewTab,
  onCloseTab,
  onDuplicateTab,
  onCloseOtherTabs,
  onRenameTab,
  onReorderTabs,
  onSplit,
  onEqualize,
  onToggleAi,
  onToggleDrawer,
  onUpdateSettings,
}) => {
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [tabCtx, setTabCtx] = useState<{ tabId: string; x: number; y: number } | null>(null);
  const [editingTabId, setEditingTabId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState("");
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [dragOverIdx, setDragOverIdx] = useState<number | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const settingsRef = useRef<HTMLDivElement>(null);

  const win = getCurrentWindow();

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
      className={`titlebar ${IS_MAC ? "is-mac" : ""}`}
      data-tauri-drag-region
      onDoubleClick={(e) => {
        if ((e.target as HTMLElement).hasAttribute("data-tauri-drag-region")) {
          void win.toggleMaximize();
        }
      }}
    >
      {IS_MAC && (
        <div className="mac-controls">
          <button
            type="button"
            className="mac-btn close"
            aria-label="Close"
            onClick={() => void win.close()}
            title="Close"
          />
          <button
            type="button"
            className="mac-btn min"
            aria-label="Minimize"
            onClick={() => void win.minimize()}
            title="Minimize"
          />
          <button
            type="button"
            className="mac-btn max"
            aria-label={isMaximized ? "Restore" : "Maximize"}
            onClick={() => void win.toggleMaximize()}
            title={isMaximized ? "Restore" : "Maximize"}
          />
        </div>
      )}

      {/* Quiet geometric brand mark harmonized with active theme accent */}
      <div className="brand-lockup" data-tauri-drag-region title="NeuroShell Terminal">
        <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
          <rect
            x="1.5"
            y="1.5"
            width="21"
            height="21"
            rx="6"
            fill="var(--bg-surface)"
            stroke="var(--border-strong)"
            strokeWidth="1.25"
          />
          <path
            d="M7.5 8.2L11.8 12L7.5 15.8"
            fill="none"
            stroke="var(--text-primary)"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <line
            x1="13"
            y1="15.8"
            x2="17"
            y2="15.8"
            stroke="var(--accent)"
            strokeWidth="2"
            strokeLinecap="round"
          />
        </svg>
        <span className="brand-wordmark">NeuroShell</span>
      </div>

      {/* Drag-reorderable Tab Strip */}
      <div className="titlebar-tabs" data-tauri-drag-region>
        {tabs.map((tab, idx) => {
          const pane = panes[tab.activePaneId];
          const isActive = tab.id === activeTabId;
          const folder = pane?.cwd ? pane.cwd.split(/[\\/]/).filter(Boolean).pop() || pane.cwd : tab.title;
          const dynamicTitle = cleanDynamicTitle(pane?.shellTitle);
          const label = tab.customTitle || dynamicTitle || folder || tab.title;
          const hasErr = pane?.lastExitCode !== null && pane?.lastExitCode !== undefined && pane.lastExitCode !== 0;

          return (
            <div
              key={tab.id}
              draggable={editingTabId !== tab.id}
              onDragStart={(e) => {
                setDragIdx(idx);
                e.dataTransfer.effectAllowed = "move";
              }}
              onDragOver={(e) => {
                e.preventDefault();
                if (dragIdx !== null && dragIdx !== idx) {
                  setDragOverIdx(idx);
                }
              }}
              onDragLeave={() => {
                if (dragOverIdx === idx) setDragOverIdx(null);
              }}
              onDrop={(e) => {
                e.preventDefault();
                if (dragIdx !== null && dragIdx !== idx) {
                  onReorderTabs(dragIdx, idx);
                }
                setDragIdx(null);
                setDragOverIdx(null);
              }}
              onDragEnd={() => {
                setDragIdx(null);
                setDragOverIdx(null);
              }}
              className={`tab-item ${isActive ? "active" : ""} ${dragOverIdx === idx ? "drag-over" : ""}`}
              onClick={() => onSelectTab(tab.id)}
              onAuxClick={(e) => {
                if (e.button === 1) onCloseTab(tab.id);
              }}
              onContextMenu={(e) => {
                e.preventDefault();
                setTabCtx({ tabId: tab.id, x: Math.min(e.clientX, window.innerWidth - 210), y: 40 });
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
                    background: "var(--bg-canvas)",
                    border: "1px solid var(--border-strong)",
                    color: "var(--text-primary)",
                    fontSize: 11.5,
                    borderRadius: 4,
                    padding: "1px 4px",
                  }}
                />
              ) : (
                <span className="tab-title">{label}</span>
              )}
              {hasErr ? (
                <span className="tab-status-dot" style={{ background: "var(--danger)" }} title={`Exit code ${pane?.lastExitCode}`} />
              ) : !isActive && pane?.hasUnreadActivity ? (
                <span className="tab-status-dot" style={{ background: "var(--accent)" }} title="New output" />
              ) : null}
              <button
                type="button"
                className="tab-close-btn"
                aria-label="Close tab"
                onClick={(e) => {
                  e.stopPropagation();
                  onCloseTab(tab.id);
                }}
              >
                <X size={11} />
              </button>
            </div>
          );
        })}

        <div ref={menuRef} style={{ position: "relative", display: "flex", alignItems: "center", flexShrink: 0 }}>
          <button
            type="button"
            className="icon-btn"
            style={{ padding: "0 6px" }}
            onClick={() => onNewTab(settings.defaultShellId)}
            title={`New Tab (${fmtShortcut("Ctrl+T")})`}
          >
            <Plus size={13} />
          </button>
          <button
            type="button"
            className="icon-btn"
            style={{ padding: "0 3px" }}
            onClick={() => setProfileMenuOpen((v) => !v)}
            title="Choose Shell Profile"
          >
            <ChevronDown size={12} />
          </button>

          {profileMenuOpen && (
            <div className="dropdown-menu popover" style={{ top: 32, left: 0 }}>
              <div className="popover-section-label" style={{ padding: "4px 8px 6px" }}>
                New Shell Tab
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

      {/* Right Toolbar + Windows 11 Caption Controls */}
      <div className="titlebar-actions">
        <button
          type="button"
          className={`mode-pill ${settings.aiEnabled ? "is-smart" : ""}`}
          onClick={onToggleAi}
          title={`Toggle Smart AI & Natural Language Mode (${fmtShortcut("Ctrl+Shift+A")})`}
        >
          <span className="mode-dot" />
          <span>{settings.aiEnabled ? "Smart" : "Raw"}</span>
        </button>

        <span className="toolbar-divider" />

        <button
          type="button"
          className="icon-btn"
          style={{ padding: "0 6px" }}
          onClick={() => onSplit("vertical")}
          title={`Split Right (${fmtShortcut("Ctrl+Shift+D")})`}
        >
          <Columns2 size={13} />
        </button>

        <button
          type="button"
          className="icon-btn"
          style={{ padding: "0 6px" }}
          onClick={() => onSplit("horizontal")}
          title={`Split Down (${fmtShortcut("Ctrl+Shift+E")})`}
        >
          <Rows2 size={13} />
        </button>

        {paneCount > 1 && (
          <button
            type="button"
            className="icon-btn"
            style={{ padding: "0 6px" }}
            onClick={onEqualize}
            title={`Balance Split Panes Evenly (${fmtShortcut("Ctrl+Shift+=")})`}
          >
            <LayoutGrid size={12} />
          </button>
        )}

        <button
          type="button"
          className={`icon-btn ${drawerOpen ? "active" : ""}`}
          onClick={onToggleDrawer}
          title={`Live System Telemetry (${fmtShortcut("Ctrl+Shift+M")})`}
        >
          <Activity size={12} />
          <span>Telemetry</span>
        </button>

        {/* Redesigned Settings Popover */}
        <div ref={settingsRef} style={{ position: "relative" }}>
          <button
            type="button"
            className={`icon-btn ${settingsOpen ? "active" : ""}`}
            style={{ padding: "0 6px" }}
            onClick={() => setSettingsOpen((v) => !v)}
            title="Appearance & Preferences"
          >
            <SlidersHorizontal size={13} />
          </button>

          {settingsOpen && (
            <div className="dropdown-menu popover" style={{ top: 32, right: 0, width: 296, padding: 12 }}>
              <div className="popover-section-label">Theme</div>
              <div className="theme-swatch-grid">
                {THEMES.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={`theme-swatch-card ${settings.theme === t.id ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ theme: t.id })}
                  >
                    <span className="theme-swatch-preview" style={{ background: t.bg }}>
                      <span
                        style={{
                          position: "absolute",
                          left: 4,
                          top: 5,
                          width: 10,
                          height: 2,
                          borderRadius: 1,
                          background: "rgba(255,255,255,0.55)",
                        }}
                      />
                      <span
                        style={{
                          position: "absolute",
                          left: 4,
                          bottom: 4,
                          width: 14,
                          height: 3,
                          borderRadius: 1,
                          background: t.accent,
                        }}
                      />
                    </span>
                    <span>{t.label}</span>
                  </button>
                ))}
              </div>

              <div style={{ borderTop: "1px solid var(--border-hairline)", margin: "10px 0 8px" }} />
              <div className="popover-section-label" style={{ display: "flex", alignItems: "center", gap: 5 }}>
                <Type size={11} /> Typography
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 11.5 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <span style={{ color: "var(--text-secondary)" }}>Font</span>
                  <select
                    className="popover-select mono"
                    value={settings.fontFamily}
                    onChange={(e) => onUpdateSettings({ fontFamily: e.target.value })}
                  >
                    {FONT_FAMILIES.map((ff) => (
                      <option key={ff.label} value={ff.value}>
                        {ff.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span style={{ color: "var(--text-secondary)" }}>Size</span>
                  <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                    <button
                      type="button"
                      className="action-chip"
                      style={{ width: 24, padding: 0 }}
                      onClick={() => onUpdateSettings({ fontSize: Math.max(10, settings.fontSize - 1) })}
                    >
                      −
                    </button>
                    <span className="mono tabular" style={{ minWidth: 26, textAlign: "center", fontSize: 11.5 }}>
                      {settings.fontSize}
                    </span>
                    <button
                      type="button"
                      className="action-chip"
                      style={{ width: 24, padding: 0 }}
                      onClick={() => onUpdateSettings({ fontSize: Math.min(24, settings.fontSize + 1) })}
                    >
                      +
                    </button>
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <span style={{ color: "var(--text-secondary)" }}>Line Height</span>
                  <div className="segmented-control" style={{ width: 156 }}>
                    {[1.18, 1.28, 1.4].map((lh) => (
                      <button
                        key={lh}
                        type="button"
                        className={`segmented-btn mono ${Math.abs(settings.lineHeight - lh) < 0.02 ? "active" : ""}`}
                        style={{ fontSize: 10.5, padding: "0 4px" }}
                        onClick={() => onUpdateSettings({ lineHeight: lh })}
                      >
                        {lh.toFixed(2)}
                      </button>
                    ))}
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                  <span style={{ color: "var(--text-secondary)" }}>Cursor</span>
                  <div className="segmented-control" style={{ width: 156 }}>
                    {(
                      [
                        { id: "bar", label: "Bar" },
                        { id: "block", label: "Block" },
                        { id: "underline", label: "Line" },
                      ] as const
                    ).map((cs) => (
                      <button
                        key={cs.id}
                        type="button"
                        className={`segmented-btn ${settings.cursorStyle === cs.id ? "active" : ""}`}
                        onClick={() => onUpdateSettings({ cursorStyle: cs.id })}
                      >
                        {cs.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div style={{ borderTop: "1px solid var(--border-hairline)", margin: "10px 0 8px" }} />
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 11.5 }}>
                <span style={{ color: "var(--text-secondary)" }}>Telemetry Dock</span>
                <div className="segmented-control" style={{ width: 156 }}>
                  <button
                    type="button"
                    className={`segmented-btn ${settings.drawerSide === "right" ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ drawerSide: "right" })}
                  >
                    <PanelRight size={11} /> Right
                  </button>
                  <button
                    type="button"
                    className={`segmented-btn ${settings.drawerSide === "bottom" ? "active" : ""}`}
                    onClick={() => onUpdateSettings({ drawerSide: "bottom" })}
                  >
                    <PanelBottom size={11} /> Bottom
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>

        {!IS_MAC && (
          <div className="win-controls">
            <button
              type="button"
              className="win-btn"
              aria-label="Minimize"
              onClick={() => void win.minimize()}
            >
              <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                <line x1="0" y1="5" x2="10" y2="5" stroke="currentColor" strokeWidth="1" />
              </svg>
            </button>
            <button
              type="button"
              className="win-btn"
              aria-label={isMaximized ? "Restore" : "Maximize"}
              onClick={() => void win.toggleMaximize()}
            >
              {isMaximized ? (
                <svg width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true">
                  <rect x="0.5" y="2.5" width="7" height="7" stroke="currentColor" strokeWidth="1" />
                  <path d="M2.5 2.5V0.5H9.5V7.5H7.5" stroke="currentColor" strokeWidth="1" />
                </svg>
              ) : (
                <svg width="10" height="10" viewBox="0 0 10 10" fill="none" aria-hidden="true">
                  <rect x="0.5" y="0.5" width="9" height="9" stroke="currentColor" strokeWidth="1" />
                </svg>
              )}
            </button>
            <button
              type="button"
              className="win-btn close"
              aria-label="Close"
              onClick={() => void win.close()}
            >
              <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                <path d="M0.5 0.5L9.5 9.5M9.5 0.5L0.5 9.5" stroke="currentColor" strokeWidth="1.05" />
              </svg>
            </button>
          </div>
        )}
      </div>

      {/* Tab Context Menu */}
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
          <div style={{ borderTop: "1px solid var(--border-hairline)", margin: "4px 0" }} />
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
});
