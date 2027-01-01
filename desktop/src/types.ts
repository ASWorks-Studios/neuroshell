export type ThemeId = "obsidian" | "pitch" | "slate" | "phosphor";

export type MonitorTabId = "ram" | "cpu" | "processes" | "ports";

export interface ShellProfile {
  id: string;
  name: string;
  dialect: string;
  program: string;
  short_badge: string;
}

export interface SpawnedPtyInfo {
  session_id: string;
  shell_id: string;
  shell_name: string;
  dialect: string;
  short_badge: string;
  cwd: string;
}

export interface DiskSnapshot {
  name: string;
  mount: string;
  total_bytes: number;
  available_bytes: number;
  used_pct: number;
}

export interface ProcessSnapshot {
  pid: number;
  name: string;
  cpu_pct: number;
  memory_bytes: number;
}

export interface OpenPortSnapshot {
  protocol: string;
  local_addr: string;
  port: number;
  pid: number;
  process_name: string;
  state: string;
}

export interface TelemetrySnapshot {
  cpu_total_pct: number;
  cpu_cores_pct: number[];
  cpu_brand: string;
  cpu_freq_mhz: number;
  ram_used_bytes: number;
  ram_total_bytes: number;
  ram_available_bytes: number;
  ram_pct: number;
  swap_used_bytes: number;
  swap_total_bytes: number;
  disks: DiskSnapshot[];
  net_rx_bytes_sec: number;
  net_tx_bytes_sec: number;
  top_processes: ProcessSnapshot[];
  open_ports: OpenPortSnapshot[];
  uptime_secs: number;
}

export interface IpcStatusResponse {
  connected: boolean;
  status: string;
  provider: string;
  model: string;
  edition: string;
  tier1_ready?: boolean;
  tier2_ready?: boolean;
  model_state?: string;
}

export interface ModelBootstrapState {
  phase:
    | "checking"
    | "downloading_tier1"
    | "downloading_tier2"
    | "downloading_runtime"
    | "verifying"
    | "loading"
    | "ready"
    | "disabled"
    | "error";
  is_first_setup: boolean;
  tier1_ready: boolean;
  tier2_ready: boolean;
  percent: number;
  downloaded_mb: number;
  total_mb: number;
  headline: string;
  detail: string;
  error: string | null;
  can_retry: boolean;
}

export interface TranslationStepDto {
  order: number;
  command: string;
  explanation: string;
  risk_level: string;
  is_destructive: boolean;
}

export interface SuggestionDto {
  label: string;
  command: string;
}

export interface TranslateResponseDto {
  success: boolean;
  command: string;
  explanation: string;
  risk_level: string;
  confidence: number;
  source: string;
  latency_ms: number;
  needs_confirmation: boolOrUndefined;
  needs_clarification?: boolean;
  is_destructive: boolean;
  is_multi_step: boolean;
  steps: TranslationStepDto[];
  suggestions?: SuggestionDto[];
  shell: string;
}

type boolOrUndefined = boolean;

export interface DiagnoseResponseDto {
  success: boolean;
  category: string;
  root_cause: string;
  auto_fix: string;
  confidence: number;
  risk_level?: string;
  needs_confirmation?: boolean;
}

export interface PaneMeta {
  paneId: string;
  shellId: string;
  shellName: string;
  shortBadge: string;
  dialect: string;
  sessionId?: string;
  cwd: string;
  shellTitle?: string;
  gitBranch: string;
  lastExitCode: number | null;
  lastDurationMs?: number | null;
  hasUnreadActivity?: boolean;
  lastCommand: string;
  exited: boolean;
}

export type SplitNode =
  | { type: "leaf"; paneId: string }
  | {
      type: "split";
      id: string;
      direction: "vertical" | "horizontal";
      ratio: number;
      first: SplitNode;
      second: SplitNode;
    };

export interface TerminalTab {
  id: string;
  title: string;
  customTitle?: string;
  root: SplitNode;
  activePaneId: string;
  zoomedPaneId: string | null;
}

export interface AppSettings {
  theme: ThemeId;
  fontSize: number;
  fontFamily: string;
  lineHeight: number;
  cursorStyle: "bar" | "block" | "underline";
  defaultShellId: string;
  aiEnabled: boolean;
  drawerSide: "right" | "bottom";
  drawerSize: number;
}

export interface BuiltinExecResult {
  handled: boolean;
  cd_command: string | null;
  new_cwd: string | null;
  terminal_output: string | null;
  pty_command: string | null;
  clear_screen: boolean;
  open_monitor_tab: MonitorTabId | null;
  set_theme: ThemeId | null;
  error: string | null;
}
