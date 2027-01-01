import type { SplitNode } from "../types";

export interface NormalizedRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface PaneRect extends NormalizedRect {
  paneId: string;
  visible: boolean;
}

export interface SplitterBar {
  splitId: string;
  direction: "vertical" | "horizontal";
  x: number;
  y: number;
  w: number;
  h: number;
  parentRect: NormalizedRect;
}

export interface LayoutResult {
  panes: Record<string, PaneRect>;
  splitters: SplitterBar[];
}

export function collectPaneIds(node: SplitNode): string[] {
  if (node.type === "leaf") return [node.paneId];
  return [...collectPaneIds(node.first), ...collectPaneIds(node.second)];
}

export function replaceLeafWithSplit(
  node: SplitNode,
  targetPaneId: string,
  newPaneId: string,
  direction: "vertical" | "horizontal",
  splitId: string
): SplitNode {
  if (node.type === "leaf") {
    if (node.paneId !== targetPaneId) return node;
    return {
      type: "split",
      id: splitId,
      direction,
      ratio: 0.5,
      first: { type: "leaf", paneId: targetPaneId },
      second: { type: "leaf", paneId: newPaneId },
    };
  }
  return {
    ...node,
    first: replaceLeafWithSplit(node.first, targetPaneId, newPaneId, direction, splitId),
    second: replaceLeafWithSplit(node.second, targetPaneId, newPaneId, direction, splitId),
  };
}

function countAlongAxis(node: SplitNode, direction: "vertical" | "horizontal"): number {
  if (node.type === "leaf") return 1;
  if (node.direction === direction) {
    return countAlongAxis(node.first, direction) + countAlongAxis(node.second, direction);
  }
  return 1;
}

/**
 * Rebalance split ratios proportionally to each branch's leaf count along the
 * split axis so 3 columns become 33.3% / 33.3% / 33.3% instead of 50% / 25% / 25%.
 */
export function equalizeTree(node: SplitNode): SplitNode {
  if (node.type === "leaf") return node;
  const first = equalizeTree(node.first);
  const second = equalizeTree(node.second);
  const c1 = countAlongAxis(first, node.direction);
  const c2 = countAlongAxis(second, node.direction);
  const ratio = c1 / (c1 + c2);
  return { ...node, ratio, first, second };
}

function equalizeMatchingChain(node: SplitNode, direction: "vertical" | "horizontal"): SplitNode {
  if (node.type === "leaf") return node;
  const first = equalizeMatchingChain(node.first, direction);
  const second = equalizeMatchingChain(node.second, direction);
  if (node.direction !== direction) {
    return { ...node, first, second };
  }
  const c1 = countAlongAxis(first, direction);
  const c2 = countAlongAxis(second, direction);
  return { ...node, ratio: c1 / (c1 + c2), first, second };
}

export function splitLeafBalanced(
  root: SplitNode,
  targetPaneId: string,
  newPaneId: string,
  direction: "vertical" | "horizontal",
  splitId: string
): SplitNode {
  const inserted = replaceLeafWithSplit(root, targetPaneId, newPaneId, direction, splitId);
  return equalizeMatchingChain(inserted, direction);
}

export function removeLeafFromTree(node: SplitNode, targetPaneId: string): SplitNode | null {
  if (node.type === "leaf") {
    return node.paneId === targetPaneId ? null : node;
  }
  const first = removeLeafFromTree(node.first, targetPaneId);
  const second = removeLeafFromTree(node.second, targetPaneId);
  if (!first) return second;
  if (!second) return first;
  return { ...node, first, second };
}

function findParentDirection(node: SplitNode, targetPaneId: string): "vertical" | "horizontal" | null {
  if (node.type === "leaf") return null;
  if (
    (node.first.type === "leaf" && node.first.paneId === targetPaneId) ||
    (node.second.type === "leaf" && node.second.paneId === targetPaneId)
  ) {
    return node.direction;
  }
  return (
    findParentDirection(node.first, targetPaneId) ??
    findParentDirection(node.second, targetPaneId)
  );
}

