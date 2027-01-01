use crate::ipc_bridge;
use crate::telemetry::TelemetrySnapshot;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet, VecDeque};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::sync::Mutex;

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct BuiltinExecResult {
    pub handled: bool,
    pub cd_command: Option<String>,
    pub new_cwd: Option<String>,
    pub terminal_output: Option<String>,
    pub pty_command: Option<String>,
    pub clear_screen: bool,
    pub open_monitor_tab: Option<String>,
    pub set_theme: Option<String>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
struct DesktopNavStore {
    #[serde(default)]
    bookmarks: HashMap<String, String>,
    #[serde(default)]
    frecency: HashMap<String, f64>,
    #[serde(default)]
    last_dir: Option<String>,
}

pub struct BuiltinEngine {
    store_path: PathBuf,
    store: Mutex<DesktopNavStore>,
}

impl Default for BuiltinEngine {
    fn default() -> Self {
        let path = default_store_path();
        Self::with_store_path(path)
    }
}

impl BuiltinEngine {
    pub fn with_store_path(store_path: PathBuf) -> Self {
        let loaded = load_store(&store_path);
        Self {
            store_path,
            store: Mutex::new(loaded),
        }
    }

    fn lock_store(&self) -> std::sync::MutexGuard<'_, DesktopNavStore> {
        self.store.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn execute(
        &self,
        raw_input: &str,
        cwd_str: &str,
        shell_id: &str,
        session_id: Option<&str>,
        telemetry: &TelemetrySnapshot,
    ) -> BuiltinExecResult {
        let mut res = self.execute_inner(raw_input, cwd_str, shell_id, telemetry);
        if !res.handled {
            return res;
        }
        if res.clear_screen {
            res.pty_command = Some(format_clear_command(shell_id));
            return res;
        }
        if res.cd_command.is_none() {
            if let (Some(sid), Some(output)) = (
                session_id.filter(|s| !s.trim().is_empty()),
                res.terminal_output.as_ref().filter(|s| !s.is_empty()),
            ) {
                let out_path = crate::pty_manager::session_out_file(sid);
                let mut normalized = output.clone();
                if !normalized.ends_with('\n') {
                    normalized.push_str("\r\n");
                }
                if fs::write(&out_path, normalized.as_bytes()).is_ok() {
                    res.pty_command = Some(format_flush_command(raw_input.trim(), shell_id, &out_path));
                }
            }
        }
        res
    }

    fn execute_inner(
        &self,
        raw_input: &str,
        cwd_str: &str,
        shell_id: &str,
        telemetry: &TelemetrySnapshot,
    ) -> BuiltinExecResult {
        let trimmed = raw_input.trim();
        if trimmed.is_empty() {
            return BuiltinExecResult::default();
        }

        let cwd = if cwd_str.trim().is_empty() {
            home_dir()
        } else {
            PathBuf::from(clean_windows_path(cwd_str.trim()))
        };

        // 1. Slash commands (/help, /status, /clear, /theme, IPC fallback)
        if trimmed.starts_with('/') {
            let first_tok = trimmed.split_whitespace().next().unwrap_or("");
            // Guard POSIX file paths like /usr/bin/python or /etc/hosts
            if first_tok.strip_prefix('/').is_some_and(|rest| rest.contains('/')) {
                return BuiltinExecResult::default();
            }
            return self.handle_slash(trimmed, &cwd, shell_id, telemetry);
        }

        // Tokenize first word (case-insensitive for commands)
        let (head, rest) = split_head_tail(trimmed);
        let head_lower = head.to_lowercase();

        // 2. Parent / Back shortcuts
        match head_lower.as_str() {
            ".." => return self.jump_to_target("..", &cwd, shell_id),
            "..." => return self.jump_to_target("...", &cwd, shell_id),
            "...." => return self.jump_to_target("....", &cwd, shell_id),
            "back" if rest.is_empty() => return self.jump_to_target("back", &cwd, shell_id),
            _ => {}
        }

        let lower_full = trimmed.to_lowercase();
        if lower_full == "go back" || lower_full == "go back one" || lower_full == "go back a directory" {
            return self.jump_to_target("back", &cwd, shell_id);
        }
        if lower_full == "go up" || lower_full == "go up one" || lower_full == "go up a directory" {
            return self.jump_to_target("..", &cwd, shell_id);
        }

        // 3. Smart Jump: z, goto, go to, jump to
        if head_lower == "z" {
            if rest.is_empty() {
                return self.show_frecency_list();
            }
            return self.jump_to_target(rest, &cwd, shell_id);
        }
        if head_lower == "goto" {
            if rest.is_empty() {
                return BuiltinExecResult {
                    handled: true,
                    terminal_output: Some(to_crlf(
                        "\x1b[33mUsage:\x1b[0m goto <folder | path | bookmark>  (e.g. \x1b[36mgoto desktop\x1b[0m)",
                    )),
                    ..Default::default()
                };
            }
            return self.jump_to_target(rest, &cwd, shell_id);
        }
        if let Some(target) = strip_prefix_ci(trimmed, "go to ") {
            let clean_t = target.trim();
            if clean_t.is_empty() || is_web_destination(clean_t) {
                return BuiltinExecResult::default();
            }
            return self.jump_to_target(clean_t, &cwd, shell_id);
        }
        if let Some(target) = strip_prefix_ci(trimmed, "jump to ") {
            let clean_t = target.trim();
            if clean_t.is_empty() || is_web_destination(clean_t) {
                return BuiltinExecResult::default();
            }
            return self.jump_to_target(clean_t, &cwd, shell_id);
        }

        // 4. Bookmarks: mark, bookmark, bm, bookmarks
        if head_lower == "bookmarks" && rest.is_empty() {
            return self.list_bookmarks();
        }
        if matches!(head_lower.as_str(), "mark" | "bookmark" | "bm") {
            return self.handle_bookmarks(rest, &cwd);
        }

        // 5. Fast directory search: f <pattern>, find dir <pattern>
        if head_lower == "f" && !rest.is_empty() {
            return self.find_directories(rest, &cwd);
        }
        if head_lower == "find" && !rest.is_empty() {
            let (sub, pat) = split_head_tail(rest);
            if sub.eq_ignore_ascii_case("dir") && !pat.trim().is_empty() {
                return self.find_directories(pat.trim(), &cwd);
            }
        }

        // 6. Create directory & cd: mk <dir>
        if head_lower == "mk" && !rest.is_empty() && !rest.starts_with('-') {
            return self.make_and_cd(rest, &cwd, shell_id);
        }

        // 7. Native inspection shortcuts: ports [filter], specs
        if head_lower == "ports" {
            return self.render_ports(telemetry, rest.trim());
        }
        if lower_full == "specs" {
            return self.render_specs(telemetry, &cwd);
        }

        // 8. Native Python Feature Suite (run, download/dl, read, delete, uninstall, inspect, github) & GitHub readme
        if head_lower == "readme" {
            return handle_readme_builtin(rest, shell_id);
        }
        let native_feature = match head_lower.as_str() {
            "run" => Some("run"),
            "download" | "dl" => Some("download"),
            "read" => Some("read"),
            "delete" => Some("delete"),
            "uninstall" => Some("uninstall"),
            "inspect" => Some("inspect"),
            "github" => Some("github"),
            _ => None,
        };
        if let Some(feat) = native_feature {
            return handle_native_python_feature(feat, rest, shell_id);
        }

        BuiltinExecResult::default()
    }

    fn handle_slash(
        &self,
        cmd: &str,
        cwd: &Path,
        shell_id: &str,
        telemetry: &TelemetrySnapshot,
    ) -> BuiltinExecResult {
        let (head, rest) = split_head_tail(cmd);
        let name = head.to_lowercase();

        match name.as_str() {
            "/clear" | "/cls" => BuiltinExecResult {
                handled: true,
                clear_screen: true,
                ..Default::default()
            },
            "/help" | "/h" | "/?" => BuiltinExecResult {
                handled: true,
                terminal_output: Some(render_help_card()),
                ..Default::default()
            },
            "/status" => BuiltinExecResult {
                handled: true,
                terminal_output: Some(render_status_card(cwd, shell_id, telemetry)),
                ..Default::default()
            },
            "/ports" => self.render_ports(telemetry, rest.trim()),
            "/specs" => self.render_specs(telemetry, cwd),
            "/bookmarks" => self.list_bookmarks(),
            "/theme" => handle_theme_command(rest),
            _ => {
                // Delegate backend slash commands (/doctor, /health, /history, /config, etc.)
                let cwd_str = clean_windows_path(&cwd.to_string_lossy());
                match ipc_bridge::execute_slash(cmd, &cwd_str, shell_id) {
                    Ok(resp) if resp.handled || !resp.output.is_empty() || !resp.error.is_empty() => {
                        let mut text = String::new();
                        if !resp.output.trim().is_empty() {
                            text.push_str(resp.output.trim_end());
                        }
                        if !resp.error.trim().is_empty() {
                            if !text.is_empty() {
                                text.push('\n');
                            }
                            text.push_str("\x1b[31m");
                            text.push_str(resp.error.trim());
                            text.push_str("\x1b[0m");
                        }
                        BuiltinExecResult {
                            handled: true,
                            terminal_output: if text.is_empty() {
                                None
                            } else {
                                Some(to_crlf(&text))
                            },
                            ..Default::default()
                        }
                    }
                    Ok(_) => BuiltinExecResult {
                        handled: true,
                        terminal_output: Some(to_crlf(&format!(
                            "\x1b[33mUnknown slash command:\x1b[0m {cmd}\n\x1b[90mRun \x1b[36m/help\x1b[90m to list available built-ins and commands.\x1b[0m"
                        ))),
                        ..Default::default()
                    },
                    Err(e) => BuiltinExecResult {
                        handled: true,
                        terminal_output: Some(to_crlf(&format!(
                            "\x1b[33mNeuroShell AI service unavailable for {head}:\x1b[0m {e}\n\x1b[90mBuilt-in commands (/help, /status, /theme, /clear, z, goto, ports, specs) work offline.\x1b[0m"
                        ))),
                        ..Default::default()
                    },
                }
            }
        }
    }

    fn jump_to_target(&self, query: &str, cwd: &Path, shell_id: &str) -> BuiltinExecResult {
        let cleaned = strip_dir_filler(query);
        let lower = cleaned.to_lowercase();

        if lower == "back" || lower == "-" {
            let guard = self.lock_store();
            let Some(prev) = guard.last_dir.as_ref() else {
                return BuiltinExecResult {
                    handled: true,
                    terminal_output: Some(to_crlf(
                        "\x1b[33mNo previous directory recorded yet.\x1b[0m",
                    )),
                    ..Default::default()
                };
            };
            let prev_path = PathBuf::from(clean_windows_path(prev));
            if !prev_path.is_dir() {
                return BuiltinExecResult {
                    handled: true,
                    terminal_output: Some(to_crlf(&format!(
                        "\x1b[33mPrevious directory no longer exists:\x1b[0m {prev}"
                    ))),
                    ..Default::default()
                };
            }
            drop(guard);
            return self.commit_jump(&prev_path, cwd, shell_id);
        }

        let target = {
            let guard = self.lock_store();
            resolve_jump_target(query, cwd, &guard)
        };

        match target {
            Some(dest) => self.commit_jump(&dest, cwd, shell_id),
            None => BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(&format!(
                    "\x1b[33mDirectory not found:\x1b[0m \"{cleaned}\"\n\x1b[90mTip: use \x1b[36mf <name>\x1b[90m to search folders or \x1b[36mmark <alias>\x1b[90m to save a bookmark.\x1b[0m"
                ))),
                ..Default::default()
            },
        }
    }

    fn commit_jump(&self, dest: &Path, prev_cwd: &Path, shell_id: &str) -> BuiltinExecResult {
        let norm_dest = clean_windows_path(&normalize_path(dest).to_string_lossy());
        let norm_prev = clean_windows_path(&prev_cwd.to_string_lossy());

        {
            let mut guard = self.lock_store();
            if !norm_prev.is_empty() && !paths_eq(&norm_prev, &norm_dest) {
                guard.last_dir = Some(norm_prev);
            }
            for score in guard.frecency.values_mut() {
                *score *= 0.98;
            }
            let entry = guard.frecency.entry(norm_dest.clone()).or_insert(0.0);
            *entry += 1.0;
            // Cap frecency map size to keep JSON tiny and fast
            if guard.frecency.len() > 250 {
                if let Some(min_k) = guard
                    .frecency
                    .iter()
                    .min_by(|a, b| a.1.partial_cmp(b.1).unwrap_or(std::cmp::Ordering::Equal))
                    .map(|(k, _)| k.clone())
                {
                    guard.frecency.remove(&min_k);
                }
            }
            let _ = save_store(&self.store_path, &guard);
        }

        let cd_cmd = format_cd_command(Path::new(&norm_dest), shell_id);
        BuiltinExecResult {
            handled: true,
            cd_command: Some(cd_cmd),
            new_cwd: Some(norm_dest),
            ..Default::default()
        }
    }

    fn show_frecency_list(&self) -> BuiltinExecResult {
        let guard = self.lock_store();
        if guard.frecency.is_empty() {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(
                    "\x1b[36mz\x1b[0m — Smart Directory Jumper\n\x1b[90mNo visited directories yet. Try \x1b[36mz desktop\x1b[90m, \x1b[36mz ..\x1b[90m, or \x1b[36mz <folder>\x1b[90m.\x1b[0m",
                )),
                ..Default::default()
            };
        }
        let mut items: Vec<(&String, &f64)> = guard.frecency.iter().collect();
        items.sort_by(|a, b| b.1.partial_cmp(a.1).unwrap_or(std::cmp::Ordering::Equal));
        let mut lines = vec!["\x1b[1;36mFrequent Directories (z)\x1b[0m".to_string()];
        for (path, score) in items.into_iter().take(12) {
            lines.push(format!("  \x1b[32m{score:5.1}\x1b[0m  {path}"));
        }
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&lines.join("\n"))),
            ..Default::default()
        }
    }

    fn list_bookmarks(&self) -> BuiltinExecResult {
        let guard = self.lock_store();
        if guard.bookmarks.is_empty() {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(
                    "\x1b[90mNo bookmarks saved. Run \x1b[36mmark <name>\x1b[90m in any directory to save it.\x1b[0m",
                )),
                ..Default::default()
            };
        }
        let mut items: Vec<(&String, &String)> = guard.bookmarks.iter().collect();
        items.sort_by(|a, b| a.0.cmp(b.0));
        let mut lines = vec!["\x1b[1;36mSaved Directory Bookmarks\x1b[0m".to_string()];
        for (alias, path) in items {
            lines.push(format!("  \x1b[33m{alias:<16}\x1b[0m -> {path}"));
        }
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&lines.join("\n"))),
            ..Default::default()
        }
    }

    fn handle_bookmarks(&self, rest: &str, cwd: &Path) -> BuiltinExecResult {
        let trimmed = rest.trim();
        if trimmed.is_empty() {
            return self.list_bookmarks();
        }
        let (sub, arg) = split_head_tail(trimmed);
        let sub_lower = sub.to_lowercase();
        if matches!(sub_lower.as_str(), "list" | "ls" | "-l") && arg.is_empty() {
            return self.list_bookmarks();
        }
        if matches!(sub_lower.as_str(), "rm" | "del" | "remove" | "delete" | "-d") {
            let target_alias = arg.trim();
            if target_alias.is_empty() {
                return BuiltinExecResult {
                    handled: true,
                    terminal_output: Some(to_crlf("\x1b[33mUsage:\x1b[0m mark rm <alias>")),
                    ..Default::default()
                };
            }
            let mut guard = self.lock_store();
            let exact_key = if guard.bookmarks.contains_key(target_alias) {
                Some(target_alias.to_string())
            } else {
                guard
                    .bookmarks
                    .keys()
                    .find(|k| k.eq_ignore_ascii_case(target_alias))
                    .cloned()
            };
            let removed = exact_key.and_then(|k| guard.bookmarks.remove(&k));
            let _ = save_store(&self.store_path, &guard);
            let msg = match removed {
                Some(p) => format!("\x1b[32m✓ Removed bookmark\x1b[0m \x1b[33m{}\x1b[0m ({p})", target_alias),
                None => format!("\x1b[33mBookmark not found:\x1b[0m {}", target_alias),
            };
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(&msg)),
                ..Default::default()
            };
        }

        let name = trimmed.split_whitespace().next().unwrap_or("");
        let clean_cwd = clean_windows_path(&cwd.to_string_lossy());
        let mut guard = self.lock_store();
        if let Some(existing_key) = guard
            .bookmarks
            .keys()
            .find(|k| k.eq_ignore_ascii_case(name))
            .cloned()
        {
            guard.bookmarks.remove(&existing_key);
        }
        guard.bookmarks.insert(name.to_string(), clean_cwd.clone());
        let _ = save_store(&self.store_path, &guard);
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&format!(
                "\x1b[32m✓ Bookmarked\x1b[0m \x1b[33m{name}\x1b[0m -> {clean_cwd}"
            ))),
            ..Default::default()
        }
    }

    fn find_directories(&self, pattern: &str, cwd: &Path) -> BuiltinExecResult {
        let needle = strip_dir_filler(pattern).to_lowercase();
        if needle.is_empty() {
            return BuiltinExecResult::default();
        }
        let dirs = collect_dirs_bfs(cwd, 4, 500);
        let mut scored: Vec<(i32, String)> = dirs
            .into_iter()
            .filter_map(|p| {
                let name = p.file_name()?.to_string_lossy().to_string();
                let sc = fuzzy_score(&needle, &name);
                if sc > 0 {
                    Some((sc, clean_windows_path(&p.to_string_lossy())))
                } else {
                    None
                }
            })
            .collect();
        scored.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.len().cmp(&b.1.len())));

        if scored.is_empty() {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(&format!(
                    "\x1b[33mNo directories matching\x1b[0m \"{needle}\" under {}",
                    clean_windows_path(&cwd.to_string_lossy())
                ))),
                ..Default::default()
            };
        }

        let mut lines = vec![format!("\x1b[1;36mDirectories matching \"{needle}\":\x1b[0m")];
        for (_, p) in scored.into_iter().take(15) {
            lines.push(format!("  \x1b[32m•\x1b[0m {p}"));
        }
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&lines.join("\n"))),
            ..Default::default()
        }
    }

    fn make_and_cd(&self, raw_dir: &str, cwd: &Path, shell_id: &str) -> BuiltinExecResult {
        let unquoted = raw_dir.trim().trim_matches('"').trim_matches('\'');
        if unquoted.is_empty() {
            return BuiltinExecResult::default();
        }
        let target = {
            let p = PathBuf::from(unquoted);
            if p.is_absolute() {
                p
            } else {
                cwd.join(p)
            }
        };
        if let Err(e) = fs::create_dir_all(&target) {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(&format!(
                    "\x1b[31mFailed to create directory:\x1b[0m {e}"
                ))),
                ..Default::default()
            };
        }
        self.commit_jump(&target, cwd, shell_id)
    }

    fn render_ports(&self, telemetry: &TelemetrySnapshot, filter: &str) -> BuiltinExecResult {
        if telemetry.open_ports.is_empty() {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(
                    "\x1b[90mNo active listening sockets reported by telemetry yet.\x1b[0m",
                )),
                ..Default::default()
            };
        }
        let needle = filter.trim().to_lowercase();
        let filtered: Vec<_> = telemetry
            .open_ports
            .iter()
            .filter(|p| {
                needle.is_empty()
                    || p.port.to_string().contains(&needle)
                    || p.process_name.to_lowercase().contains(&needle)
                    || p.protocol.to_lowercase().contains(&needle)
            })
            .collect();
        if filtered.is_empty() {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf(&format!(
                    "\x1b[90mNo listening ports matching\x1b[0m \"{filter}\"."
                ))),
                ..Default::default()
            };
        }
        let mut lines = vec![
            "\x1b[1;36mListening Ports\x1b[0m".to_string(),
            format!(
                "\x1b[90m{:<6} {:<8} {:<16} {:<7} {:<22} {}\x1b[0m",
                "PROTO", "PORT", "ADDRESS", "PID", "PROCESS", "STATE"
            ),
        ];
        for p in filtered.iter().take(30) {
            lines.push(format!(
                "{:<6} \x1b[32m{:<8}\x1b[0m {:<16} {:<7} \x1b[36m{:<22}\x1b[0m {}",
                p.protocol,
                p.port,
                p.local_addr,
                p.pid,
                truncate_str(&p.process_name, 21),
                p.state
            ));
        }
        if filtered.len() > 30 {
            lines.push(format!(
                "\x1b[90m... and {} more (run \x1b[36mopen ports monitor\x1b[90m to inspect & terminate).\x1b[0m",
                filtered.len() - 30
            ));
        }
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&lines.join("\n"))),
            ..Default::default()
        }
    }

    fn render_specs(&self, t: &TelemetrySnapshot, cwd: &Path) -> BuiltinExecResult {
        let total_gb = t.ram_total_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
        let used_gb = t.ram_used_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
        let hrs = t.uptime_secs / 3600;
        let mins = (t.uptime_secs % 3600) / 60;
        let mut lines = vec![
            "\x1b[1;36mNeuroShell System Specifications\x1b[0m".to_string(),
            format!(
                "  \x1b[90mCPU:\x1b[0m     {} ({} cores @ {} MHz)",
                if t.cpu_brand.is_empty() { "Host CPU" } else { t.cpu_brand.trim() },
                t.cpu_cores_pct.len().max(1),
                t.cpu_freq_mhz
            ),
            format!(
                "  \x1b[90mMemory:\x1b[0m  {used_gb:.2} / {total_gb:.2} GB ({:.0}%)",
                t.ram_pct
            ),
            format!("  \x1b[90mUptime:\x1b[0m  {hrs}h {mins}m"),
            format!(
                "  \x1b[90mCWD:\x1b[0m     {}",
                clean_windows_path(&cwd.to_string_lossy())
            ),
        ];
        for d in &t.disks {
            let d_tot = d.total_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
            let d_free = d.available_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
            lines.push(format!(
                "  \x1b[90mDisk:\x1b[0m    {} — {d_free:.1} GB free / {d_tot:.1} GB ({:.0}% used)",
                d.mount, d.used_pct
            ));
        }
        BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&lines.join("\n"))),
            ..Default::default()
        }
    }
}

