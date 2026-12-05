import React, { useEffect, useMemo, useState } from "react";
import { Copy, Download, FileText, Search, X } from "lucide-react";
import { writeClipboardText } from "../utils/clipboard";

interface OutputInspectorModalProps {
  command: string;
  output: string;
  onClose: () => void;
}

export const OutputInspectorModal: React.FC<OutputInspectorModalProps> = ({
  command,
  output,
  onClose,
}) => {
  const [mode, setMode] = useState<"formatted" | "raw">("formatted");
  const [copied, setCopied] = useState(false);
  const [filterText, setFilterText] = useState("");

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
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

  const displayedText = useMemo(() => {
    const base = mode === "formatted" && parsedJson ? parsedJson : output || "(empty)";
    const needle = filterText.trim().toLowerCase();
    if (!needle) return base;
    const matched = base
      .split(/\r?\n/)
      .filter((line) => line.toLowerCase().includes(needle));
    return matched.length > 0 ? matched.join("\n") : "(no matching lines)";
  }, [mode, parsedJson, output, filterText]);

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
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0, 0, 0, 0.65)",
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
          width: 780,
          maxWidth: "92vw",
          height: "75vh",
          background: "var(--bg-chrome)",
          border: "1px solid var(--border-strong)",
          borderRadius: 8,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: 40,
            padding: "0 12px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <span className="mono" style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            <FileText size={13} style={{ color: "var(--accent)", flexShrink: 0 }} />
            <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>Output · {command}</span>
          </span>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 4, background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", borderRadius: 4, padding: "2px 6px" }}>
              <Search size={11} style={{ color: "var(--text-muted)" }} />
              <input
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter lines..."
                className="mono"
                style={{ width: 130, background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 11.5 }}
              />
            </div>
            {parsedJson && (
              <>
                <button
                  type="button"
                  className={`action-chip ${mode === "formatted" ? "primary" : ""}`}
                  onClick={() => setMode("formatted")}
                >
                  Pretty JSON
                </button>
                <button
                  type="button"
                  className={`action-chip ${mode === "raw" ? "primary" : ""}`}
                  onClick={() => setMode("raw")}
                >
                  Raw
                </button>
              </>
            )}
            <button
              type="button"
              className="action-chip"
              onClick={() => {
                void writeClipboardText(displayedText)
                  .then(() => {
                    setCopied(true);
                    setTimeout(() => setCopied(false), 1500);
                  })
                  .catch(() => {});
              }}
            >
              <Copy size={11} /> {copied ? "Copied" : "Copy"}
            </button>
            <button type="button" className="action-chip" onClick={handleSave} title="Save to neuroshell-output.txt">
              <Download size={11} /> Save
            </button>
            <button type="button" className="icon-btn" onClick={onClose} title="Close (Esc)">
              <X size={13} />
            </button>
          </div>
        </div>
        <pre
          className="mono"
          style={{
            flex: 1,
            margin: 0,
            padding: 12,
            overflow: "auto",
            background: "var(--bg-canvas)",
            color: "var(--text-primary)",
            fontSize: 12,
            lineHeight: 1.45,
            userSelect: "text",
          }}
        >
          {displayedText}
        </pre>
      </div>
    </div>
  );
};
