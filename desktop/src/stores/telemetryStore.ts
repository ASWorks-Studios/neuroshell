import { useSyncExternalStore } from "react";
import type { IpcStatusResponse, ModelBootstrapState, TelemetrySnapshot } from "../types";

export interface TelemetryStoreState {
  telemetry: TelemetrySnapshot | null;
  cpuHistory: number[];
  ramHistory: number[];
  rxHistory: number[];
  txHistory: number[];
}

type Listener = () => void;

let telemetryState: TelemetryStoreState = {
  telemetry: null,
  cpuHistory: [],
  ramHistory: [],
  rxHistory: [],
  txHistory: [],
};

let ipcStatusState: IpcStatusResponse = {
  connected: false,
  status: "warming",
  provider: "local",
  model: "Model Loading...",
  edition: "standard",
  tier1_ready: false,
  tier2_ready: false,
  model_state: "loading",
};

let modelStatusState: ModelBootstrapState | null = null;

const telemetryListeners = new Set<Listener>();
const ipcListeners = new Set<Listener>();
const modelListeners = new Set<Listener>();

function emit(listeners: Set<Listener>): void {
  listeners.forEach((fn) => fn());
}

export function pushTelemetry(snap: TelemetrySnapshot, appendHistory = true): void {
  if (!appendHistory) {
    telemetryState = { ...telemetryState, telemetry: snap };
    emit(telemetryListeners);
    return;
  }
  telemetryState = {
    telemetry: snap,
    cpuHistory: [...telemetryState.cpuHistory.slice(-59), snap.cpu_total_pct],
    ramHistory: [...telemetryState.ramHistory.slice(-59), snap.ram_pct],
    rxHistory: [...telemetryState.rxHistory.slice(-59), snap.net_rx_bytes_sec],
    txHistory: [...telemetryState.txHistory.slice(-59), snap.net_tx_bytes_sec],
  };
  emit(telemetryListeners);
}

export function getTelemetryState(): TelemetryStoreState {
  return telemetryState;
}

export function setIpcStatus(next: IpcStatusResponse): void {
  const prev = ipcStatusState;
  if (
    prev.connected === next.connected &&
    prev.status === next.status &&
    prev.provider === next.provider &&
    prev.model === next.model &&
    prev.edition === next.edition &&
    prev.tier1_ready === next.tier1_ready &&
    prev.tier2_ready === next.tier2_ready &&
    prev.model_state === next.model_state
  ) {
    return;
  }
  ipcStatusState = next;
  emit(ipcListeners);
}

export function getIpcStatus(): IpcStatusResponse {
  return ipcStatusState;
}

export function setModelStatus(next: ModelBootstrapState | null): void {
  modelStatusState = next;
  emit(modelListeners);
}

export function getModelStatus(): ModelBootstrapState | null {
  return modelStatusState;
}

function subscribeTelemetry(listener: Listener): () => void {
  telemetryListeners.add(listener);
  return () => {
    telemetryListeners.delete(listener);
  };
}

function subscribeIpc(listener: Listener): () => void {
  ipcListeners.add(listener);
  return () => {
    ipcListeners.delete(listener);
  };
}

function subscribeModel(listener: Listener): () => void {
  modelListeners.add(listener);
  return () => {
    modelListeners.delete(listener);
  };
}

export function useTelemetryState(): TelemetryStoreState {
  return useSyncExternalStore(subscribeTelemetry, getTelemetryState, getTelemetryState);
}

export function useIpcStatus(): IpcStatusResponse {
  return useSyncExternalStore(subscribeIpc, getIpcStatus, getIpcStatus);
}

export function useModelStatus(): ModelBootstrapState | null {
  return useSyncExternalStore(subscribeModel, getModelStatus, getModelStatus);
}
