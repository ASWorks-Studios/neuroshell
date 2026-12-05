use serde::Serialize;
use std::fs;
use std::path::{Path, PathBuf};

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

pub fn available_profiles() -> Vec<ShellProfile> {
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

        profiles.push(ShellProfile {
            id: "powershell".into(),
            name: "Windows PowerShell".into(),
            dialect: "powershell".into(),
            program: "powershell.exe".into(),
            short_badge: "PS".into(),
        });

        profiles.push(ShellProfile {
            id: "cmd".into(),
            name: "Command Prompt".into(),
            dialect: "cmd".into(),
            program: "cmd.exe".into(),
            short_badge: "CMD".into(),
        });

        let wsl_sys = Path::new(r"C:\Windows\System32\wsl.exe");
        if wsl_sys.is_file() || find_on_path("wsl.exe").is_some() {
            profiles.push(ShellProfile {
                id: "wsl".into(),
                name: "Linux (WSL)".into(),
                dialect: "bash".into(),
                program: "wsl.exe".into(),
                short_badge: "WSL".into(),
            });
            for distro in detect_wsl_distros() {
                profiles.push(ShellProfile {
                    id: format!("wsl:{distro}"),
                    name: format!("WSL ({distro})"),
                    dialect: "bash".into(),
                    program: "wsl.exe".into(),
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
        for (id, name, bin, badge) in [
            ("zsh", "Zsh", "zsh", "ZSH"),
            ("bash", "Bash", "bash", "SH"),
            ("fish", "Fish", "fish", "FSH"),
        ] {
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
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let Ok(out) = std::process::Command::new("wsl.exe")
        .args(["-l", "-q"])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
    else {
        return Vec::new();
    };
    if !out.status.success() || out.stdout.is_empty() {
        return Vec::new();
    }
    let decoded = if out.stdout.len() >= 2 && out.stdout.len() % 2 == 0 && out.stdout[1] == 0 {
        let units: Vec<u16> = out
            .stdout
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

pub fn resolve_launch_spec(profile_id: &str) -> (ShellProfile, Vec<String>) {
    let profiles = available_profiles();
    let profile = profiles
        .iter()
        .find(|p| p.id == profile_id)
        .cloned()
        .unwrap_or_else(|| profiles.into_iter().next().expect("at least one shell"));

    let integration_dir = std::env::temp_dir().join("neuroshell_term_init");
    let _ = fs::create_dir_all(&integration_dir);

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
        } elseif ($null -ne $__native -and $__native -ne 0) {
            $code = $__native
        }
    }
    $global:__NeuroShellPrevNativeExit = $__native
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
            let args = if fs::write(&ps1_path, script).is_ok() {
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
            let _ = fs::write(&helper_cmd, helper_body);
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
[ -f ~/.bashrc ] && source ~/.bashrc
shopt -s interactive_comments 2>/dev/null || true
__ns_precmd() {
  local rc=$?
  if [ -n "$NEUROSHELL_OUT_FILE" ] && [ -f "$NEUROSHELL_OUT_FILE" ]; then
    cat "$NEUROSHELL_OUT_FILE"
    rm -f "$NEUROSHELL_OUT_FILE"
  fi
  local host_pwd="$PWD"
  if command -v cygpath >/dev/null 2>&1; then
    host_pwd="$(cygpath -w "$PWD" 2>/dev/null || printf '%s' "$PWD")"
  fi
  printf '\e]133;D;%s\a\e]9;9;%s\a\e]133;A\a' "$rc" "$host_pwd"
}
PROMPT_COMMAND="__ns_precmd${PROMPT_COMMAND:+; $PROMPT_COMMAND}"
PS0='\[\e]133;C\a\]'
PS1="${PS1}\[\e]133;B\a\]"
"#;
            let args = if fs::write(&bashrc, script).is_ok() {
                vec!["--rcfile".into(), bashrc.to_string_lossy().into_owned(), "-i".into()]
            } else {
                vec!["-i".into()]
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
}
