import React, { useMemo, useRef } from "react";
import type { AppSettings, MonitorTabId, PaneMeta, SplitNode, ThemeId } from "../types";
import { collectPaneIds, computeLayout } from "../utils/layoutEngine";
import { TerminalPane } from "./TerminalPane";

interface SplitContainerProps {
  node: SplitNode;
  panes: Record<string, PaneMeta>;
  activePaneId: string;
  zoomedPaneId: string | null;
  isTabVisible: boolean;
  focusNonce: number;
  settings: AppSettings;
  onFocusPane: (paneId: string) => void;
  onUpdatePane: (paneId: string, patch: Partial<PaneMeta>) => void;
  onUpdateRatio: (splitId: string, ratio: number) => void;
  onSplitPane: (paneId: string, direction: "vertical" | "horizontal") => void;
  onClosePane: (paneId: string) => void;
  onToggleZoom: (paneId: string) => void;
  onEqualizePanes: () => void;
  onOpenMonitor: (tab: MonitorTabId) => void;
  onOpenInspector: (command: string, output: string) => void;
  onSetTheme: (theme: ThemeId) => void;
}

export const SplitContainer: React.FC<SplitContainerProps> = ({
  node,
  panes,
  activePaneId,
  zoomedPaneId,
  isTabVisible,
  focusNonce,
  settings,
  onFocusPane,
  onUpdatePane,
  onUpdateRatio,
  onSplitPane,
  onClosePane,
  onToggleZoom,
  onEqualizePanes,
  onOpenMonitor,
  onOpenInspector,
  onSetTheme,
}) => {
  const stageRef = useRef<HTMLDivElement>(null);

  const orderedPaneIds = useMemo(() => collectPaneIds(node), [node]);
  const layout = useMemo(() => computeLayout(node, zoomedPaneId), [node, zoomedPaneId]);
  const paneCount = orderedPaneIds.length;
  const isSplit = paneCount > 1;

  const startDrag = (
    e: React.MouseEvent<HTMLDivElement>,
    splitId: string,
    direction: "vertical" | "horizontal",
    parentRect: { x: number; y: number; w: number; h: number }
  ) => {
    e.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;
    const rect = stage.getBoundingClientRect();
    const isVert = direction === "vertical";

    const onMove = (mv: MouseEvent) => {
      const norm = isVert
        ? (mv.clientX - rect.left) / Math.max(1, rect.width)
        : (mv.clientY - rect.top) / Math.max(1, rect.height);
      const local = isVert
        ? (norm - parentRect.x) / Math.max(0.05, parentRect.w)
        : (norm - parentRect.y) / Math.max(0.05, parentRect.h);
      onUpdateRatio(splitId, Math.min(0.85, Math.max(0.15, local)));
    };

    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  return (
    <div ref={stageRef} className="split-stage">
      {/* Flat key-stable pane layer: splitting/closing/zooming NEVER unmounts surviving shells */}
      {orderedPaneIds.map((paneId) => {
        const pane = panes[paneId];
        const r = layout.panes[paneId];
        if (!pane || !r) return null;

        const gapPx = isSplit && !zoomedPaneId ? 1 : 0;
        const style: React.CSSProperties = r.visible
          ? {
              left: `calc(${r.x * 100}% + ${gapPx}px)`,
              top: `calc(${r.y * 100}% + ${gapPx}px)`,
              width: `calc(${r.w * 100}% - ${gapPx * 2}px)`,
              height: `calc(${r.h * 100}% - ${gapPx * 2}px)`,
              visibility: "visible",
              pointerEvents: "auto",
            }
          : {
              left: 0,
              top: 0,
              width: "100%",
              height: "100%",
              visibility: "hidden",
              pointerEvents: "none",
              zIndex: -1,
            };

        return (
          <div key={paneId} className="split-slot" style={style}>
            <TerminalPane
              pane={pane}
              isActive={paneId === activePaneId}
              isSplit={isSplit}
              isZoomed={zoomedPaneId === paneId}
              isTabVisible={isTabVisible && r.visible}
              focusNonce={focusNonce}
              settings={settings}
              onFocus={onFocusPane}
              onUpdatePane={onUpdatePane}
              onSplitRight={() => onSplitPane(paneId, "vertical")}
              onSplitDown={() => onSplitPane(paneId, "horizontal")}
              onClosePane={() => onClosePane(paneId)}
              onToggleZoom={() => onToggleZoom(paneId)}
              onEqualizePanes={onEqualizePanes}
              onOpenMonitor={onOpenMonitor}
              onOpenInspector={onOpenInspector}
              onSetTheme={onSetTheme}
            />
          </div>
        );
      })}

      {/* 6px interactive drag handles centered cleanly over every split seam */}
      {layout.splitters.map((bar) => {
        const isVert = bar.direction === "vertical";
        return (
          <div
            key={bar.splitId}
            className="split-handle"
            onMouseDown={(e) => startDrag(e, bar.splitId, bar.direction, bar.parentRect)}
            style={
              isVert
                ? {
                    left: `calc(${bar.x * 100}% - 3px)`,
                    top: `${bar.y * 100}%`,
                    width: 6,
                    height: `${bar.h * 100}%`,
                    cursor: "col-resize",
                  }
                : {
                    left: `${bar.x * 100}%`,
                    top: `calc(${bar.y * 100}% - 3px)`,
                    width: `${bar.w * 100}%`,
                    height: 6,
                    cursor: "row-resize",
                  }
            }
          >
            <div
              className="split-handle-line"
              style={isVert ? { width: 1, height: "100%" } : { width: "100%", height: 1 }}
            />
          </div>
        );
      })}
    </div>
  );
};
