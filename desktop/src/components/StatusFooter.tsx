import React from "react";
import { Activity, Cpu, Download, GitBranch, HardDrive, LayoutGrid, Loader2, Network, Sparkles } from "lucide-react";
import type { IpcStatusResponse, ModelBootstrapState, MonitorTabId, PaneMeta, TelemetrySnapshot } from "../types";

interface StatusFooterProps {
  pane: PaneMeta | undefined;
  paneCount: number;
  telemetry: TelemetrySnapshot | null;
  cpuHistory: number[];
  ipcStatus: IpcStatusResponse;
  modelStatus: ModelBootstrapState | null;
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
  if (bytesPerSec < 1024) return `${bytesPerSec} B/s`;
  if (bytesPerSec < 1024 * 1024) return `${(bytesPerSec / 1024).toFixed(0)} KB/s`;
  return `${(bytesPerSec / (1024 * 1024)).toFixed(1)} MB/s`;
}

const MiniSparkline: React.FC<{ values: number[]; color: string }> = ({ values, color }) => {
  const pts = values.slice(-20);
  if (pts.length < 2) return null;
  const w = 36;
  const h = 11;
  const path = pts
    .map((v, i) => {
      const x = (i / (pts.length - 1)) * w;
      const y = h - Math.min(100, Math.max(0, v)) * (h / 100);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg width={w} height={h} style={{ display: "block" }}>
      <path d={path} fill="none" stroke={color} strokeWidth="1.4" />
    </svg>
  );
};

export const StatusFooter: React.FC<StatusFooterProps> = ({
  pane,
  paneCount,
  telemetry,
  cpuHistory,
  ipcStatus,
  modelStatus,
  aiEnabled,
  onEqualizePanes,
  onOpenMonitor,
  onOpenPalette,
  onToggleModelToast,
}) => {
  const cpuPct = telemetry ? Math.round(telemetry.cpu_total_pct) : 0;
  const ramPct = telemetry ? Math.round(telemetry.ram_pct) : 0;
  const ramUsed = telemetry ? fmtBytesGb(telemetry.ram_used_bytes) : "0.0";
  const ramTotal = telemetry ? fmtBytesGb(telemetry.ram_total_bytes) : "0.0";
  const ramColor = ramPct > 85 ? "var(--danger)" : ramPct > 70 ? "var(--warn)" : "var(--accent)";
  const cpuColor = cpuPct > 85 ? "var(--danger)" : cpuPct > 65 ? "var(--warn)" : "var(--info)";

  return (
    <footer className="status-footer mono tabular">
      <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0, overflow: "hidden" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5, color: "var(--text-primary)", flexShrink: 0 }}>
          <span
            style={{
              width: 7,
              height: 7,
              borderRadius: "50%",
              background: pane?.exited ? "var(--danger)" : "var(--accent)",
            }}
          />
          {pane?.shellName || "Shell"}
        </span>

        {pane?.cwd && (
          <span
            style={{
              color: "var(--text-muted)",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              maxWidth: 300,
            }}
            title={pane.cwd}
          >
            {pane.cwd}
          </span>
        )}

        {pane?.gitBranch && (
          <span style={{ display: "inline-flex", alignItems: "center", gap: 4, color: "var(--info)", flexShrink: 0 }}>
            <GitBranch size={11} />
            {pane.gitBranch}
          </span>
        )}

        {paneCount > 1 && (
          <button
            type="button"
            className="hud-pill mono"
            onClick={onEqualizePanes}
            title="Click to balance split panes evenly (Ctrl+Shift+=)"
          >
            <LayoutGrid size={11} style={{ color: "var(--accent)" }} />
            <span>{paneCount} panes</span>
          </button>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
        {telemetry && (
          <>
            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("cpu")}
              title="Click for real-time per-core CPU monitor"
            >
              <Cpu size={11} style={{ color: cpuColor }} />
              <span>CPU {cpuPct}%</span>
              <MiniSparkline values={cpuHistory} color={cpuColor} />
            </button>

            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("ram")}
              title="Click for real-time RAM & process memory monitor"
            >
              <HardDrive size={11} style={{ color: ramColor }} />
              <span style={{ color: ramColor }}>
                RAM {ramUsed}/{ramTotal}GB ({ramPct}%)
              </span>
            </button>

            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("ports")}
              title="Click for real-time Network & Open Ports"
            >
              <Network size={11} />
              <span>↓{fmtRate(telemetry.net_rx_bytes_sec)} ↑{fmtRate(telemetry.net_tx_bytes_sec)}</span>
            </button>

            <button
              type="button"
              className="hud-pill mono tabular"
              onClick={() => onOpenMonitor("ports")}
              title="Click for live listening TCP/UDP ports"
            >
              <Activity size={11} />
              <span>{telemetry.open_ports.length} ports</span>
            </button>
          </>
        )}

        {(() => {
          const phase = modelStatus?.phase;
          const isDl =
            phase === "downloading_tier1" ||
            phase === "downloading_tier2" ||
            phase === "downloading_runtime";
          const isVerify = phase === "verifying";
          const isErr = phase === "error";
          const modelsMissingAfterSetup =
            phase === "ready" &&
            ipcStatus.connected &&
            (ipcStatus.model_state === "missing" || ipcStatus.tier1_ready === false);
          const isLoading =
            !isErr &&
            (phase === "loading" ||
              phase === "checking" ||
              (!ipcStatus.connected && phase !== "ready") ||
              ipcStatus.model_state === "loading");
          const isWarmingOffline = !isErr && !isLoading && !ipcStatus.connected && phase === "ready";
          const showToastOnClick = isDl || isVerify || isErr || (isLoading && modelStatus?.is_first_setup);

          let label = "AI: Local Ready";
          let icon = (
            <Sparkles
              size={11}
              style={{ color: aiEnabled && ipcStatus.connected ? "var(--accent)" : "var(--text-muted)" }}
            />
          );
          if (!aiEnabled) {
            label = "AI: Raw";
          } else if (isDl && modelStatus) {
            label = `AI: Downloading ${modelStatus.percent}%`;
            icon = <Download size={11} style={{ color: "var(--info)" }} />;
          } else if (isVerify) {
            label = "AI: Verifying...";
            icon = <Loader2 size={11} className="ns-spin" style={{ color: "var(--info)" }} />;
          } else if (isErr) {
            label = "AI: Setup Paused";
            icon = <Sparkles size={11} style={{ color: "var(--warn)" }} />;
          } else if (isLoading) {
            label = "AI: Model Loading...";
            icon = <Loader2 size={11} className="ns-spin" style={{ color: "var(--accent)" }} />;
          } else if (isWarmingOffline) {
            label = "AI: Engine Warming...";
            icon = <Loader2 size={11} className="ns-spin" style={{ color: "var(--warn)" }} />;
          } else if (modelsMissingAfterSetup) {
            label = "AI: Rule Engine";
            icon = <Sparkles size={11} style={{ color: "var(--warn)" }} />;
          }

          return (
            <button
              type="button"
              className="hud-pill mono"
              onClick={showToastOnClick ? onToggleModelToast : onOpenPalette}
              title={
                showToastOnClick
                  ? `${modelStatus?.detail || label} — Click to toggle setup card`
                  : "Open Command Palette (Ctrl+K)"
              }
            >
              {icon}
              <span>{label}</span>
            </button>
          );
        })()}
      </div>
    </footer>
  );
};
