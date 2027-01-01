import React, { useEffect, useMemo, useRef, useState } from "react";
import { Copy, Download, FileText, Search, WrapText, X } from "lucide-react";
import { writeClipboardText } from "../utils/clipboard";

interface OutputInspectorModalProps {
  command: string;
  output: string;
  onClose: () => void;
}

function renderJsonLine(line: string): React.ReactNode {
  const tokenRe = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false)\b|\b(null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
  const parts: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = tokenRe.exec(line)) !== null) {
    if (m.index > last) {
      parts.push(line.slice(last, m.index));
    }
    if (m[1]) {
      if (m[2]) {
        parts.push(<span key={k++} className="json-key">{m[1]}</span>);
        parts.push(m[2]);
      } else {
        parts.push(<span key={k++} className="json-str">{m[1]}</span>);
      }
    } else if (m[3]) {
      parts.push(<span key={k++} className="json-bool">{m[3]}</span>);
    } else if (m[4]) {
      parts.push(<span key={k++} className="json-null">{m[4]}</span>);
    } else if (m[5]) {
      parts.push(<span key={k++} className="json-num">{m[5]}</span>);
    }
    last = m.index + m[0].length;
  }
  if (last < line.length) {
    parts.push(line.slice(last));
  }
  return parts;
}

export const OutputInspectorModal: React.FC<OutputInspectorModalProps> = ({
  command,
  output,
  onClose,
}) => {
  const [mode, setMode] = useState<"formatted" | "raw">("formatted");
  const [copied, setCopied] = useState(false);
  const [wrap, setWrap] = useState(false);
  const [filterText, setFilterText] = useState("");
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, [onClose]);

  const parsedJson = useMemo(() => {
    const trimmed = output.trim();
    const start = trimmed.indexOf("{");
    const arrStart = trimmed.indexOf("[");
    const idx = start === -1 ? arrStart : arrStart === -1 ? start : Math.min(start, arrStart);
    if (idx === -1) return null;
    try {
      return JSON.stringify(JSON.parse(trimmed.slice(idx)), null, 2);
    } catch {
      return null;
    }
  }, [output]);

  const isJsonActive = mode === "formatted" && Boolean(parsedJson);

  const { allLines, shownLines } = useMemo(() => {
    const base = isJsonActive && parsedJson ? parsedJson : output || "(empty)";
    const lines = base.split(/\r?\n/);
    const needle = filterText.trim().toLowerCase();
    if (!needle) {
      return { allLines: lines, shownLines: lines.map((text, idx) => ({ num: idx + 1, text })) };
    }
    const filtered = lines
      .map((text, idx) => ({ num: idx + 1, text }))
      .filter((item) => item.text.toLowerCase().includes(needle));
    return { allLines: lines, shownLines: filtered };
  }, [isJsonActive, parsedJson, output, filterText]);

  const displayedText = shownLines.map((l) => l.text).join("\n");

  const handleSave = () => {
    const blob = new Blob([displayedText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "neuroshell-output.txt";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div
      className="modal-backdrop"
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0, 0, 0, 0.58)",
        backdropFilter: "blur(5px)",
        WebkitBackdropFilter: "blur(5px)",
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        zIndex: 85,
      }}
      onMouseDown={onClose}
    >
      <div
        onMouseDown={(e) => e.stopPropagation()}
        style={{
          width: 820,
          maxWidth: "92vw",
          height: "76vh",
          background: "var(--bg-elevated)",
          backdropFilter: "blur(22px) saturate(150%)",
          WebkitBackdropFilter: "blur(22px) saturate(150%)",
          border: "1px solid var(--border-strong)",
          borderRadius: 12,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          boxShadow: "var(--specular-top), var(--shadow-float)",
          animation: "ns-sheet-in 0.13s cubic-bezier(0.22, 1, 0.36, 1)",
        }}
      >
        <div
          style={{
            height: 44,
            padding: "0 12px 0 14px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
          }}
        >
          <span
            className="mono"
            style={{
              fontSize: 12,
              display: "flex",
              alignItems: "center",
              gap: 7,
              minWidth: 0,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            <FileText size={13} style={{ color: "var(--accent)", flexShrink: 0 }} />
            <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
              {command}
            </span>
            <span className="tab-badge tabular">
              {shownLines.length}/{allLines.length} lines
            </span>
          </span>

          <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 5,
                background: "var(--bg-canvas)",
                border: "1px solid var(--border-hairline)",
                borderRadius: 6,
                padding: "3px 8px",
              }}
            >
              <Search size={11} style={{ color: "var(--text-muted)" }} />
              <input
                autoFocus
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter lines..."
                className="mono"
                style={{
                  width: 140,
                  background: "transparent",
                  border: "none",
                  outline: "none",
                  color: "var(--text-primary)",
                  fontSize: 11.5,
                }}
              />
            </div>

            {parsedJson && (
              <div className="segmented-control" style={{ width: 108 }}>
                <button
                  type="button"
                  className={`segmented-btn ${mode === "formatted" ? "active" : ""}`}
                  style={{ height: 20, fontSize: 10.5 }}
                  onClick={() => setMode("formatted")}
                >
                  JSON
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${mode === "raw" ? "active" : ""}`}
                  style={{ height: 20, fontSize: 10.5 }}
                  onClick={() => setMode("raw")}
                >
                  Raw
                </button>
              </div>
            )}

            <button
              type="button"
              className={`action-chip ${wrap ? "primary" : ""}`}
              onClick={() => setWrap((w) => !w)}
              title="Toggle word wrap"
            >
              <WrapText size={11} />
            </button>
            <button
              type="button"
              className="action-chip"
              onClick={() => {
                void writeClipboardText(displayedText)
                  .then(() => {
                    setCopied(true);
                    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
                    copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
                  })
                  .catch(() => {});
              }}
            >
              <Copy size={11} /> {copied ? "Copied" : "Copy"}
            </button>
            <button type="button" className="action-chip" onClick={handleSave} title="Save to neuroshell-output.txt">
              <Download size={11} /> Save
            </button>
            <button type="button" className="icon-btn" style={{ padding: "0 5px" }} onClick={onClose} title="Close (Esc)">
              <X size={13} />
            </button>
          </div>
        </div>

        <div
          className="mono"
          style={{
            flex: 1,
            overflow: "auto",
            background: "var(--bg-canvas)",
            color: "var(--text-primary)",
            fontSize: 12,
            lineHeight: 1.5,
            userSelect: "text",
            padding: "8px 0",
          }}
        >
          {shownLines.length === 0 ? (
            <div style={{ padding: "24px 16px", color: "var(--text-muted)" }}>(no matching lines)</div>
          ) : (
            shownLines.map((row) => (
              <div
                key={row.num}
                style={{
                  display: "flex",
                  padding: "0 14px",
                  whiteSpace: wrap ? "pre-wrap" : "pre",
                  wordBreak: wrap ? "break-word" : "normal",
                }}
              >
                <span
                  className="tabular"
                  style={{
                    width: 42,
                    paddingRight: 12,
                    textAlign: "right",
                    color: "var(--text-muted)",
                    opacity: 0.55,
                    userSelect: "none",
                    flexShrink: 0,
                  }}
                >
                  {row.num}
                </span>
                <span style={{ flex: 1 }}>
                  {isJsonActive ? renderJsonLine(row.text) : row.text}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
