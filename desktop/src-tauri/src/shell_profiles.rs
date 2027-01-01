use serde::Serialize;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

static PROFILES_CACHE: OnceLock<Vec<ShellProfile>> = OnceLock::new();

pub fn shell_init_dir() -> PathBuf {
    let base = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    let dir = base.join(".neuroshell").join("shell_init");
    if fs::create_dir_all(&dir).is_ok() {
        return dir;
    }
    let fallback = std::env::temp_dir().join("neuroshell_term_init");
    let _ = fs::create_dir_all(&fallback);
    fallback
}

fn write_file_atomic(path: &Path, content: &str) -> std::io::Result<()> {
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, content)?;
    if fs::rename(&tmp, path).is_err() {
        let _ = fs::remove_file(path);
        fs::rename(&tmp, path)?;
    }
    Ok(())
}

#[derive(Debug, Clone, Serialize)]
pub struct ShellProfile {
    pub id: String,
    pub name: String,
    pub dialect: String,
    pub program: String,
    pub short_badge: String,
}

fn find_on_path(binary: &str) -> Option<PathBuf> {
    if let Ok(path_var) = std::env::var("PATH") {
        let sep = if cfg!(windows) { ';' } else { ':' };
        for dir in path_var.split(sep) {
            if dir.trim().is_empty() {
                continue;
            }
            let candidate = Path::new(dir).join(binary);
            if candidate.is_file() {
                return Some(candidate);
            }
        }
    }
    None
}

#[cfg(windows)]
fn system32_exe(rel: &str, fallback: &str) -> String {
    let sys_root = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let candidate = Path::new(&sys_root).join("System32").join(rel);
    if candidate.is_file() {
        candidate.to_string_lossy().into_owned()
    } else {
        fallback.into()
    }
}

pub fn available_profiles() -> Vec<ShellProfile> {
    PROFILES_CACHE.get_or_init(detect_all_profiles).clone()
}

fn detect_all_profiles() -> Vec<ShellProfile> {
    let mut profiles = Vec::new();

    #[cfg(windows)]
    {
        if let Some(pwsh) = find_on_path("pwsh.exe") {
            profiles.push(ShellProfile {
                id: "pwsh".into(),
                name: "PowerShell 7".into(),
                dialect: "pwsh".into(),
                program: pwsh.to_string_lossy().into_owned(),
                short_badge: "PS7".into(),
            });
        }

        let ps_exe = system32_exe(r"WindowsPowerShell\v1.0\powershell.exe", "powershell.exe");
        profiles.push(ShellProfile {
            id: "powershell".into(),
            name: "Windows PowerShell".into(),
            dialect: "powershell".into(),
            program: ps_exe,
            short_badge: "PS".into(),
        });

        let cmd_exe = system32_exe("cmd.exe", "cmd.exe");
        profiles.push(ShellProfile {
            id: "cmd".into(),
            name: "Command Prompt".into(),
            dialect: "cmd".into(),
            program: cmd_exe,
            short_badge: "CMD".into(),
        });

        let wsl_exe = system32_exe("wsl.exe", "wsl.exe");
        if Path::new(&wsl_exe).is_file() || find_on_path("wsl.exe").is_some() {
            profiles.push(ShellProfile {
                id: "wsl".into(),
                name: "Linux (WSL)".into(),
                dialect: "bash".into(),
                program: wsl_exe.clone(),
                short_badge: "WSL".into(),
            });
            for distro in detect_wsl_distros() {
                profiles.push(ShellProfile {
                    id: format!("wsl:{distro}"),
                    name: format!("WSL ({distro})"),
                    dialect: "bash".into(),
                    program: wsl_exe.clone(),
                    short_badge: "WSL".into(),
                });
            }
        }

        let git_bash_candidates = [
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
        ];
        for cand in git_bash_candidates {
            if Path::new(cand).is_file() {
                profiles.push(ShellProfile {
                    id: "gitbash".into(),
                    name: "Git Bash".into(),
                    dialect: "bash".into(),
                    program: cand.into(),
                    short_badge: "SH".into(),
                });
                break;
            }
        }
    }

    #[cfg(not(windows))]
    {
        let mut candidates: Vec<(&str, &str, &str, &str)> = vec![
            ("zsh", "Zsh", "zsh", "ZSH"),
            ("bash", "Bash", "bash", "SH"),
            ("fish", "Fish", "fish", "FSH"),
        ];
        if let Ok(user_shell) = std::env::var("SHELL") {
            let base = Path::new(&user_shell)
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if let Some(pos) = candidates.iter().position(|(_, _, bin, _)| *bin == base) {
                let preferred = candidates.remove(pos);
                candidates.insert(0, preferred);
            }
        }
        for (id, name, bin, badge) in candidates {
            if let Some(p) = find_on_path(bin) {
                profiles.push(ShellProfile {
                    id: id.into(),
                    name: name.into(),
                    dialect: id.into(),
                    program: p.to_string_lossy().into_owned(),
                    short_badge: badge.into(),
                });
            }
        }
        if profiles.is_empty() {
            profiles.push(ShellProfile {
                id: "sh".into(),
                name: "POSIX Shell".into(),
                dialect: "sh".into(),
                program: "/bin/sh".into(),
                short_badge: "SH".into(),
            });
        }
    }

    profiles
}

