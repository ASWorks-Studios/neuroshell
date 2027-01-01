use crate::shell_profiles::resolve_launch_spec;
use portable_pty::{native_pty_system, CommandBuilder, MasterPty, PtySize};
use serde::Serialize;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, SystemTime};
use tauri::{AppHandle, Emitter};
use uuid::Uuid;

pub fn session_out_file(session_id: &str) -> PathBuf {
    let safe_id: String = session_id
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    let dir = std::env::temp_dir().join("neuroshell_term_out");
    let _ = std::fs::create_dir_all(&dir);
    let name = if safe_id.is_empty() {
        "default".to_string()
    } else {
        safe_id
    };
    dir.join(format!("{name}.out"))
}

fn prune_stale_out_files() {
    let dir = std::env::temp_dir().join("neuroshell_term_out");
    let Ok(entries) = std::fs::read_dir(&dir) else {
        return;
    };
    let now = SystemTime::now();
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) != Some("out") {
            continue;
        }
        if let Ok(meta) = entry.metadata() {
            if let Ok(modified) = meta.modified() {
                if let Ok(age) = now.duration_since(modified) {
                    if age > Duration::from_secs(600) {
                        let _ = std::fs::remove_file(path);
                    }
                }
            }
        }
    }
}

struct PtySession {
    master: Arc<Mutex<Box<dyn MasterPty + Send>>>,
    writer: Arc<Mutex<Box<dyn Write + Send>>>,
    child: Box<dyn portable_pty::Child + Send + Sync>,
    #[cfg(windows)]
    _job: Option<WinJobHandle>,
    rolling_output: Arc<Mutex<String>>,
    current_cmd_output: Arc<Mutex<String>>,
}

#[cfg(windows)]
struct WinJobHandle(isize);

#[cfg(windows)]
impl Drop for WinJobHandle {
    fn drop(&mut self) {
        if self.0 != 0 {
            unsafe {
                windows_sys::Win32::Foundation::CloseHandle(
                    self.0 as windows_sys::Win32::Foundation::HANDLE,
                );
            }
        }
    }
}

#[cfg(windows)]
fn attach_child_job_object(pid: u32) -> Option<WinJobHandle> {
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows_sys::Win32::System::Threading::{
        OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE,
    };

    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return None;
        }
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let ok = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const std::ffi::c_void,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if ok == 0 {
            CloseHandle(job);
            return None;
        }
        let proc: HANDLE = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid);
        if proc.is_null() {
            CloseHandle(job);
            return None;
        }
        let assigned = AssignProcessToJobObject(job, proc);
        CloseHandle(proc);
        if assigned == 0 {
            CloseHandle(job);
            return None;
        }
        Some(WinJobHandle(job as isize))
    }
}

fn append_bounded_clean(target: &Arc<Mutex<String>>, clean: &str, max_len: usize, keep_len: usize) {
    if clean.is_empty() {
        return;
    }
    if let Ok(mut guard) = target.lock() {
        guard.push_str(clean);
        if guard.len() > max_len {
            let excess = guard.len() - keep_len;
            let mut idx = excess;
            while idx < guard.len() && !guard.is_char_boundary(idx) {
                idx += 1;
            }
            guard.drain(..idx);
        }
    }
}

pub struct PtyManager {
    sessions: Arc<Mutex<HashMap<String, PtySession>>>,
}

#[derive(Clone, Serialize)]
pub struct SpawnedPtyInfo {
    pub session_id: String,
    pub shell_id: String,
    pub shell_name: String,
    pub dialect: String,
    pub short_badge: String,
    pub cwd: String,
}

impl Default for PtyManager {
    fn default() -> Self {
        Self {
            sessions: Arc::new(Mutex::new(HashMap::new())),
        }
    }
}

/// Stateful VT/ANSI diagnostic stripper:
/// - Never duplicates preceding text on non-CSI/OSC escapes (`ESC =`, `ESC ( B`, `ESC 7`, DCS, APC).
/// - Handles sequences split across ConPTY read chunks cleanly.
/// - Collapses `\r` progress-bar overwrites so stderr diagnostics remain concise.
struct VtDiagStripper {
    state: u8, // 0=ground, 1=esc, 2=csi, 3=osc, 4=osc_esc, 5=str_ignore(dcs/apc/pm), 6=str_esc
}