pub fn strip_dir_filler(raw: &str) -> String {
    let mut s = raw.trim().trim_matches('"').trim_matches('\'').trim().to_string();
    loop {
        if let Some(rest) = strip_prefix_ci(&s, "to ")
            .or_else(|| strip_prefix_ci(&s, "the "))
            .or_else(|| strip_prefix_ci(&s, "my "))
        {
            s = rest.trim().to_string();
        } else {
            break;
        }
    }
    loop {
        if let Some(rest) = strip_suffix_ci(&s, " directory")
            .or_else(|| strip_suffix_ci(&s, " folder"))
            .or_else(|| strip_suffix_ci(&s, " dir"))
            .filter(|r| !r.is_empty())
        {
            s = rest.trim().to_string();
        } else {
            break;
        }
    }
    s
}

pub fn format_cd_command(target: &Path, shell_id: &str) -> String {
    let raw = clean_windows_path(&target.to_string_lossy());
    let shell_lower = shell_id.to_lowercase();
    if shell_lower == "cmd" {
        let safe = raw.replace('"', "");
        return format!("cd /d \"{safe}\"");
    }
    if shell_lower == "wsl" || shell_lower.starts_with("wsl:") {
        let posix = windows_to_posix_path(&raw, true);
        let safe = posix.replace('\'', "'\\''");
        return format!("cd '{safe}'");
    }
    if shell_lower == "gitbash" || shell_lower == "bash" || shell_lower == "zsh" || shell_lower == "sh" || shell_lower == "fish" {
        let posix = windows_to_posix_path(&raw, false);
        let safe = posix.replace('\'', "'\\''");
        return format!("cd '{safe}'");
    }
    // PowerShell / pwsh
    let escaped = raw.replace('\'', "''");
    if raw.contains(['[', ']', '*', '?']) {
        format!("cd -LiteralPath '{escaped}'")
    } else {
        format!("cd '{escaped}'")
    }
}