#[cfg(windows)]
fn detect_wsl_distros() -> Vec<String> {
    use std::os::windows::process::CommandExt;
    use std::time::Duration;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let wsl_exe = system32_exe("wsl.exe", "wsl.exe");
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let res = std::process::Command::new(wsl_exe)
            .args(["-l", "-q"])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
        let _ = tx.send(res);
    });
    let Ok(Ok(out)) = rx.recv_timeout(Duration::from_millis(1500)) else {
        return Vec::new();
    };
    if !out.status.success() || out.stdout.is_empty() {
        return Vec::new();
    }
    let has_utf16_bom = out.stdout.len() >= 2 && out.stdout[0] == 0xFF && out.stdout[1] == 0xFE;
    let looks_utf16 = has_utf16_bom
        || (out.stdout.len() >= 4 && out.stdout.len() % 2 == 0 && out.stdout[1] == 0 && out.stdout[3] == 0);
    let decoded = if looks_utf16 {
        let slice = if has_utf16_bom { &out.stdout[2..] } else { &out.stdout[..] };
        let units: Vec<u16> = slice
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .collect();
        String::from_utf16_lossy(&units)
    } else {
        String::from_utf8_lossy(&out.stdout).into_owned()
    };
    let mut distros = Vec::new();
    for line in decoded.lines() {
        let name = line.trim_matches(|c: char| c.is_whitespace() || c == '\0' || c == '\u{feff}');
        if !name.is_empty()
            && !name.to_lowercase().contains("docker-desktop")
            && !distros.iter().any(|d: &String| d.eq_ignore_ascii_case(name))
        {
            distros.push(name.to_string());
            if distros.len() >= 6 {
                break;
            }
        }
    }
    distros
}

fn resolve_profile_fast(profile_id: &str) -> ShellProfile {
    if let Some(cached) = PROFILES_CACHE.get() {
        if let Some(found) = cached.iter().find(|p| p.id == profile_id) {
            return found.clone();
        }
    }
    #[cfg(windows)]
    {
        match profile_id {
            "pwsh" => {
                if let Some(pwsh) = find_on_path("pwsh.exe") {
                    return ShellProfile {
                        id: "pwsh".into(),
                        name: "PowerShell 7".into(),
                        dialect: "pwsh".into(),
                        program: pwsh.to_string_lossy().into_owned(),
                        short_badge: "PS7".into(),
                    };
                }
            }
            "powershell" => {
                return ShellProfile {
                    id: "powershell".into(),
                    name: "Windows PowerShell".into(),
                    dialect: "powershell".into(),
                    program: system32_exe(r"WindowsPowerShell\v1.0\powershell.exe", "powershell.exe"),
                    short_badge: "PS".into(),
                };
            }
            "cmd" => {
                return ShellProfile {
                    id: "cmd".into(),
                    name: "Command Prompt".into(),
                    dialect: "cmd".into(),
                    program: system32_exe("cmd.exe", "cmd.exe"),
                    short_badge: "CMD".into(),
                };
            }
            "gitbash" => {
                for cand in [
                    r"C:\Program Files\Git\bin\bash.exe",
                    r"C:\Program Files (x86)\Git\bin\bash.exe",
                ] {
                    if Path::new(cand).is_file() {
                        return ShellProfile {
                            id: "gitbash".into(),
                            name: "Git Bash".into(),
                            dialect: "bash".into(),
                            program: cand.into(),
                            short_badge: "SH".into(),
                        };
                    }
                }
            }
            _ => {}
        }
    }
    let profiles = available_profiles();
    profiles
        .iter()
        .find(|p| p.id == profile_id)
        .cloned()
        .unwrap_or_else(|| profiles.into_iter().next().expect("at least one shell"))
}