impl VtDiagStripper {
    fn new() -> Self {
        Self { state: 0 }
    }

    fn strip(&mut self, input: &str) -> String {
        let mut out = String::with_capacity(input.len());
        for ch in input.chars() {
            match self.state {
                0 => match ch {
                    '\x1b' => self.state = 1,
                    '\u{009b}' => self.state = 2, // 8-bit CSI
                    '\u{009d}' => self.state = 3, // 8-bit OSC
                    '\r' => out.push('\r'),
                    c if c.is_control() && c != '\n' && c != '\t' => {}
                    c => out.push(c),
                },
                1 => match ch {
                    '[' => self.state = 2,
                    ']' => self.state = 3,
                    'P' | '_' | '^' | 'X' => self.state = 5, // DCS / APC / PM / SOS
                    '(' | ')' | '*' | '+' | '#' | '%' | ' ' => self.state = 7, // 1 intermediate byte
                    _ => self.state = 0, // Single-char ESC sequence (ESC =, ESC >, ESC 7, ESC 8, ESC M, etc.)
                },
                2 => {
                    // CSI ends at final byte 0x40..=0x7E
                    if ('@'..='~').contains(&ch) {
                        self.state = 0;
                    }
                }
                3 => match ch {
                    '\x07' | '\u{009c}' => self.state = 0,
                    '\x1b' => self.state = 4,
                    _ => {}
                },
                4 => {
                    if ch == '\\' {
                        self.state = 0;
                    } else if ch != '\x1b' {
                        self.state = 3;
                    }
                }
                5 => match ch {
                    '\u{009c}' => self.state = 0,
                    '\x1b' => self.state = 6,
                    _ => {}
                },
                6 => {
                    if ch == '\\' {
                        self.state = 0;
                    } else if ch != '\x1b' {
                        self.state = 5;
                    }
                }
                7 => {
                    self.state = 0;
                }
                _ => self.state = 0,
            }
        }
        out
    }
}

#[cfg(test)]
fn strip_ansi_for_diag(input: &str) -> String {
    VtDiagStripper::new().strip(input)
}

impl PtyManager {
    pub fn spawn(
        &self,
        app: AppHandle,
        shell_id: String,
        cwd: Option<String>,
        cols: u16,
        rows: u16,
        session_id: Option<String>,
    ) -> Result<SpawnedPtyInfo, String> {
        prune_stale_out_files();

        let pty_system = native_pty_system();
        let size = PtySize {
            rows: rows.max(4),
            cols: cols.max(20),
            pixel_width: 0,
            pixel_height: 0,
        };
        let pair = pty_system
            .openpty(size)
            .map_err(|e| format!("Failed to allocate PTY: {e}"))?;

        let (profile, args) = resolve_launch_spec(&shell_id);
        let session_id = session_id
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| Uuid::new_v4().to_string());
        let out_file = session_out_file(&session_id);
        let _ = std::fs::remove_file(&out_file);
        let out_file_str = out_file.to_string_lossy().into_owned();

        let normalized_cwd = cwd.map(|raw| {
            let s = raw.trim();
            if cfg!(windows) {
                let after = s
                    .strip_prefix("/cygdrive/")
                    .or_else(|| s.strip_prefix("/mnt/"))
                    .or_else(|| s.strip_prefix('/'))
                    .unwrap_or("");
                let ab = after.as_bytes();
                if s.starts_with('/')
                    && !after.is_empty()
                    && ab[0].is_ascii_alphabetic()
                    && (ab.len() == 1 || ab[1] == b'/')
                {
                    let d = (ab[0] as char).to_ascii_uppercase();
                    let rest = if ab.len() > 2 { after[2..].replace('/', "\\") } else { String::new() };
                    return if rest.is_empty() { format!("{d}:\\") } else { format!("{d}:\\{rest}") };
                }
            }
            s.to_string()
        });
        let resolved_cwd = normalized_cwd
            .filter(|c| Path::new(c).is_dir())
            .or_else(|| {
                std::env::current_dir()
                    .ok()
                    .map(|p| p.to_string_lossy().into_owned())
            })
            .unwrap_or_else(|| ".".into());