fn windows_to_posix_path(path: &str, wsl: bool) -> String {
    let bytes = path.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        let drive = (bytes[0] as char).to_ascii_lowercase();
        let tail = path.get(2..).unwrap_or("").replace('\\', "/");
        if wsl {
            return format!("/mnt/{drive}{tail}");
        }
        return format!("/{drive}{tail}");
    }
    path.replace('\\', "/")
}

fn resolve_jump_target(query: &str, cwd: &Path, store: &DesktopNavStore) -> Option<PathBuf> {
    let literal = query.trim().trim_matches('"').trim_matches('\'').trim();
    if literal.is_empty() {
        return None;
    }

    // 1. Direct path check (~/..., ./..., relative, or absolute)
    if literal == "~" {
        let h = home_dir();
        if h.is_dir() {
            return Some(h);
        }
    } else if let Some(rest) = literal.strip_prefix("~/").or_else(|| literal.strip_prefix("~\\")) {
        let h = home_dir().join(rest);
        if h.is_dir() {
            return Some(h);
        }
    } else {
        let p = PathBuf::from(literal);
        let candidate = if p.is_absolute() { p } else { cwd.join(p) };
        if candidate.is_dir() {
            return Some(candidate);
        }
    }

    // 2. Cleaned natural keywords & special folders
    let cleaned = strip_dir_filler(literal);
    let lower = cleaned.to_lowercase();
    if lower.is_empty() {
        return None;
    }

    if lower == ".." || lower == "parent" {
        return cwd.parent().map(Path::to_path_buf);
    }
    if lower == "..." || lower == "../.." {
        return cwd.parent().and_then(Path::parent).map(Path::to_path_buf);
    }
    if lower == "...." || lower == "../../.." {
        return cwd
            .parent()
            .and_then(Path::parent)
            .and_then(Path::parent)
            .map(Path::to_path_buf);
    }
    if lower == "~" || lower == "home" {
        let h = home_dir();
        if h.is_dir() {
            return Some(h);
        }
    }

    let home = home_dir();
    let special_sub = match lower.as_str() {
        "desktop" | "desk" => Some("Desktop"),
        "downloads" | "download" | "dl" => Some("Downloads"),
        "documents" | "document" | "docs" | "doc" => Some("Documents"),
        "pictures" | "pics" => Some("Pictures"),
        "music" => Some("Music"),
        "videos" | "video" => Some("Videos"),
        _ => None,
    };
    if let Some(sub) = special_sub {
        let d = home.join(sub);
        if d.is_dir() {
            return Some(d);
        }
    }

    // 3. Exact bookmark lookup (case-insensitive fallback)
    if let Some(p) = store.bookmarks.get(&cleaned) {
        let pb = PathBuf::from(p);
        if pb.is_dir() {
            return Some(pb);
        }
    }
    for (alias, p) in &store.bookmarks {
        if alias.eq_ignore_ascii_case(&cleaned) {
            let pb = PathBuf::from(p);
            if pb.is_dir() {
                return Some(pb);
            }
        }
    }

    // 4. Score ancestors, siblings, local children, frecency history, and shallow home scan
    let mut seen: HashSet<String> = HashSet::new();
    let mut best: Option<(i32, PathBuf)> = None;
    let mut consider = |path: PathBuf, bonus: i32| {
        if !path.is_dir() {
            return;
        }
        let key = clean_windows_path(&path.to_string_lossy()).to_lowercase();
        if !seen.insert(key) {
            return;
        }
        let name = path
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_default();
        if name.is_empty() {
            return;
        }
        let sc = fuzzy_score(&lower, &name);
        if sc > 0 {
            let total = sc + bonus;
            if best.as_ref().map(|(b, _)| total > *b).unwrap_or(true) {
                best = Some((total, path));
            }
        }
    };

    // Ancestors & siblings
    for anc in cwd.ancestors().skip(1) {
        consider(anc.to_path_buf(), 80);
    }
    if let Some(parent) = cwd.parent() {
        for sib in collect_dirs_bfs(parent, 1, 80) {
            consider(sib, 60);
        }
    }
    // Current working directory tree (depth <= 3)
    for child in collect_dirs_bfs(cwd, 3, 280) {
        consider(child, 90);
    }
    // Frecency history
    for (hist_path, freq) in &store.frecency {
        let bonus = ((*freq).min(20.0) * 10.0) as i32;
        consider(PathBuf::from(hist_path), bonus);
    }
    // Shallow home directory scan (depth <= 2)
    for hdir in collect_dirs_bfs(&home, 2, 240) {
        consider(hdir, 30);
    }

    best.map(|(_, p)| p)
}