/**
 * Removes a leaf pane and rebalances sibling splits along the removed pane's
 * axis so closing 1 of 3 columns snaps cleanly back to 50% / 50%.
 */
export function removeLeafBalanced(node: SplitNode, targetPaneId: string): SplitNode | null {
  const dir = findParentDirection(node, targetPaneId);
  const next = removeLeafFromTree(node, targetPaneId);
  if (!next || !dir) return next;
  return equalizeMatchingChain(next, dir);
}

export function updateSplitRatio(node: SplitNode, splitId: string, ratio: number): SplitNode {
  if (node.type === "leaf") return node;
  if (node.id === splitId) return { ...node, ratio };
  return {
    ...node,
    first: updateSplitRatio(node.first, splitId, ratio),
    second: updateSplitRatio(node.second, splitId, ratio),
  };
}

export function computeLayout(root: SplitNode, zoomedPaneId: string | null): LayoutResult {
  const allIds = collectPaneIds(root);
  const panes: Record<string, PaneRect> = {};
  const splitters: SplitterBar[] = [];

  if (zoomedPaneId && allIds.includes(zoomedPaneId)) {
    for (const id of allIds) {
      panes[id] =
        id === zoomedPaneId
          ? { paneId: id, x: 0, y: 0, w: 1, h: 1, visible: true }
          : { paneId: id, x: 0, y: 0, w: 0, h: 0, visible: false };
    }
    return { panes, splitters };
  }

  const walk = (node: SplitNode, rect: NormalizedRect) => {
    if (node.type === "leaf") {
      panes[node.paneId] = { paneId: node.paneId, ...rect, visible: true };
      return;
    }
    if (node.direction === "vertical") {
      const w1 = rect.w * node.ratio;
      const w2 = rect.w - w1;
      splitters.push({
        splitId: node.id,
        direction: "vertical",
        x: rect.x + w1,
        y: rect.y,
        w: 0,
        h: rect.h,
        parentRect: rect,
      });
      walk(node.first, { x: rect.x, y: rect.y, w: w1, h: rect.h });
      walk(node.second, { x: rect.x + w1, y: rect.y, w: w2, h: rect.h });
    } else {
      const h1 = rect.h * node.ratio;
      const h2 = rect.h - h1;
      splitters.push({
        splitId: node.id,
        direction: "horizontal",
        x: rect.x,
        y: rect.y + h1,
        w: rect.w,
        h: 0,
        parentRect: rect,
      });
      walk(node.first, { x: rect.x, y: rect.y, w: rect.w, h: h1 });
      walk(node.second, { x: rect.x, y: rect.y + h1, w: rect.w, h: h2 });
    }
  };

  walk(root, { x: 0, y: 0, w: 1, h: 1 });
  return { panes, splitters };
}

export function findAdjacentPane(
  panes: Record<string, PaneRect>,
  activePaneId: string,
  dir: "left" | "right" | "up" | "down"
): string | null {
  const cur = panes[activePaneId];
  if (!cur || !cur.visible) return null;
  const cx = cur.x + cur.w / 2;
  const cy = cur.y + cur.h / 2;

  let bestId: string | null = null;
  let bestScore = Infinity;

  for (const [id, r] of Object.entries(panes)) {
    if (id === activePaneId || !r.visible) continue;
    const rx = r.x + r.w / 2;
    const ry = r.y + r.h / 2;
    const dx = rx - cx;
    const dy = ry - cy;

    if (dir === "left" && dx >= -0.001) continue;
    if (dir === "right" && dx <= 0.001) continue;
    if (dir === "up" && dy >= -0.001) continue;
    if (dir === "down" && dy <= 0.001) continue;

    // Favor alignment along orthogonal axis
    const primary = dir === "left" || dir === "right" ? Math.abs(dx) : Math.abs(dy);
    const ortho = dir === "left" || dir === "right" ? Math.abs(dy) : Math.abs(dx);
    const score = primary + ortho * 2.5;
    if (score < bestScore) {
      bestScore = score;
      bestId = id;
    }
  }

  return bestId;
}
