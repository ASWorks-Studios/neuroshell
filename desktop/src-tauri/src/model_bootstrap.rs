use crate::ipc_bridge;
use serde::{Deserialize, Serialize};
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Mutex;
use tauri::{AppHandle, Emitter};

const DEFAULT_RELEASE_BASE: &str =
    "https://github.com/ASWorks-Studios/neuroshell/releases/download/v5.20.0";

const TIER1_ASSET: &str = "neuroshell-models-tier1-v5.20.0.zip";
const TIER2_ASSET: &str = "neuroshell-models-tier2-v5.20.0.zip";

const TIER1_BYTES: u64 = 24_756_366;
const TIER2_BYTES: u64 = 402_162_017;

pub fn platform_llama_asset() -> (&'static str, u64) {
    match (std::env::consts::OS, std::env::consts::ARCH) {
        ("windows", "aarch64") => ("neuroshell-llama-runtime-win-arm64.zip", 21_293_780),
        ("windows", _) => ("neuroshell-llama-runtime-win-x64.zip", 21_293_780),
        ("macos", "aarch64") => ("neuroshell-llama-runtime-macos-arm64.zip", 21_293_780),
        ("macos", _) => ("neuroshell-llama-runtime-macos-x64.zip", 21_293_780),
        ("linux", "aarch64") => ("neuroshell-llama-runtime-linux-arm64.zip", 21_293_780),
        _ => ("neuroshell-llama-runtime-linux-x64.zip", 21_293_780),
    }
}

fn total_setup_bytes() -> u64 {
    TIER1_BYTES + TIER2_BYTES + platform_llama_asset().1
}

pub const TIER1_FILES: &[(&str, &str, u64)] = &[
    (
        "action_vectors.db",
        "c788cd14f173fbcc6284a27069c598d1f495a969835a0e6ad462ee6a67286876",
        3_125_248,
    ),
    (
        "bge_small_int8.onnx",
        "7907358b4675aa4b6aa5148bc1fb09631b3ad97cea034eb26604c96f1f119380",
        33_802_239,
    ),
    (
        "canonical_recipes.json",
        "4ce8abdc4d31fd1ed6fa6e7b94e954f6add80aad376739796fa0873f782c373a",
        159_033,
    ),
    (
        "vocab.txt",
        "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
        231_508,
    ),
];