        let mut cmd = CommandBuilder::new(&profile.program);
        for a in &args {
            cmd.arg(a);
        }
        cmd.cwd(&resolved_cwd);
        cmd.env("TERM", "xterm-256color");
        cmd.env("COLORTERM", "truecolor");
        cmd.env("TERM_PROGRAM", "NeuroShellTerminal");
        cmd.env("NEUROSHELL_GUI", "1");
        cmd.env("NEUROSHELL_OUT_FILE", &out_file_str);

        if profile.id == "cmd" {
            let init_dir = crate::shell_profiles::shell_init_dir();
            let cur_path = std::env::var("PATH").unwrap_or_default();
            // APPEND (never prepend) helper dir so system binaries cannot be shadowed.
            let merged_path = if cur_path.is_empty() {
                init_dir.to_string_lossy().into_owned()
            } else {
                format!("{cur_path};{}", init_dir.to_string_lossy())
            };
            cmd.env("PATH", merged_path);
        } else if profile.id == "zsh" {
            let zdir = crate::shell_profiles::shell_init_dir().join("zsh");
            if let Ok(orig_zdotdir) = std::env::var("ZDOTDIR") {
                if !orig_zdotdir.trim().is_empty() {
                    cmd.env("NEUROSHELL_ORIG_ZDOTDIR", orig_zdotdir);
                }
            }
            cmd.env("ZDOTDIR", zdir.to_string_lossy().as_ref());
        } else if profile.id == "wsl" || profile.id.starts_with("wsl:") {
            let cur_wsl = std::env::var("WSLENV").unwrap_or_default();
            let merged_wsl = if cur_wsl.trim().is_empty() {
                "NEUROSHELL_OUT_FILE/p".to_string()
            } else {
                format!("{cur_wsl}:NEUROSHELL_OUT_FILE/p")
            };
            cmd.env("WSLENV", merged_wsl);
        }

        let child = pair
            .slave
            .spawn_command(cmd)
            .map_err(|e| format!("Failed to start shell '{}': {e}", profile.name))?;
        drop(pair.slave);

        #[cfg(windows)]
        let job_handle = child.process_id().and_then(attach_child_job_object);

        let mut reader = pair
            .master
            .try_clone_reader()
            .map_err(|e| format!("Failed to clone PTY reader: {e}"))?;
        let writer = pair
            .master
            .take_writer()
            .map_err(|e| format!("Failed to acquire PTY writer: {e}"))?;

        let rolling = Arc::new(Mutex::new(String::with_capacity(8192)));
        let current_cmd = Arc::new(Mutex::new(String::with_capacity(4096)));

        {
            let mut map = self.sessions.lock().map_err(|_| "PTY lock poisoned")?;
            map.insert(
                session_id.clone(),
                PtySession {
                    master: Arc::new(Mutex::new(pair.master)),
                    writer: Arc::new(Mutex::new(writer)),
                    child,
                    #[cfg(windows)]
                    _job: job_handle,
                    rolling_output: Arc::clone(&rolling),
                    current_cmd_output: Arc::clone(&current_cmd),
                },
            );
        }

        let sid_thread = session_id.clone();
        let app_thread = app.clone();
        let rolling_thread = Arc::clone(&rolling);
        let cmd_thread = Arc::clone(&current_cmd);
        let sessions_ref = Arc::clone(&self.sessions);

        // Decoupled bounded reader -> coalescing emitter: applies natural backpressure
        // so stdout floods cannot OOM heap, while keeping 0ms latency on keystroke echoes.
        let (chunk_tx, chunk_rx) = std::sync::mpsc::sync_channel::<Vec<u8>>(64);
        thread::spawn(move || {
            let mut buf = [0u8; 8192];
            loop {
                match reader.read(&mut buf) {
                    Ok(0) => break,
                    Ok(n) => {
                        if chunk_tx.send(buf[..n].to_vec()).is_err() {
                            break;
                        }
                    }
                    Err(_) => break,
                }
            }
        });