fn fuzzy_score(query: &str, candidate: &str) -> i32 {
    let q = query.trim().to_lowercase();
    let c = candidate.trim().to_lowercase();
    if q.is_empty() || c.is_empty() {
        return 0;
    }
    if c == q {
        return 1000;
    }
    if c.starts_with(&q) {
        let diff = (c.len().saturating_sub(q.len())).min(200) as i32;
        return 750 - diff;
    }
    // Word-boundary prefix (e.g. "llm-train" matching "train")
    for part in c.split(|ch: char| ch == '-' || ch == '_' || ch == ' ' || ch == '.') {
        if !part.is_empty() && part.starts_with(&q) {
            return 550;
        }
    }
    if let Some(idx) = c.find(&q) {
        return 380 - (idx.min(120) as i32);
    }
    // Sequential character subsequence match for short abbreviations like "dsk" -> "Desktop"
    if q.len() >= 3 {
        let mut qi = q.chars().peekable();
        for ch in c.chars() {
            if qi.peek() == Some(&ch) {
                qi.next();
            }
        }
        if qi.peek().is_none() {
            return 160;
        }
    }
    0
}

fn collect_dirs_bfs(root: &Path, max_depth: usize, max_entries: usize) -> Vec<PathBuf> {
    const SKIP: &[&str] = &[
        ".git",
        "node_modules",
        "target",
        "dist",
        "build",
        "__pycache__",
        ".venv",
        "venv",
        ".cargo",
        "appdata",
    ];
    let mut out = Vec::new();
    let mut queue: VecDeque<(PathBuf, usize)> = VecDeque::new();
    queue.push_back((root.to_path_buf(), 0));

    while let Some((dir, depth)) = queue.pop_front() {
        if depth >= max_depth || out.len() >= max_entries {
            continue;
        }
        let Ok(rd) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in rd.flatten() {
            if out.len() >= max_entries {
                break;
            }
            let Ok(ft) = entry.file_type() else {
                continue;
            };
            if !ft.is_dir() {
                continue;
            }
            let name = entry.file_name().to_string_lossy().to_lowercase();
            if name.starts_with('.') || SKIP.contains(&name.as_str()) {
                continue;
            }
            let path = entry.path();
            out.push(path.clone());
            if depth + 1 < max_depth {
                queue.push_back((path, depth + 1));
            }
        }
    }
    out
}

