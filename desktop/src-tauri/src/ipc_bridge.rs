use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

static REQ_COUNTER: AtomicU64 = AtomicU64::new(1);
static LAST_DAEMON_SPAWN_MS: AtomicU64 = AtomicU64::new(0);
static DAEMON_MUTEX: Mutex<()> = Mutex::new(());

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SuggestionDto {
    pub label: String,
    pub command: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IpcStatusResponse {
    pub connected: bool,
    pub status: String,
    pub provider: String,
    pub model: String,
    pub edition: String,
    pub tier1_ready: bool,
    pub tier2_ready: bool,
    pub model_state: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TranslationStepDto {
    pub order: i32,
    pub command: String,
    pub explanation: String,
    pub risk_level: String,
    pub is_destructive: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TranslateResponseDto {
    pub success: bool,
    pub command: String,
    pub explanation: String,
    pub risk_level: String,
    pub confidence: f64,
    pub source: String,
    pub latency_ms: f64,
    pub needs_confirmation: bool,
    pub needs_clarification: bool,
    pub is_destructive: bool,
    pub is_multi_step: bool,
    pub steps: Vec<TranslationStepDto>,
    pub suggestions: Vec<SuggestionDto>,
    pub shell: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiagnoseResponseDto {
    pub success: bool,
    pub category: String,
    pub root_cause: String,
    pub auto_fix: String,
    pub confidence: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SlashResponseDto {
    pub handled: bool,
    pub command: String,
    pub output: String,
    pub error: String,
}

fn find_neuroshell_root() -> Option<PathBuf> {
    if let Ok(env_root) = std::env::var("NEUROSHELL_HOME") {
        let p = PathBuf::from(env_root);
        if p.join("core").join("ipc_server.py").is_file() {
            return Some(p);
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        for anc in exe.ancestors() {
            if anc.join("core").join("ipc_server.py").is_file() {
                return Some(anc.to_path_buf());
            }
            let sub = anc.join("neuroshell");
            if sub.join("core").join("ipc_server.py").is_file() {
                return Some(sub);
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        for anc in cwd.ancestors() {
            if anc.join("core").join("ipc_server.py").is_file() {
                return Some(anc.to_path_buf());
            }
            let sub = anc.join("neuroshell");
            if sub.join("core").join("ipc_server.py").is_file() {
                return Some(sub);
            }
        }
    }
    None
}

fn find_python_executable(root: &Path) -> String {
    #[cfg(windows)]
    {
        let bundled = root.join("python_runtime").join("python.exe");
        if bundled.is_file() {
            return bundled.to_string_lossy().into_owned();
        }
        let venv = root.join(".venv").join("Scripts").join("python.exe");
        if venv.is_file() {
            return venv.to_string_lossy().into_owned();
        }
        if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
            for ver in ["Python312", "Python311", "Python310"] {
                let p = Path::new(&local_app)
                    .join("Programs")
                    .join("Python")
                    .join(ver)
                    .join("python.exe");
                if p.is_file() {
                    return p.to_string_lossy().into_owned();
                }
            }
        }
        "python.exe".into()
    }
    #[cfg(not(windows))]
    {
        let venv = root.join(".venv").join("bin").join("python3");
        if venv.is_file() {
            return venv.to_string_lossy().into_owned();
        }
        "python3".into()
    }
}

#[cfg(windows)]
fn send_pipe_message(payload: &str) -> Result<String, String> {
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, ERROR_MORE_DATA, GENERIC_READ, GENERIC_WRITE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::Storage::FileSystem::{CreateFileW, ReadFile, WriteFile, FILE_ATTRIBUTE_NORMAL, OPEN_EXISTING};
    use windows_sys::Win32::System::Pipes::{SetNamedPipeHandleState, WaitNamedPipeW, PIPE_READMODE_MESSAGE};

    let pipe_name = r"\\.\pipe\neuroshell_ipc";
    let wide: Vec<u16> = OsStr::new(pipe_name).encode_wide().chain(Some(0)).collect();

    unsafe {
        let mut h_pipe = CreateFileW(
            wide.as_ptr(),
            GENERIC_READ | GENERIC_WRITE,
            0,
            std::ptr::null(),
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            std::ptr::null_mut(),
        );
        if h_pipe == INVALID_HANDLE_VALUE {
            WaitNamedPipeW(wide.as_ptr(), 400);
            h_pipe = CreateFileW(
                wide.as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                0,
                std::ptr::null(),
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                std::ptr::null_mut(),
            );
        }
        if h_pipe == INVALID_HANDLE_VALUE {
            return Err(format!("IPC pipe unavailable (err {})", GetLastError()));
        }

        let mut mode = PIPE_READMODE_MESSAGE;
        SetNamedPipeHandleState(h_pipe, &mut mode, std::ptr::null(), std::ptr::null());

        let bytes = payload.as_bytes();
        let mut written: u32 = 0;
        let ok_w = WriteFile(
            h_pipe,
            bytes.as_ptr(),
            bytes.len() as u32,
            &mut written,
            std::ptr::null_mut(),
        );
        if ok_w == 0 {
            let err = GetLastError();
            CloseHandle(h_pipe);
            return Err(format!("IPC write failed (err {err})"));
        }

        let mut out = Vec::<u8>::with_capacity(4096);
        let mut chunk = [0u8; 8192];
        loop {
            let mut read: u32 = 0;
            let ok_r = ReadFile(
                h_pipe,
                chunk.as_mut_ptr(),
                chunk.len() as u32,
                &mut read,
                std::ptr::null_mut(),
            );
            if read > 0 {
                out.extend_from_slice(&chunk[..read as usize]);
            }
            if ok_r != 0 {
                break;
            }
            if GetLastError() == ERROR_MORE_DATA {
                continue;
            }
            break;
        }
        CloseHandle(h_pipe);
        String::from_utf8(out).map_err(|e| format!("Invalid UTF-8 from IPC: {e}"))
    }
}

#[cfg(not(windows))]
fn send_pipe_message(payload: &str) -> Result<String, String> {
    use std::io::{BufRead, BufReader, Write};
    use std::os::unix::net::UnixStream;
    let home = std::env::var("HOME").map_err(|_| "HOME not set".to_string())?;
    let sock = Path::new(&home).join(".neuroshell").join("ipc.sock");
    let mut stream = UnixStream::connect(&sock).map_err(|e| format!("IPC socket error: {e}"))?;
    stream.write_all(payload.as_bytes()).map_err(|e| e.to_string())?;
    stream.write_all(b"\n").map_err(|e| e.to_string())?;
    stream.flush().map_err(|e| e.to_string())?;
    let mut line = String::new();
    BufReader::new(stream).read_line(&mut line).map_err(|e| e.to_string())?;
    Ok(line)
}

pub fn find_neuroshell_root_pub() -> Option<PathBuf> {
    find_neuroshell_root()
}

pub fn find_neuroshell_root_and_python() -> Option<(PathBuf, String)> {
    let root = find_neuroshell_root()?;
    let py = find_python_executable(&root);
    Some((root, py))
}

pub fn open_external_url(url: &str) -> Result<(), String> {
    let trimmed = url.trim();
    let lower = trimmed.to_lowercase();
    if !(lower.starts_with("https://") || lower.starts_with("http://")) {
        return Err("Only http:// and https:// URLs are permitted".into());
    }
    if trimmed.chars().any(|c| c.is_control() || matches!(c, '"' | '\'' | '`' | '&' | '|' | ';' | '<' | '>')) {
        return Err("URL contains unsupported characters".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        std::process::Command::new("cmd.exe")
            .args(["/C", "start", "", trimmed])
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|e| format!("Failed to open browser: {e}"))?;
        return Ok(());
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg(trimmed)
            .spawn()
            .map_err(|e| format!("Failed to open browser: {e}"))?;
        return Ok(());
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open")
            .arg(trimmed)
            .spawn()
            .map_err(|e| format!("Failed to open browser: {e}"))?;
        return Ok(());
    }
}

pub fn ensure_daemon_started_async() {
    let now_ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let prev = LAST_DAEMON_SPAWN_MS.load(Ordering::Relaxed);
    if now_ms.saturating_sub(prev) < 15_000 {
        return;
    }
    if LAST_DAEMON_SPAWN_MS
        .compare_exchange(prev, now_ms, Ordering::SeqCst, Ordering::Relaxed)
        .is_err()
    {
        return;
    }
    std::thread::spawn(|| {
        let _guard = DAEMON_MUTEX.lock();
        // Skip spawning if daemon is already listening
        let ping_req = r#"{"jsonrpc":"2.0","method":"ping","params":{},"id":0}"#;
        if send_pipe_message(ping_req).is_ok() {
            return;
        }
        let Some(root) = find_neuroshell_root() else {
            return;
        };
        let py = find_python_executable(&root);
        let stderr_cfg = std::env::var("USERPROFILE")
            .or_else(|_| std::env::var("HOME"))
            .ok()
            .and_then(|home| {
                let log_dir = PathBuf::from(home).join(".neuroshell").join("logs");
                std::fs::create_dir_all(&log_dir).ok()?;
                std::fs::File::create(log_dir.join("ipc_daemon.log"))
                    .ok()
                    .map(Stdio::from)
            })
            .unwrap_or_else(Stdio::null);
        let mut cmd = std::process::Command::new(py);
        cmd.arg("-X")
            .arg("utf8")
            .arg("-m")
            .arg("core.ipc_server")
            .current_dir(&root)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(stderr_cfg);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let _ = cmd.spawn();
    });
}

fn rpc_call(method: &str, params: Value) -> Result<Value, String> {
    let id = REQ_COUNTER.fetch_add(1, Ordering::Relaxed);
    let req = json!({
        "jsonrpc": "2.0",
        "method": method,
        "params": params,
        "id": id
    });
    let serialized = serde_json::to_string(&req).map_err(|e| e.to_string())?;

    let raw = match send_pipe_message(&serialized) {
        Ok(r) => r,
        Err(first_err) => {
            ensure_daemon_started_async();
            // Retry cleanly while cold Python daemon completes startup imports
            let mut last = Err(first_err);
            for _ in 0..30 {
                std::thread::sleep(std::time::Duration::from_millis(250));
                if let Ok(r) = send_pipe_message(&serialized) {
                    last = Ok(r);
                    break;
                }
            }
            last?
        }
    };

    let parsed: Value = serde_json::from_str(raw.trim())
        .map_err(|e| format!("Malformed JSON-RPC response: {e}"))?;
    if let Some(err) = parsed.get("error") {
        let msg = err.get("message").and_then(|m| m.as_str()).unwrap_or("IPC error");
        return Err(msg.to_string());
    }
    Ok(parsed.get("result").cloned().unwrap_or(Value::Null))
}

fn parse_status_value(val: &Value) -> IpcStatusResponse {
    IpcStatusResponse {
        connected: true,
        status: val.get("status").and_then(|v| v.as_str()).unwrap_or("ready").into(),
        provider: val.get("provider").and_then(|v| v.as_str()).unwrap_or("local").into(),
        model: val.get("model").and_then(|v| v.as_str()).unwrap_or("Dual-Engine v2").into(),
        edition: val.get("edition").and_then(|v| v.as_str()).unwrap_or("standard").into(),
        tier1_ready: val.get("tier1_ready").and_then(|v| v.as_bool()).unwrap_or(false),
        tier2_ready: val.get("tier2_ready").and_then(|v| v.as_bool()).unwrap_or(false),
        model_state: val.get("model_state").and_then(|v| v.as_str()).unwrap_or("loading").into(),
    }
}

pub fn reload_models() -> Result<IpcStatusResponse, String> {
    let val = rpc_call("reload_models", json!({}))?;
    Ok(parse_status_value(&val))
}

pub fn get_status() -> IpcStatusResponse {
    // Non-blocking fast probe: never stall status polling for 1.6s when daemon is warming or crashed
    let req = r#"{"jsonrpc":"2.0","method":"status","params":{},"id":0}"#;
    let Ok(raw) = send_pipe_message(req) else {
        ensure_daemon_started_async();
        return IpcStatusResponse {
            connected: false,
            status: "offline".into(),
            provider: "offline".into(),
            model: "Model Loading...".into(),
            edition: "standard".into(),
            tier1_ready: false,
            tier2_ready: false,
            model_state: "loading".into(),
        };
    };
    let parsed: Result<Value, _> = serde_json::from_str(raw.trim());
    if let Ok(parsed) = parsed {
        if parsed.get("error").is_none() {
            let val = parsed.get("result").cloned().unwrap_or(Value::Null);
            return parse_status_value(&val);
        }
    }
    IpcStatusResponse {
        connected: false,
        status: "offline".into(),
        provider: "offline".into(),
        model: "Model Loading...".into(),
        edition: "standard".into(),
        tier1_ready: false,
        tier2_ready: false,
        model_state: "loading".into(),
    }
}

pub fn translate_nl(
    query: &str,
    cwd: &str,
    shell: &str,
    screen_entities: &[String],
) -> Result<TranslateResponseDto, String> {
    let val = rpc_call(
        "translate",
        json!({
            "query": query,
            "cwd": cwd,
            "shell": shell,
            "screen_entities": screen_entities,
        }),
    )?;
    let command = val.get("command").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let risk_level = val.get("risk_level").and_then(|v| v.as_str()).unwrap_or("BLOCKED").to_string();
    let needs_clarification = val
        .get("needs_clarification")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);
    let suggestions = val
        .get("suggestions")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|item| {
                    let label = item.get("label").and_then(|v| v.as_str())?.to_string();
                    let command = item.get("command").and_then(|v| v.as_str())?.to_string();
                    Some(SuggestionDto { label, command })
                })
                .collect()
        })
        .unwrap_or_default();
    let steps = val
        .get("steps")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .map(|s| TranslationStepDto {
                    order: s.get("order").and_then(|v| v.as_i64()).unwrap_or(1) as i32,
                    command: s.get("command").and_then(|v| v.as_str()).unwrap_or("").into(),
                    explanation: s.get("explanation").and_then(|v| v.as_str()).unwrap_or("").into(),
                    risk_level: s.get("risk_level").and_then(|v| v.as_str()).unwrap_or("CAUTION").into(),
                    is_destructive: s.get("is_destructive").and_then(|v| v.as_bool()).unwrap_or(false),
                })
                .collect()
        })
        .unwrap_or_default();

    Ok(TranslateResponseDto {
        success: !command.is_empty(),
        command,
        explanation: val.get("explanation").and_then(|v| v.as_str()).unwrap_or("").into(),
        risk_level,
        confidence: val.get("confidence").and_then(|v| v.as_f64()).unwrap_or(0.0),
        source: val.get("source").and_then(|v| v.as_str()).unwrap_or("local").into(),
        latency_ms: val.get("latency_ms").and_then(|v| v.as_f64()).unwrap_or(0.0),
        needs_confirmation: val.get("needs_confirmation").and_then(|v| v.as_bool()).unwrap_or(true),
        needs_clarification,
        is_destructive: val.get("is_destructive").and_then(|v| v.as_bool()).unwrap_or(false),
        is_multi_step: val.get("is_multi_step").and_then(|v| v.as_bool()).unwrap_or(false),
        steps,
        suggestions,
        shell: val.get("shell").and_then(|v| v.as_str()).unwrap_or(shell).into(),
    })
}

pub fn explain_command(command: &str, shell: &str) -> Result<String, String> {
    let val = rpc_call("explain_command", json!({ "command": command, "shell": shell }))?;
    Ok(val
        .get("explanation")
        .and_then(|v| v.as_str())
        .unwrap_or("No explanation available.")
        .to_string())
}

pub fn assess_command(command: &str, cwd: &str, shell: &str) -> Result<Value, String> {
    rpc_call("assess_command", json!({ "command": command, "cwd": cwd, "shell": shell }))
}

pub fn diagnose_error(
    command: &str,
    output: &str,
    exit_code: i32,
    cwd: &str,
    shell: &str,
) -> Result<DiagnoseResponseDto, String> {
    let val = rpc_call(
        "diagnose_error",
        json!({
            "command": command,
            "output": output,
            "exit_code": exit_code,
            "cwd": cwd,
            "shell": shell,
        }),
    )?;
    let auto_fix = val.get("auto_fix").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let root_cause = val.get("root_cause").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let confidence = val.get("confidence").and_then(|v| v.as_f64()).unwrap_or(0.5);
    Ok(DiagnoseResponseDto {
        success: !auto_fix.is_empty() || (!root_cause.is_empty() && confidence > 0.0),
        category: val.get("category").and_then(|v| v.as_str()).unwrap_or("error").into(),
        root_cause,
        auto_fix,
        confidence,
    })
}

pub fn record_translation(query: &str, command: &str, cwd: &str, shell: &str, exit_code: i32) {
    let _ = rpc_call(
        "record_translation",
        json!({
            "query": query,
            "command": command,
            "cwd": cwd,
            "shell": shell,
            "exit_code": exit_code,
        }),
    );
}

pub fn execute_slash(command: &str, cwd: &str) -> Result<SlashResponseDto, String> {
    let val = rpc_call(
        "slash",
        json!({
            "command": command,
            "cwd": cwd,
        }),
    )?;
    Ok(SlashResponseDto {
        handled: val.get("handled").and_then(|v| v.as_bool()).unwrap_or(false),
        command: val
            .get("command")
            .and_then(|v| v.as_str())
            .unwrap_or(command)
            .to_string(),
        output: val
            .get("output")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string(),
        error: val
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string(),
    })
}