        thread::spawn(move || {
            let data_event = format!("pty:data:{sid_thread}");
            let exit_event = format!("pty:exit:{sid_thread}");
            let mut utf8_carry = Vec::<u8>::new();
            let mut diag_stripper = VtDiagStripper::new();

            loop {
                let Ok(first) = chunk_rx.recv() else {
                    break;
                };

                // Coalesce only during burst throughput so interactive keystrokes stay 0ms
                coalesce_chunks(first, &chunk_rx, &mut utf8_carry, Duration::from_millis(8), 65536);

                let text = match std::str::from_utf8(&utf8_carry) {
                    Ok(valid) => {
                        let s = valid.to_owned();
                        utf8_carry.clear();
                        s
                    }
                    Err(err) => {
                        let valid_up_to = err.valid_up_to();
                        let mut s = if valid_up_to > 0 {
                            let part = String::from_utf8_lossy(&utf8_carry[..valid_up_to]).into_owned();
                            utf8_carry.drain(..valid_up_to);
                            part
                        } else {
                            String::new()
                        };
                        // Advance ONLY past genuinely invalid bytes — preserve trailing partial UTF-8 sequence!
                        if let Some(bad_len) = err.error_len() {
                            let end = bad_len.min(utf8_carry.len());
                            s.push('\u{fffd}');
                            utf8_carry.drain(..end);
                        }
                        if s.is_empty() {
                            continue;
                        }
                        s
                    }
                };

                if !text.is_empty() {
                    // Inline OSC 133;C reset eliminates the async mark_command_start wipe race on fast errors.
                    if let Some(pos) = text.rfind("\x1b]133;C") {
                        let after = &text[pos + 7..];
                        let body = after
                            .split_once('\x07')
                            .map(|(_, rest)| rest)
                            .or_else(|| after.split_once("\x1b\\").map(|(_, rest)| rest))
                            .unwrap_or("");
                        if let Ok(mut g) = cmd_thread.lock() {
                            g.clear();
                        }
                        let clean_tail = diag_stripper.strip(body);
                        let clean_all = diag_stripper.strip(&text);
                        append_bounded_clean(&rolling_thread, &clean_all, 24576, 16384);
                        append_bounded_clean(&cmd_thread, &clean_tail, 24576, 16384);
                    } else {
                        let clean = diag_stripper.strip(&text);
                        append_bounded_clean(&rolling_thread, &clean, 24576, 16384);
                        append_bounded_clean(&cmd_thread, &clean, 24576, 16384);
                    }
                    let _ = app_thread.emit(&data_event, text);
                }
            }

            if !utf8_carry.is_empty() {
                let tail = String::from_utf8_lossy(&utf8_carry).into_owned();
                let clean = diag_stripper.strip(&tail);
                append_bounded_clean(&rolling_thread, &clean, 24576, 16384);
                append_bounded_clean(&cmd_thread, &clean, 24576, 16384);
                let _ = app_thread.emit(&data_event, tail);
            }

            // Release the global sessions lock BEFORE blocking on child.wait()!
            let removed = sessions_ref.lock().ok().and_then(|mut map| map.remove(&sid_thread));
            let exit_code = if let Some(mut sess) = removed {
                sess.child
                    .wait()
                    .map(|st| st.exit_code() as i32)
                    .unwrap_or(0)
            } else {
                0
            };
            let _ = app_thread.emit(&exit_event, exit_code);
        });

