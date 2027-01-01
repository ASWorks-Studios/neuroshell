import React, { useEffect, useRef, useState } from "react";
import {
  Check,
  Clock,
  Download,
  GitBranch,
  LayoutGrid,
  Loader2,
  Network,
  Radio,
} from "lucide-react";
import { useIpcStatus, useModelStatus, useTelemetryState } from "../stores/telemetryStore";
import type { MonitorTabId, PaneMeta } from "../types";
import { writeClipboardText } from "../utils/clipboard";
import { fmtShortcut } from "../utils/platform";

interface StatusFooterProps {
  pane: PaneMeta | undefined;
  paneCount: number;
  aiEnabled: boolean;
  onEqualizePanes: () => void;
  onOpenMonitor: (tab: MonitorTabId) => void;
  onOpenPalette: () => void;
  onToggleModelToast: () => void;
}

function fmtBytesGb(bytes: number): string {
  return (bytes / (1024 * 1024 * 1024)).toFixed(1);
}

function fmtRate(bytesPerSec: number): string {
  if (bytesPerSec < 1024) return `${bytesPerSec}B/s`;
  if (bytesPerSec < 1024 * 1024) return `${(bytesPerSec / 1024).toFixed(0)}K/s`;
  return `${(bytesPerSec / (1024 * 1024)).toFixed(1)}M/s`;
}

function fmtDuration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
  const m = Math.floor(ms / 60000);
  const s = Math.round((ms % 60000) / 1000);
  return `${m}m ${s}s`;
}

function shortenCwd(cwd: string): string {
  const winHome = /^[a-zA-Z]:\\Users\\[^\\]+/i;
  if (winHome.test(cwd)) return cwd.replace(winHome, "~");
  const unixHome = /^\/(?:home|Users)\/[^/]+/;
  if (unixHome.test(cwd)) return cwd.replace(unixHome, "~");
  return cwd;
}