fn handle_theme_command(rest: &str) -> BuiltinExecResult {
    let arg = rest.trim().to_lowercase();
    if arg.is_empty() || arg == "list" {
        return BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(
                "\x1b[1;36mAvailable Terminal Themes\x1b[0m\n  \x1b[32mobsidian\x1b[0m   Obsidian Black (default)\n  \x1b[32mpitch\x1b[0m      Pitch Black (#000000)\n  \x1b[32mslate\x1b[0m      GitHub Dark Slate\n  \x1b[32mphosphor\x1b[0m   Green Phosphor\n\x1b[90mUsage: \x1b[36m/theme <name>\x1b[0m",
            )),
            ..Default::default()
        };
    }
    let resolved = match arg.as_str() {
        "obsidian" | "default" | "dark" => Some("obsidian"),
        "pitch" | "black" | "amoled" => Some("pitch"),
        "slate" | "blue" | "github" => Some("slate"),
        "phosphor" | "green" | "matrix" | "emerald" => Some("phosphor"),
        _ => None,
    };
    match resolved {
        Some(theme) => BuiltinExecResult {
            handled: true,
            set_theme: Some(theme.to_string()),
            terminal_output: Some(to_crlf(&format!(
                "\x1b[32m✓ Theme switched to\x1b[0m \x1b[1m{theme}\x1b[0m"
            ))),
            ..Default::default()
        },
        None => BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&format!(
                "\x1b[33mUnknown theme:\x1b[0m {arg}\n\x1b[90mAvailable: obsidian, pitch, slate, phosphor\x1b[0m"
            ))),
            ..Default::default()
        },
    }
}

fn is_web_destination(target: &str) -> bool {
    let low = target.to_lowercase();
    low.contains("github")
        || low.contains("google")
        || low.contains("youtube")
        || low.contains("stackoverflow")
        || low.contains("http://")
        || low.contains("https://")
        || low.ends_with(".com")
        || low.ends_with(".org")
        || low.ends_with(".dev")
        || low.ends_with(".io")
}

fn handle_readme_builtin(rest: &str, shell_id: &str) -> BuiltinExecResult {
    let mut web = false;
    let mut repo_arg: Option<String> = None;
    for tok in rest.split_whitespace() {
        if tok == "-w" || tok == "--web" {
            web = true;
            continue;
        }
        if tok.starts_with('-')
            || tok.chars().any(|c| matches!(c, ';' | '&' | '|' | '$' | '`' | '<' | '>' | '"' | '\''))
        {
            return BuiltinExecResult {
                handled: true,
                terminal_output: Some(to_crlf("\x1b[33mInvalid repository name.\x1b[0m")),
                ..Default::default()
            };
        }
        if repo_arg.is_none() {
            repo_arg = Some(tok.to_string());
        }
    }
    match repo_arg {
        None => {
            let web_flag = if web { " --web" } else { "" };
            BuiltinExecResult {
                handled: true,
                pty_command: Some(format!("gh repo view{web_flag}")),
                ..Default::default()
            }
        }
        Some(r) if r.contains('/') => {
            let web_flag = if web { " --web" } else { "" };
            BuiltinExecResult {
                handled: true,
                pty_command: Some(format!("gh repo view {r}{web_flag}")),
                ..Default::default()
            }
        }
        Some(r) => {
            // Bare repo name without owner/ -> dynamically search user account + joined GitHub organizations
            let py_rest = if web {
                format!("readme {r} -w")
            } else {
                format!("readme {r}")
            };
            handle_native_python_feature("github", &py_rest, shell_id)
        }
    }
}

fn split_simple_args(input: &str) -> Vec<String> {
    let mut args = Vec::new();
    let mut cur = String::new();
    let mut quote: Option<char> = None;
    let mut chars = input.chars().peekable();
    while let Some(ch) = chars.next() {
        match quote {
            Some(q) if ch == '\\' && q == '"' && chars.peek() == Some(&'"') => {
                if let Some(next_q) = chars.next() {
                    cur.push(next_q);
                }
            }
            Some(q) if ch == q => quote = None,
            Some(_) => cur.push(ch),
            None if ch == '"' => quote = Some(ch),
            None if ch == '\'' && cur.is_empty() => quote = Some(ch),
            None if ch.is_whitespace() => {
                if !cur.is_empty() {
                    args.push(std::mem::take(&mut cur));
                }
            }
            None => cur.push(ch),
        }
    }
    if !cur.is_empty() {
        args.push(cur);
    }
    args
}

fn quote_shell_arg(arg: &str, shell_id: &str) -> String {
    let lower = shell_id.to_lowercase();
    if lower == "cmd" {
        let safe = arg.replace('"', "\"\"");
        if safe
            .chars()
            .any(|c| matches!(c, ' ' | '\t' | '&' | '^' | '%' | '=' | '?' | '*' | '(' | ')' | '<' | '>' | '|' | ',' | ';'))
        {
            let trailing_bs = safe.chars().rev().take_while(|&c| c == '\\').count();
            let padded = if trailing_bs > 0 {
                format!("{safe}{}", "\\".repeat(trailing_bs))
            } else {
                safe
            };
            return format!("\"{padded}\"");
        }
        return safe;
    }
    if lower == "powershell" || lower == "pwsh" {
        if arg
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '/' | ':' | '\\' | '-'))
        {
            return arg.to_string();
        }
        return format!("'{}'", arg.replace('\'', "''"));
    }
    if arg
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '/' | ':' | '-'))
    {
        return arg.to_string();
    }
    format!("'{}'", arg.replace('\'', "'\\''"))
}

fn escape_python_sq(s: &str) -> String {
    s.replace('\\', "\\\\").replace('\'', "\\'")
}