        Ok(SpawnedPtyInfo {
            session_id,
            shell_id: profile.id,
            shell_name: profile.name,
            dialect: profile.dialect,
            short_badge: profile.short_badge,
            cwd: resolved_cwd,
        })
    }

    pub fn write(&self, session_id: &str, data: &str) -> Result<(), String> {
        let writer_arc = {
            let map = self.sessions.lock().map_err(|_| "PTY lock poisoned")?;
            let sess = map
                .get(session_id)
                .ok_or_else(|| "Terminal session not found".to_string())?;
            Arc::clone(&sess.writer)
        };
        let mut writer = writer_arc.lock().map_err(|_| "PTY writer lock poisoned")?;
        writer
            .write_all(data.as_bytes())
            .map_err(|e| format!("Failed to write to PTY: {e}"))?;
        writer
            .flush()
            .map_err(|e| format!("Failed to flush PTY: {e}"))?;
        Ok(())
    }

    pub fn resize(&self, session_id: &str, cols: u16, rows: u16) -> Result<(), String> {
        let master_arc = {
            let map = self.sessions.lock().map_err(|_| "PTY lock poisoned")?;
            map.get(session_id).map(|sess| Arc::clone(&sess.master))
        };
        if let Some(master_arc) = master_arc {
            let master = master_arc.lock().map_err(|_| "PTY master lock poisoned")?;
            master
                .resize(PtySize {
                    rows: rows.max(4),
                    cols: cols.max(20),
                    pixel_width: 0,
                    pixel_height: 0,
                })
                .map_err(|e| format!("Failed to resize PTY: {e}"))?;
        }
        Ok(())
    }

    pub fn mark_command_start(&self, session_id: &str) {
        if let Ok(map) = self.sessions.lock() {
            if let Some(sess) = map.get(session_id) {
                if let Ok(mut guard) = sess.current_cmd_output.lock() {
                    guard.clear();
                }
            }
        }
    }

    pub fn recent_output(&self, session_id: &str, max_chars: usize) -> String {
        let map = match self.sessions.lock() {
            Ok(m) => m,
            Err(_) => return String::new(),
        };
        let Some(sess) = map.get(session_id) else {
            return String::new();
        };
        let cmd_text = sess
            .current_cmd_output
            .lock()
            .map(|g| g.clone())
            .unwrap_or_default();
        let source = if !cmd_text.trim().is_empty() {
            cmd_text
        } else {
            sess.rolling_output
                .lock()
                .map(|g| g.clone())
                .unwrap_or_default()
        };
        if source.len() <= max_chars {
            return source;
        }
        let mut start = source.len() - max_chars;
        while start < source.len() && !source.is_char_boundary(start) {
            start += 1;
        }
        source[start..].to_string()
    }

    pub fn kill(&self, session_id: &str) -> Result<(), String> {
        // Drop/kill session OUTSIDE the global sessions lock so teardown never stalls other panes.
        let removed = self
            .sessions
            .lock()
            .map_err(|_| "PTY lock poisoned")?
            .remove(session_id);
        if let Some(mut sess) = removed {
            let _ = sess.child.kill();
        }
        let _ = std::fs::remove_file(session_out_file(session_id));
        Ok(())
    }

    pub fn kill_all(&self) {
        let drained: Vec<(String, PtySession)> = self
            .sessions
            .lock()
            .map(|mut map| map.drain().collect())
            .unwrap_or_default();
        for (sid, mut sess) in drained {
            let _ = sess.child.kill();
            let _ = std::fs::remove_file(session_out_file(&sid));
        }
    }
}

