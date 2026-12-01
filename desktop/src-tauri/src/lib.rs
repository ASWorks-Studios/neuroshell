mod builtins;
mod ipc_bridge;
mod model_bootstrap;
mod pty_manager;
mod shell_profiles;
mod telemetry;

use builtins::{BuiltinEngine, BuiltinExecResult};
use ipc_bridge::{DiagnoseResponseDto, IpcStatusResponse, SlashResponseDto, TranslateResponseDto};
use model_bootstrap::{ModelBootstrapManager, ModelBootstrapState};
use pty_manager::{PtyManager, SpawnedPtyInfo};
use serde_json::Value;
use shell_profiles::{available_profiles, ShellProfile};
use std::sync::Arc;
use tauri::{AppHandle, Manager, RunEvent, State};
use telemetry::{kill_process_by_pid, read_git_branch, TelemetryMonitor, TelemetrySnapshot};

struct AppState {
    pty: PtyManager,
    telemetry: TelemetryMonitor,
    builtins: BuiltinEngine,
    bootstrap: Arc<ModelBootstrapManager>,
}

#[tauri::command]
fn list_shell_profiles() -> Vec<ShellProfile> {
    available_profiles()
}

#[tauri::command]
fn spawn_pty(
    app: AppHandle,
    state: State<'_, AppState>,
    shell_id: String,
    cwd: Option<String>,
    cols: u16,
    rows: u16,
    session_id: Option<String>,
) -> Result<SpawnedPtyInfo, String> {
    state.pty.spawn(app, shell_id, cwd, cols, rows, session_id)
}

#[tauri::command]
fn write_pty(state: State<'_, AppState>, session_id: String, data: String) -> Result<(), String> {
    state.pty.write(&session_id, &data)
}

#[tauri::command]
fn resize_pty(
    state: State<'_, AppState>,
    session_id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    state.pty.resize(&session_id, cols, rows)
}

#[tauri::command]
fn mark_pty_command_start(state: State<'_, AppState>, session_id: String) {
    state.pty.mark_command_start(&session_id);
}

#[tauri::command]
fn get_pty_recent_output(state: State<'_, AppState>, session_id: String, max_chars: Option<usize>) -> String {
    state.pty.recent_output(&session_id, max_chars.unwrap_or(6000))
}

#[tauri::command]
fn kill_pty(state: State<'_, AppState>, session_id: String) -> Result<(), String> {
    state.pty.kill(&session_id)
}

#[tauri::command]
fn get_telemetry_snapshot(state: State<'_, AppState>) -> TelemetrySnapshot {
    state.telemetry.latest()
}

#[tauri::command]
fn kill_process(pid: u32) -> Result<(), String> {
    kill_process_by_pid(pid)
}

#[tauri::command]
fn get_git_branch(cwd: String) -> String {
    read_git_branch(&cwd)
}

#[tauri::command]
fn get_initial_cwd() -> String {
    if let Ok(home) = std::env::var("NEUROSHELL_START_CWD") {
        if std::path::Path::new(&home).is_dir() {
            return home;
        }
    }
    std::env::current_dir()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| ".".into())
}

#[tauri::command]
async fn ipc_status() -> IpcStatusResponse {
    tauri::async_runtime::spawn_blocking(ipc_bridge::get_status)
        .await
        .unwrap_or(IpcStatusResponse {
            connected: false,
            status: "error".into(),
            provider: "offline".into(),
            model: "Model Loading...".into(),
            edition: "standard".into(),
            tier1_ready: false,
            tier2_ready: false,
            model_state: "loading".into(),
        })
}

#[tauri::command]
fn get_model_setup_status(state: State<'_, AppState>) -> ModelBootstrapState {
    state.bootstrap.current()
}

#[tauri::command]
fn retry_model_setup(app: AppHandle, state: State<'_, AppState>) {
    state.bootstrap.retry(app);
}

