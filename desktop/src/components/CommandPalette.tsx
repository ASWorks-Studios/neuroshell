import React, { useEffect, useMemo, useRef, useState } from "react";
import { Command, CornerDownLeft, Search, X } from "lucide-react";

export interface PaletteAction {
  id: string;
  label: string;
  category?: string;
  shortcut?: string;
  icon?: React.ReactNode;
  run: () => void;
}

interface CommandPaletteProps {
  actions: PaletteAction[];
  onClose: () => void;
}

function scoreFuzzy(query: string, target: string): number {
  const q = query.trim().toLowerCase();
  const t = target.toLowerCase();
  if (!q) return 1;
  if (t.includes(q)) return 200 - t.indexOf(q);
  const parts = q.split(/\s+/).filter(Boolean);
  if (parts.length > 1 && parts.every((p) => t.includes(p))) return 120;
  let qi = 0;
  for (let i = 0; i < t.length && qi < q.length; i++) {
    if (t[i] === q[qi]) qi++;
  }
  return qi === q.length ? 60 : 0;
}

function renderHighlighted(text: string, query: string): React.ReactNode {
  const q = query.trim();
  if (!q) return text;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx >= 0) {
    return (
      <>
        {text.slice(0, idx)}
        <strong style={{ color: "var(--accent)", fontWeight: 600 }}>
          {text.slice(idx, idx + q.length)}
        </strong>
        {text.slice(idx + q.length)}
      </>
    );
  }
  return text;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({ actions, onClose }) => {
  const [query, setQuery] = useState("");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const filtered = useMemo(() => {
    const q = query.trim();
    if (!q) return actions;
    return actions
      .map((a) => ({
        a,
        score: scoreFuzzy(q, `${a.label} ${a.category || ""} ${a.shortcut || ""}`),
      }))
      .filter((x) => x.score > 0)
      .sort((x, y) => y.score - x.score)
      .map((x) => x.a);
  }, [actions, query]);

  const safeIdx = filtered.length > 0 ? Math.min(selectedIdx, filtered.length - 1) : 0;

  useEffect(() => {
    itemRefs.current[safeIdx]?.scrollIntoView({ block: "nearest" });
  }, [safeIdx, filtered.length]);

  const grouped = useMemo(() => {
    const groups: { name: string; items: { action: PaletteAction; flatIdx: number }[] }[] = [];
    const map = new Map<string, { action: PaletteAction; flatIdx: number }[]>();
    filtered.forEach((action, flatIdx) => {
      const cat = action.category || "Actions";
      let arr = map.get(cat);
      if (!arr) {
        arr = [];
        map.set(cat, arr);
        groups.push({ name: cat, items: arr });
      }
      arr.push({ action, flatIdx });
    });
    return groups;
  }, [filtered]);

  return (
    <div
      className="modal-backdrop"
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0, 0, 0, 0.52)",
        backdropFilter: "blur(4px)",
        WebkitBackdropFilter: "blur(4px)",
        display: "flex",
        justifyContent: "center",
        alignItems: "flex-start",
        paddingTop: 68,
        zIndex: 80,
      }}
      onMouseDown={onClose}
    >
      <div
        onMouseDown={(e) => e.stopPropagation()}
        style={{
          width: 540,
          maxWidth: "92vw",
          background: "var(--bg-elevated)",
          backdropFilter: "blur(22px) saturate(150%)",
          WebkitBackdropFilter: "blur(22px) saturate(150%)",
          border: "1px solid var(--border-strong)",
          borderRadius: 12,
          overflow: "hidden",
          boxShadow: "var(--specular-top), var(--shadow-float)",
          animation: "ns-sheet-in 0.13s cubic-bezier(0.22, 1, 0.36, 1)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "12px 14px",
            borderBottom: "1px solid var(--border-hairline)",
          }}
        >
          <Search size={15} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
          <input
            autoFocus
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIdx(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                onClose();
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                setSelectedIdx((i) => Math.min(Math.max(0, filtered.length - 1), i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setSelectedIdx((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter" && filtered[safeIdx]) {
                filtered[safeIdx].run();
                onClose();
              }
            }}
            placeholder="Search commands, shells, themes, or panes..."
            style={{
              flex: 1,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text-primary)",
              fontSize: 13.5,
            }}
          />
          <button type="button" className="icon-btn" style={{ padding: "0 5px" }} onClick={onClose} title="Close (Esc)">
            <X size={13} />
          </button>
        </div>

        <div style={{ maxHeight: 356, overflowY: "auto", padding: "6px 8px 12px" }}>
          {filtered.length === 0 ? (
            <div
              style={{
                padding: "28px 16px",
                textAlign: "center",
                fontSize: 12.5,
                color: "var(--text-muted)",
              }}
            >
              No matching commands for “{query}”
            </div>
          ) : (
            grouped.map((group) => (
              <div key={group.name} style={{ marginBottom: 6 }}>
                <div className="popover-section-label" style={{ padding: "6px 8px 4px" }}>
                  {group.name}
                </div>
                {group.items.map(({ action, flatIdx }) => {
                  const selected = flatIdx === safeIdx;
                  return (
                    <button
                      key={action.id}
                      ref={(el) => {
                        itemRefs.current[flatIdx] = el;
                      }}
                      type="button"
                      onMouseEnter={() => setSelectedIdx(flatIdx)}
                      onClick={() => {
                        action.run();
                        onClose();
                      }}
                      style={{
                        width: "100%",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "7.5px 10px",
                        borderRadius: 7,
                        border: "1px solid transparent",
                        borderColor: selected ? "var(--border-hairline)" : "transparent",
                        cursor: "pointer",
                        background: selected ? "var(--bg-active)" : "transparent",
                        color: selected ? "var(--text-primary)" : "var(--text-secondary)",
                        fontSize: 12.5,
                        textAlign: "left",
                        transition: "background 0.08s ease",
                      }}
                    >
                      <span style={{ display: "flex", alignItems: "center", gap: 9, minWidth: 0 }}>
                        <span style={{ color: selected ? "var(--accent)" : "var(--text-muted)", display: "inline-flex" }}>
                          {action.icon || <Command size={13} />}
                        </span>
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {renderHighlighted(action.label, query)}
                        </span>
                      </span>
                      {action.shortcut ? (
                        <span className="tab-badge mono">{action.shortcut}</span>
                      ) : selected ? (
                        <CornerDownLeft size={12} style={{ color: "var(--text-muted)" }} />
                      ) : null}
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <div
          className="mono"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "7px 14px",
            borderTop: "1px solid var(--border-hairline)",
            background: "color-mix(in srgb, var(--bg-canvas) 55%, transparent)",
            fontSize: 10.5,
            color: "var(--text-muted)",
          }}
        >
          <span>↑↓ Navigate · ↵ Execute · Esc Close</span>
          <span>{filtered.length} commands</span>
        </div>
      </div>
    </div>
  );
};