const MiniSparkline: React.FC<{ values: number[]; color: string }> = ({ values, color }) => {
  const pts = values.slice(-20);
  if (pts.length < 2) return null;
  const w = 34;
  const h = 11;
  const path = pts
    .map((v, i) => {
      const x = (i / (pts.length - 1)) * w;
      const y = h - Math.min(100, Math.max(0, v)) * ((h - 2) / 100) - 1;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg width={w} height={h} style={{ display: "block", opacity: 0.9 }}>
      <path d={path} fill="none" stroke={color} strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};

export const StatusFooter: React.FC<StatusFooterProps> = React.memo(({
  pane,
  paneCount,
  aiEnabled,
  onEqualizePanes,
  onOpenMonitor,
  onOpenPalette,
  onToggleModelToast,
}) => {
  const { telemetry, cpuHistory } = useTelemetryState();
  const ipcStatus = useIpcStatus();
  const modelStatus = useModelStatus();
  const [copiedCwd, setCopiedCwd] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const cpuPct = telemetry ? Math.round(telemetry.cpu_total_pct) : 0;
  const ramPct = telemetry ? Math.round(telemetry.ram_pct) : 0;
  const ramUsed = telemetry ? fmtBytesGb(telemetry.ram_used_bytes) : "0.0";
  const ramTotal = telemetry ? fmtBytesGb(telemetry.ram_total_bytes) : "0.0";
  const ramColor = ramPct > 85 ? "var(--danger)" : ramPct > 70 ? "var(--warn)" : "var(--text-secondary)";
  const cpuColor = cpuPct > 85 ? "var(--danger)" : cpuPct > 65 ? "var(--warn)" : "var(--info)";

  const phase = modelStatus?.phase;
  const isDl =
    phase === "downloading_tier1" ||
    phase === "downloading_tier2" ||
    phase === "downloading_runtime";
  const isVerify = phase === "verifying";
  const isErr = phase === "error";
  const isLoading =
    !isErr &&
    phase !== "disabled" &&
    (phase === "loading" ||
      phase === "checking" ||
      (!ipcStatus.connected && phase !== "ready") ||
      ipcStatus.model_state === "loading");
  const isWarmingOffline = !isErr && !isLoading && !ipcStatus.connected && phase === "ready";
  const modelsMissingAfterSetup =
    phase === "ready" &&
    ipcStatus.connected &&
    (ipcStatus.model_state === "missing" || ipcStatus.tier1_ready === false);
  const showToastOnClick = isDl || isVerify || isErr || (isLoading && modelStatus?.is_first_setup);

  let aiLabel = "Local AI";
  let aiDot = aiEnabled && ipcStatus.connected ? "var(--accent)" : "var(--text-muted)";
  let aiIcon: React.ReactNode = null;

  if (!aiEnabled) {
    aiLabel = "Raw Mode";
    aiDot = "var(--text-muted)";
  } else if (isDl && modelStatus) {
    aiLabel = `Setup ${modelStatus.percent}%`;
    aiIcon = <Download size={10} style={{ color: "var(--info)" }} />;
  } else if (isVerify) {
    aiLabel = "Verifying";
    aiIcon = <Loader2 size={10} className="ns-spin" style={{ color: "var(--info)" }} />;
  } else if (isErr) {
    aiLabel = "Setup Paused";
    aiDot = "var(--warn)";
  } else if (isLoading) {
    aiLabel = "Warming AI";
    aiIcon = <Loader2 size={10} className="ns-spin" style={{ color: "var(--accent)" }} />;
  } else if (isWarmingOffline) {
    aiLabel = "Reconnecting";
    aiIcon = <Loader2 size={10} className="ns-spin" style={{ color: "var(--warn)" }} />;
  } else if (modelsMissingAfterSetup) {
    aiLabel = "Rule Engine";
    aiDot = "var(--warn)";
  }

  return (
    <footer className="status-footer mono tabular">
      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, overflow: "hidden" }}>
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 5,
            color: "var(--text-primary)",
            flexShrink: 0,
            paddingRight: 2,
          }}
        >
          <span
            className="tab-status-dot"
            style={{ background: pane?.exited ? "var(--danger)" : "var(--accent)" }}
          />
          <span>{pane?.shortBadge || "SH"}</span>
        </span>

        {pane?.cwd && (
          <button
            type="button"
            className="hud-pill mono"
            style={{ maxWidth: 270, color: copiedCwd ? "var(--accent)" : "var(--text-secondary)" }}
            onClick={() => {
              void writeClipboardText(pane.cwd)
                .then(() => {
                  setCopiedCwd(true);
                  if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
                  copyTimerRef.current = window.setTimeout(() => setCopiedCwd(false), 1400);
                })
                .catch(() => {});
            }}
            title={`Click to copy path: ${pane.cwd}`}
          >
            {copiedCwd ? (
              <>
                <Check size={10} />
                <span>Copied path</span>
              </>
            ) : (
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {shortenCwd(pane.cwd)}
              </span>
            )}
          </button>
        )}

        {pane?.gitBranch && (
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              color: "var(--info)",
              flexShrink: 0,
              fontSize: 10.75,
            }}
          >
            <GitBranch size={10} />
            <span>{pane.gitBranch}</span>
          </span>
        )}

        {pane?.lastExitCode !== null && pane?.lastExitCode !== undefined && (
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 3,
              fontSize: 10.5,
              flexShrink: 0,
              color: pane.lastExitCode === 0 ? "var(--text-muted)" : "var(--danger)",
            }}
            title={`Last command exit code: ${pane.lastExitCode}`}
          >
            <Clock size={9.5} />
            {pane.lastExitCode === 0 ? "✓" : `✕ ${pane.lastExitCode}`}
            {pane.lastDurationMs != null ? ` ${fmtDuration(pane.lastDurationMs)}` : ""}
          </span>
        )}

        {paneCount > 1 && (
          <button
            type="button"
            className="hud-pill mono"
            onClick={onEqualizePanes}
            title={`Balance split panes evenly (${fmtShortcut("Ctrl+Shift+=")})`}
          >
            <LayoutGrid size={10} style={{ color: "var(--accent)" }} />
            <span>{paneCount}</span>
          </button>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
        {telemetry && (
          <>
            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("cpu")}
              title="Open CPU per-core telemetry"
            >
              <span style={{ color: "var(--text-muted)" }}>CPU</span>
              <span style={{ color: cpuColor }}>{cpuPct}%</span>
              <MiniSparkline values={cpuHistory} color={cpuColor} />
            </button>

            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("ram")}
              title={`RAM ${ramUsed} / ${ramTotal} GB — click to inspect`}
            >
              <span style={{ color: "var(--text-muted)" }}>RAM</span>
              <span style={{ color: ramColor }}>{ramPct}%</span>
            </button>

            <button
              type="button"
              className="hud-pill mono tabular footer-secondary"
              onClick={() => onOpenMonitor("ports")}
              title="Network throughput & open ports"
            >
              <Network size={10} />
              <span>↓{fmtRate(telemetry.net_rx_bytes_sec)} ↑{fmtRate(telemetry.net_tx_bytes_sec)}</span>
            </button>

            <button
              type="button"
              className="hud-pill mono tabular footer-secondary"
              onClick={() => onOpenMonitor("ports")}
              title="Active listening TCP/UDP ports"
            >
              <Radio size={10} />
              <span>{telemetry.open_ports.length}</span>
            </button>

            <span className="footer-divider" />
          </>
        )}

        <button
          type="button"
          className="hud-pill mono"
          onClick={showToastOnClick ? onToggleModelToast : onOpenPalette}
          title={
            showToastOnClick
              ? `${modelStatus?.detail || aiLabel} — click to view setup progress`
              : `Open Command Palette (${fmtShortcut("Ctrl+K")} / F1)`
          }
        >
          {aiIcon || <span className="tab-status-dot" style={{ background: aiDot }} />}
          <span>{aiLabel}</span>
        </button>
      </div>
    </footer>
  );
});