pub fn resolve_launch_spec(profile_id: &str) -> (ShellProfile, Vec<String>) {
    let profile = resolve_profile_fast(profile_id);
    let integration_dir = shell_init_dir();

    match profile.id.as_str() {
        "powershell" | "pwsh" => {
            // Standard OSC 133 + OSC 9;9 integration preserving user profile, PSReadLine,
            // Tab completion, variables, virtual environments, $LASTEXITCODE, and ConPTY-synced built-in output.
            let ps1_path = integration_dir.join(format!("init_{}.ps1", profile.id));
            let script = r#"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$global:__NeuroShellOrigPrompt = if (Test-Path Function:\prompt) { $function:prompt } else { $null }
$global:__NeuroShellLastHistId = 0
$global:__NeuroShellPrevNativeExit = $null
function global:prompt {
    $__ok = $?
    $__native = $global:LASTEXITCODE
    $__hist = (Get-History -Count 1 -ErrorAction SilentlyContinue)
    $__histId = if ($__hist) { $__hist.Id } else { 0 }
    $code = 0
    if ($__histId -ne $global:__NeuroShellLastHistId) {
        $global:__NeuroShellLastHistId = $__histId
        if (-not $__ok) {
            $code = if ($null -ne $__native -and $__native -ne 0) { $__native } else { 1 }
        } elseif ($null -ne $__native -and $__native -ne 0 -and $__native -ne $global:__NeuroShellPrevNativeExit) {
            $code = $__native
        }
    }
    $global:__NeuroShellPrevNativeExit = $__native
    $global:LASTEXITCODE = 0
    if ($env:NEUROSHELL_OUT_FILE -and [System.IO.File]::Exists($env:NEUROSHELL_OUT_FILE)) {
        try {
            $__nsOut = [System.IO.File]::ReadAllText($env:NEUROSHELL_OUT_FILE, [System.Text.UTF8Encoding]::new($false))
            [System.IO.File]::Delete($env:NEUROSHELL_OUT_FILE)
            [Console]::Out.Write($__nsOut)
            if ($__nsOut.Length -gt 0 -and -not $__nsOut.EndsWith("`n")) {
                [Console]::Out.Write("`r`n")
            }
        } catch {}
    }
    $esc = [char]27
    $bel = [char]7
    $cwd = $PWD.ProviderPath
    [Console]::Write("$esc]133;D;$code$bel")
    [Console]::Write("$esc]9;9;$cwd$bel")
    [Console]::Write("$esc]133;A$bel")
    $out = if ($global:__NeuroShellOrigPrompt) { & $global:__NeuroShellOrigPrompt } else { "PS $($executionContext.SessionState.Path.CurrentLocation)> " }
    if ($null -eq $out -or $out -eq '') { $out = "PS> " }
    return "$out$esc]133;B$bel"
}
try {
    Import-Module PSReadLine -ErrorAction SilentlyContinue
    if (Get-Module PSReadLine) {
        Set-PSReadLineKeyHandler -Chord 'Ctrl+u' -Function RevertLine
        Set-PSReadLineKeyHandler -Key Enter -ScriptBlock {
            $esc = [char]27; $bel = [char]7
            [Console]::Write("$esc]133;C$bel")
            [Microsoft.PowerShell.PSConsoleReadLine]::AcceptLine()
        }
    }
} catch {}
"#;
            let args = if write_file_atomic(&ps1_path, script).is_ok() {
                vec![
                    "-NoLogo".into(),
                    "-NoExit".into(),
                    "-ExecutionPolicy".into(),
                    "Bypass".into(),
                    "-File".into(),
                    ps1_path.to_string_lossy().into_owned(),
                ]
            } else {
                vec!["-NoLogo".into(), "-NoExit".into()]
            };
            (profile, args)
        }
        "cmd" => {
            let helper_cmd = integration_dir.join("ns_out.cmd");
            let helper_body = "@echo off\r\nif defined NEUROSHELL_OUT_FILE if exist \"%NEUROSHELL_OUT_FILE%\" (\r\n  type \"%NEUROSHELL_OUT_FILE%\"\r\n  del /q \"%NEUROSHELL_OUT_FILE%\" >nul 2>&1\r\n)\r\n";
            let _ = write_file_atomic(&helper_cmd, helper_body);
            // Native CMD prompt with OSC 133;A / 9;9 / B markers
            let args = vec![
                "/K".into(),
                "chcp 65001>nul & prompt $E]133;D$E\\$E]9;9;$P$E\\$E]133;A$E\\$P$G$E]133;B$E\\".into(),
            ];
            (profile, args)
        }
        "gitbash" | "bash" => {
            let bashrc = integration_dir.join("neuroshell.bashrc");
            let script = r#"
[ -f /etc/profile ] && source /etc/profile 2>/dev/null || true
[ -f ~/.bashrc ] && source ~/.bashrc
shopt -s interactive_comments 2>/dev/null || true
__ns_precmd() {
  local rc=$?
  if [ -n "$NEUROSHELL_OUT_FILE" ] && [ -f "$NEUROSHELL_OUT_FILE" ]; then
    cat "$NEUROSHELL_OUT_FILE"
    rm -f "$NEUROSHELL_OUT_FILE"
  fi
  local host_pwd="$PWD"
  case "$PWD" in
    /[a-zA-Z]/*)
      local d="${PWD:1:1}"
      host_pwd="${d^^}:${PWD:2}"
      ;;
    /[a-zA-Z])
      local d="${PWD:1:1}"
      host_pwd="${d^^}:/"
      ;;
  esac
  printf '\033]133;D;%s\007\033]9;9;%s\007\033]133;A\007' "$rc" "$host_pwd"
}
if declare -p PROMPT_COMMAND 2>/dev/null | grep -q 'declare -a'; then
  PROMPT_COMMAND=(__ns_precmd "${PROMPT_COMMAND[@]}")
else
  PROMPT_COMMAND="__ns_precmd${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
fi
PS0=$'\033]133;C\007'
PS1="${PS1}\[\033]133;B\007\]"
"#;
            let args = if write_file_atomic(&bashrc, script).is_ok() {
                vec!["--rcfile".into(), bashrc.to_string_lossy().into_owned(), "-i".into()]
            } else {
                vec!["-i".into()]
            };
            (profile, args)
        }
        "zsh" => {
            let args = if write_zsh_init(&integration_dir).is_ok() {
                vec!["-i".into()]
            } else {
                vec!["-i".into()]
            };
            (profile, args)
        }
        "fish" => {
            let args = match write_fish_init(&integration_dir) {
                Ok(fish_path) => {
                    let safe = fish_path.to_string_lossy().replace('\'', "'\\''");
                    vec!["-C".into(), format!("source '{safe}'")]
                }
                Err(_) => vec!["-i".into()],
            };
            (profile, args)
        }
        "wsl" => {
            // WSL defaults straight into the user's native Linux distro shell
            let args = vec![];
            (profile, args)
        }
        id if id.starts_with("wsl:") => {
            let distro = id[4..].to_string();
            (profile, vec!["-d".into(), distro])
        }
        _ => (profile, vec!["-i".into()]),
    }
}

pub fn write_zsh_init(integration_dir: &Path) -> std::io::Result<PathBuf> {
    let zdir = integration_dir.join("zsh");
    fs::create_dir_all(&zdir)?;
    let zshenv = r#"
__ns_orig="${NEUROSHELL_ORIG_ZDOTDIR:-$HOME}"
if [ -r "$__ns_orig/.zshenv" ]; then
  source "$__ns_orig/.zshenv"
fi
unset __ns_orig
"#;
    let zshrc = r#"
__ns_orig="${NEUROSHELL_ORIG_ZDOTDIR:-}"
if [ -n "$__ns_orig" ]; then
  export ZDOTDIR="$__ns_orig"
else
  unset ZDOTDIR
fi
__ns_rc_dir="${__ns_orig:-$HOME}"
[ -r "$__ns_rc_dir/.zshrc" ] && source "$__ns_rc_dir/.zshrc"
unset __ns_orig __ns_rc_dir
autoload -Uz add-zsh-hook
__ns_precmd() {
  local rc=$?
  if [ -n "$NEUROSHELL_OUT_FILE" ] && [ -f "$NEUROSHELL_OUT_FILE" ]; then
    cat "$NEUROSHELL_OUT_FILE"
    rm -f "$NEUROSHELL_OUT_FILE"
  fi
  printf '\033]133;D;%s\007\033]7;file://%s%s\007\033]133;A\007' "$rc" "${HOST:-localhost}" "$PWD"
}
__ns_preexec() {
  printf '\033]133;C\007'
}
add-zsh-hook precmd __ns_precmd
add-zsh-hook preexec __ns_preexec
PROMPT="${PROMPT}%{"$'\033]133;B\007'"%}"
"#;
    write_file_atomic(&zdir.join(".zshenv"), zshenv)?;
    write_file_atomic(&zdir.join(".zshrc"), zshrc)?;
    Ok(zdir)
}

pub fn write_fish_init(integration_dir: &Path) -> std::io::Result<PathBuf> {
    let fdir = integration_dir.join("fish");
    fs::create_dir_all(&fdir)?;
    let init_path = fdir.join("init.fish");
    let script = r#"
if functions -q fish_prompt
    functions -c fish_prompt __ns_orig_fish_prompt
end
function fish_prompt
    set -l __ns_rc $status
    if set -q NEUROSHELL_OUT_FILE; and test -f "$NEUROSHELL_OUT_FILE"
        cat "$NEUROSHELL_OUT_FILE"
        rm -f "$NEUROSHELL_OUT_FILE"
    end
    printf '\033]133;D;%s\007\033]7;file://%s%s\007\033]133;A\007' "$__ns_rc" "$hostname" "$PWD"
    if functions -q __ns_orig_fish_prompt
        __ns_orig_fish_prompt
    else
        echo -n (prompt_pwd) '> '
    end
    printf '\033]133;B\007'
end
function __ns_fish_preexec --on-event fish_preexec
    printf '\033]133;C\007'
end
"#;
    write_file_atomic(&init_path, script)?;
    Ok(init_path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_at_least_one_native_shell() {
        let profiles = available_profiles();
        assert!(!profiles.is_empty());
        #[cfg(windows)]
        {
            assert!(profiles.iter().any(|p| p.id == "powershell"));
            assert!(profiles.iter().any(|p| p.id == "cmd"));
        }
    }

    #[test]
    fn resolves_powershell_with_osc133_init() {
        #[cfg(windows)]
        {
            let (profile, args) = resolve_launch_spec("powershell");
            assert_eq!(profile.dialect, "powershell");
            assert!(args.contains(&"-NoLogo".to_string()));
        }
    }

    #[test]
    fn generates_zsh_and_fish_init_scripts() {
        let base = std::env::temp_dir().join(format!("ns_shell_init_test_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let zdir = write_zsh_init(&base).expect("write_zsh_init");
        let zsh_env = fs::read_to_string(zdir.join(".zshenv")).unwrap();
        let zsh_rc = fs::read_to_string(zdir.join(".zshrc")).unwrap();
        assert!(zsh_env.contains("NEUROSHELL_ORIG_ZDOTDIR"));
        assert!(zsh_rc.contains("133;D"));
        assert!(zsh_rc.contains("7;file://"));
        assert!(zsh_rc.contains("133;B"));
        assert!(zsh_rc.contains("NEUROSHELL_OUT_FILE"));

        let fish_file = write_fish_init(&base).expect("write_fish_init");
        let fish_rc = fs::read_to_string(&fish_file).unwrap();
        assert!(fish_rc.contains("fish_prompt"));
        assert!(fish_rc.contains("fish_preexec"));
        assert!(fish_rc.contains("133;D"));
        assert!(fish_rc.contains("133;C"));
        assert!(fish_rc.contains("NEUROSHELL_OUT_FILE"));
        let _ = fs::remove_dir_all(&base);
    }
}