#[tauri::command]
async fn ipc_translate(
    query: String,
    cwd: String,
    shell: String,
    screen_entities: Option<Vec<String>>,
) -> Result<TranslateResponseDto, String> {
    let entities = screen_entities.unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || {
        ipc_bridge::translate_nl(&query, &cwd, &shell, &entities)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn telemetry_set_detailed(state: State<'_, AppState>, enabled: bool) {
    state.telemetry.set_detailed(enabled);
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    ipc_bridge::open_external_url(&url)
}

#[tauri::command]
async fn ipc_explain(command: String, shell: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || ipc_bridge::explain_command(&command, &shell))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn ipc_assess(command: String, cwd: String, shell: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || ipc_bridge::assess_command(&command, &cwd, &shell))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn ipc_diagnose_error(
    command: String,
    output: String,
    exit_code: i32,
    cwd: String,
) -> Result<DiagnoseResponseDto, String> {
    tauri::async_runtime::spawn_blocking(move || {
        ipc_bridge::diagnose_error(&command, &output, exit_code, &cwd)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn ipc_record_translation(
    query: String,
    command: String,
    cwd: String,
    shell: String,
    exit_code: i32,
) {
    let _ = tauri::async_runtime::spawn_blocking(move || {
        ipc_bridge::record_translation(&query, &command, &cwd, &shell, exit_code)
    })
    .await;
}

#[tauri::command]
async fn ipc_slash(command: String, cwd: String) -> Result<SlashResponseDto, String> {
    tauri::async_runtime::spawn_blocking(move || ipc_bridge::execute_slash(&command, &cwd))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn execute_builtin(
    state: State<'_, AppState>,
    input: String,
    cwd: String,
    shell_id: String,
    session_id: Option<String>,
) -> BuiltinExecResult {
    let snapshot = state.telemetry.latest();
    state
        .builtins
        .execute(&input, &cwd, &shell_id, session_id.as_deref(), &snapshot)
}

#[tauri::command]
fn get_maximized_frame_inset() -> u32 {
    #[cfg(windows)]
    {
        use windows_sys::Win32::UI::WindowsAndMessaging::{
            GetSystemMetrics, SM_CXPADDEDBORDER, SM_CXSIZEFRAME,
        };
        let frame = unsafe { GetSystemMetrics(SM_CXSIZEFRAME) + GetSystemMetrics(SM_CXPADDEDBORDER) };
        if frame > 0 {
            return (frame as u32).clamp(4, 24);
        }
        return 8;
    }
    #[cfg(not(windows))]
    {
        0
    }
}

pub fn run() {
    let state = AppState {
        pty: PtyManager::default(),
        telemetry: TelemetryMonitor::default(),
        builtins: BuiltinEngine::default(),
        bootstrap: Arc::new(ModelBootstrapManager::default()),
    };

    let app = tauri::Builder::default()
        .manage(state)
        .setup(|app| {
            ipc_bridge::ensure_daemon_started_async();
            let st = app.state::<AppState>();
            st.telemetry.start(app.handle().clone());
            st.bootstrap.start(app.handle().clone());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            list_shell_profiles,
            spawn_pty,
            write_pty,
            resize_pty,
            mark_pty_command_start,
            get_pty_recent_output,
            kill_pty,
            get_telemetry_snapshot,
            kill_process,
            get_git_branch,
            get_initial_cwd,
            ipc_status,
            get_model_setup_status,
            retry_model_setup,
            ipc_translate,
            ipc_explain,
            ipc_assess,
            ipc_diagnose_error,
            ipc_record_translation,
            ipc_slash,
            execute_builtin,
            get_maximized_frame_inset,
            telemetry_set_detailed,
            open_external_url,
        ])
        .build(tauri::generate_context!())
        .expect("error building NeuroShell Terminal");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            let state = app_handle.state::<AppState>();
            state.bootstrap.cancel_active_download();
            state.pty.kill_all();
        }
    });
}