fn handle_native_python_feature(feature: &str, rest: &str, shell_id: &str) -> BuiltinExecResult {
    let trimmed = rest.trim();
    if trimmed.is_empty() && !matches!(feature, "uninstall" | "github") {
        return BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(&format!(
                "\x1b[33mUsage:\x1b[0m {feature} <target>  (run \x1b[36m/help\x1b[0m for examples)"
            ))),
            ..Default::default()
        };
    }
    #[cfg(not(test))]
    ipc_bridge::ensure_daemon_started_async();
    let Some((root, py)) = ipc_bridge::find_neuroshell_root_and_python() else {
        return BuiltinExecResult {
            handled: true,
            terminal_output: Some(to_crlf(
                "\x1b[31mNeuroShell Python core directory not found (set NEUROSHELL_HOME).\x1b[0m",
            )),
            ..Default::default()
        };
    };

    let mut args = if trimmed.is_empty() {
        Vec::new()
    } else {
        split_simple_args(trimmed)
    };
    // Join multi-word application alias queries (e.g. `download google chrome`, `download docker desktop`)
    if feature == "download"
        && args.len() >= 2
        && args
            .iter()
            .all(|a| !a.starts_with('-') && !a.contains("://") && !a.contains('\\') && !a.contains('/') && !a.contains('.'))
    {
        args = vec![args.join(" ")];
    }
    let quoted_args: Vec<String> = args.iter().map(|a| quote_shell_arg(a, shell_id)).collect();
    let args_tail = if quoted_args.is_empty() {
        String::new()
    } else {
        format!(" {}", quoted_args.join(" "))
    };
    let root_clean = clean_windows_path(&root.to_string_lossy());
    let shell_lower = shell_id.to_lowercase();

    let pty_cmd = if shell_lower == "powershell" || shell_lower == "pwsh" {
        let py_q = quote_shell_arg(&py, shell_id);
        let root_py = escape_python_sq(&root_clean.replace('\\', "/"));
        format!(
            "& {py_q} -X utf8 -c \"import sys; sys.path.insert(0, '{root_py}'); from core.native_commands import main; raise SystemExit(main())\" {feature}{args_tail}"
        )
    } else if shell_lower == "cmd" {
        let py_q = format!("\"{}\"", py.replace('"', ""));
        let root_py = escape_python_sq(&root_clean.replace('\\', "/")).replace('"', "");
        format!(
            "{py_q} -X utf8 -c \"import sys; sys.path.insert(0, '{root_py}'); from core.native_commands import main; raise SystemExit(main())\" {feature}{args_tail}"
        )
    } else if shell_lower == "wsl" || shell_lower.starts_with("wsl:") {
        let wsl_root = escape_python_sq(&windows_to_posix_path(&root_clean, true));
        format!(
            "python3 -X utf8 -c \"import sys; sys.path.insert(0, '{wsl_root}'); from core.native_commands import main; raise SystemExit(main())\" {feature}{args_tail}"
        )
    } else {
        // Git Bash / native MSYS shell running Windows python.exe:
        // shell command uses MSYS path for executable, but Windows Python needs a Windows sys.path!
        let exe_for_shell = if cfg!(windows) {
            windows_to_posix_path(&py, false)
        } else {
            py.clone()
        };
        let sys_root = escape_python_sq(&root_clean.replace('\\', "/"));
        let py_q = quote_shell_arg(&exe_for_shell, shell_id);
        format!(
            "{py_q} -X utf8 -c \"import sys; sys.path.insert(0, '{sys_root}'); from core.native_commands import main; raise SystemExit(main())\" {feature}{args_tail}"
        )
    };

    BuiltinExecResult {
        handled: true,
        pty_command: Some(pty_cmd),
        ..Default::default()
    }
}

fn format_clear_command(shell_id: &str) -> String {
    match shell_id.to_lowercase().as_str() {
        "powershell" | "pwsh" => "Clear-Host".to_string(),
        "cmd" => "cls".to_string(),
        _ => "clear".to_string(),
    }
}

fn format_flush_command(raw_cmd: &str, shell_id: &str, out_path: &Path) -> String {
    let lower = shell_id.to_lowercase();
    if lower == "cmd" {
        return "ns_out".to_string();
    }
    if lower == "wsl" || lower.starts_with("wsl:") {
        let raw = clean_windows_path(&out_path.to_string_lossy());
        let posix = windows_to_posix_path(&raw, true).replace('\'', "'\\''");
        return format!("cat '{posix}' && rm -f '{posix}'");
    }
    if lower == "zsh" {
        let raw = clean_windows_path(&out_path.to_string_lossy());
        let safe = raw.replace('\'', "'\\''");
        return format!("cat '{safe}' && rm -f '{safe}'");
    }
    if lower == "fish" {
        let raw = clean_windows_path(&out_path.to_string_lossy());
        let safe = raw.replace('\'', "'\\''");
        return format!("cat '{safe}'; and rm -f '{safe}'");
    }
    let single_line: String = raw_cmd
        .chars()
        .map(|c| if c == '\r' || c == '\n' { ' ' } else { c })
        .collect();
    format!("# {}", single_line.trim())
}

fn render_help_card() -> String {
    to_crlf(concat!(
        "\x1b[1;36mNeuroShell Terminal v",
        env!("CARGO_PKG_VERSION"),
        " — Built-in Command Reference\x1b[0m\n\
\x1b[1mNavigation & Bookmarks\x1b[0m\n\
  \x1b[36mz <query>\x1b[0m        Smart jump (e.g. \x1b[90mz desk\x1b[0m)\n\
  \x1b[36mgoto / go to\x1b[0m     Jump to folder (e.g. \x1b[90mgo to desktop directory\x1b[0m)\n\
  \x1b[36m.. / ... / ....\x1b[0m  Jump 1, 2, or 3 parent directories up\n\
  \x1b[36mback / go back\x1b[0m   Switch back to the previous directory\n\
  \x1b[36mmark / bm / f / mk\x1b[0m Save bookmark, list, search dirs, or mkdir+cd\n\
\x1b[1mCode, Downloads & GitHub\x1b[0m\n\
  \x1b[36mrun <file>\x1b[0m       Compile & run 17+ languages (py, cpp, java, rs, go, ts)\n\
  \x1b[36mdownload <url|app>\x1b[0m Resumable SHA-256 download or winget/brew install (\x1b[36mdl\x1b[0m)\n\
  \x1b[36mreadme [repo]\x1b[0m    View GitHub README (searches your user + orgs)\n\
  \x1b[36mgithub repos/orgs\x1b[0m List all personal + org repos, or \x1b[90mgithub repos <org>\x1b[0m\n\
  \x1b[36mread / inspect\x1b[0m   Styled Markdown viewer or scrollable pager\n\
  \x1b[36mdelete / uninstall\x1b[0m Safe recycle-bin delete or package uninstaller\n\
\x1b[1mSystem & Slash Commands\x1b[0m\n\
  \x1b[36m/help /status /clear\x1b[0m  Reference card, live system card, clear buffer\n\
  \x1b[36m/theme [name]\x1b[0m         Themes: \x1b[90mobsidian | pitch | slate | phosphor\x1b[0m\n\
  \x1b[36mports / specs\x1b[0m         Listening ports table or hardware specs\n\
\x1b[1mKeys & Live AI\x1b[0m\n\
  \x1b[36mCtrl+Space\x1b[0m AI Bar • \x1b[36mF1 / Ctrl+Shift+P\x1b[0m Palette • \x1b[36mCtrl+Shift+M\x1b[0m Live Monitor\n\
  \x1b[36mCtrl+Shift+D/E\x1b[0m Split • \x1b[36mCtrl+Shift+F\x1b[0m Search • \x1b[36mAlt+Y\x1b[0m Error Fix",
    ))
}

fn render_status_card(cwd: &Path, shell_id: &str, t: &TelemetrySnapshot) -> String {
    let ipc = ipc_bridge::get_status();
    let ipc_label = if ipc.connected {
        format!("\x1b[32mOnline\x1b[0m ({} / {})", ipc.provider, ipc.model)
    } else {
        "\x1b[33mOffline\x1b[0m (local built-ins active)".to_string()
    };
    let used_gb = t.ram_used_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
    let tot_gb = t.ram_total_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
    to_crlf(&format!(
        "\x1b[1;36mNeuroShell Live Status\x1b[0m\n\
  \x1b[90mShell:\x1b[0m      {shell_id}\n\
  \x1b[90mCWD:\x1b[0m        {}\n\
  \x1b[90mCPU:\x1b[0m        {:.0}%   \x1b[90mRAM:\x1b[0m {used_gb:.1}/{tot_gb:.1} GB ({:.0}%)\n\
  \x1b[90mPorts:\x1b[0m      {} listening\n\
  \x1b[90mAI Engine:\x1b[0m  {ipc_label}",
        clean_windows_path(&cwd.to_string_lossy()),
        t.cpu_total_pct,
        t.ram_pct,
        t.open_ports.len()
    ))
}

fn default_store_path() -> PathBuf {
    home_dir().join(".neuroshell").join("desktop_nav.json")
}

