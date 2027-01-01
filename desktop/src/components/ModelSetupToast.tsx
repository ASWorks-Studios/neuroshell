import React from "react";
import { AlertTriangle, CheckCircle2, Download, Loader2, RefreshCw, X } from "lucide-react";
import { useModelStatus } from "../stores/telemetryStore";

interface ModelSetupToastProps {
  minimized: boolean;
  readyFadeVisible: boolean;
  onMinimize: () => void;
  onRetry: () => void;
}

export const ModelSetupToast: React.FC<ModelSetupToastProps> = React.memo(({
  minimized,
  readyFadeVisible,
  onMinimize,
  onRetry,
}) => {
  const status = useModelStatus();
  if (!status || minimized || status.phase === "disabled") return null;

  const isDownloading =
    status.phase === "downloading_tier1" ||
    status.phase === "downloading_tier2" ||
    status.phase === "downloading_runtime" ||
    status.phase === "verifying";

  const isLoading = status.phase === "loading" || status.phase === "checking";
  const isError = status.phase === "error";
  const isReadyBanner = status.phase === "ready" && status.is_first_setup && readyFadeVisible;

  if (status.phase === "ready" && !isReadyBanner) return null;

  if (!status.is_first_setup && isLoading) {
    return (
      <div className="model-toast model-toast-compact" role="status" aria-live="polite">
        <Loader2 size={12} className="ns-spin" style={{ color: "var(--accent)", flexShrink: 0 }} />
        <span className="mono" style={{ fontSize: 11, color: "var(--text-primary)" }}>
          Warming local AI...
        </span>
        <button type="button" className="model-toast-close" onClick={onMinimize} title="Hide">
          <X size={11} />
        </button>
      </div>
    );
  }

  return (
    <div
      className={`model-toast ${isError ? "is-error" : isReadyBanner ? "is-ready" : ""}`}
      role="status"
      aria-live="polite"
    >
      <div className="model-toast-header">
        <div style={{ display: "flex", alignItems: "center", gap: 7, minWidth: 0 }}>
          {isReadyBanner ? (
            <CheckCircle2 size={14} style={{ color: "var(--accent)", flexShrink: 0 }} />
          ) : isError ? (
            <AlertTriangle size={14} style={{ color: "var(--warn)", flexShrink: 0 }} />
          ) : isDownloading ? (
            <Download size={14} style={{ color: "var(--info)", flexShrink: 0 }} />
          ) : (
            <Loader2 size={14} className="ns-spin" style={{ color: "var(--accent)", flexShrink: 0 }} />
          )}
          <span style={{ fontWeight: 600, fontSize: 12, color: "var(--text-primary)" }}>
            {status.headline}
          </span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {(isDownloading || (isLoading && status.is_first_setup)) && (
            <span className="mono tabular" style={{ fontSize: 11, color: "var(--info)" }}>
              {status.percent}%
            </span>
          )}
          <button
            type="button"
            className="model-toast-close"
            onClick={onMinimize}
            title="Minimize to status bar"
          >
            <X size={12} />
          </button>
        </div>
      </div>

      <div className="model-toast-detail mono">{status.detail}</div>

      {(isDownloading || (isLoading && status.is_first_setup)) && (
        <>
          <div className="model-progress-track">
            <div
              className={`model-progress-fill ${status.phase === "loading" || status.phase === "verifying" ? "is-loading" : ""}`}
              style={{ width: `${Math.max(4, Math.min(100, status.percent))}%` }}
            />
          </div>
          <div className="model-toast-foot">
            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <span className="tab-status-dot" style={{ background: "var(--accent)" }} />
              {status.tier1_ready
                ? "Tier-1 Router active · finishing Coder-0.5B"
                : "Terminal ready — local AI installing in background"}
            </span>
          </div>
        </>
      )}

      {isError && (
        <div className="model-toast-actions">
          <span
            className="mono"
            style={{
              fontSize: 10.5,
              color: "var(--text-muted)",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {status.error || "Download interrupted"}
          </span>
          {status.can_retry && (
            <button type="button" className="action-chip primary" onClick={onRetry}>
              <RefreshCw size={11} />
              <span>Retry</span>
            </button>
          )}
        </div>
      )}
    </div>
  );
});
