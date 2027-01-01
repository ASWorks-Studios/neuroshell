import React, { useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import {
  Activity,
  Cpu,
  HardDrive,
  Network,
  OctagonX,
  PanelBottom,
  PanelRight,
  Pause,
  Play,
  Search,
  X,
} from "lucide-react";
import { useTelemetryState } from "../stores/telemetryStore";
import type { MonitorTabId, TelemetrySnapshot } from "../types";

interface LiveMonitorDrawerProps {
  activeTab: MonitorTabId;
  drawerSide: "right" | "bottom";
  drawerSize: number;
  onSelectTab: (tab: MonitorTabId) => void;
  onToggleDock: () => void;
  onResizeDrawer: (nextSize: number) => void;
  onClose: () => void;
}

function fmtMemMb(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(0)} MB`;
}

function fmtGb(bytes: number): string {
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function fmtRate(bytesPerSec: number): string {
  if (bytesPerSec < 1024) return `${bytesPerSec} B/s`;
  if (bytesPerSec < 1024 * 1024) return `${(bytesPerSec / 1024).toFixed(1)} KB/s`;
  return `${(bytesPerSec / (1024 * 1024)).toFixed(2)} MB/s`;
}

function fmtUptime(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (h >= 24) {
    const d = Math.floor(h / 24);
    return `${d}d ${h % 24}h`;
  }
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function buildSmoothPath(points: { x: number; y: number }[]): string {
  if (points.length < 2) return "";
  let d = `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)}`;
  for (let i = 1; i < points.length; i++) {
    const prev = points[i - 1];
    const curr = points[i];
    const cx = (prev.x + curr.x) / 2;
    d += ` C${cx.toFixed(1)},${prev.y.toFixed(1)} ${cx.toFixed(1)},${curr.y.toFixed(1)} ${curr.x.toFixed(1)},${curr.y.toFixed(1)}`;
  }
  return d;
}

const SparkChart: React.FC<{
  id: string;
  values: number[];
  colorVar: string;
  height?: number;
  maxVal?: number;
  label?: string;
  peakLabel?: string;
}> = ({ id, values, colorVar, height = 62, maxVal = 100, label, peakLabel }) => {
  const pts = values.slice(-60);
  const w = 320;
  const gradId = `ns_grad_${id}`;

  const { linePath, fillPath } = useMemo(() => {
    if (pts.length < 2) return { linePath: "", fillPath: "" };
    const safeMax = Math.max(1, maxVal);
    const coords = pts.map((v, idx) => {
      const x = (idx / Math.max(1, pts.length - 1)) * w;
      const clamped = Math.min(safeMax, Math.max(0, v));
      const y = height - (clamped / safeMax) * (height - 8) - 4;
      return { x, y };
    });
    const lp = buildSmoothPath(coords);
    return {
      linePath: lp,
      fillPath: lp ? `${lp} L${w},${height} L0,${height} Z` : "",
    };
  }, [pts, height, maxVal]);

  return (
    <div
      style={{
        background: "var(--bg-canvas)",
        border: "1px solid var(--border-hairline)",
        borderRadius: 8,
        padding: "8px 10px 6px",
      }}
    >
      {(label || peakLabel) && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            fontSize: 10.5,
            color: "var(--text-muted)",
            marginBottom: 6,
          }}
        >
          <span>{label}</span>
          {peakLabel && <span className="mono tabular">{peakLabel}</span>}
        </div>
      )}
      <svg
        viewBox={`0 0 ${w} ${height}`}
        preserveAspectRatio="none"
        style={{ width: "100%", height, display: "block" }}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={colorVar} stopOpacity="0.24" />
            <stop offset="100%" stopColor={colorVar} stopOpacity="0.01" />
          </linearGradient>
        </defs>
        <line x1="0" y1={height * 0.33} x2={w} y2={height * 0.33} stroke="var(--border-hairline)" strokeDasharray="2,4" vectorEffect="non-scaling-stroke" />
        <line x1="0" y1={height * 0.66} x2={w} y2={height * 0.66} stroke="var(--border-hairline)" strokeDasharray="2,4" vectorEffect="non-scaling-stroke" />
        {fillPath && <path d={fillPath} fill={`url(#${gradId})`} />}
        {linePath && <path d={linePath} fill="none" stroke={colorVar} strokeWidth="1.75" strokeLinecap="round" vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
  );
};

