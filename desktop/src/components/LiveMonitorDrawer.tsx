import React, { useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import {
  Activity,
  Cpu,
  HardDrive,
  Network,
  PanelBottom,
  PanelRight,
  Pause,
  Play,
  Search,
  Skull,
  X,
} from "lucide-react";
import type { MonitorTabId, TelemetrySnapshot } from "../types";

interface LiveMonitorDrawerProps {
  telemetry: TelemetrySnapshot | null;
  cpuHistory: number[];
  ramHistory: number[];
  rxHistory: number[];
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

const SparkChart: React.FC<{
  values: number[];
  color: string;
  height?: number;
  maxVal?: number;
  label?: string;
}> = ({ values, color, height = 56, maxVal = 100, label }) => {
  const pts = values.slice(-60);
  const w = 320;
  const path = useMemo(() => {
    if (pts.length < 2) return "";
    return pts
      .map((v, idx) => {
        const x = (idx / Math.max(1, pts.length - 1)) * w;
        const clamped = Math.min(maxVal, Math.max(0, v));
        const y = height - (clamped / Math.max(1, maxVal)) * (height - 6) - 3;
        return `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }, [pts, height, maxVal]);

  const fillPath = useMemo(() => {
    if (!path) return "";
    return `${path} L${w},${height} L0,${height} Z`;
  }, [path, height]);

  return (
    <div style={{ position: "relative", background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", borderRadius: 6, padding: "6px 8px" }}>
      {label && (
        <div style={{ fontSize: 10.5, color: "var(--text-muted)", marginBottom: 4 }}>{label}</div>
      )}
      <svg viewBox={`0 0 ${w} ${height}`} style={{ width: "100%", height, display: "block" }}>
        <line x1="0" y1={height * 0.25} x2={w} y2={height * 0.25} stroke="var(--border-hairline)" strokeDasharray="3,3" />
        <line x1="0" y1={height * 0.5} x2={w} y2={height * 0.5} stroke="var(--border-hairline)" strokeDasharray="3,3" />
        <line x1="0" y1={height * 0.75} x2={w} y2={height * 0.75} stroke="var(--border-hairline)" strokeDasharray="3,3" />
        {fillPath && <path d={fillPath} fill={color} fillOpacity="0.12" />}
        {path && <path d={path} fill="none" stroke={color} strokeWidth="1.8" />}
      </svg>
    </div>
  );
};

export const LiveMonitorDrawer: React.FC<LiveMonitorDrawerProps> = ({
  telemetry,
  cpuHistory,
  ramHistory,
  rxHistory,
  activeTab,
  drawerSide,
  drawerSize,
  onSelectTab,
  onToggleDock,
  onResizeDrawer,
  onClose,
}) => {
  const [paused, setPaused] = useState(false);
  const [frozenSnap, setFrozenSnap] = useState<TelemetrySnapshot | null>(null);
  const [procFilter, setProcFilter] = useState("");
  const [portFilter, setPortFilter] = useState("");
  const [procSort, setProcSort] = useState<"ram" | "cpu">("ram");
  const [confirmKillPid, setConfirmKillPid] = useState<number | null>(null);
  const [killMsg, setKillMsg] = useState("");

  const snap = paused && frozenSnap ? frozenSnap : telemetry;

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
    const startX = e.clientX;
    const startY = e.clientY;
    const startSize = drawerSize;

    const onMove = (mv: MouseEvent) => {
      if (drawerSide === "right") {
        const maxRight = Math.max(300, Math.min(720, window.innerWidth - 280));
        const next = Math.min(maxRight, Math.max(300, startSize + (startX - mv.clientX)));
        onResizeDrawer(next);
      } else {
        const maxBottom = Math.max(200, Math.min(520, window.innerHeight - 200));
        const next = Math.min(maxBottom, Math.max(200, startSize + (startY - mv.clientY)));
        onResizeDrawer(next);
      }
    };

    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const sortedProcesses = useMemo(() => {
    if (!snap) return [];
    const q = procFilter.trim().toLowerCase();
    const list = snap.top_processes.filter((p) =>
      !q || p.name.toLowerCase().includes(q) || String(p.pid).includes(q)
    );
    return [...list].sort((a, b) =>
      procSort === "ram" ? b.memory_bytes - a.memory_bytes : b.cpu_pct - a.cpu_pct
    );
  }, [snap, procFilter, procSort]);

  const filteredPorts = useMemo(() => {
    if (!snap) return [];
    const q = portFilter.trim().toLowerCase();
    return snap.open_ports.filter(
      (pt) => !q || String(pt.port).includes(q) || pt.process_name.toLowerCase().includes(q) || pt.protocol.toLowerCase().includes(q)
    );
  }, [snap, portFilter]);

  const handleKill = async (pid: number) => {
    try {
      await invoke("kill_process", { pid });
      setKillMsg(`Terminated PID ${pid}`);
      setConfirmKillPid(null);
      setTimeout(() => setKillMsg(""), 2500);
    } catch (e) {
      setKillMsg(String(e));
      setConfirmKillPid(null);
      setTimeout(() => setKillMsg(""), 3500);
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
        title="Drag to resize Live Monitor"
      />

      <aside className="drawer-panel">
        {/* Header */}
        <div
          style={{
            height: 36,
            padding: "0 10px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, fontWeight: 600 }}>
            <span
              style={{
                width: 7,
                height: 7,
                borderRadius: "50%",
                background: paused ? "var(--warn)" : "var(--accent)",
              }}
            />
            <span>Live Telemetry</span>
            {snap && (
              <span className="mono tabular" style={{ fontSize: 10.5, fontWeight: 400, color: "var(--text-muted)" }}>
                up {fmtUptime(snap.uptime_secs)}
              </span>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 3 }}>
            <button type="button" className="action-chip" onClick={togglePause} title="Pause/Resume live sampling">
              {paused ? <Play size={11} /> : <Pause size={11} />}
              <span>{paused ? "Resume" : "Pause"}</span>
            </button>
            <button
              type="button"
              className="icon-btn"
              onClick={onToggleDock}
              title={drawerSide === "right" ? "Dock to Bottom" : "Dock to Right"}
            >
              {drawerSide === "right" ? <PanelBottom size={13} /> : <PanelRight size={13} />}
            </button>
            <button type="button" className="icon-btn" onClick={onClose} title="Close Live Monitor (Ctrl+Shift+M)">
              <X size={13} />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div
          style={{
            display: "flex",
            borderBottom: "1px solid var(--border-hairline)",
            padding: "4px 8px",
            gap: 4,
            background: "var(--bg-canvas)",
          }}
        >
          {(
            [
              { id: "ram", label: "RAM", icon: HardDrive },
              { id: "cpu", label: "CPU", icon: Cpu },
              { id: "processes", label: "Processes", icon: Activity },
              { id: "ports", label: "Ports & Net", icon: Network },
            ] as const
          ).map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              className={`icon-btn ${activeTab === id ? "active" : ""}`}
              style={{ flex: 1, justifyContent: "center" }}
              onClick={() => onSelectTab(id)}
            >
              <Icon size={12} />
              <span>{label}</span>
            </button>
          ))}
        </div>

        {/* Scrollable Telemetry Body */}
        <div style={{ flex: 1, overflowY: "auto", padding: 10, display: "flex", flexDirection: "column", gap: 10 }}>
          {!snap ? (
            <div style={{ color: "var(--text-muted)", fontSize: 12, padding: 16 }}>
              Initializing native Win32 telemetry stream...
            </div>
          ) : (
            <>
              {killMsg && (
                <div style={{ fontSize: 11.5, padding: "5px 8px", borderRadius: 5, background: "var(--info-dim)", color: "var(--info)" }}>
                  {killMsg}
                </div>
              )}

              {activeTab === "ram" && (
                <>
                  <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-hairline)", borderRadius: 6, padding: 10 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 6 }}>
                      <span style={{ fontSize: 11.5, color: "var(--text-secondary)", fontWeight: 600 }}>PHYSICAL MEMORY</span>
                      <span className="mono tabular" style={{ fontSize: 14, fontWeight: 700, color: snap.ram_pct > 85 ? "var(--danger)" : "var(--accent)" }}>
                        {snap.ram_pct.toFixed(1)}%
                      </span>
                    </div>
                    <div style={{ height: 9, borderRadius: 4, background: "var(--bg-canvas)", overflow: "hidden", border: "1px solid var(--border-hairline)" }}>
                      <div
                        style={{
                          width: `${Math.min(100, snap.ram_pct)}%`,
                          height: "100%",
                          background: snap.ram_pct > 85 ? "var(--danger)" : snap.ram_pct > 70 ? "var(--warn)" : "var(--accent)",
                          transition: "width 0.35s ease",
                        }}
                      />
                    </div>
                    <div className="mono tabular" style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "var(--text-muted)", marginTop: 7 }}>
                      <span>Used: {fmtGb(snap.ram_used_bytes)}</span>
                      <span>Free: {fmtGb(snap.ram_available_bytes)}</span>
                      <span>Total: {fmtGb(snap.ram_total_bytes)}</span>
                    </div>
                    {snap.swap_total_bytes > 0 && (
                      <div className="mono tabular" style={{ fontSize: 10.5, color: "var(--text-muted)", marginTop: 4 }}>
                        Commit / Pagefile: {fmtGb(snap.swap_used_bytes)} / {fmtGb(snap.swap_total_bytes)}
                      </div>
                    )}
                  </div>

                  <SparkChart values={ramHistory} color="#22c55e" label="RAM Utilization (60s Live Window)" />

                  <div>
                    <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", marginBottom: 6 }}>
                      TOP MEMORY PROCESSES (LIVE)
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      {snap.top_processes.slice(0, 8).map((p) => {
                        const pctOfTotal = snap.ram_total_bytes > 0 ? (p.memory_bytes / snap.ram_total_bytes) * 100 : 0;
                        return (
                          <div
                            key={p.pid}
                            className="mono tabular"
                            style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              gap: 8,
                              padding: "5px 8px",
                              borderRadius: 5,
                              background: "var(--bg-canvas)",
                              border: "1px solid var(--border-hairline)",
                              fontSize: 11.5,
                            }}
                          >
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }} title={`${p.name} (PID ${p.pid})`}>
                              {p.name} <span style={{ color: "var(--text-muted)" }}>({p.pid})</span>
                            </span>
                            <span style={{ color: "var(--text-secondary)", fontSize: 10.5 }}>{pctOfTotal.toFixed(1)}%</span>
                            <span style={{ color: "var(--accent)", minWidth: 64, textAlign: "right" }}>
                              {fmtMemMb(p.memory_bytes)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}

              {activeTab === "cpu" && (
                <>
                  <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-hairline)", borderRadius: 6, padding: 10 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
                      <span style={{ fontSize: 11.5, color: "var(--text-secondary)", fontWeight: 600 }}>CPU UTILIZATION</span>
                      <span className="mono tabular" style={{ fontSize: 14, fontWeight: 700, color: "var(--info)" }}>
                        {snap.cpu_total_pct.toFixed(1)}%
                      </span>
                    </div>
                    <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 6 }}>
                      {snap.cpu_brand || "Host Processor"} · {snap.cpu_freq_mhz} MHz · {snap.cpu_cores_pct.length} threads
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 5 }}>
                      {snap.cpu_cores_pct.slice(0, 32).map((corePct, idx) => (
                        <div key={idx} className="mono tabular" style={{ background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", borderRadius: 4, padding: "4px 6px", fontSize: 10.5 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                            <span style={{ color: "var(--text-muted)" }}>C{idx}</span>
                            <span>{Math.round(corePct)}%</span>
                          </div>
                          <div style={{ height: 4, background: "var(--bg-elevated)", borderRadius: 2, overflow: "hidden" }}>
                            <div style={{ width: `${Math.min(100, corePct)}%`, height: "100%", background: corePct > 80 ? "var(--danger)" : "var(--info)" }} />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <SparkChart values={cpuHistory} color="#38bdf8" label="Total CPU Load (60s Live Window)" />
                </>
              )}

              {activeTab === "processes" && (
                <>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <div style={{ flex: 1, display: "flex", alignItems: "center", gap: 6, background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", borderRadius: 5, padding: "4px 8px" }}>
                      <Search size={12} style={{ color: "var(--text-muted)" }} />
                      <input
                        value={procFilter}
                        onChange={(e) => setProcFilter(e.target.value)}
                        placeholder="Filter process or PID..."
                        className="mono"
                        style={{ width: "100%", border: "none", outline: "none", background: "transparent", color: "var(--text-primary)", fontSize: 11.5 }}
                      />
                    </div>
                    <button
                      type="button"
                      className={`action-chip ${procSort === "ram" ? "primary" : ""}`}
                      onClick={() => setProcSort("ram")}
                    >
                      RAM
                    </button>
                    <button
                      type="button"
                      className={`action-chip ${procSort === "cpu" ? "primary" : ""}`}
                      onClick={() => setProcSort("cpu")}
                    >
                      CPU
                    </button>
                  </div>

                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    {sortedProcesses.map((p) => (
                      <div
                        key={p.pid}
                        className="mono tabular"
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 6,
                          padding: "5px 8px",
                          borderRadius: 5,
                          background: "var(--bg-canvas)",
                          border: "1px solid var(--border-hairline)",
                          fontSize: 11,
                        }}
                      >
                        <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={p.name}>
                          {p.name} <span style={{ color: "var(--text-muted)" }}>#{p.pid}</span>
                        </span>
                        <span style={{ color: "var(--info)", minWidth: 42, textAlign: "right" }}>
                          {p.cpu_pct.toFixed(1)}%
                        </span>
                        <span style={{ color: "var(--accent)", minWidth: 56, textAlign: "right" }}>
                          {fmtMemMb(p.memory_bytes)}
                        </span>
                        {confirmKillPid === p.pid ? (
                          <button type="button" className="action-chip danger" onClick={() => void handleKill(p.pid)}>
                            Confirm
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="icon-btn"
                            title={`Terminate ${p.name} (PID ${p.pid})`}
                            onClick={() => setConfirmKillPid(p.pid)}
                          >
                            <Skull size={11} />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              )}

              {activeTab === "ports" && (
                <>
                  <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-hairline)", borderRadius: 6, padding: 10 }}>
                    <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", marginBottom: 6 }}>
                      NETWORK THROUGHPUT & DRIVES
                    </div>
                    <div className="mono tabular" style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5, marginBottom: 6 }}>
                      <span style={{ color: "var(--accent)" }}>RX: {fmtRate(snap.net_rx_bytes_sec)}</span>
                      <span style={{ color: "var(--info)" }}>TX: {fmtRate(snap.net_tx_bytes_sec)}</span>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
                      {snap.disks.map((d) => (
                        <div key={d.mount} className="mono tabular" style={{ fontSize: 11 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 2 }}>
                            <span>{d.mount}</span>
                            <span style={{ color: "var(--text-muted)" }}>
                              {fmtGb(d.available_bytes)} free / {fmtGb(d.total_bytes)}
                            </span>
                          </div>
                          <div style={{ height: 4, borderRadius: 2, background: "var(--bg-canvas)", overflow: "hidden" }}>
                            <div style={{ width: `${Math.min(100, d.used_pct)}%`, height: "100%", background: d.used_pct > 90 ? "var(--danger)" : "var(--accent)" }} />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <SparkChart
                    values={rxHistory.map((b) => Math.min(100, (b / (1024 * 1024)) * 10))}
                    color="#34d399"
                    label="Inbound Network Activity (Relative Scale)"
                  />

                  <div style={{ display: "flex", alignItems: "center", gap: 6, background: "var(--bg-canvas)", border: "1px solid var(--border-hairline)", borderRadius: 5, padding: "4px 8px" }}>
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
                    <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", marginBottom: 6 }}>
                      ACTIVE LISTENING PORTS ({filteredPorts.length})
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      {filteredPorts.map((port, idx) => (
                        <div
                          key={`${port.protocol}-${port.port}-${port.pid}-${idx}`}
                          className="mono tabular"
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: 6,
                            padding: "5px 8px",
                            borderRadius: 5,
                            background: "var(--bg-canvas)",
                            border: "1px solid var(--border-hairline)",
                            fontSize: 11,
                          }}
                        >
                          <span style={{ color: "var(--accent)", minWidth: 74 }}>
                            {port.protocol}:{port.port}
                          </span>
                          <span style={{ color: "var(--text-muted)", fontSize: 10.5 }}>{port.local_addr}</span>
                          <span style={{ flex: 1, textAlign: "right", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {port.process_name} ({port.pid})
                          </span>
                          {confirmKillPid === port.pid ? (
                            <button type="button" className="action-chip danger" onClick={() => void handleKill(port.pid)}>
                              Kill
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="icon-btn"
                              title={`Terminate ${port.process_name} (PID ${port.pid})`}
                              onClick={() => setConfirmKillPid(port.pid)}
                            >
                              <Skull size={11} />
                            </button>
                          )}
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
};