fn home_dir() -> PathBuf {
    if let Ok(p) = std::env::var("USERPROFILE") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    if let Ok(p) = std::env::var("HOME") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn load_store(path: &Path) -> DesktopNavStore {
    fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default()
}

fn save_store(path: &Path, store: &DesktopNavStore) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let json = serde_json::to_string_pretty(store).map_err(|e| e.to_string())?;
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, json).map_err(|e| e.to_string())?;
    fs::rename(&tmp, path).or_else(|_| {
        let _ = fs::remove_file(path);
        fs::rename(&tmp, path)
    }).map_err(|e| e.to_string())
}

fn clean_windows_path(s: &str) -> String {
    let trimmed = if let Some(unc) = s.strip_prefix(r"\\?\UNC\") {
        return format!(r"\\{unc}");
    } else {
        s.strip_prefix(r"\\?\").unwrap_or(s)
    };
    if cfg!(windows) {
        let after = trimmed
            .strip_prefix("/cygdrive/")
            .or_else(|| trimmed.strip_prefix("/mnt/"))
            .or_else(|| trimmed.strip_prefix('/'))
            .unwrap_or("");
        let ab = after.as_bytes();
        if trimmed.starts_with('/')
            && !after.is_empty()
            && ab[0].is_ascii_alphabetic()
            && (ab.len() == 1 || ab[1] == b'/')
        {
            let drive = (ab[0] as char).to_ascii_uppercase();
            let rest_path = after
                .get(2..)
                .map(|r| r.replace('/', "\\"))
                .unwrap_or_default();
            return if rest_path.is_empty() {
                format!("{drive}:\\")
            } else {
                format!("{drive}:\\{rest_path}")
            };
        }
    }
    trimmed.to_string()
}

fn normalize_path(path: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for comp in path.components() {
        match comp {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

fn paths_eq(a: &str, b: &str) -> bool {
    if cfg!(windows) {
        a.eq_ignore_ascii_case(b)
    } else {
        a == b
    }
}

fn split_head_tail(s: &str) -> (&str, &str) {
    let trimmed = s.trim();
    match trimmed.find(char::is_whitespace) {
        Some(idx) => match (trimmed.get(..idx), trimmed.get(idx..)) {
            (Some(head), Some(tail)) => (head, tail.trim_start()),
            _ => (trimmed, ""),
        },
        None => (trimmed, ""),
    }
}

fn strip_prefix_ci<'a>(s: &'a str, prefix: &str) -> Option<&'a str> {
    if prefix.is_ascii() {
        let candidate = s.get(..prefix.len())?;
        if candidate.eq_ignore_ascii_case(prefix) {
            return s.get(prefix.len()..);
        }
        return None;
    }
    let mut s_chars = s.char_indices().peekable();
    for p_ch in prefix.chars() {
        let (_, s_ch) = s_chars.next()?;
        if !s_ch.to_lowercase().eq(p_ch.to_lowercase()) {
            return None;
        }
    }
    let next_idx = s_chars.peek().map(|&(idx, _)| idx).unwrap_or(s.len());
    s.get(next_idx..)
}

fn strip_suffix_ci<'a>(s: &'a str, suffix: &str) -> Option<&'a str> {
    if suffix.is_ascii() {
        let split_at = s.len().checked_sub(suffix.len())?;
        let candidate = s.get(split_at..)?;
        if candidate.eq_ignore_ascii_case(suffix) {
            return s.get(..split_at);
        }
        return None;
    }
    let mut s_chars = s.char_indices().rev().peekable();
    let mut split_at = s.len();
    for p_ch in suffix.chars().rev() {
        let (idx, s_ch) = s_chars.next()?;
        if !s_ch.to_lowercase().eq(p_ch.to_lowercase()) {
            return None;
        }
        split_at = idx;
    }
    s.get(..split_at)
}

fn truncate_str(s: &str, max_chars: usize) -> String {
    if s.chars().count() <= max_chars {
        s.to_string()
    } else {
        let mut out: String = s.chars().take(max_chars.saturating_sub(1)).collect();
        out.push('~');
        out
    }
}