export const LiveMonitorDrawer: React.FC<LiveMonitorDrawerProps> = React.memo(({
  activeTab,
  drawerSide,
  drawerSize,
  onSelectTab,
  onToggleDock,
  onResizeDrawer,
  onClose,
}) => {
  const { telemetry, cpuHistory, ramHistory, rxHistory } = useTelemetryState();
  const [paused, setPaused] = useState(false);
  const [frozenSnap, setFrozenSnap] = useState<TelemetrySnapshot | null>(null);
  const [procFilter, setProcFilter] = useState("");
  const [portFilter, setPortFilter] = useState("");
  const [procSort, setProcSort] = useState<"ram" | "cpu">("ram");
  const [confirmKillPid, setConfirmKillPid] = useState<number | null>(null);
  const [killMsg, setKillMsg] = useState("");
  const killTimerRef = useRef<number | null>(null);
  const resizeCleanupRef = useRef<(() => void) | null>(null);

  const snap = paused && frozenSnap ? frozenSnap : telemetry;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "INPUT" && !(e.target as HTMLElement).classList.contains("xterm-helper-textarea")) {
          (e.target as HTMLElement).blur();
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      resizeCleanupRef.current?.();
      resizeCleanupRef.current = null;
      if (killTimerRef.current !== null) {
        window.clearTimeout(killTimerRef.current);
        killTimerRef.current = null;
      }
    };
  }, [onClose]);

  const togglePause = () => {
    if (!paused && telemetry) {
      setFrozenSnap(telemetry);
      setPaused(true);
    } else {
      setPaused(false);
      setFrozenSnap(null);
    }
  };

  const startResize = (e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    resizeCleanupRef.current?.();
    const startX = e.clientX;
    const startY = e.clientY;
    const startSize = drawerSize;
    const prevCursor = document.body.style.cursor;
    const prevSelect = document.body.style.userSelect;
    document.body.style.cursor = drawerSide === "right" ? "col-resize" : "row-resize";
    document.body.style.userSelect = "none";

    let raf = 0;
    let pendingSize: number | null = null;

    const onMove = (mv: MouseEvent) => {
      if (drawerSide === "right") {
        const maxRight = Math.max(300, Math.min(720, window.innerWidth - 280));
        pendingSize = Math.min(maxRight, Math.max(300, startSize + (startX - mv.clientX)));
      } else {
        const maxBottom = Math.max(200, Math.min(520, window.innerHeight - 200));
        pendingSize = Math.min(maxBottom, Math.max(200, startSize + (startY - mv.clientY)));
      }
      if (!raf) {
        raf = requestAnimationFrame(() => {
          raf = 0;
          if (pendingSize !== null) onResizeDrawer(pendingSize);
        });
      }
    };

    const onUp = () => {
      if (raf) cancelAnimationFrame(raf);
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevSelect;
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      window.removeEventListener("blur", onUp);
      resizeCleanupRef.current = null;
    };
    resizeCleanupRef.current = onUp;
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    window.addEventListener("blur", onUp);
  };

  const sortedProcesses = useMemo(() => {
    if (!snap) return [];
    const q = procFilter.trim().toLowerCase();
    const list = snap.top_processes.filter(
      (p) => !q || p.name.toLowerCase().includes(q) || String(p.pid).includes(q)
    );
    return [...list].sort((a, b) =>
      procSort === "ram" ? b.memory_bytes - a.memory_bytes : b.cpu_pct - a.cpu_pct
    );
  }, [snap, procFilter, procSort]);

  const filteredPorts = useMemo(() => {
    if (!snap) return [];
    const q = portFilter.trim().toLowerCase();
    return snap.open_ports.filter(
      (pt) =>
        !q ||
        String(pt.port).includes(q) ||
        pt.process_name.toLowerCase().includes(q) ||
        pt.protocol.toLowerCase().includes(q)
    );
  }, [snap, portFilter]);

  const netPeak = useMemo(() => {
    const mx = rxHistory.reduce((acc, v) => Math.max(acc, v), 0);
    return Math.max(64 * 1024, Math.ceil(mx * 1.15));
  }, [rxHistory]);

  const handleKill = async (pid: number) => {
    const setTimedMsg = (msg: string, ms: number) => {
      setKillMsg(msg);
      if (killTimerRef.current !== null) window.clearTimeout(killTimerRef.current);
      killTimerRef.current = window.setTimeout(() => {
        killTimerRef.current = null;
        setKillMsg("");
      }, ms);
    };
    try {
      await invoke("kill_process", { pid });
      setConfirmKillPid(null);
      setTimedMsg(`Terminated PID ${pid}`, 2500);
    } catch (e) {
      setConfirmKillPid(null);
      setTimedMsg(String(e), 3500);
    }
  };

  return (
    <div
      className="drawer-shell"
      style={
        drawerSide === "right"
          ? { width: drawerSize, flexDirection: "row" }
          : { height: drawerSize, flexDirection: "column" }
      }
    >
      <div
        className={drawerSide === "right" ? "drawer-resizer-v" : "drawer-resizer-h"}
        onMouseDown={startResize}
        title="Drag to resize telemetry drawer"
      />

      <aside className="drawer-panel">
        {/* Header */}
        <div
          style={{
            height: 38,
            padding: "0 10px 0 12px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12, fontWeight: 600 }}>
            <span
              className="tab-status-dot"
              style={{ background: paused ? "var(--warn)" : "var(--accent)" }}
            />
            <span>Telemetry</span>
            {snap && (
              <span className="mono tabular" style={{ fontSize: 10.5, fontWeight: 400, color: "var(--text-muted)" }}>
                up {fmtUptime(snap.uptime_secs)}
              </span>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 2 }}>
            <button type="button" className="action-chip" onClick={togglePause} title="Pause / resume sampling">
              {paused ? <Play size={10} /> : <Pause size={10} />}
              <span>{paused ? "Resume" : "Pause"}</span>
            </button>
            <button
              type="button"
              className="icon-btn"
              style={{ padding: "0 5px" }}
              onClick={onToggleDock}
              title={drawerSide === "right" ? "Dock Bottom" : "Dock Right"}
            >
              {drawerSide === "right" ? <PanelBottom size={13} /> : <PanelRight size={13} />}
            </button>
            <button type="button" className="icon-btn" style={{ padding: "0 5px" }} onClick={onClose} title="Close (Esc)">
              <X size={13} />
            </button>
          </div>
        </div>

        {/* Segmented Tabs */}
        <div style={{ padding: "8px 10px 6px" }}>
          <div className="segmented-control">
            {(
              [
                { id: "ram", label: "RAM", icon: HardDrive },
                { id: "cpu", label: "CPU", icon: Cpu },
                { id: "processes", label: "Procs", icon: Activity },
                { id: "ports", label: "Ports", icon: Network },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                className={`segmented-btn ${activeTab === id ? "active" : ""}`}
                onClick={() => onSelectTab(id)}
              >
                <Icon size={11} />
                <span>{label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Body */}
        <div style={{ flex: 1, overflowY: "auto", padding: "4px 10px 12px", display: "flex", flexDirection: "column", gap: 10 }}>
          {!snap ? (
            <div style={{ color: "var(--text-muted)", fontSize: 12, padding: 14 }}>
              Connecting to native telemetry stream...
            </div>
          ) : (
            <>
              {killMsg && (
                <div
                  style={{
                    fontSize: 11,
                    padding: "6px 9px",
                    borderRadius: 6,
                    background: "var(--info-dim)",
                    border: "1px solid var(--info-border)",
                    color: "var(--info)",
                  }}
                >
                  {killMsg}
                </div>
              )}

              {activeTab === "ram" && (
                <>
                  <div
                    style={{
                      background: "var(--bg-surface)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 8,
                      padding: 11,
                      boxShadow: "var(--specular-top)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 7 }}>
                      <span className="popover-section-label" style={{ padding: 0 }}>Physical Memory</span>
                      <span
                        className="mono tabular"
                        style={{
                          fontSize: 15,
                          fontWeight: 600,
                          color: snap.ram_pct > 85 ? "var(--danger)" : snap.ram_pct > 70 ? "var(--warn)" : "var(--accent)",
                        }}
                      >
                        {snap.ram_pct.toFixed(1)}%
                      </span>
                    </div>
                    <div style={{ height: 6, borderRadius: 999, background: "var(--bg-canvas)", overflow: "hidden" }}>
                      <div
                        style={{
                          width: `${Math.min(100, snap.ram_pct)}%`,
                          height: "100%",
                          borderRadius: 999,
                          background: snap.ram_pct > 85 ? "var(--danger)" : snap.ram_pct > 70 ? "var(--warn)" : "var(--accent)",
                          transition: "width 0.35s ease",
                        }}
                      />
                    </div>
                    <div
                      className="mono tabular"
                      style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "var(--text-muted)", marginTop: 8 }}
                    >
                      <span>{fmtGb(snap.ram_used_bytes)} used</span>
                      <span>{fmtGb(snap.ram_available_bytes)} free</span>
                      <span>{fmtGb(snap.ram_total_bytes)} total</span>
                    </div>
                    {snap.swap_total_bytes > 0 && (
                      <div className="mono tabular" style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 4 }}>
                        Commit {fmtGb(snap.swap_used_bytes)} / {fmtGb(snap.swap_total_bytes)}
                      </div>
                    )}
                  </div>

                  <SparkChart id="ram" values={ramHistory} colorVar="var(--accent)" label="Memory Usage (60s)" peakLabel="100%" />

                  <div>
                    <div className="popover-section-label" style={{ padding: "0 4px 4px" }}>Top Memory Consumers</div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                      {snap.top_processes.slice(0, 8).map((p) => {
                        const pctOfTotal = snap.ram_total_bytes > 0 ? (p.memory_bytes / snap.ram_total_bytes) * 100 : 0;
                        return (
                          <div key={p.pid} className="metric-row mono tabular" title={`${p.name} (PID ${p.pid})`}>
                            <div
                              className="metric-row-bar"
                              style={{ width: `${Math.min(100, pctOfTotal * 3.5)}%`, background: "var(--accent)" }}
                            />
                            <div className="metric-row-content">
                              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
                                {p.name} <span style={{ color: "var(--text-muted)" }}>#{p.pid}</span>
                              </span>
                              <span style={{ color: "var(--text-muted)", fontSize: 10.5 }}>{pctOfTotal.toFixed(1)}%</span>
                              <span style={{ color: "var(--text-primary)", minWidth: 56, textAlign: "right" }}>
                                {fmtMemMb(p.memory_bytes)}
                              </span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}

              {activeTab === "cpu" && (
                <>
                  <div
                    style={{
                      background: "var(--bg-surface)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 8,
                      padding: 11,
                      boxShadow: "var(--specular-top)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
                      <span className="popover-section-label" style={{ padding: 0 }}>Processor Load</span>
                      <span className="mono tabular" style={{ fontSize: 15, fontWeight: 600, color: "var(--info)" }}>
                        {snap.cpu_total_pct.toFixed(1)}%
                      </span>
                    </div>
                    <div style={{ fontSize: 10.5, color: "var(--text-muted)", marginBottom: 8 }}>
                      {snap.cpu_brand || "Host Processor"} · {snap.cpu_freq_mhz} MHz · {snap.cpu_cores_pct.length}T
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 5 }}>
                      {snap.cpu_cores_pct.slice(0, 32).map((corePct, idx) => (
                        <div
                          key={idx}
                          className="mono tabular"
                          style={{
                            background: "var(--bg-canvas)",
                            borderRadius: 5,
                            padding: "4px 6px",
                            fontSize: 10,
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                            <span style={{ color: "var(--text-muted)" }}>C{idx}</span>
                            <span>{Math.round(corePct)}%</span>
                          </div>
                          <div style={{ height: 3.5, background: "var(--bg-surface)", borderRadius: 999, overflow: "hidden" }}>
                            <div
                              style={{
                                width: `${Math.min(100, corePct)}%`,
                                height: "100%",
                                borderRadius: 999,
                                background: corePct > 80 ? "var(--danger)" : corePct > 55 ? "var(--warn)" : "var(--info)",
                              }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <SparkChart id="cpu" values={cpuHistory} colorVar="var(--info)" label="Total CPU Load (60s)" peakLabel="100%" />
                </>
              )}

              {activeTab === "processes" && (
                <>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <div
                      style={{
                        flex: 1,
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        background: "var(--bg-canvas)",
                        border: "1px solid var(--border-hairline)",
                        borderRadius: 6,
                        padding: "4px 8px",
                      }}
                    >
                      <Search size={12} style={{ color: "var(--text-muted)" }} />
                      <input
                        value={procFilter}
                        onChange={(e) => setProcFilter(e.target.value)}
                        placeholder="Filter name or PID..."
                        className="mono"
                        style={{ width: "100%", border: "none", outline: "none", background: "transparent", color: "var(--text-primary)", fontSize: 11.5 }}
                      />
                    </div>
                    <div className="segmented-control" style={{ flexShrink: 0, width: 88 }}>
                      <button type="button" className={`segmented-btn ${procSort === "ram" ? "active" : ""}`} onClick={() => setProcSort("ram")}>
                        RAM
                      </button>
                      <button type="button" className={`segmented-btn ${procSort === "cpu" ? "active" : ""}`} onClick={() => setProcSort("cpu")}>
                        CPU
                      </button>
                    </div>
                  </div>

                  <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                    {sortedProcesses.map((p) => {
                      const barPct =
                        procSort === "ram"
                          ? snap.ram_total_bytes > 0
                            ? (p.memory_bytes / snap.ram_total_bytes) * 350
                            : 0
                          : p.cpu_pct;
                      return (
                        <div key={p.pid} className="metric-row mono tabular">
                          <div
                            className="metric-row-bar"
                            style={{
                              width: `${Math.min(100, barPct)}%`,
                              background: procSort === "ram" ? "var(--accent)" : "var(--info)",
                            }}
                          />
                          <div className="metric-row-content">
                            <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={p.name}>
                              {p.name} <span style={{ color: "var(--text-muted)" }}>#{p.pid}</span>
                            </span>
                            <span style={{ color: "var(--info)", minWidth: 40, textAlign: "right" }}>
                              {p.cpu_pct.toFixed(1)}%
                            </span>
                            <span style={{ color: "var(--text-secondary)", minWidth: 52, textAlign: "right" }}>
                              {fmtMemMb(p.memory_bytes)}
                            </span>
                            {confirmKillPid === p.pid ? (
                              <button type="button" className="action-chip danger-solid" style={{ height: 20, padding: "0 7px", fontSize: 10 }} onClick={() => void handleKill(p.pid)}>
                                Kill
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="pane-hdr-btn close"
                                title={`Stop ${p.name} (PID ${p.pid})`}
                                onClick={() => setConfirmKillPid(p.pid)}
                              >
                                <OctagonX size={11.5} />
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}

              {activeTab === "ports" && (
                <>
                  <div
                    style={{
                      background: "var(--bg-surface)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 8,
                      padding: 11,
                      boxShadow: "var(--specular-top)",
                    }}
                  >
                    <div className="popover-section-label" style={{ padding: "0 0 6px" }}>Network & Storage</div>
                    <div className="mono tabular" style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5, marginBottom: 8 }}>
                      <span style={{ color: "var(--accent)" }}>↓ {fmtRate(snap.net_rx_bytes_sec)}</span>
                      <span style={{ color: "var(--info)" }}>↑ {fmtRate(snap.net_tx_bytes_sec)}</span>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                      {snap.disks.map((d) => (
                        <div key={d.mount} className="mono tabular" style={{ fontSize: 10.75 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                            <span>{d.mount}</span>
                            <span style={{ color: "var(--text-muted)" }}>
                              {fmtGb(d.available_bytes)} free / {fmtGb(d.total_bytes)}
                            </span>
                          </div>
                          <div style={{ height: 4, borderRadius: 999, background: "var(--bg-canvas)", overflow: "hidden" }}>
                            <div
                              style={{
                                width: `${Math.min(100, d.used_pct)}%`,
                                height: "100%",
                                borderRadius: 999,
                                background: d.used_pct > 90 ? "var(--danger)" : "var(--accent)",
                              }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <SparkChart
                    id="net"
                    values={rxHistory}
                    maxVal={netPeak}
                    colorVar="var(--accent)"
                    label="Inbound Throughput (60s)"
                    peakLabel={`Peak ${fmtRate(netPeak)}`}
                  />

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      background: "var(--bg-canvas)",
                      border: "1px solid var(--border-hairline)",
                      borderRadius: 6,
                      padding: "4px 8px",
                    }}
                  >
                    <Search size={12} style={{ color: "var(--text-muted)" }} />
                    <input
                      value={portFilter}
                      onChange={(e) => setPortFilter(e.target.value)}
                      placeholder="Filter port or process..."
                      className="mono"
                      style={{ width: "100%", border: "none", outline: "none", background: "transparent", color: "var(--text-primary)", fontSize: 11.5 }}
                    />
                  </div>

                  <div>
                    <div className="popover-section-label" style={{ padding: "0 4px 4px" }}>
                      Listening Sockets ({filteredPorts.length})
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
                      {filteredPorts.map((port, idx) => (
                        <div key={`${port.protocol}-${port.port}-${port.pid}-${idx}`} className="metric-row mono tabular">
                          <div className="metric-row-content">
                            <span style={{ color: "var(--accent)", minWidth: 72 }}>
                              {port.protocol}:{port.port}
                            </span>
                            <span style={{ color: "var(--text-muted)", fontSize: 10 }}>{port.local_addr}</span>
                            <span style={{ flex: 1, textAlign: "right", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {port.process_name} <span style={{ color: "var(--text-muted)" }}>({port.pid})</span>
                            </span>
                            {confirmKillPid === port.pid ? (
                              <button type="button" className="action-chip danger-solid" style={{ height: 20, padding: "0 7px", fontSize: 10 }} onClick={() => void handleKill(port.pid)}>
                                Kill
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="pane-hdr-btn close"
                                title={`Stop ${port.process_name} (PID ${port.pid})`}
                                onClick={() => setConfirmKillPid(port.pid)}
                              >
                                <OctagonX size={11.5} />
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
});