fn coalesce_chunks(
    first: Vec<u8>,
    chunk_rx: &std::sync::mpsc::Receiver<Vec<u8>>,
    utf8_carry: &mut Vec<u8>,
    coalesce_window: Duration,
    max_batch_bytes: usize,
) {
    let first_len = first.len();
    utf8_carry.extend_from_slice(&first);

    // Coalesce ONLY during burst throughput (>= 1024 B or 2+ queued chunks);
    // keep 0ms flush latency for normal 2-chunk interactive ConPTY keystroke echoes.
    let should_coalesce = if first_len >= 1024 {
        true
    } else if let Ok(second) = chunk_rx.try_recv() {
        utf8_carry.extend_from_slice(&second);
        let mut extra = 0usize;
        while let Ok(more) = chunk_rx.try_recv() {
            utf8_carry.extend_from_slice(&more);
            extra += 1;
            if utf8_carry.len() >= max_batch_bytes || extra >= 3 {
                break;
            }
        }
        utf8_carry.len() >= 1024 || extra >= 2
    } else {
        false
    };

    if should_coalesce {
        let deadline = std::time::Instant::now() + coalesce_window;
        while utf8_carry.len() < max_batch_bytes {
            while let Ok(more) = chunk_rx.try_recv() {
                utf8_carry.extend_from_slice(&more);
                if utf8_carry.len() >= max_batch_bytes {
                    break;
                }
            }
            if utf8_carry.len() >= max_batch_bytes {
                break;
            }
            let rem = deadline.saturating_duration_since(std::time::Instant::now());
            if rem.is_zero() {
                break;
            }
            match chunk_rx.recv_timeout(rem.min(Duration::from_millis(4))) {
                Ok(more) => utf8_carry.extend_from_slice(&more),
                Err(_) => break,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{append_bounded_clean, coalesce_chunks, session_out_file, strip_ansi_for_diag};
    use crate::shell_profiles::resolve_launch_spec;
    use std::io::{Read, Write};
    use std::sync::{mpsc, Arc, Mutex};
    use std::time::{Duration, Instant};

    #[test]
    fn strips_csi_and_osc133_markers_cleanly() {
        let raw = "\x1b]133;A\x07\x1b[32mpython\x1b[0m version\r\n\x1b[91mNo such file\x1b[0m\x1b]133;D;2\x07";
        let clean = strip_ansi_for_diag(raw);
        assert_eq!(clean, "python version\r\nNo such file");
    }

    #[test]
    fn strip_ansi_preserves_multibyte_utf8_characters() {
        let raw = "\x1b[32m✔ Transformed\x1b[0m ─ café 🚀";
        let clean = strip_ansi_for_diag(raw);
        assert_eq!(clean, "✔ Transformed ─ café 🚀");
    }

    #[test]
    fn command_start_clears_previous_output_cleanly() {
        let buf = Arc::new(Mutex::new(String::new()));
        append_bounded_clean(&buf, "old error output", 4096, 2048);
        assert_eq!(*buf.lock().unwrap(), "old error output");
        buf.lock().unwrap().clear();
        append_bounded_clean(&buf, "fresh command output", 4096, 2048);
        assert_eq!(*buf.lock().unwrap(), "fresh command output");
    }

    #[cfg(windows)]
    struct ChildGuard(Option<Box<dyn portable_pty::Child + Send + Sync>>);

    #[cfg(windows)]
    impl Drop for ChildGuard {
        fn drop(&mut self) {
            if let Some(mut c) = self.0.take() {
                let _ = c.kill();
                let _ = c.wait();
            }
        }
    }

    #[cfg(windows)]
    fn wait_for_output_ci(
        rx: &mpsc::Receiver<String>,
        acc: &mut String,
        needle: &str,
        timeout: Duration,
    ) -> bool {
        let needle_l = needle.to_lowercase();
        let start = Instant::now();
        while start.elapsed() < timeout {
            if acc.to_lowercase().contains(&needle_l) {
                return true;
            }
            let rem = timeout.saturating_sub(start.elapsed());
            match rx.recv_timeout(rem.min(Duration::from_millis(80))) {
                Ok(chunk) => acc.push_str(&chunk),
                Err(mpsc::RecvTimeoutError::Timeout) => {}
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
            }
        }
        acc.to_lowercase().contains(&needle_l)
    }

    #[cfg(windows)]
    fn drain_briefly(rx: &mpsc::Receiver<String>, acc: &mut String, dur: Duration) {
        let start = Instant::now();
        while start.elapsed() < dur {
            match rx.recv_timeout(Duration::from_millis(30)) {
                Ok(chunk) => acc.push_str(&chunk),
                Err(_) => {}
            }
        }
    }

    #[cfg(windows)]
    #[test]
    fn conpty_powershell_ctrl_u_replaces_typed_line_and_flushes_builtin() {
        let pty_system = portable_pty::native_pty_system();
        let pair = pty_system
            .openpty(portable_pty::PtySize {
                rows: 24,
                cols: 80,
                pixel_width: 0,
                pixel_height: 0,
            })
            .unwrap();

        let sid = format!("ps_conpty_test_{}", std::process::id());
        let out_file = session_out_file(&sid);
        let _ = std::fs::remove_file(&out_file);

        let (profile, args) = resolve_launch_spec("powershell");
        let mut cmd = portable_pty::CommandBuilder::new(&profile.program);
        for a in &args {
            cmd.arg(a);
        }
        cmd.cwd("C:\\Windows");
        cmd.env("TERM", "xterm-256color");
        cmd.env("NEUROSHELL_OUT_FILE", out_file.to_string_lossy().as_ref());

        let child = pair.slave.spawn_command(cmd).unwrap();
        let _guard = ChildGuard(Some(child));
        drop(pair.slave);

        let mut reader = pair.master.try_clone_reader().unwrap();
        let mut writer = pair.master.take_writer().unwrap();

        let (tx, rx) = mpsc::channel::<String>();
        std::thread::spawn(move || {
            let mut buf = [0u8; 4096];
            while let Ok(n) = reader.read(&mut buf) {
                if n == 0 {
                    break;
                }
                let s = String::from_utf8_lossy(&buf[..n]).into_owned();
                if tx.send(s).is_err() {
                    break;
                }
            }
        });

        let mut raw = String::new();
        assert!(
            wait_for_output_ci(&rx, &mut raw, "]133;B", Duration::from_secs(12)),
            "Timed out waiting for initial PowerShell prompt. Output:\n{raw}"
        );

        // Type 'z desk' then replace line via non-escape Ctrl+U (\x15)
        writer.write_all(b"z desk").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(160));
        writer.write_all(b"\x15cd 'C:\\'\r").unwrap();
        writer.flush().unwrap();

        assert!(
            wait_for_output_ci(&rx, &mut raw, "]9;9;C:\\", Duration::from_secs(8)),
            "Expected CWD OSC 9;9;C:\\ after Ctrl+U cd. Output:\n{raw}"
        );
        drain_briefly(&rx, &mut raw, Duration::from_millis(150));
        assert!(
            !raw.to_lowercase().contains("z deskcd"),
            "Regression: typed text concatenated with injected command!\n{raw}"
        );
        assert!(
            !raw.contains("CommandNotFoundException"),
            "Unexpected PowerShell error after Ctrl+U clear!\n{raw}"
        );

        // Verify dropfile flush through PowerShell prompt
        std::fs::write(&out_file, "CONPTY_HELP_SYNC_OK\r\n").unwrap();
        writer.write_all(b"/help").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(140));
        writer.write_all(b"\x15# /help\r").unwrap();
        writer.flush().unwrap();

        assert!(
            wait_for_output_ci(&rx, &mut raw, "CONPTY_HELP_SYNC_OK", Duration::from_secs(8)),
            "Timed out waiting for PowerShell dropfile flush. Output:\n{raw}"
        );
        assert!(
            !out_file.exists(),
            "NEUROSHELL_OUT_FILE should be deleted by PowerShell prompt after flushing"
        );

        writer.write_all(b"Write-Output BOTTOM_TYPE_OK\r").unwrap();
        writer.flush().unwrap();
        assert!(
            wait_for_output_ci(&rx, &mut raw, "BOTTOM_TYPE_OK", Duration::from_secs(8)),
            "Bottom prompt became unresponsive after dropfile flush. Output:\n{raw}"
        );
        let _ = std::fs::remove_file(&out_file);
    }

    #[cfg(windows)]
    #[test]
    fn conpty_cmd_esc_pause_replaces_typed_line_and_flushes_ns_out() {
        let pty_system = portable_pty::native_pty_system();
        let pair = pty_system
            .openpty(portable_pty::PtySize {
                rows: 24,
                cols: 80,
                pixel_width: 0,
                pixel_height: 0,
            })
            .unwrap();

        let sid = format!("cmd_conpty_test_{}", std::process::id());
        let out_file = session_out_file(&sid);
        let _ = std::fs::remove_file(&out_file);

        let (profile, args) = resolve_launch_spec("cmd");
        let mut cmd = portable_pty::CommandBuilder::new(&profile.program);
        for a in &args {
            cmd.arg(a);
        }
        cmd.cwd("C:\\Windows");
        cmd.env("TERM", "xterm-256color");
        cmd.env("NEUROSHELL_OUT_FILE", out_file.to_string_lossy().as_ref());
        let init_dir = crate::shell_profiles::shell_init_dir();
        let cur_path = std::env::var("PATH").unwrap_or_default();
        cmd.env("PATH", format!("{cur_path};{}", init_dir.to_string_lossy()));

        let child = pair.slave.spawn_command(cmd).unwrap();
        let _guard = ChildGuard(Some(child));
        drop(pair.slave);

        let mut reader = pair.master.try_clone_reader().unwrap();
        let mut writer = pair.master.take_writer().unwrap();

        let (tx, rx) = mpsc::channel::<String>();
        std::thread::spawn(move || {
            let mut buf = [0u8; 4096];
            while let Ok(n) = reader.read(&mut buf) {
                if n == 0 {
                    break;
                }
                let s = String::from_utf8_lossy(&buf[..n]).into_owned();
                if tx.send(s).is_err() {
                    break;
                }
            }
        });

        let mut raw = String::new();
        assert!(
            wait_for_output_ci(&rx, &mut raw, "]133;B", Duration::from_secs(10)),
            "Timed out waiting for initial CMD prompt. Output:\n{raw}"
        );

        writer.write_all(b"z desk").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(120));
        writer.write_all(b"\x1b").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(75));
        writer.write_all(b"cd /d \"C:\\\"\r").unwrap();
        writer.flush().unwrap();

        assert!(
            wait_for_output_ci(&rx, &mut raw, "]9;9;C:\\", Duration::from_secs(8)),
            "Expected CWD OSC 9;9;C:\\ in CMD after paused ESC clear. Output:\n{raw}"
        );
        drain_briefly(&rx, &mut raw, Duration::from_millis(120));
        assert!(
            !raw.to_lowercase().contains("z deskcd"),
            "CMD concatenated typed line with injected command!\n{raw}"
        );

        std::fs::write(&out_file, "CMD_FLUSH_OK\r\n").unwrap();
        writer.write_all(b"/help").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(100));
        writer.write_all(b"\x1b").unwrap();
        writer.flush().unwrap();
        std::thread::sleep(Duration::from_millis(75));
        writer.write_all(b"ns_out\r").unwrap();
        writer.flush().unwrap();

        assert!(
            wait_for_output_ci(&rx, &mut raw, "CMD_FLUSH_OK", Duration::from_secs(8)),
            "Timed out waiting for CMD ns_out flush. Output:\n{raw}"
        );
        assert!(
            !out_file.exists(),
            "NEUROSHELL_OUT_FILE should be deleted by ns_out.cmd"
        );
        let _ = std::fs::remove_file(&out_file);
    }

    #[test]
    fn coalesce_preserves_consecutive_small_chunks_without_drops() {
        let (tx, rx) = mpsc::channel::<Vec<u8>>();
        let chunks: Vec<Vec<u8>> = (0..10)
            .map(|i| format!("chunk-{i:02}-payload;").into_bytes())
            .collect();
        let expected: Vec<u8> = chunks.iter().flatten().copied().collect();
        for chunk in chunks {
            assert!(chunk.len() <= 256);
            tx.send(chunk).unwrap();
        }
        drop(tx);

        let mut collected = Vec::new();
        while let Ok(first) = rx.recv() {
            coalesce_chunks(first, &rx, &mut collected, Duration::from_millis(12), 65536);
        }
        assert_eq!(
            collected, expected,
            "Coalescing dropped bytes from consecutive small chunks"
        );
    }

    #[test]
    fn coalesce_preserves_all_small_chunks_across_batch_limit() {
        let (tx, rx) = mpsc::channel::<Vec<u8>>();
        let mut expected = Vec::new();
        for i in 0..80 {
            let chunk = format!("line-{i:04}-abcdefghij\n").into_bytes();
            assert!(chunk.len() <= 256);
            expected.extend_from_slice(&chunk);
            tx.send(chunk).unwrap();
        }
        drop(tx);

        let mut out = Vec::new();
        let mut batch = Vec::new();
        while let Ok(first) = rx.recv() {
            coalesce_chunks(first, &rx, &mut batch, Duration::from_millis(5), 256);
            out.extend_from_slice(&batch);
            batch.clear();
        }
        assert_eq!(out, expected);
    }
}