fn to_crlf(s: &str) -> String {
    s.replace("\r\n", "\n").replace('\n', "\r\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_engine(tag: &str) -> (BuiltinEngine, PathBuf) {
        let base = std::env::temp_dir().join(format!("ns_builtin_test_{tag}_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        fs::create_dir_all(&base).unwrap();
        let store = base.join("nav.json");
        (BuiltinEngine::with_store_path(store), base)
    }

    #[test]
    fn strip_filler_handles_natural_directory_phrases() {
        assert_eq!(strip_dir_filler("desktop directory"), "desktop");
        assert_eq!(strip_dir_filler("the desktop folder"), "desktop");
        assert_eq!(strip_dir_filler("to my downloads dir"), "downloads");
        assert_eq!(strip_dir_filler("  'src' "), "src");
    }

    #[test]
    fn z_and_go_to_resolve_special_and_fuzzy_dirs() {
        let (eng, base) = temp_engine("jump");
        let work = base.join("workspace");
        let target = work.join("alpha_project");
        fs::create_dir_all(&target).unwrap();

        let t = TelemetrySnapshot::default();
        let r1 = eng.execute("z alpha", &work.to_string_lossy(), "powershell", None, &t);
        assert!(r1.handled);
        assert!(r1.cd_command.as_deref().unwrap_or("").contains("alpha_project"));

        let r2 = eng.execute("go to alpha_project directory", &work.to_string_lossy(), "powershell", None, &t);
        assert!(r2.handled);
        assert!(r2.cd_command.as_deref().unwrap_or("").contains("alpha_project"));

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn bookmarks_persist_and_jump_and_delete() {
        let (eng, base) = temp_engine("bookmarks");
        let proj = base.join("my_proj");
        fs::create_dir_all(&proj).unwrap();
        let t = TelemetrySnapshot::default();

        let mk_res = eng.execute("mark mp", &proj.to_string_lossy(), "powershell", None, &t);
        assert!(mk_res.handled);
        assert!(mk_res.terminal_output.as_deref().unwrap_or("").contains("mp"));

        let jump_res = eng.execute("z mp", &base.to_string_lossy(), "powershell", None, &t);
        assert!(jump_res.handled);
        assert!(jump_res.cd_command.as_deref().unwrap_or("").contains("my_proj"));

        let rm_res = eng.execute("bm rm mp", &base.to_string_lossy(), "powershell", None, &t);
        assert!(rm_res.handled);
        assert!(rm_res.terminal_output.as_deref().unwrap_or("").contains("Removed bookmark"));

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn posix_paths_not_intercepted_as_slash_commands() {
        let (eng, base) = temp_engine("posix");
        let t = TelemetrySnapshot::default();
        let r = eng.execute("/usr/bin/python --version", &base.to_string_lossy(), "gitbash", None, &t);
        assert!(!r.handled);
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn format_cd_handles_powershell_brackets_cmd_and_wsl() {
        let p = Path::new(r"C:\Users\lenovo\My [Test] Dir");
        assert_eq!(
            format_cd_command(p, "powershell"),
            "cd -LiteralPath 'C:\\Users\\lenovo\\My [Test] Dir'"
        );
        assert_eq!(
            format_cd_command(Path::new(r"C:\Users\lenovo\Desktop"), "cmd"),
            "cd /d \"C:\\Users\\lenovo\\Desktop\""
        );
        assert_eq!(
            format_cd_command(Path::new(r"C:\Users\lenovo\Desktop"), "wsl"),
            "cd '/mnt/c/Users/lenovo/Desktop'"
        );
    }

    #[test]
    fn slash_help_and_theme_work_offline() {
        let (eng, base) = temp_engine("slash");
        let t = TelemetrySnapshot::default();
        let help = eng.execute("/help", &base.to_string_lossy(), "powershell", None, &t);
        assert!(help.handled);
        assert!(help.terminal_output.as_deref().unwrap_or("").contains("Smart jump"));

        let theme = eng.execute("/theme pitch", &base.to_string_lossy(), "powershell", None, &t);
        assert!(theme.handled);
        assert_eq!(theme.set_theme.as_deref(), Some("pitch"));
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn pty_command_and_out_file_sync_across_shells() {
        let (eng, base) = temp_engine("ptyflush");
        let t = TelemetrySnapshot::default();
        let sid = format!("test_sess_{}", std::process::id());
        let out_file = crate::pty_manager::session_out_file(&sid);

        let ps_res = eng.execute("/help", &base.to_string_lossy(), "powershell", Some(&sid), &t);
        assert_eq!(ps_res.pty_command.as_deref(), Some("# /help"));
        assert!(out_file.is_file());
        let written = fs::read_to_string(&out_file).unwrap();
        assert!(written.contains("Built-in Command Reference"));

        let cmd_res = eng.execute("/help", &base.to_string_lossy(), "cmd", Some(&sid), &t);
        assert_eq!(cmd_res.pty_command.as_deref(), Some("ns_out"));

        let wsl_res = eng.execute("/help", &base.to_string_lossy(), "wsl", Some(&sid), &t);
        assert!(wsl_res.pty_command.as_deref().unwrap_or("").starts_with("cat '"));

        let clr_ps = eng.execute("/clear", &base.to_string_lossy(), "powershell", Some(&sid), &t);
        assert_eq!(clr_ps.pty_command.as_deref(), Some("Clear-Host"));
        let clr_cmd = eng.execute("/clear", &base.to_string_lossy(), "cmd", Some(&sid), &t);
        assert_eq!(clr_cmd.pty_command.as_deref(), Some("cls"));
        let clr_wsl = eng.execute("/clear", &base.to_string_lossy(), "wsl", Some(&sid), &t);
        assert_eq!(clr_wsl.pty_command.as_deref(), Some("clear"));

        let _ = fs::remove_file(&out_file);
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn web_destinations_bypass_directory_jumper_and_native_tools_route_to_pty() {
        let (eng, base) = temp_engine("native_tools");
        let t = TelemetrySnapshot::default();

        // 'go to torvalds github' must NOT fail as directory not found in builtins
        let gh_res = eng.execute("go to torvalds github", &base.to_string_lossy(), "powershell", None, &t);
        assert!(!gh_res.handled);

        // 'readme owner/repo -w' works cleanly offline
        let rm = eng.execute("readme torvalds/linux -w", &base.to_string_lossy(), "powershell", None, &t);
        assert!(rm.handled);
        assert_eq!(rm.pty_command.as_deref(), Some("gh repo view torvalds/linux --web"));

        // Bare 'readme <repo>' routes dynamically across user + organizations via core.native_commands github
        let prev_home = std::env::var("NEUROSHELL_HOME").ok();
        let repo_root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        std::env::set_var("NEUROSHELL_HOME", repo_root);

        let rm_bare = eng.execute("readme neuroshell", &base.to_string_lossy(), "powershell", None, &t);
        assert!(rm_bare.handled);
        assert!(rm_bare.pty_command.as_deref().unwrap_or("").contains("github readme neuroshell"));

        let gh_repos = eng.execute("github repos", &base.to_string_lossy(), "powershell", None, &t);
        assert!(gh_repos.handled);
        assert!(gh_repos.pty_command.as_deref().unwrap_or("").contains("github repos"));

        let run_res = eng.execute("run app.cpp", &base.to_string_lossy(), "powershell", None, &t);
        assert!(run_res.handled);
        assert!(run_res.pty_command.as_deref().unwrap_or("").contains("core.native_commands"));
        assert!(run_res.pty_command.as_deref().unwrap_or("").contains("run app.cpp"));

        let dl_res = eng.execute("download https://example.com/a.zip", &base.to_string_lossy(), "cmd", None, &t);
        assert!(dl_res.handled);
        assert!(dl_res.pty_command.as_deref().unwrap_or("").contains("download https://example.com/a.zip"));

        match prev_home {
            Some(v) => std::env::set_var("NEUROSHELL_HOME", v),
            None => std::env::remove_var("NEUROSHELL_HOME"),
        }
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn msys_path_bookmarks_and_download_multiword_normalization() {
        let (eng, base) = temp_engine("msys_bm");
        let t = TelemetrySnapshot::default();

        // MSYS /c/... style CWD should normalize cleanly into Windows path when on Windows
        let norm_cwd = clean_windows_path("/c/Users/Public");
        if cfg!(windows) {
            assert_eq!(norm_cwd, r"C:\Users\Public");
        }

        // Bookmarks: case-insensitive removal and `mark list` alias
        let add = eng.execute("mark DevDir", &base.to_string_lossy(), "powershell", None, &t);
        assert!(add.handled);
        let list = eng.execute("mark list", &base.to_string_lossy(), "powershell", None, &t);
        assert!(list.handled);
        assert!(list.terminal_output.as_deref().unwrap_or("").contains("DevDir"));

        let del = eng.execute("bm rm devdir", &base.to_string_lossy(), "powershell", None, &t);
        assert!(del.handled);
        assert!(del.terminal_output.as_deref().unwrap_or("").contains("Removed bookmark"));

        // Multi-word download app alias stays joined as one quoted argument
        let prev_home = std::env::var("NEUROSHELL_HOME").ok();
        let repo_root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        std::env::set_var("NEUROSHELL_HOME", repo_root);
        let dl_chrome = eng.execute("download google chrome", &base.to_string_lossy(), "powershell", None, &t);
        assert!(dl_chrome.handled);
        let cmd_out = dl_chrome.pty_command.as_deref().unwrap_or("");
        assert!(cmd_out.contains("'google chrome'") || cmd_out.contains("\"google chrome\""));
        match prev_home {
            Some(v) => std::env::set_var("NEUROSHELL_HOME", v),
            None => std::env::remove_var("NEUROSHELL_HOME"),
        }

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn multibyte_utf8_prefix_and_builtins_never_panic() {
        // Multi-byte UTF-8 where ASCII prefix lengths (1, 2, 3, 4, 5...) land inside a char
        let samples = [
            "🚀 launch",
            "🔥",
            "日本語フォルダ",
            "中文目录 folder",
            "ééé café",
            "İ folder",
            "go to 🚀日本語",
            "take me to 日本語 directory",
            "/日本語/path",
            "~/🚀/docs",
            "a🚀b",
        ];

        for s in samples {
            assert_eq!(strip_prefix_ci(s, "go to "), if s.starts_with("go to ") { Some("🚀日本語") } else { None });
            let _ = strip_prefix_ci(s, "take me to ");
            let _ = strip_prefix_ci(s, "a");
            let _ = strip_prefix_ci(s, "ab");
            let _ = strip_prefix_ci(s, "abc");
            let _ = strip_prefix_ci(s, "ÉÉ");
            let _ = strip_suffix_ci(s, " folder");
            let _ = strip_suffix_ci(s, " directory");
            let _ = strip_dir_filler(s);
            let _ = split_head_tail(s);
            let _ = clean_windows_path(s);
            let _ = windows_to_posix_path(s, true);
        }

        // Verify exact case-insensitive matches for both ASCII and accented Unicode prefixes
        assert_eq!(strip_prefix_ci("GO TO café", "go to "), Some("café"));
        assert_eq!(strip_prefix_ci("ÉÉÉ café", "éé"), Some("É café"));
        assert_eq!(strip_dir_filler("To the 日本語 folder"), "日本語");
        assert_eq!(strip_dir_filler("My 🚀 dir"), "🚀");

        // End-to-end execution through BuiltinEngine with multi-byte inputs
        let (eng, base) = temp_engine("utf8_safe");
        let t = TelemetrySnapshot::default();
        for input in samples {
            let _ = eng.execute(input, &base.to_string_lossy(), "powershell", None, &t);
        }
        let _ = fs::remove_dir_all(&base);
    }
}