pub const TIER2_FILES: &[(&str, &str, u64)] = &[
    (
        "neuroshell-coder-0.5b-q4_k_m.gguf",
        "a0794280484aba98416eee7d7b2c182fc0bbfa9e62ba4443573ffc22e26d1eb2",
        397_807_616,
    ),
    (
        "neuroshell-explain-lora.gguf",
        "2b592718a925da7727f775c6b3178851c20bd11e6e4dc2f3ae3ccce2ef752cef",
        2_176_416,
    ),
    (
        "neuroshell-fixer-lora.gguf",
        "db8f869c8dbaed574644c8c395089a3918cd4c6433595aa845a4d75cb6585c80",
        2_176_416,
    ),
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelBootstrapState {
    pub phase: String,
    pub is_first_setup: bool,
    pub tier1_ready: bool,
    pub tier2_ready: bool,
    pub percent: u8,
    pub downloaded_mb: f64,
    pub total_mb: f64,
    pub headline: String,
    pub detail: String,
    pub error: Option<String>,
    pub can_retry: bool,
}

impl Default for ModelBootstrapState {
    fn default() -> Self {
        Self {
            phase: "checking".into(),
            is_first_setup: false,
            tier1_ready: false,
            tier2_ready: false,
            percent: 0,
            downloaded_mb: 0.0,
            total_mb: round1(total_setup_bytes() as f64 / (1024.0 * 1024.0)),
            headline: "Checking Local AI...".into(),
            detail: "Inspecting local model weights...".into(),
            error: None,
            can_retry: false,
        }
    }
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

// ── Minimal FIPS 180-4 streaming SHA-256 (zero external crate dependency) ─────

const K256: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

struct Sha256 {
    state: [u32; 8],
    len_bits: u64,
    buf: [u8; 64],
    buf_len: usize,
}

impl Sha256 {
    fn new() -> Self {
        Self {
            state: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
            ],
            len_bits: 0,
            buf: [0; 64],
            buf_len: 0,
        }
    }

    fn compress(state: &mut [u32; 8], block: &[u8; 64]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                block[i * 4],
                block[i * 4 + 1],
                block[i * 4 + 2],
                block[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }

        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = *state;
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K256[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }

        state[0] = state[0].wrapping_add(a);
        state[1] = state[1].wrapping_add(b);
        state[2] = state[2].wrapping_add(c);
        state[3] = state[3].wrapping_add(d);
        state[4] = state[4].wrapping_add(e);
        state[5] = state[5].wrapping_add(f);
        state[6] = state[6].wrapping_add(g);
        state[7] = state[7].wrapping_add(h);
    }

    fn update(&mut self, mut data: &[u8]) {
        self.len_bits = self.len_bits.wrapping_add((data.len() as u64) * 8);
        if self.buf_len > 0 {
            let take = (64 - self.buf_len).min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let block = self.buf;
                Self::compress(&mut self.state, &block);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            let mut block = [0u8; 64];
            block.copy_from_slice(&data[..64]);
            Self::compress(&mut self.state, &block);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    fn finalize_hex(mut self) -> String {
        let bit_len = self.len_bits;
        self.buf[self.buf_len] = 0x80;
        self.buf_len += 1;
        if self.buf_len > 56 {
            for b in &mut self.buf[self.buf_len..64] {
                *b = 0;
            }
            let block = self.buf;
            Self::compress(&mut self.state, &block);
            self.buf_len = 0;
        }
        for b in &mut self.buf[self.buf_len..56] {
            *b = 0;
        }
        self.buf[56..64].copy_from_slice(&bit_len.to_be_bytes());
        let block = self.buf;
        Self::compress(&mut self.state, &block);
        let mut out = String::with_capacity(64);
        for word in self.state {
            use std::fmt::Write;
            let _ = write!(&mut out, "{word:08x}");
        }
        out
    }
}

pub fn sha256_file(path: &Path) -> Result<String, String> {
    let mut f = File::open(path).map_err(|e| format!("Failed to open {}: {e}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; 1024 * 1024];
    loop {
        let n = f
            .read(&mut buf)
            .map_err(|e| format!("Failed reading {}: {e}", path.display()))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher.finalize_hex())
}

fn user_neuroshell_dir() -> PathBuf {
    if let Ok(home) = std::env::var("USERPROFILE").or_else(|_| std::env::var("HOME")) {
        PathBuf::from(home).join(".neuroshell")
    } else {
        PathBuf::from(".neuroshell")
    }
}

fn target_models_dir() -> PathBuf {
    if let Ok(override_dir) = std::env::var("NEUROSHELL_MODEL_DIR") {
        let trimmed = override_dir.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    user_neuroshell_dir().join("models").join("native_ai")
}

fn target_llama_dir() -> PathBuf {
    if let Ok(override_dir) = std::env::var("NEUROSHELL_LLAMA_DIR") {
        let trimmed = override_dir.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    user_neuroshell_dir().join("bin").join("llama")
}

fn candidate_model_dirs() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(override_dir) = std::env::var("NEUROSHELL_MODEL_DIR") {
        let trimmed = override_dir.trim();
        if !trimmed.is_empty() {
            dirs.push(PathBuf::from(trimmed));
            return dirs;
        }
    }
    if let Some(root) = ipc_bridge::find_neuroshell_root_pub() {
        dirs.push(root.join("models").join("native_ai"));
    }
    dirs.push(user_neuroshell_dir().join("models").join("native_ai"));
    dirs
}

fn candidate_llama_dirs() -> Vec<PathBuf> {
    let mut dirs = Vec::new();
    if let Ok(override_dir) = std::env::var("NEUROSHELL_LLAMA_DIR") {
        let trimmed = override_dir.trim();
        if !trimmed.is_empty() {
            dirs.push(PathBuf::from(trimmed));
            return dirs;
        }
    }
    if let Some(root) = ipc_bridge::find_neuroshell_root_pub() {
        dirs.push(root.join("bin").join("llama"));
    }
    dirs.push(user_neuroshell_dir().join("bin").join("llama"));
    dirs
}

fn has_expected_files(dir: &Path, spec: &[(&str, &str, u64)]) -> bool {
    if !dir.join("manifest.json").is_file() {
        return false;
    }
    spec.iter().all(|(name, _, expected_len)| {
        dir.join(name)
            .metadata()
            .map(|m| m.is_file() && m.len() == *expected_len)
            .unwrap_or(false)
    })
}

fn has_llama_server() -> bool {
    let exe_name = if cfg!(windows) { "llama-server.exe" } else { "llama-server" };
    candidate_llama_dirs()
        .into_iter()
        .any(|d| d.join(exe_name).is_file())
}

fn detect_installed_tiers() -> (bool, bool, bool) {
    let dirs = candidate_model_dirs();
    let t1 = dirs.iter().any(|d| has_expected_files(d, TIER1_FILES));
    let t2 = dirs.iter().any(|d| has_expected_files(d, TIER2_FILES));
    let llama = has_llama_server();
    (t1, t2, llama)
}

fn release_base_url() -> String {
    if let Ok(val) = std::env::var("NEUROSHELL_RELEASE_BASE_URL") {
        let trimmed = val.trim().trim_end_matches('/');
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    DEFAULT_RELEASE_BASE.to_string()
}

fn write_tier1_manifest(dir: &Path) -> Result<(), String> {
    let manifest = serde_json::json!({
        "schema_version": 2,
        "encoding": {
            "dimension": 384,
            "max_tokens": 128,
            "output": "sentence_embedding",
            "normalization": "l2",
            "encoder": "bge-small-en-v1.5-int8",
            "query_normalization": "slots-v2"
        },
        "provenance": "neuroshell-standard-5.18.0-bge-coder05b-v2",
        "files": {
            "action_vectors.db": TIER1_FILES[0].1,
            "bge_small_int8.onnx": TIER1_FILES[1].1,
            "canonical_recipes.json": TIER1_FILES[2].1,
            "vocab.txt": TIER1_FILES[3].1
        }
    });
    write_manifest_atomic(dir, &manifest)
}

fn write_full_manifest(dir: &Path) -> Result<(), String> {
    let manifest = serde_json::json!({
        "schema_version": 2,
        "encoding": {
            "dimension": 384,
            "max_tokens": 128,
            "output": "sentence_embedding",
            "normalization": "l2",
            "encoder": "bge-small-en-v1.5-int8",
            "query_normalization": "slots-v2"
        },
        "provenance": "neuroshell-standard-5.18.0-bge-coder05b-v2",
        "files": {
            "action_vectors.db": TIER1_FILES[0].1,
            "bge_small_int8.onnx": TIER1_FILES[1].1,
            "canonical_recipes.json": TIER1_FILES[2].1,
            "vocab.txt": TIER1_FILES[3].1
        },
        "slm_files": {
            "neuroshell-coder-0.5b-q4_k_m.gguf": TIER2_FILES[0].1,
            "neuroshell-explain-lora.gguf": TIER2_FILES[1].1,
            "neuroshell-fixer-lora.gguf": TIER2_FILES[2].1
        }
    });
    write_manifest_atomic(dir, &manifest)
}

fn write_manifest_atomic(dir: &Path, manifest: &serde_json::Value) -> Result<(), String> {
    fs::create_dir_all(dir).map_err(|e| format!("Failed creating {}: {e}", dir.display()))?;
    let tmp = dir.join("manifest.json.tmp");
    let dst = dir.join("manifest.json");
    let body = serde_json::to_string_pretty(manifest).map_err(|e| e.to_string())? + "\n";
    let mut f = File::create(&tmp).map_err(|e| format!("Failed writing manifest tmp: {e}"))?;
    f.write_all(body.as_bytes()).map_err(|e| e.to_string())?;
    drop(f);
    if dst.exists() {
        let _ = fs::remove_file(&dst);
    }
    fs::rename(&tmp, &dst).map_err(|e| format!("Failed placing manifest.json: {e}"))
}

fn move_file_robust(src: &Path, dst: &Path) -> Result<(), String> {
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    if dst.exists() {
        let _ = fs::remove_file(dst);
    }
    if fs::rename(src, dst).is_ok() {
        return Ok(());
    }
    fs::copy(src, dst).map_err(|e| format!("Failed copying {}: {e}", src.display()))?;
    let _ = fs::remove_file(src);
    Ok(())
}

fn find_file_recursive(root: &Path, file_name: &str) -> Option<PathBuf> {
    let direct = root.join(file_name);
    if direct.is_file() {
        return Some(direct);
    }
    let Ok(entries) = fs::read_dir(root) else {
        return None;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if let Some(found) = find_file_recursive(&path, file_name) {
                return Some(found);
            }
        }
    }
    None
}

fn install_verified_group(
    staging: &Path,
    dest_dir: &Path,
    spec: &[(&str, &str, u64)],
) -> Result<(), String> {
    fs::create_dir_all(dest_dir).map_err(|e| e.to_string())?;
    for (name, expected_sha, expected_len) in spec {
        let src = find_file_recursive(staging, name)
            .ok_or_else(|| format!("Extracted archive missing {name}"))?;
        let meta = fs::metadata(&src).map_err(|e| e.to_string())?;
        if meta.len() != *expected_len {
            return Err(format!(
                "Size mismatch for {name}: got {}, expected {expected_len}",
                meta.len()
            ));
        }
        let actual_sha = sha256_file(&src)?;
        if actual_sha != *expected_sha {
            return Err(format!("SHA-256 verification failed for {name}"));
        }
        move_file_robust(&src, &dest_dir.join(name))?;
    }
    Ok(())
}

fn system_tool_path(win_name: &str, unix_name: &str) -> PathBuf {
    #[cfg(windows)]
    {
        let _ = unix_name;
        let sys_root = std::env::var("SystemRoot")
            .or_else(|_| std::env::var("WINDIR"))
            .unwrap_or_else(|_| r"C:\Windows".to_string());
        let candidate = PathBuf::from(sys_root).join("System32").join(win_name);
        if candidate.is_file() {
            return candidate;
        }
        PathBuf::from(win_name)
    }
    #[cfg(not(windows))]
    {
        let _ = win_name;
        for dir in ["/usr/bin", "/bin"] {
            let candidate = PathBuf::from(dir).join(unix_name);
            if candidate.is_file() {
                return candidate;
            }
        }
        PathBuf::from(unix_name)
    }
}

fn move_tree_contents(src_dir: &Path, dst_dir: &Path) -> Result<(), String> {
    fs::create_dir_all(dst_dir).map_err(|e| e.to_string())?;
    for entry in fs::read_dir(src_dir).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let path = entry.path();
        let meta = fs::symlink_metadata(&path).map_err(|e| e.to_string())?;
        if meta.file_type().is_symlink() {
            return Err(format!("Refusing to install symlink: {}", path.display()));
        }
        let dest = dst_dir.join(entry.file_name());
        if meta.is_dir() {
            move_tree_contents(&path, &dest)?;
        } else if meta.is_file() {
            move_file_robust(&path, &dest)?;
        }
    }
    Ok(())
}

fn run_curl_download<F>(
    url: &str,
    dest_zip: &Path,
    resume: bool,
    active_pid: &AtomicU32,
    cancel_requested: &AtomicBool,
    mut on_bytes: F,
) -> Result<(), i32>
where
    F: FnMut(u64),
{
    if cancel_requested.load(Ordering::Relaxed) {
        return Err(-3);
    }
    let part = dest_zip.with_extension("zip.part");
    if !resume && part.exists() {
        let _ = fs::remove_file(&part);
    }
    if let Some(parent) = part.parent() {
        let _ = fs::create_dir_all(parent);
    }

    let mut cmd = std::process::Command::new(system_tool_path("curl.exe", "curl"));
    cmd.arg("-fsSL")
        .arg("--retry")
        .arg("3")
        .arg("--retry-delay")
        .arg("2")
        .arg("--connect-timeout")
        .arg("15");
    if resume {
        cmd.arg("-C").arg("-");
    }
    cmd.arg("-o")
        .arg(&part)
        .arg(url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd.spawn().map_err(|_| -1)?;
    active_pid.store(child.id(), Ordering::SeqCst);
    let result = loop {
        if cancel_requested.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            break Err(-3);
        }
        if let Ok(meta) = fs::metadata(&part) {
            on_bytes(meta.len());
        }
        match child.try_wait() {
            Ok(Some(status)) => {
                if status.success() {
                    if let Ok(meta) = fs::metadata(&part) {
                        on_bytes(meta.len());
                    }
                    if dest_zip.exists() {
                        let _ = fs::remove_file(dest_zip);
                    }
                    break fs::rename(&part, dest_zip).map_err(|_| -2);
                }
                break Err(status.code().unwrap_or(1));
            }
            Ok(None) => std::thread::sleep(std::time::Duration::from_millis(250)),
            Err(_) => break Err(-1),
        }
    };
    active_pid.store(0, Ordering::SeqCst);
    result
}

fn download_with_progress<F>(
    url: &str,
    dest_zip: &Path,
    active_pid: &AtomicU32,
    cancel_requested: &AtomicBool,
    on_bytes: &mut F,
) -> Result<(), String>
where
    F: FnMut(u64),
{
    match run_curl_download(url, dest_zip, true, active_pid, cancel_requested, |b| on_bytes(b)) {
        Ok(()) => Ok(()),
        Err(-3) => Err("Download cancelled on application exit".into()),
        Err(33) | Err(22) => {
            // Stale partial range; restart cleanly once without -C -
            run_curl_download(url, dest_zip, false, active_pid, cancel_requested, |b| on_bytes(b))
                .map_err(|code| format!("Download failed from {url} (exit {code})"))
        }
        Err(code) => Err(format!("Download failed from {url} (exit {code})")),
    }
}

const MAX_ZIP_ENTRIES: u64 = 4096;
const MAX_ZIP_CD_BYTES: u64 = 16 * 1024 * 1024;
const MAX_ZIP_UNCOMPRESSED_BYTES: u64 = 2 * 1024 * 1024 * 1024;

fn is_valid_sha256_hex(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit())
}

fn parse_sha256sums_for_asset(content: &str, asset_name: &str) -> Result<String, String> {
    let mut found: Option<String> = None;
    for raw_line in content.lines() {
        let line = raw_line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut parts = line.splitn(2, char::is_whitespace);
        let Some(hash_raw) = parts.next() else {
            continue;
        };
        let Some(rest_raw) = parts.next() else {
            continue;
        };
        let hash = hash_raw.trim();
        if !is_valid_sha256_hex(hash) {
            continue;
        }
        let name_field = rest_raw.trim().trim_start_matches('*').trim_start_matches("./");
        if name_field == asset_name {
            let normalized = hash.to_ascii_lowercase();
            if let Some(prev) = &found {
                if prev != &normalized {
                    return Err(format!(
                        "Conflicting SHA-256 entries for {asset_name} in SHA256SUMS.txt"
                    ));
                }
            } else {
                found = Some(normalized);
            }
        }
    }
    found.ok_or_else(|| format!("SHA256SUMS.txt does not contain an entry for {asset_name}"))
}

fn fetch_text_with_curl(
    url: &str,
    dest_file: &Path,
    active_pid: &AtomicU32,
    cancel_requested: &AtomicBool,
) -> Result<String, String> {
    if cancel_requested.load(Ordering::Relaxed) {
        return Err("Download cancelled on application exit".into());
    }
    let _ = fs::remove_file(dest_file);
    run_curl_download(url, dest_file, false, active_pid, cancel_requested, |_| {})
        .map_err(|code| format!("Failed downloading {url} (exit {code})"))?;
    let meta = fs::metadata(dest_file).map_err(|e| format!("Failed reading {url}: {e}"))?;
    if meta.len() > 2 * 1024 * 1024 {
        let _ = fs::remove_file(dest_file);
        return Err(format!("Checksum manifest at {url} exceeds 2 MiB safety cap"));
    }
    let text = fs::read_to_string(dest_file)
        .map_err(|e| format!("Invalid UTF-8 in checksum manifest from {url}: {e}"))?;
    let _ = fs::remove_file(dest_file);
    Ok(text)
}

fn dev_allow_unverified_runtime() -> bool {
    std::env::var("NEUROSHELL_ALLOW_UNVERIFIED_RUNTIME")
        .map(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes"))
        .unwrap_or(false)
}

fn resolve_expected_llama_sha256(
    base_url: &str,
    llama_asset: &str,
    cache_dir: &Path,
    active_pid: &AtomicU32,
    cancel_requested: &AtomicBool,
) -> Result<Option<String>, String> {
    if let Ok(pinned) = std::env::var("NEUROSHELL_LLAMA_ARCHIVE_SHA256") {
        let trimmed = pinned.trim();
        if !trimmed.is_empty() {
            if !is_valid_sha256_hex(trimmed) {
                return Err(
                    "NEUROSHELL_LLAMA_ARCHIVE_SHA256 must be a valid 64-character SHA-256 hex digest"
                        .into(),
                );
            }
            return Ok(Some(trimmed.to_ascii_lowercase()));
        }
    }

    let sums_url = format!("{base_url}/SHA256SUMS.txt");
    let sums_path = cache_dir.join("SHA256SUMS.txt");
    match fetch_text_with_curl(&sums_url, &sums_path, active_pid, cancel_requested)
        .and_then(|txt| parse_sha256sums_for_asset(&txt, llama_asset))
    {
        Ok(digest) => Ok(Some(digest)),
        Err(reason) => {
            if dev_allow_unverified_runtime() {
                Ok(None)
            } else {
                Err(format!(
                    "Refused unverified llama runtime archive ({reason}). Ensure SHA256SUMS.txt is published or pin NEUROSHELL_LLAMA_ARCHIVE_SHA256."
                ))
            }
        }
    }
}

fn verify_file_sha256(path: &Path, expected_hex: &str, label: &str) -> Result<(), String> {
    if !is_valid_sha256_hex(expected_hex) {
        return Err(format!("Invalid expected SHA-256 digest for {label}"));
    }
    let actual = sha256_file(path)?;
    if !actual.eq_ignore_ascii_case(expected_hex) {
        return Err(format!(
            "SHA-256 mismatch for {label}: expected {}, got {actual}",
            expected_hex.to_ascii_lowercase()
        ));
    }
    Ok(())
}

fn verify_runtime_manifest_if_present(src_root: &Path) -> Result<(), String> {
    let manifest_path = src_root.join("runtime_manifest.json");
    let Ok(meta) = fs::symlink_metadata(&manifest_path) else {
        return Ok(());
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err("Invalid runtime_manifest.json in runtime archive".into());
    }
    let raw = fs::read_to_string(&manifest_path)
        .map_err(|e| format!("Failed reading runtime_manifest.json: {e}"))?;
    let val: serde_json::Value = serde_json::from_str(&raw)
        .map_err(|e| format!("Corrupt runtime_manifest.json: {e}"))?;
    let Some(files) = val.get("files").and_then(|v| v.as_object()) else {
        return Ok(());
    };
    for (name, digest_val) in files {
        validate_archive_entry_path(name)?;
        if name.contains('/') || name.contains('\\') {
            return Err(format!("Nested path not allowed in runtime_manifest.json: {name}"));
        }
        let expected = digest_val
            .as_str()
            .ok_or_else(|| format!("Invalid digest entry for {name} in runtime_manifest.json"))?;
        let target = src_root.join(name);
        let tmeta = fs::symlink_metadata(&target)
            .map_err(|_| format!("Runtime file listed in manifest is missing: {name}"))?;
        if tmeta.file_type().is_symlink() || !tmeta.is_file() {
            return Err(format!("Runtime manifest target is not a regular file: {name}"));
        }
        verify_file_sha256(&target, expected, name)?;
    }
    Ok(())
}

fn is_windows_reserved_name(component: &str) -> bool {
    let stem = component.split('.').next().unwrap_or(component);
    let upper = stem.to_ascii_uppercase();
    matches!(
        upper.as_str(),
        "CON"
            | "PRN"
            | "AUX"
            | "NUL"
            | "COM1"
            | "COM2"
            | "COM3"
            | "COM4"
            | "COM5"
            | "COM6"
            | "COM7"
            | "COM8"
            | "COM9"
            | "LPT1"
            | "LPT2"
            | "LPT3"
            | "LPT4"
            | "LPT5"
            | "LPT6"
            | "LPT7"
            | "LPT8"
            | "LPT9"
    )
}

fn validate_archive_entry_path(raw: &str) -> Result<(), String> {
    if raw.is_empty() {
        return Err("Archive contains an empty entry path".into());
    }
    if raw.bytes().any(|b| b == 0 || b < 0x20 || b == 0x7f) {
        return Err(format!("Archive entry contains control characters: {raw:?}"));
    }
    if raw.starts_with('/') || raw.starts_with('\\') {
        return Err(format!("Archive entry uses absolute path: {raw}"));
    }
    if raw.contains(':') {
        return Err(format!("Archive entry contains forbidden drive/stream colon: {raw}"));
    }
    let trimmed = raw.trim_end_matches(|c| c == '/' || c == '\\');
    if trimmed.is_empty() {
        return Err(format!("Archive entry resolves to empty path: {raw}"));
    }
    for segment in trimmed.split(['/', '\\']) {
        if segment.is_empty() || segment == "." || segment == ".." {
            return Err(format!("Archive entry contains unsafe path traversal segment: {raw}"));
        }
        if is_windows_reserved_name(segment) {
            return Err(format!("Archive entry uses reserved Windows device name: {raw}"));
        }
    }
    Ok(())
}

fn read_u16_le(buf: &[u8], offset: usize) -> Result<u16, String> {
    let slice = buf
        .get(offset..offset + 2)
        .ok_or_else(|| "Truncated ZIP metadata (u16)".to_string())?;
    Ok(u16::from_le_bytes([slice[0], slice[1]]))
}

fn read_u32_le(buf: &[u8], offset: usize) -> Result<u32, String> {
    let slice = buf
        .get(offset..offset + 4)
        .ok_or_else(|| "Truncated ZIP metadata (u32)".to_string())?;
    Ok(u32::from_le_bytes([slice[0], slice[1], slice[2], slice[3]]))
}

fn read_u64_le(buf: &[u8], offset: usize) -> Result<u64, String> {
    let slice = buf
        .get(offset..offset + 8)
        .ok_or_else(|| "Truncated ZIP metadata (u64)".to_string())?;
    Ok(u64::from_le_bytes([
        slice[0], slice[1], slice[2], slice[3], slice[4], slice[5], slice[6], slice[7],
    ]))
}

fn parse_zip64_extra(
    extra: &[u8],
    need_uncomp: bool,
    need_comp: bool,
    need_offset: bool,
) -> (Option<u64>, Option<u64>) {
    let mut pos = 0usize;
    while pos + 4 <= extra.len() {
        let Ok(header_id) = read_u16_le(extra, pos) else {
            break;
        };
        let Ok(data_len) = read_u16_le(extra, pos + 2) else {
            break;
        };
        let data_start = pos + 4;
        let data_end = data_start.saturating_add(data_len as usize);
        if data_end > extra.len() {
            break;
        }
        if header_id == 0x0001 {
            let mut cursor = data_start;
            let uncomp = if need_uncomp && cursor + 8 <= data_end {
                let v = read_u64_le(extra, cursor).ok();
                cursor += 8;
                v
            } else {
                None
            };
            if need_comp && cursor + 8 <= data_end {
                cursor += 8;
            }
            let lfh_off = if need_offset && cursor + 8 <= data_end {
                read_u64_le(extra, cursor).ok()
            } else {
                None
            };
            return (uncomp, lfh_off);
        }
        pos = data_end;
    }
    (None, None)
}

fn validate_zip_archive_entries(zip_path: &Path) -> Result<(), String> {
    let mut file =
        File::open(zip_path).map_err(|e| format!("Failed opening archive {}: {e}", zip_path.display()))?;
    let file_len = file
        .metadata()
        .map_err(|e| format!("Failed stating archive: {e}"))?
        .len();
    if file_len < 22 {
        return Err("Archive is too small to be a valid ZIP".into());
    }

    let tail_len = file_len.min(65557) as usize;
    let tail_start = file_len - tail_len as u64;
    file.seek(SeekFrom::Start(tail_start))
        .map_err(|e| format!("Failed seeking archive tail: {e}"))?;
    let mut tail = vec![0u8; tail_len];
    file.read_exact(&mut tail)
        .map_err(|e| format!("Failed reading archive tail: {e}"))?;

    // Locate End of Central Directory (EOCD) record
    let mut eocd_rel: Option<usize> = None;
    for i in (0..=tail_len.saturating_sub(22)).rev() {
        if tail[i..i + 4] == [0x50, 0x4b, 0x05, 0x06] {
            let comment_len = read_u16_le(&tail, i + 20)? as usize;
            if i + 22 + comment_len == tail_len {
                eocd_rel = Some(i);
                break;
            }
        }
    }
    let eocd_pos = eocd_rel.ok_or_else(|| "Invalid ZIP archive: missing EOCD record".to_string())?;
    let mut cd_entries = read_u16_le(&tail, eocd_pos + 10)? as u64;
    let mut cd_size = read_u32_le(&tail, eocd_pos + 12)? as u64;
    let mut cd_offset = read_u32_le(&tail, eocd_pos + 16)? as u64;

    // Handle ZIP64 EOCD if any sentinel values are present
    if cd_entries == 0xFFFF || cd_size == 0xFFFF_FFFF || cd_offset == 0xFFFF_FFFF {
        let eocd_abs = tail_start + eocd_pos as u64;
        if eocd_abs < 20 {
            return Err("Invalid ZIP64 archive: missing locator".into());
        }
        let mut loc = [0u8; 20];
        file.seek(SeekFrom::Start(eocd_abs - 20))
            .map_err(|e| format!("Failed seeking ZIP64 locator: {e}"))?;
        file.read_exact(&mut loc)
            .map_err(|e| format!("Failed reading ZIP64 locator: {e}"))?;
        if loc[0..4] != [0x50, 0x4b, 0x06, 0x07] {
            return Err("Invalid ZIP64 archive: bad locator signature".into());
        }
        let z64_offset = read_u64_le(&loc, 8)?;
        if z64_offset.saturating_add(56) > file_len {
            return Err("Invalid ZIP64 archive: EOCD out of bounds".into());
        }
        let mut z64 = [0u8; 56];
        file.seek(SeekFrom::Start(z64_offset))
            .map_err(|e| format!("Failed seeking ZIP64 EOCD: {e}"))?;
        file.read_exact(&mut z64)
            .map_err(|e| format!("Failed reading ZIP64 EOCD: {e}"))?;
        if z64[0..4] != [0x50, 0x4b, 0x06, 0x06] {
            return Err("Invalid ZIP64 archive: bad EOCD signature".into());
        }
        cd_entries = read_u64_le(&z64, 32)?;
        cd_size = read_u64_le(&z64, 40)?;
        cd_offset = read_u64_le(&z64, 48)?;
    }

    if cd_entries == 0 {
        return Err("ZIP archive contains no entries".into());
    }
    if cd_entries > MAX_ZIP_ENTRIES {
        return Err(format!("ZIP archive exceeds entry limit ({cd_entries} > {MAX_ZIP_ENTRIES})"));
    }
    if cd_size > MAX_ZIP_CD_BYTES {
        return Err("ZIP central directory exceeds safety size limit".into());
    }
    if cd_offset.checked_add(cd_size).map_or(true, |end| end > file_len) {
        return Err("ZIP central directory extends past end of file".into());
    }

    file.seek(SeekFrom::Start(cd_offset))
        .map_err(|e| format!("Failed seeking central directory: {e}"))?;
    let mut cd = vec![0u8; cd_size as usize];
    file.read_exact(&mut cd)
        .map_err(|e| format!("Failed reading central directory: {e}"))?;

    let mut pos = 0usize;
    let mut total_uncompressed: u64 = 0;

    for _ in 0..cd_entries {
        if pos + 46 > cd.len() || cd[pos..pos + 4] != [0x50, 0x4b, 0x01, 0x02] {
            return Err("Corrupt ZIP central directory header".into());
        }
        let comp_size32 = read_u32_le(&cd, pos + 20)?;
        let uncomp_size32 = read_u32_le(&cd, pos + 24)?;
        let name_len = read_u16_le(&cd, pos + 28)? as usize;
        let extra_len = read_u16_le(&cd, pos + 30)? as usize;
        let comment_len = read_u16_le(&cd, pos + 32)? as usize;
        let external_attr = read_u32_le(&cd, pos + 38)?;
        let lfh_offset32 = read_u32_le(&cd, pos + 42)?;

        let name_start = pos + 46;
        let name_end = name_start + name_len;
        let extra_end = name_end + extra_len;
        let entry_end = extra_end + comment_len;
        if entry_end > cd.len() {
            return Err("Truncated ZIP central directory entry".into());
        }

        let name_bytes = &cd[name_start..name_end];
        let name = std::str::from_utf8(name_bytes)
            .map_err(|_| "ZIP entry filename is not valid UTF-8".to_string())?;
        validate_archive_entry_path(name)?;

        // Reject Unix symlinks and special files (FIFO, char/block devices, sockets)
        let unix_mode = (external_attr >> 16) & 0o170000;
        if unix_mode != 0 && unix_mode != 0o100000 && unix_mode != 0o040000 {
            return Err(format!(
                "ZIP archive contains disallowed symlink or special file: {name} (mode 0o{:o})",
                unix_mode
            ));
        }
        // Reject Windows reparse points (symlinks / junctions)
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;
        if (external_attr & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
            return Err(format!("ZIP archive contains Windows reparse point: {name}"));
        }

        let extra_bytes = &cd[name_end..extra_end];
        let (z64_uncomp, z64_lfh) = parse_zip64_extra(
            extra_bytes,
            uncomp_size32 == 0xFFFF_FFFF,
            comp_size32 == 0xFFFF_FFFF,
            lfh_offset32 == 0xFFFF_FFFF,
        );
        let entry_uncomp = z64_uncomp.unwrap_or(uncomp_size32 as u64);
        total_uncompressed = total_uncompressed
            .checked_add(entry_uncomp)
            .ok_or_else(|| "ZIP uncompressed size overflow".to_string())?;
        if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES {
            return Err("ZIP archive uncompressed size exceeds 2 GiB safety cap".into());
        }

        // Cross-check Local File Header filename against Central Directory to block parser differentials
        let lfh_offset = z64_lfh.unwrap_or(lfh_offset32 as u64);
        if lfh_offset.checked_add(30).map_or(true, |end| end > file_len) {
            return Err(format!("ZIP local file header out of bounds for {name}"));
        }
        let mut lfh = [0u8; 30];
        file.seek(SeekFrom::Start(lfh_offset))
            .map_err(|e| format!("Failed seeking local header: {e}"))?;
        file.read_exact(&mut lfh)
            .map_err(|e| format!("Failed reading local header: {e}"))?;
        if lfh[0..4] != [0x50, 0x4b, 0x03, 0x04] {
            return Err(format!("Invalid ZIP local file header signature for {name}"));
        }
        let lfh_name_len = read_u16_le(&lfh, 26)? as usize;
        if lfh_name_len != name_len {
            return Err(format!("ZIP local/central filename mismatch for {name}"));
        }
        let mut lfh_name = vec![0u8; lfh_name_len];
        file.read_exact(&mut lfh_name)
            .map_err(|e| format!("Failed reading local header filename: {e}"))?;
        if lfh_name != name_bytes {
            return Err(format!("ZIP local/central filename mismatch for {name}"));
        }

        pos = entry_end;
    }

    Ok(())
}

fn verify_extracted_tree_confined(root: &Path, dir: &Path) -> Result<(), String> {
    for entry in fs::read_dir(dir).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let path = entry.path();
        let meta = fs::symlink_metadata(&path).map_err(|e| e.to_string())?;
        if meta.file_type().is_symlink() {
            return Err(format!(
                "Extracted archive contains disallowed symlink: {}",
                path.display()
            ));
        }
        let canon = path
            .canonicalize()
            .map_err(|e| format!("Failed canonicalizing extracted path {}: {e}", path.display()))?;
        if !canon.starts_with(root) {
            return Err(format!(
                "Extracted archive path escaped staging root: {}",
                path.display()
            ));
        }
        if meta.is_dir() {
            verify_extracted_tree_confined(root, &path)?;
        }
    }
    Ok(())
}

fn extract_zip_to(zip_path: &Path, staging: &Path) -> Result<(), String> {
    validate_zip_archive_entries(zip_path)?;
    if staging.exists() {
        let _ = fs::remove_dir_all(staging);
    }
    fs::create_dir_all(staging).map_err(|e| e.to_string())?;
    #[cfg(target_os = "linux")]
    let out = {
        let mut cmd = std::process::Command::new(system_tool_path("unzip.exe", "unzip"));
        cmd.arg("-q")
            .arg("-o")
            .arg(zip_path)
            .arg("-d")
            .arg(staging)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped());
        match cmd.output() {
            Ok(o) => o,
            Err(_) => {
                let mut py = std::process::Command::new(system_tool_path("python.exe", "python3"));
                py.arg("-m")
                    .arg("zipfile")
                    .arg("-e")
                    .arg(zip_path)
                    .arg(staging)
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::piped());
                py.output()
                    .map_err(|e| format!("Failed launching zip extractor (unzip/python3): {e}"))?
            }
        }
    };
    #[cfg(not(target_os = "linux"))]
    let out = {
        let mut cmd = std::process::Command::new(system_tool_path("tar.exe", "tar"));
        cmd.arg("-xf")
            .arg(zip_path)
            .arg("-C")
            .arg(staging)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        cmd.output()
            .map_err(|e| format!("Failed launching extractor: {e}"))?
    };
    if !out.status.success() {
        let msg = String::from_utf8_lossy(&out.stderr).trim().to_string();
        return Err(if msg.is_empty() {
            format!("Archive extraction failed (exit {})", out.status.code().unwrap_or(1))
        } else {
            msg
        });
    }
    let canon_staging = staging
        .canonicalize()
        .map_err(|e| format!("Failed canonicalizing staging dir: {e}"))?;
    verify_extracted_tree_confined(&canon_staging, staging)?;
    Ok(())
}

pub struct ModelBootstrapManager {
    state: Mutex<ModelBootstrapState>,
    running: AtomicBool,
    cancel_requested: AtomicBool,
    active_dl_pid: AtomicU32,
}

impl Default for ModelBootstrapManager {
    fn default() -> Self {
        Self {
            state: Mutex::new(ModelBootstrapState::default()),
            running: AtomicBool::new(false),
            cancel_requested: AtomicBool::new(false),
            active_dl_pid: AtomicU32::new(0),
        }
    }
}

impl ModelBootstrapManager {
    pub fn cancel_active_download(&self) {
        self.cancel_requested.store(true, Ordering::SeqCst);
        let pid = self.active_dl_pid.swap(0, Ordering::SeqCst);
        if pid != 0 {
            let _ = crate::telemetry::kill_process_by_pid(pid);
        }
    }

    pub fn current(&self) -> ModelBootstrapState {
        self.state
            .lock()
            .map(|g| g.clone())
            .unwrap_or_else(|_| ModelBootstrapState::default())
    }

    pub fn start(self: &std::sync::Arc<Self>, app: AppHandle) {
        if std::env::var("NEUROSHELL_DISABLE_MODEL_BOOTSTRAP")
            .map(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes"))
            .unwrap_or(false)
        {
            self.publish(
                &app,
                ModelBootstrapState {
                    phase: "ready".into(),
                    is_first_setup: false,
                    tier1_ready: false,
                    tier2_ready: false,
                    percent: 100,
                    downloaded_mb: 0.0,
                    total_mb: 0.0,
                    headline: "Bootstrap Disabled".into(),
                    detail: "Auto-download disabled via NEUROSHELL_DISABLE_MODEL_BOOTSTRAP".into(),
                    error: None,
                    can_retry: false,
                },
            );
            return;
        }
        self.cancel_requested.store(false, Ordering::SeqCst);
        if self.running.swap(true, Ordering::SeqCst) {
            return;
        }
        let this = std::sync::Arc::clone(self);
        std::thread::spawn(move || {
            this.run_pipeline(&app);
            this.running.store(false, Ordering::SeqCst);
        });
    }

    pub fn retry(self: &std::sync::Arc<Self>, app: AppHandle) {
        self.start(app);
    }

    fn publish(&self, app: &AppHandle, next: ModelBootstrapState) {
        if let Ok(mut guard) = self.state.lock() {
            *guard = next.clone();
        }
        let _ = app.emit("model:status", next);
    }

    fn wait_for_ipc_model_ready(&self) -> (bool, bool) {
        for _ in 0..90 {
            if self.cancel_requested.load(Ordering::Relaxed) {
                break;
            }
            let st = ipc_bridge::get_status();
            if st.connected && (st.tier1_ready || st.model_state == "ready" || st.model_state == "tier1_only") {
                return (st.tier1_ready, st.tier2_ready);
            }
            std::thread::sleep(std::time::Duration::from_millis(350));
        }
        (false, false)
    }

    fn trigger_ipc_reload_best_effort(&self) {
        for _ in 0..8 {
            if self.cancel_requested.load(Ordering::Relaxed) {
                return;
            }
            if ipc_bridge::reload_models().is_ok() {
                return;
            }
            std::thread::sleep(std::time::Duration::from_millis(400));
        }
    }

    fn run_pipeline(&self, app: &AppHandle) {
        let (has_t1, has_t2, has_llama) = detect_installed_tiers();
        let (llama_asset, llama_bytes) = platform_llama_asset();
        let total_setup = total_setup_bytes();

        if has_t1 && has_t2 && has_llama {
            self.publish(
                app,
                ModelBootstrapState {
                    phase: "loading".into(),
                    is_first_setup: false,
                    tier1_ready: true,
                    tier2_ready: true,
                    percent: 92,
                    downloaded_mb: round1(total_setup as f64 / (1024.0 * 1024.0)),
                    total_mb: round1(total_setup as f64 / (1024.0 * 1024.0)),
                    headline: "Model Loading...".into(),
                    detail: "Warming local BGE-Small + Coder-0.5B...".into(),
                    error: None,
                    can_retry: false,
                },
            );
            let probe = ipc_bridge::get_status();
            if probe.connected && probe.model_state == "missing" {
                self.trigger_ipc_reload_best_effort();
            }
            let (t1_live, t2_live) = self.wait_for_ipc_model_ready();
            let final_probe = ipc_bridge::get_status();
            let ready_ok = t1_live || (final_probe.connected && final_probe.tier1_ready);
            self.publish(
                app,
                ModelBootstrapState {
                    phase: if ready_ok { "ready" } else { "error" }.into(),
                    is_first_setup: false,
                    tier1_ready: t1_live,
                    tier2_ready: t2_live,
                    percent: 100,
                    downloaded_mb: round1(total_setup as f64 / (1024.0 * 1024.0)),
                    total_mb: round1(total_setup as f64 / (1024.0 * 1024.0)),
                    headline: if ready_ok {
                        "Local AI Ready".into()
                    } else {
                        "AI Service Unavailable".into()
                    },
                    detail: if ready_ok {
                        "Dual-Engine v2 active offline".into()
                    } else {
                        "Models exist on disk, but IPC daemon did not become ready".into()
                    },
                    error: if ready_ok {
                        None
                    } else {
                        Some("IPC daemon unreachable during warmup".into())
                    },
                    can_retry: !ready_ok,
                },
            );
            return;
        }

        // First-time background setup path
        let base_url = release_base_url();
        let models_dir = target_models_dir();
        let llama_dir = target_llama_dir();
        let cache_dir = user_neuroshell_dir().join("cache").join("model_setup");
        let staging_dir = cache_dir.join("staging");

        let mut base_done: u64 = 0;
        let needed_bytes: u64 = (if has_t1 { 0 } else { TIER1_BYTES })
            + (if has_t2 { 0 } else { TIER2_BYTES })
            + (if has_llama { 0 } else { llama_bytes });
        let total_mb = round1((needed_bytes.max(1)) as f64 / (1024.0 * 1024.0));
        let mut t1_done = has_t1;
        let mut t2_done = has_t2;

        // ── Stage 1: Tier-1 Fast Vector Model ────────────────────────────────
        if !t1_done {
            let zip_path = cache_dir.join(TIER1_ASSET);
            let url = format!("{base_url}/{TIER1_ASSET}");
            let mut last_emit = std::time::Instant::now()
                .checked_sub(std::time::Duration::from_secs(1))
                .unwrap_or_else(std::time::Instant::now);

            self.publish(
                app,
                ModelBootstrapState {
                    phase: "downloading_tier1".into(),
                    is_first_setup: true,
                    tier1_ready: false,
                    tier2_ready: t2_done,
                    percent: 2,
                    downloaded_mb: 0.0,
                    total_mb,
                    headline: "Setting up Local AI".into(),
                    detail: "Downloading Tier-1 Neural Router (23.6 MB)...".into(),
                    error: None,
                    can_retry: false,
                },
            );

            let dl_res = download_with_progress(
                &url,
                &zip_path,
                &self.active_dl_pid,
                &self.cancel_requested,
                &mut |bytes| {
                if last_emit.elapsed().as_millis() >= 250 {
                    last_emit = std::time::Instant::now();
                    let cur = base_done + bytes.min(TIER1_BYTES);
                    let pct = (((cur as f64 / needed_bytes.max(1) as f64) * 90.0) as u8).clamp(2, 90);
                    self.publish(
                        app,
                        ModelBootstrapState {
                            phase: "downloading_tier1".into(),
                            is_first_setup: true,
                            tier1_ready: false,
                            tier2_ready: t2_done,
                            percent: pct,
                            downloaded_mb: round1(cur as f64 / (1024.0 * 1024.0)),
                            total_mb,
                            headline: "Setting up Local AI".into(),
                            detail: format!(
                                "Downloading Tier-1 Router ({:.1} / {:.1} MB)",
                                bytes as f64 / (1024.0 * 1024.0),
                                TIER1_BYTES as f64 / (1024.0 * 1024.0)
                            ),
                            error: None,
                            can_retry: false,
                        },
                    );
                }
            });
            if let Err(err) = dl_res {
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }

            self.publish(
                app,
                ModelBootstrapState {
                    phase: "verifying".into(),
                    is_first_setup: true,
                    tier1_ready: false,
                    tier2_ready: t2_done,
                    percent: 12,
                    downloaded_mb: round1((base_done + TIER1_BYTES) as f64 / (1024.0 * 1024.0)),
                    total_mb,
                    headline: "Verifying AI Integrity".into(),
                    detail: "Checking Tier-1 SHA-256 checksums...".into(),
                    error: None,
                    can_retry: false,
                },
            );

            if let Err(err) = extract_zip_to(&zip_path, &staging_dir)
                .and_then(|_| install_verified_group(&staging_dir, &models_dir, TIER1_FILES))
                .and_then(|_| write_tier1_manifest(&models_dir))
            {
                let _ = fs::remove_dir_all(&staging_dir);
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }
            let _ = fs::remove_file(&zip_path);
            let _ = fs::remove_dir_all(&staging_dir);
            t1_done = true;
            base_done += TIER1_BYTES;
            self.trigger_ipc_reload_best_effort();
        }

        // ── Stage 2: Tier-2 Qwen2.5-Coder-0.5B + LoRAs ───────────────────────
        if !t2_done {
            let zip_path = cache_dir.join(TIER2_ASSET);
            let url = format!("{base_url}/{TIER2_ASSET}");
            let mut last_emit = std::time::Instant::now()
                .checked_sub(std::time::Duration::from_secs(1))
                .unwrap_or_else(std::time::Instant::now);

            let dl_res = download_with_progress(
                &url,
                &zip_path,
                &self.active_dl_pid,
                &self.cancel_requested,
                &mut |bytes| {
                    if last_emit.elapsed().as_millis() >= 250 {
                        last_emit = std::time::Instant::now();
                        let cur = base_done + bytes.min(TIER2_BYTES);
                        let pct = (((cur as f64 / needed_bytes.max(1) as f64) * 90.0) as u8).clamp(5, 90);
                        self.publish(
                            app,
                            ModelBootstrapState {
                                phase: "downloading_tier2".into(),
                                is_first_setup: true,
                                tier1_ready: t1_done,
                                tier2_ready: false,
                                percent: pct,
                                downloaded_mb: round1(cur as f64 / (1024.0 * 1024.0)),
                                total_mb,
                                headline: "Downloading Local AI Model".into(),
                                detail: format!(
                                    "Coder-0.5B + LoRAs ({:.1} / {:.1} MB)",
                                    bytes as f64 / (1024.0 * 1024.0),
                                    TIER2_BYTES as f64 / (1024.0 * 1024.0)
                                ),
                                error: None,
                                can_retry: false,
                            },
                        );
                    }
                },
            );
            if let Err(err) = dl_res {
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }

            self.publish(
                app,
                ModelBootstrapState {
                    phase: "verifying".into(),
                    is_first_setup: true,
                    tier1_ready: t1_done,
                    tier2_ready: false,
                    percent: 88,
                    downloaded_mb: round1((base_done + TIER2_BYTES) as f64 / (1024.0 * 1024.0)),
                    total_mb,
                    headline: "Verifying AI Integrity".into(),
                    detail: "Checking Coder-0.5B SHA-256 checksums...".into(),
                    error: None,
                    can_retry: false,
                },
            );

            if let Err(err) = extract_zip_to(&zip_path, &staging_dir)
                .and_then(|_| install_verified_group(&staging_dir, &models_dir, TIER2_FILES))
                .and_then(|_| write_full_manifest(&models_dir))
            {
                let _ = fs::remove_dir_all(&staging_dir);
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }
            let _ = fs::remove_file(&zip_path);
            let _ = fs::remove_dir_all(&staging_dir);
            t2_done = true;
            base_done += TIER2_BYTES;
        }

        // ── Stage 3: llama.cpp Runtime ────────────────────────────────────────
        if !has_llama {
            // Verify checksum manifest FIRST so we fail fast before downloading 20+ MB.
            let expected_llama_sha = match resolve_expected_llama_sha256(
                &base_url,
                llama_asset,
                &cache_dir,
                &self.active_dl_pid,
                &self.cancel_requested,
            ) {
                Ok(digest) => digest,
                Err(err) => {
                    self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                    return;
                }
            };

            let zip_path = cache_dir.join(llama_asset);
            let url = format!("{base_url}/{llama_asset}");
            let mut last_emit = std::time::Instant::now()
                .checked_sub(std::time::Duration::from_secs(1))
                .unwrap_or_else(std::time::Instant::now);

            let dl_res = download_with_progress(
                &url,
                &zip_path,
                &self.active_dl_pid,
                &self.cancel_requested,
                &mut |bytes| {
                    if last_emit.elapsed().as_millis() >= 250 {
                        last_emit = std::time::Instant::now();
                        let cur = base_done + bytes.min(llama_bytes);
                        let pct = (((cur as f64 / needed_bytes.max(1) as f64) * 90.0) as u8).clamp(80, 94);
                        self.publish(
                            app,
                            ModelBootstrapState {
                                phase: "downloading_runtime".into(),
                                is_first_setup: true,
                                tier1_ready: t1_done,
                                tier2_ready: t2_done,
                                percent: pct,
                                downloaded_mb: round1(cur as f64 / (1024.0 * 1024.0)),
                                total_mb,
                                headline: "Installing Local Inference Engine".into(),
                                detail: format!(
                                    "Downloading llama.cpp runtime ({:.1} MB)",
                                    bytes as f64 / (1024.0 * 1024.0)
                                ),
                                error: None,
                                can_retry: false,
                            },
                        );
                    }
                },
            );
            if let Err(err) = dl_res {
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }

            self.publish(
                app,
                ModelBootstrapState {
                    phase: "verifying".into(),
                    is_first_setup: true,
                    tier1_ready: t1_done,
                    tier2_ready: t2_done,
                    percent: 94,
                    downloaded_mb: round1((base_done + llama_bytes) as f64 / (1024.0 * 1024.0)),
                    total_mb,
                    headline: "Verifying Inference Engine".into(),
                    detail: "Checking llama.cpp runtime SHA-256 & archive safety...".into(),
                    error: None,
                    can_retry: false,
                },
            );

            let verify_and_install = (|| -> Result<(), String> {
                if let Some(expected_hex) = expected_llama_sha.as_deref() {
                    verify_file_sha256(&zip_path, expected_hex, llama_asset)?;
                }
                extract_zip_to(&zip_path, &staging_dir)?;
                let exe_name = if cfg!(windows) { "llama-server.exe" } else { "llama-server" };
                let Some(server_exe) = find_file_recursive(&staging_dir, exe_name) else {
                    return Err(format!("Runtime archive missing {exe_name}"));
                };
                let src_root = server_exe.parent().unwrap_or(&staging_dir);
                verify_runtime_manifest_if_present(src_root)?;
                move_tree_contents(src_root, &llama_dir)?;
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    let installed = llama_dir.join("llama-server");
                    if installed.is_file() {
                        let perms = fs::Permissions::from_mode(0o755);
                        fs::set_permissions(&installed, perms)
                            .map_err(|e| format!("Failed marking llama-server executable: {e}"))?;
                    }
                }
                Ok(())
            })();

            if let Err(err) = verify_and_install {
                let _ = fs::remove_file(&zip_path);
                let _ = fs::remove_dir_all(&staging_dir);
                self.publish_error(app, t1_done, t2_done, total_mb, base_done, err);
                return;
            }
            let _ = fs::remove_file(&zip_path);
            let _ = fs::remove_dir_all(&staging_dir);
        }

        // ── Stage 4: Live Model Loading into Python Daemon ────────────────────
        self.publish(
            app,
            ModelBootstrapState {
                phase: "loading".into(),
                is_first_setup: true,
                tier1_ready: t1_done,
                tier2_ready: t2_done,
                percent: 96,
                downloaded_mb: total_mb,
                total_mb,
                headline: "Model Loading...".into(),
                detail: "Initializing BGE-Small & Coder-0.5B in background...".into(),
                error: None,
                can_retry: false,
            },
        );

        self.trigger_ipc_reload_best_effort();
        let (live_t1, live_t2) = self.wait_for_ipc_model_ready();
        let _ = fs::remove_dir_all(&cache_dir);

        if live_t1 {
            self.publish(
                app,
                ModelBootstrapState {
                    phase: "ready".into(),
                    is_first_setup: true,
                    tier1_ready: true,
                    tier2_ready: live_t2,
                    percent: 100,
                    downloaded_mb: total_mb,
                    total_mb,
                    headline: "Local AI Ready".into(),
                    detail: if live_t2 {
                        "Dual-Engine v2 installed & active offline".into()
                    } else {
                        "Tier-1 Router active offline".into()
                    },
                    error: None,
                    can_retry: false,
                },
            );
        } else {
            self.publish(
                app,
                ModelBootstrapState {
                    phase: "error".into(),
                    is_first_setup: true,
                    tier1_ready: t1_done,
                    tier2_ready: t2_done,
                    percent: 100,
                    downloaded_mb: total_mb,
                    total_mb,
                    headline: "AI Service Unavailable".into(),
                    detail: "Models verified on disk, but IPC service did not become ready.".into(),
                    error: Some("IPC daemon unreachable after model installation".into()),
                    can_retry: true,
                },
            );
        }
    }

    fn publish_error(
        &self,
        app: &AppHandle,
        t1_done: bool,
        t2_done: bool,
        total_mb: f64,
        base_done: u64,
        err: String,
    ) {
        if self.cancel_requested.load(Ordering::Relaxed) {
            return;
        }
        self.publish(
            app,
            ModelBootstrapState {
                phase: "error".into(),
                is_first_setup: true,
                tier1_ready: t1_done,
                tier2_ready: t2_done,
                percent: if t1_done { 15 } else { 0 },
                downloaded_mb: round1(base_done as f64 / (1024.0 * 1024.0)),
                total_mb,
                headline: "AI Setup Paused".into(),
                detail: "Check internet connection to finish downloading models.".into(),
                error: Some(err),
                can_retry: true,
            },
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_matches_nist_vectors() {
        let h_empty = Sha256::new();
        assert_eq!(
            h_empty.finalize_hex(),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );

        let mut h_abc = Sha256::new();
        h_abc.update(b"abc");
        assert_eq!(
            h_abc.finalize_hex(),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );

        let mut h_long = Sha256::new();
        h_long.update(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq");
        assert_eq!(
            h_long.finalize_hex(),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
    }

    #[test]
    fn install_verified_group_rejects_corrupt_sha_and_accepts_exact() {
        let dir = std::env::temp_dir().join(format!("ns_boot_test_{}", std::process::id()));
        let staging = dir.join("stage");
        let dest = dir.join("dest");
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&staging).unwrap();

        let payload = b"abc";
        fs::write(staging.join("sample.bin"), payload).unwrap();
        let spec_bad = [(
            "sample.bin",
            "0000000000000000000000000000000000000000000000000000000000000000",
            3u64,
        )];
        assert!(install_verified_group(&staging, &dest, &spec_bad).is_err());

        let spec_ok = [(
            "sample.bin",
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            3u64,
        )];
        assert!(install_verified_group(&staging, &dest, &spec_ok).is_ok());
        assert_eq!(fs::read(dest.join("sample.bin")).unwrap(), payload);

        write_full_manifest(&dest).unwrap();
        assert!(dest.join("manifest.json").is_file());
        let _ = fs::remove_dir_all(&dir);
    }

    fn build_stored_zip(entries: &[(&str, &[u8], u32)]) -> Vec<u8> {
        let mut out = Vec::new();
        let mut cd = Vec::new();
        for (name, data, ext_attr) in entries {
            let lfh_offset = out.len() as u32;
            let name_bytes = name.as_bytes();
            let size = data.len() as u32;
            // Local file header
            out.extend_from_slice(&[0x50, 0x4b, 0x03, 0x04]);
            out.extend_from_slice(&20u16.to_le_bytes()); // version needed
            out.extend_from_slice(&0u16.to_le_bytes()); // flags
            out.extend_from_slice(&0u16.to_le_bytes()); // method = store
            out.extend_from_slice(&0u16.to_le_bytes()); // time
            out.extend_from_slice(&0u16.to_le_bytes()); // date
            out.extend_from_slice(&0u32.to_le_bytes()); // crc32 (unused by header validator)
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&(name_bytes.len() as u16).to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes()); // extra len
            out.extend_from_slice(name_bytes);
            out.extend_from_slice(data);

            // Central directory header
            cd.extend_from_slice(&[0x50, 0x4b, 0x01, 0x02]);
            cd.extend_from_slice(&((3u16 << 8) | 20u16).to_le_bytes()); // Unix creator
            cd.extend_from_slice(&20u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u32.to_le_bytes());
            cd.extend_from_slice(&size.to_le_bytes());
            cd.extend_from_slice(&size.to_le_bytes());
            cd.extend_from_slice(&(name_bytes.len() as u16).to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&0u16.to_le_bytes());
            cd.extend_from_slice(&ext_attr.to_le_bytes());
            cd.extend_from_slice(&lfh_offset.to_le_bytes());
            cd.extend_from_slice(name_bytes);
        }
        let cd_offset = out.len() as u32;
        let cd_size = cd.len() as u32;
        out.extend_from_slice(&cd);
        // EOCD
        out.extend_from_slice(&[0x50, 0x4b, 0x05, 0x06]);
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
        out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
        out.extend_from_slice(&cd_size.to_le_bytes());
        out.extend_from_slice(&cd_offset.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out
    }

    #[test]
    fn platform_llama_asset_returns_valid_zip_name() {
        let (asset, size) = platform_llama_asset();
        assert!(asset.starts_with("neuroshell-llama-runtime-"));
        assert!(asset.ends_with(".zip"));
        assert!(size > 0);
        assert!(total_setup_bytes() > TIER1_BYTES + TIER2_BYTES);
    }

    #[test]
    fn sha256sums_parser_and_zip_slip_validator_enforce_integrity() {
        let (llama_asset, _) = platform_llama_asset();
        let valid_hash = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        let sums = format!(
            "# release checksums\n{valid_hash}  {llama_asset}\n\
             aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa *other.zip\n"
        );
        assert_eq!(
            parse_sha256sums_for_asset(&sums, llama_asset).unwrap(),
            valid_hash
        );
        assert!(parse_sha256sums_for_asset(&sums, "missing.zip").is_err());

        let dir = std::env::temp_dir().join(format!("ns_zip_guard_test_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        // Safe archive passes
        let safe_zip = dir.join("safe.zip");
        fs::write(&safe_zip, build_stored_zip(&[("llama-server.exe", b"ok", 0o100644 << 16)])).unwrap();
        assert!(validate_zip_archive_entries(&safe_zip).is_ok());

        // Path traversal (..) is rejected
        let slip_zip = dir.join("slip.zip");
        fs::write(&slip_zip, build_stored_zip(&[("../evil.exe", b"bad", 0o100644 << 16)])).unwrap();
        assert!(validate_zip_archive_entries(&slip_zip).is_err());

        // Absolute path & drive letter are rejected
        let abs_zip = dir.join("abs.zip");
        fs::write(&abs_zip, build_stored_zip(&[("C:/Windows/evil.dll", b"bad", 0o100644 << 16)])).unwrap();
        assert!(validate_zip_archive_entries(&abs_zip).is_err());

        // Symlink entry is rejected
        let sym_zip = dir.join("sym.zip");
        fs::write(&sym_zip, build_stored_zip(&[("link.dll", b"/etc/passwd", 0o120777 << 16)])).unwrap();
        assert!(validate_zip_archive_entries(&sym_zip).is_err());

        let _ = fs::remove_dir_all(&dir);
    }
}
