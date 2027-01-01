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
    pty: Arc<PtyManager>,
    telemetry: TelemetryMonitor,
    builtins: Arc<BuiltinEngine>,
    bootstrap: Arc<ModelBootstrapManager>,
}

#[tauri::command]
async fn list_shell_profiles() -> Vec<ShellProfile> {
    tauri::async_runtime::spawn_blocking(available_profiles)
        .await
        .unwrap_or_default()
}

#[tauri::command]
async fn spawn_pty(
    app: AppHandle,
    state: State<'_, AppState>,
    shell_id: String,
    cwd: Option<String>,
    cols: u16,
    rows: u16,
    session_id: Option<String>,
) -> Result<SpawnedPtyInfo, String> {
    let pty = Arc::clone(&state.pty);
    tauri::async_runtime::spawn_blocking(move || pty.spawn(app, shell_id, cwd, cols, rows, session_id))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn write_pty(state: State<'_, AppState>, session_id: String, data: String) -> Result<(), String> {
    state.pty.write(&session_id, &data)
}

#[tauri::command]
async fn resize_pty(
    state: State<'_, AppState>,
    session_id: String,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    let pty = Arc::clone(&state.pty);
    tauri::async_runtime::spawn_blocking(move || pty.resize(&session_id, cols, rows))
        .await
        .map_err(|e| e.to_string())?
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
async fn kill_process(pid: u32) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || kill_process_by_pid(pid))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn get_git_branch(cwd: String) -> String {
    tauri::async_runtime::spawn_blocking(move || read_git_branch(&cwd))
        .await
        .unwrap_or_default()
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
    shell: Option<String>,
) -> Result<DiagnoseResponseDto, String> {
    let active_shell = shell.unwrap_or_else(|| "powershell".into());
    tauri::async_runtime::spawn_blocking(move || {
        ipc_bridge::diagnose_error(&command, &output, exit_code, &cwd, &active_shell)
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
async fn ipc_slash(command: String, cwd: String, shell: Option<String>) -> Result<SlashResponseDto, String> {
    let sh = shell.unwrap_or_else(|| "powershell".into());
    tauri::async_runtime::spawn_blocking(move || ipc_bridge::execute_slash(&command, &cwd, &sh))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn execute_builtin(
    state: State<'_, AppState>,
    input: String,
    cwd: String,
    shell_id: String,
    session_id: Option<String>,
) -> Result<BuiltinExecResult, String> {
    let snapshot = state.telemetry.latest();
    let builtins = Arc::clone(&state.builtins);
    tauri::async_runtime::spawn_blocking(move || {
        builtins.execute(&input, &cwd, &shell_id, session_id.as_deref(), &snapshot)
    })
    .await
    .map_err(|e| e.to_string())
}

#[tauri::command]
async fn read_clipboard() -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(read_clipboard_sync)
        .await
        .map_err(|e| e.to_string())?
}

fn read_clipboard_sync() -> Result<String, String> {
    #[cfg(windows)]
    {
        use std::ptr::null_mut;
        use windows_sys::Win32::System::DataExchange::{
            CloseClipboard, GetClipboardData, IsClipboardFormatAvailable, OpenClipboard,
        };
        use windows_sys::Win32::System::Memory::{GlobalLock, GlobalSize, GlobalUnlock};

        const CF_UNICODETEXT: u32 = 13;

        struct ClipboardGuard;
        impl Drop for ClipboardGuard {
            fn drop(&mut self) {
                unsafe {
                    CloseClipboard();
                }
            }
        }

        let mut opened = false;
        for _ in 0..10 {
            if unsafe { OpenClipboard(null_mut()) } != 0 {
                opened = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        if !opened {
            return Err("Clipboard is busy".into());
        }
        let _guard = ClipboardGuard;

        if unsafe { IsClipboardFormatAvailable(CF_UNICODETEXT) } == 0 {
            return Ok(String::new());
        }
        let handle = unsafe { GetClipboardData(CF_UNICODETEXT) };
        if handle.is_null() {
            return Ok(String::new());
        }
        let ptr = unsafe { GlobalLock(handle) };
        if ptr.is_null() {
            return Err("Failed to lock clipboard handle".into());
        }
        let byte_size = unsafe { GlobalSize(handle) };
        let u16_len = byte_size / 2;
        let text = if u16_len > 0 {
            let slice = unsafe { std::slice::from_raw_parts(ptr as *const u16, u16_len) };
            let nul_pos = slice.iter().position(|&c| c == 0).unwrap_or(u16_len);
            String::from_utf16_lossy(&slice[..nul_pos])
        } else {
            String::new()
        };
        unsafe {
            let _ = GlobalUnlock(handle);
        }
        Ok(text)
    }
    #[cfg(target_os = "macos")]
    {
        let out = std::process::Command::new("/usr/bin/pbpaste")
            .output()
            .map_err(|e| format!("pbpaste failed: {e}"))?;
        if !out.status.success() {
            return Err("pbpaste returned non-zero status".into());
        }
        return String::from_utf8(out.stdout)
            .map_err(|e| format!("Clipboard UTF-8 decode failed: {e}"));
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        let has_wayland = std::env::var("WAYLAND_DISPLAY")
            .map(|v| !v.trim().is_empty())
            .unwrap_or(false);
        let candidates: &[(&str, &[&str])] = if has_wayland {
            &[
                ("wl-paste", &["--no-newline"]),
                ("xclip", &["-selection", "clipboard", "-o"]),
                ("xsel", &["--clipboard", "--output"]),
            ]
        } else {
            &[
                ("xclip", &["-selection", "clipboard", "-o"]),
                ("xsel", &["--clipboard", "--output"]),
                ("wl-paste", &["--no-newline"]),
            ]
        };
        for (bin, args) in candidates {
            if let Ok(out) = std::process::Command::new(bin).args(*args).output() {
                if out.status.success() {
                    return Ok(String::from_utf8_lossy(&out.stdout).into_owned());
                }
            }
        }
        Err("Install wl-clipboard, xclip, or xsel for native Linux clipboard support".into())
    }
    #[cfg(not(any(windows, unix)))]
    {
        Err("Native clipboard unavailable on this platform".into())
    }
}

#[tauri::command]
async fn write_clipboard(text: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || write_clipboard_sync(&text))
        .await
        .map_err(|e| e.to_string())?
}

fn write_clipboard_sync(text: &str) -> Result<(), String> {
    #[cfg(windows)]
    {
        use std::ptr::null_mut;
        use windows_sys::Win32::Foundation::GlobalFree;
        use windows_sys::Win32::System::DataExchange::{
            CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData,
        };
        use windows_sys::Win32::System::Memory::{
            GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE,
        };

        const CF_UNICODETEXT: u32 = 13;
        let wide: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
        let bytes = wide
            .len()
            .checked_mul(std::mem::size_of::<u16>())
            .ok_or_else(|| "Clipboard text too large".to_string())?;

        let hmem = unsafe { GlobalAlloc(GMEM_MOVEABLE, bytes) };
        if hmem.is_null() {
            return Err("Clipboard allocation failed".into());
        }
        let dst = unsafe { GlobalLock(hmem) };
        if dst.is_null() {
            unsafe {
                GlobalFree(hmem);
            }
            return Err("Clipboard memory lock failed".into());
        }
        unsafe {
            std::ptr::copy_nonoverlapping(wide.as_ptr(), dst as *mut u16, wide.len());
            let _ = GlobalUnlock(hmem);
        }

        struct ClipboardGuard;
        impl Drop for ClipboardGuard {
            fn drop(&mut self) {
                unsafe {
                    CloseClipboard();
                }
            }
        }

        let mut opened = false;
        for _ in 0..10 {
            if unsafe { OpenClipboard(null_mut()) } != 0 {
                opened = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        if !opened {
            unsafe {
                GlobalFree(hmem);
            }
            return Err("Clipboard is busy".into());
        }
        let _guard = ClipboardGuard;

        unsafe {
            if EmptyClipboard() == 0 {
                GlobalFree(hmem);
                return Err("EmptyClipboard failed".into());
            }
            let set_res = SetClipboardData(CF_UNICODETEXT, hmem);
            if set_res.is_null() {
                GlobalFree(hmem);
                return Err("SetClipboardData failed".into());
            }
        }
        Ok(())
    }
    #[cfg(target_os = "macos")]
    {
        use std::io::Write;
        use std::process::{Command, Stdio};
        let mut child = Command::new("/usr/bin/pbcopy")
            .stdin(Stdio::piped())
            .spawn()
            .map_err(|e| format!("pbcopy failed: {e}"))?;
        if let Some(mut stdin) = child.stdin.take() {
            stdin
                .write_all(text.as_bytes())
                .map_err(|e| format!("pbcopy stdin write failed: {e}"))?;
        }
        let status = child.wait().map_err(|e| format!("pbcopy wait failed: {e}"))?;
        if !status.success() {
            return Err("pbcopy returned non-zero status".into());
        }
        Ok(())
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        use std::io::Write;
        use std::process::{Command, Stdio};
        let has_wayland = std::env::var("WAYLAND_DISPLAY")
            .map(|v| !v.trim().is_empty())
            .unwrap_or(false);
        let candidates: &[(&str, &[&str])] = if has_wayland {
            &[
                ("wl-copy", &[]),
                ("xclip", &["-selection", "clipboard", "-i"]),
                ("xsel", &["--clipboard", "--input"]),
            ]
        } else {
            &[
                ("xclip", &["-selection", "clipboard", "-i"]),
                ("xsel", &["--clipboard", "--input"]),
                ("wl-copy", &[]),
            ]
        };
        for (bin, args) in candidates {
            if let Ok(mut child) = Command::new(bin)
                .args(*args)
                .stdin(Stdio::piped())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
            {
                if let Some(mut stdin) = child.stdin.take() {
                    let _ = stdin.write_all(text.as_bytes());
                }
                if let Ok(status) = child.wait() {
                    if status.success() {
                        return Ok(());
                    }
                }
            }
        }
        Err("Install wl-clipboard, xclip, or xsel for native Linux clipboard support".into())
    }
    #[cfg(not(any(windows, unix)))]
    {
        let _ = text;
        Err("Native clipboard unavailable on this platform".into())
    }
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
        pty: Arc::new(PtyManager::default()),
        telemetry: TelemetryMonitor::default(),
        builtins: Arc::new(BuiltinEngine::default()),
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
            read_clipboard,
            write_clipboard,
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
            ipc_bridge::shutdown_daemon();
        }
    });
}
