use serde::Serialize;
use std::collections::HashMap;
use std::fs;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use sysinfo::{Disks, Networks, Pid, ProcessRefreshKind, ProcessesToUpdate, System};
use tauri::{AppHandle, Emitter};

#[derive(Debug, Clone, Serialize, Default)]
pub struct DiskSnapshot {
    pub name: String,
    pub mount: String,
    pub total_bytes: u64,
    pub available_bytes: u64,
    pub used_pct: f32,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct ProcessSnapshot {
    pub pid: u32,
    pub name: String,
    pub cpu_pct: f32,
    pub memory_bytes: u64,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct OpenPortSnapshot {
    pub protocol: String,
    pub local_addr: String,
    pub port: u16,
    pub pid: u32,
    pub process_name: String,
    pub state: String,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct TelemetrySnapshot {
    pub cpu_total_pct: f32,
    pub cpu_cores_pct: Vec<f32>,
    pub cpu_brand: String,
    pub cpu_freq_mhz: u64,
    pub ram_used_bytes: u64,
    pub ram_total_bytes: u64,
    pub ram_available_bytes: u64,
    pub ram_pct: f32,
    pub swap_used_bytes: u64,
    pub swap_total_bytes: u64,
    pub disks: Vec<DiskSnapshot>,
    pub net_rx_bytes_sec: u64,
    pub net_tx_bytes_sec: u64,
    pub top_processes: Vec<ProcessSnapshot>,
    pub open_ports: Vec<OpenPortSnapshot>,
    pub uptime_secs: u64,
}

#[cfg(windows)]
fn collect_open_ports(pid_names: &HashMap<u32, String>) -> Vec<OpenPortSnapshot> {
    use std::net::{Ipv4Addr, Ipv6Addr};
    use windows_sys::Win32::Networking::WinSock::{AF_INET, AF_INET6};
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        GetExtendedTcpTable, GetExtendedUdpTable, MIB_TCP6ROW_OWNER_PID, MIB_TCP6TABLE_OWNER_PID,
        MIB_TCPROW_OWNER_PID, MIB_TCPTABLE_OWNER_PID, MIB_UDP6ROW_OWNER_PID,
        MIB_UDP6TABLE_OWNER_PID, MIB_UDPROW_OWNER_PID, MIB_UDPTABLE_OWNER_PID,
        TCP_TABLE_OWNER_PID_LISTENER, UDP_TABLE_OWNER_PID,
    };

    let mut ports = Vec::new();
    const ERROR_INSUFFICIENT_BUFFER: u32 = 122;
    unsafe {
        // TCP listeners (IPv4) with 3x ERROR_INSUFFICIENT_BUFFER retry
        let mut size: u32 = 0;
        let _ = GetExtendedTcpTable(
            std::ptr::null_mut(),
            &mut size,
            0,
            AF_INET as u32,
            TCP_TABLE_OWNER_PID_LISTENER,
            0,
        );
        for _ in 0..3 {
            if (size as usize) < std::mem::size_of::<u32>() {
                break;
            }
            let mut words = vec![0u32; (size as usize).div_ceil(4) + 8];
            let buf_bytes = words.len() * 4;
            size = buf_bytes as u32;
            let rc = GetExtendedTcpTable(
                words.as_mut_ptr() as *mut _,
                &mut size,
                0,
                AF_INET as u32,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            );
            if rc == ERROR_INSUFFICIENT_BUFFER {
                continue;
            }
            if rc == 0 {
                let base = words.as_ptr() as *const u8;
                let count = words[0] as usize;
                let row_size = std::mem::size_of::<MIB_TCPROW_OWNER_PID>();
                let header_off = std::mem::offset_of!(MIB_TCPTABLE_OWNER_PID, table);
                let max_rows = buf_bytes.saturating_sub(header_off) / row_size;
                for i in 0..count.min(max_rows) {
                    let row = std::ptr::read_unaligned(
                        base.add(header_off + i * row_size) as *const MIB_TCPROW_OWNER_PID
                    );
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = Ipv4Addr::from(u32::from_be(row.dwLocalAddr)).to_string();
                    let pid = row.dwOwningPid;
                    ports.push(OpenPortSnapshot {
                        protocol: "TCP".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: pid_names.get(&pid).cloned().unwrap_or_else(|| format!("PID {pid}")),
                        state: "LISTEN".into(),
                    });
                }
            }
            break;
        }

        // TCP listeners (IPv6) with 3x retry
        let mut size6: u32 = 0;
        let _ = GetExtendedTcpTable(
            std::ptr::null_mut(),
            &mut size6,
            0,
            AF_INET6 as u32,
            TCP_TABLE_OWNER_PID_LISTENER,
            0,
        );
        for _ in 0..3 {
            if (size6 as usize) < std::mem::size_of::<u32>() {
                break;
            }
            let mut words = vec![0u32; (size6 as usize).div_ceil(4) + 8];
            let buf_bytes = words.len() * 4;
            size6 = buf_bytes as u32;
            let rc = GetExtendedTcpTable(
                words.as_mut_ptr() as *mut _,
                &mut size6,
                0,
                AF_INET6 as u32,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            );
            if rc == ERROR_INSUFFICIENT_BUFFER {
                continue;
            }
            if rc == 0 {
                let base = words.as_ptr() as *const u8;
                let count = words[0] as usize;
                let row_size = std::mem::size_of::<MIB_TCP6ROW_OWNER_PID>();
                let header_off = std::mem::offset_of!(MIB_TCP6TABLE_OWNER_PID, table);
                let max_rows = buf_bytes.saturating_sub(header_off) / row_size;
                for i in 0..count.min(max_rows) {
                    let row = std::ptr::read_unaligned(
                        base.add(header_off + i * row_size) as *const MIB_TCP6ROW_OWNER_PID
                    );
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = format!("[{}]", Ipv6Addr::from(row.ucLocalAddr));
                    let pid = row.dwOwningPid;
                    ports.push(OpenPortSnapshot {
                        protocol: "TCP6".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: pid_names.get(&pid).cloned().unwrap_or_else(|| format!("PID {pid}")),
                        state: "LISTEN".into(),
                    });
                }
            }
            break;
        }

        // UDP listeners (IPv4) with 3x retry
        let mut usize_b: u32 = 0;
        let _ = GetExtendedUdpTable(
            std::ptr::null_mut(),
            &mut usize_b,
            0,
            AF_INET as u32,
            UDP_TABLE_OWNER_PID,
            0,
        );
        for _ in 0..3 {
            if (usize_b as usize) < std::mem::size_of::<u32>() {
                break;
            }
            let mut words = vec![0u32; (usize_b as usize).div_ceil(4) + 8];
            let buf_bytes = words.len() * 4;
            usize_b = buf_bytes as u32;
            let rc = GetExtendedUdpTable(
                words.as_mut_ptr() as *mut _,
                &mut usize_b,
                0,
                AF_INET as u32,
                UDP_TABLE_OWNER_PID,
                0,
            );
            if rc == ERROR_INSUFFICIENT_BUFFER {
                continue;
            }
            if rc == 0 {
                let base = words.as_ptr() as *const u8;
                let count = words[0] as usize;
                let row_size = std::mem::size_of::<MIB_UDPROW_OWNER_PID>();
                let header_off = std::mem::offset_of!(MIB_UDPTABLE_OWNER_PID, table);
                let max_rows = buf_bytes.saturating_sub(header_off) / row_size;
                for i in 0..count.min(max_rows) {
                    let row = std::ptr::read_unaligned(
                        base.add(header_off + i * row_size) as *const MIB_UDPROW_OWNER_PID
                    );
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = Ipv4Addr::from(u32::from_be(row.dwLocalAddr)).to_string();
                    let pid = row.dwOwningPid;
                    ports.push(OpenPortSnapshot {
                        protocol: "UDP".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: pid_names.get(&pid).cloned().unwrap_or_else(|| format!("PID {pid}")),
                        state: "OPEN".into(),
                    });
                }
            }
            break;
        }

        // UDP listeners (IPv6) with 3x retry
        let mut usize_b6: u32 = 0;
        let _ = GetExtendedUdpTable(
            std::ptr::null_mut(),
            &mut usize_b6,
            0,
            AF_INET6 as u32,
            UDP_TABLE_OWNER_PID,
            0,
        );
        for _ in 0..3 {
            if (usize_b6 as usize) < std::mem::size_of::<u32>() {
                break;
            }
            let mut words = vec![0u32; (usize_b6 as usize).div_ceil(4) + 8];
            let buf_bytes = words.len() * 4;
            usize_b6 = buf_bytes as u32;
            let rc = GetExtendedUdpTable(
                words.as_mut_ptr() as *mut _,
                &mut usize_b6,
                0,
                AF_INET6 as u32,
                UDP_TABLE_OWNER_PID,
                0,
            );
            if rc == ERROR_INSUFFICIENT_BUFFER {
                continue;
            }
            if rc == 0 {
                let base = words.as_ptr() as *const u8;
                let count = words[0] as usize;
                let row_size = std::mem::size_of::<MIB_UDP6ROW_OWNER_PID>();
                let header_off = std::mem::offset_of!(MIB_UDP6TABLE_OWNER_PID, table);
                let max_rows = buf_bytes.saturating_sub(header_off) / row_size;
                for i in 0..count.min(max_rows) {
                    let row = std::ptr::read_unaligned(
                        base.add(header_off + i * row_size) as *const MIB_UDP6ROW_OWNER_PID
                    );
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = format!("[{}]", Ipv6Addr::from(row.ucLocalAddr));
                    let pid = row.dwOwningPid;
                    ports.push(OpenPortSnapshot {
                        protocol: "UDP6".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: pid_names.get(&pid).cloned().unwrap_or_else(|| format!("PID {pid}")),
                        state: "OPEN".into(),
                    });
                }
            }
            break;
        }
    }
    // Prioritize TCP LISTEN sockets before UDP OPEN before truncating to 128
    ports.sort_by(|a, b| {
        let rank_a = if a.state == "LISTEN" { 0 } else { 1 };
        let rank_b = if b.state == "LISTEN" { 0 } else { 1 };
        rank_a.cmp(&rank_b).then_with(|| a.port.cmp(&b.port)).then_with(|| a.protocol.cmp(&b.protocol))
    });
    ports.truncate(128);
    ports
}

#[cfg(any(target_os = "linux", test))]
fn parse_proc_net_table(
    content: &str,
    proto: &str,
    is_v6: bool,
    tcp_listen_only: bool,
) -> Vec<(String, String, u16, u64, &'static str)> {
    use std::net::{Ipv4Addr, Ipv6Addr};
    let mut rows = Vec::new();
    for line in content.lines().skip(1) {
        let cols: Vec<&str> = line.split_whitespace().collect();
        if cols.len() < 10 {
            continue;
        }
        let state_hex = cols[3];
        if tcp_listen_only && state_hex != "0A" {
            continue;
        }
        let state_label = if tcp_listen_only { "LISTEN" } else { "OPEN" };
        let Some((ip_hex, port_hex)) = cols[1].split_once(':') else {
            continue;
        };
        let Ok(port) = u16::from_str_radix(port_hex, 16) else {
            continue;
        };
        let Ok(inode) = cols[9].parse::<u64>() else {
            continue;
        };
        let addr = if is_v6 {
            if ip_hex.len() != 32 {
                continue;
            }
            let mut bytes = [0u8; 16];
            let mut ok = true;
            for i in 0..4 {
                if let Ok(word) = u32::from_str_radix(&ip_hex[i * 8..(i + 1) * 8], 16) {
                    bytes[i * 4..(i + 1) * 4].copy_from_slice(&word.to_ne_bytes());
                } else {
                    ok = false;
                    break;
                }
            }
            if !ok {
                continue;
            }
            format!("[{}]", Ipv6Addr::from(bytes))
        } else {
            let Ok(word) = u32::from_str_radix(ip_hex, 16) else {
                continue;
            };
            Ipv4Addr::from(word.to_ne_bytes()).to_string()
        };
        rows.push((proto.to_string(), addr, port, inode, state_label));
    }
    rows
}

#[cfg(target_os = "linux")]
fn collect_open_ports(pid_names: &HashMap<u32, String>) -> Vec<OpenPortSnapshot> {
    let mut inode_to_pid: HashMap<u64, u32> = HashMap::new();
    if let Ok(proc_entries) = fs::read_dir("/proc") {
        for entry in proc_entries.flatten() {
            let Ok(pid) = entry.file_name().to_string_lossy().parse::<u32>() else {
                continue;
            };
            let fd_dir = entry.path().join("fd");
            let Ok(fds) = fs::read_dir(fd_dir) else {
                continue;
            };
            for fd in fds.flatten() {
                if let Ok(target) = fs::read_link(fd.path()) {
                    let s = target.to_string_lossy();
                    if let Some(rest) = s.strip_prefix("socket:[").and_then(|x| x.strip_suffix(']')) {
                        if let Ok(inode) = rest.parse::<u64>() {
                            inode_to_pid.entry(inode).or_insert(pid);
                        }
                    }
                }
            }
        }
    }

    let mut ports = Vec::new();
    for (path, proto, is_v6, tcp_listen_only) in [
        ("/proc/net/tcp", "TCP", false, true),
        ("/proc/net/tcp6", "TCP6", true, true),
        ("/proc/net/udp", "UDP", false, false),
        ("/proc/net/udp6", "UDP6", true, false),
    ] {
        if let Ok(content) = fs::read_to_string(path) {
            for (protocol, local_addr, port, inode, state) in
                parse_proc_net_table(&content, proto, is_v6, tcp_listen_only)
            {
                let pid = inode_to_pid.get(&inode).copied().unwrap_or(0);
                let process_name = if pid > 0 {
                    pid_names
                        .get(&pid)
                        .cloned()
                        .unwrap_or_else(|| format!("PID {pid}"))
                } else {
                    "—".into()
                };
                ports.push(OpenPortSnapshot {
                    protocol,
                    local_addr,
                    port,
                    pid,
                    process_name,
                    state: state.into(),
                });
            }
        }
    }
    ports.sort_by(|a, b| {
        let rank_a = if a.state == "LISTEN" { 0 } else { 1 };
        let rank_b = if b.state == "LISTEN" { 0 } else { 1 };
        rank_a
            .cmp(&rank_b)
            .then_with(|| a.port.cmp(&b.port))
            .then_with(|| a.protocol.cmp(&b.protocol))
    });
    ports.truncate(128);
    ports
}

#[cfg(target_os = "macos")]
fn collect_open_ports(pid_names: &HashMap<u32, String>) -> Vec<OpenPortSnapshot> {
    let Ok(out) = std::process::Command::new("lsof")
        .args(["-nP", "-iTCP", "-sTCP:LISTEN", "-iUDP", "-F", "pcnP"])
        .output()
    else {
        return Vec::new();
    };
    if !out.status.success() {
        return Vec::new();
    }
    let text = String::from_utf8_lossy(&out.stdout);
    let mut ports = Vec::new();
    let mut cur_pid: u32 = 0;
    let mut cur_cmd = String::new();
    let mut cur_proto = "TCP".to_string();
    for line in text.lines() {
        if let Some(rest) = line.strip_prefix('p') {
            cur_pid = rest.parse::<u32>().unwrap_or(0);
            cur_cmd.clear();
            cur_proto = "TCP".into();
        } else if let Some(rest) = line.strip_prefix('c') {
            cur_cmd = rest.to_string();
        } else if let Some(rest) = line.strip_prefix('P') {
            cur_proto = rest.to_ascii_uppercase();
        } else if let Some(rest) = line.strip_prefix('n') {
            let Some((host, port_str)) = rest.rsplit_once(':') else {
                continue;
            };
            let Ok(port) = port_str.parse::<u16>() else {
                continue;
            };
            let is_v6 = host.starts_with('[') && host.ends_with(']');
            let protocol = match (cur_proto.as_str(), is_v6) {
                ("UDP", true) => "UDP6",
                ("UDP", false) => "UDP",
                (_, true) => "TCP6",
                _ => "TCP",
            };
            let state = if protocol.starts_with("TCP") {
                "LISTEN"
            } else {
                "OPEN"
            };
            let process_name = if !cur_cmd.is_empty() {
                cur_cmd.clone()
            } else {
                pid_names
                    .get(&cur_pid)
                    .cloned()
                    .unwrap_or_else(|| format!("PID {cur_pid}"))
            };
            ports.push(OpenPortSnapshot {
                protocol: protocol.into(),
                local_addr: host.to_string(),
                port,
                pid: cur_pid,
                process_name,
                state: state.into(),
            });
        }
    }
    ports.sort_by(|a, b| {
        let rank_a = if a.state == "LISTEN" { 0 } else { 1 };
        let rank_b = if b.state == "LISTEN" { 0 } else { 1 };
        rank_a
            .cmp(&rank_b)
            .then_with(|| a.port.cmp(&b.port))
            .then_with(|| a.protocol.cmp(&b.protocol))
    });
    ports.truncate(128);
    ports
}

#[cfg(not(any(windows, target_os = "linux", target_os = "macos")))]
fn collect_open_ports(_pid_names: &HashMap<u32, String>) -> Vec<OpenPortSnapshot> {
    Vec::new()
}

pub struct TelemetryMonitor {
    latest: Arc<Mutex<TelemetrySnapshot>>,
    detailed: Arc<AtomicBool>,
}

impl Default for TelemetryMonitor {
    fn default() -> Self {
        Self {
            latest: Arc::new(Mutex::new(TelemetrySnapshot::default())),
            detailed: Arc::new(AtomicBool::new(false)),
        }
    }
}

impl TelemetryMonitor {
    pub fn set_detailed(&self, enabled: bool) {
        self.detailed.store(enabled, Ordering::Relaxed);
    }

    pub fn latest(&self) -> TelemetrySnapshot {
        self.latest
            .lock()
            .map(|g| g.clone())
            .unwrap_or_default()
    }

    pub fn start(&self, app: AppHandle) {
        let store = Arc::clone(&self.latest);
        let detailed_flag = Arc::clone(&self.detailed);
        thread::spawn(move || {
            let mut sys = System::new();
            let mut disks = Disks::new_with_refreshed_list();
            let mut networks = Networks::new_with_refreshed_list();
            sys.refresh_memory();
            sys.refresh_cpu_all();
            thread::sleep(Duration::from_millis(250));
            let mut last_net_sample = Instant::now();
            let mut tick_count: u64 = 0;

            loop {
                let tick_start = Instant::now();
                let is_detailed = detailed_flag.load(Ordering::Relaxed);
                sys.refresh_memory();
                sys.refresh_cpu_all();
                let poll_procs = is_detailed || (tick_count % 5 == 0);
                if poll_procs {
                    sys.refresh_processes_specifics(
                        ProcessesToUpdate::All,
                        true,
                        ProcessRefreshKind::nothing().with_memory().with_cpu(),
                    );
                }
                networks.refresh(true);
                let net_dt = last_net_sample.elapsed().as_secs_f64().max(0.25);
                last_net_sample = Instant::now();
                if (is_detailed && tick_count % 5 == 0) || tick_count % 15 == 0 {
                    disks.refresh(true);
                }

                let cpu_total = sys.global_cpu_usage();
                let cpu_cores: Vec<f32> = sys.cpus().iter().map(|c| c.cpu_usage()).collect();
                let cpu_brand = sys
                    .cpus()
                    .first()
                    .map(|c| c.brand().trim().to_string())
                    .unwrap_or_default();
                let cpu_freq = sys.cpus().first().map(|c| c.frequency()).unwrap_or(0);
                let num_cpus = (sys.cpus().len().max(1)) as f32;

                let ram_total = sys.total_memory();
                let ram_used = sys.used_memory();
                let ram_avail = sys.available_memory();
                let ram_pct = if ram_total > 0 {
                    (ram_used as f32 / ram_total as f32) * 100.0
                } else {
                    0.0
                };

                let mut rx_total: u64 = 0;
                let mut tx_total: u64 = 0;
                for (_name, net) in networks.iter() {
                    rx_total = rx_total.saturating_add(net.received());
                    tx_total = tx_total.saturating_add(net.transmitted());
                }
                let rx_sec = (rx_total as f64 / net_dt).round() as u64;
                let tx_sec = (tx_total as f64 / net_dt).round() as u64;

                let mut pid_names = HashMap::new();
                let procs: Vec<ProcessSnapshot> = if poll_procs {
                    let all: Vec<ProcessSnapshot> = sys
                        .processes()
                        .iter()
                        .map(|(pid, p)| {
                            let pid_u = pid.as_u32();
                            let name = p.name().to_string_lossy().into_owned();
                            pid_names.insert(pid_u, name.clone());
                            ProcessSnapshot {
                                pid: pid_u,
                                name,
                                cpu_pct: (p.cpu_usage() / num_cpus).clamp(0.0, 100.0),
                                memory_bytes: p.memory(),
                            }
                        })
                        .collect();
                    let mut by_ram = all.clone();
                    by_ram.sort_by(|a, b| b.memory_bytes.cmp(&a.memory_bytes));
                    let mut by_cpu = all;
                    by_cpu.sort_by(|a, b| b.cpu_pct.partial_cmp(&a.cpu_pct).unwrap_or(std::cmp::Ordering::Equal));
                    let mut seen = std::collections::HashSet::new();
                    let mut merged = Vec::with_capacity(28);
                    for p in by_ram.into_iter().take(16).chain(by_cpu.into_iter().take(12)) {
                        if seen.insert(p.pid) {
                            merged.push(p);
                        }
                    }
                    merged.sort_by(|a, b| b.memory_bytes.cmp(&a.memory_bytes));
                    merged.truncate(28);
                    merged
                } else {
                    store
                        .lock()
                        .map(|g| g.top_processes.clone())
                        .unwrap_or_default()
                };

                let disk_list: Vec<DiskSnapshot> = disks
                    .iter()
                    .filter(|d| d.total_space() > 0)
                    .map(|d| {
                        let total = d.total_space();
                        let avail = d.available_space();
                        let used = total.saturating_sub(avail);
                        DiskSnapshot {
                            name: d.name().to_string_lossy().into_owned(),
                            mount: d.mount_point().to_string_lossy().into_owned(),
                            total_bytes: total,
                            available_bytes: avail,
                            used_pct: (used as f32 / total as f32) * 100.0,
                        }
                    })
                    .collect();

                let open_ports = if (is_detailed && tick_count % 2 == 0) || (!is_detailed && tick_count % 5 == 0) {
                    collect_open_ports(&pid_names)
                } else {
                    store
                        .lock()
                        .map(|g| g.open_ports.clone())
                        .unwrap_or_default()
                };

                let snap = TelemetrySnapshot {
                    cpu_total_pct: cpu_total,
                    cpu_cores_pct: cpu_cores,
                    cpu_brand,
                    cpu_freq_mhz: cpu_freq,
                    ram_used_bytes: ram_used,
                    ram_total_bytes: ram_total,
                    ram_available_bytes: ram_avail,
                    ram_pct,
                    swap_used_bytes: sys.used_swap(),
                    swap_total_bytes: sys.total_swap(),
                    disks: disk_list,
                    net_rx_bytes_sec: rx_sec,
                    net_tx_bytes_sec: tx_sec,
                    top_processes: procs,
                    open_ports,
                    uptime_secs: System::uptime(),
                };

                if let Ok(mut guard) = store.lock() {
                    *guard = snap.clone();
                }
                let _ = app.emit("telemetry:snapshot", &snap);

                tick_count += 1;
                let sleep_ms = if is_detailed { 1000 } else { 2000 };
                let elapsed = tick_start.elapsed();
                if elapsed < Duration::from_millis(sleep_ms) {
                    thread::sleep(Duration::from_millis(sleep_ms) - elapsed);
                }
            }
        });
    }
}

pub fn kill_process_by_pid(pid: u32) -> Result<(), String> {
    if pid <= 4 || pid == std::process::id() {
        return Err("Refusing to terminate protected system or host process".into());
    }
    let mut sys = System::new();
    let target = Pid::from_u32(pid);
    sys.refresh_processes(ProcessesToUpdate::Some(&[target]), true);
    let proc = sys
        .process(target)
        .ok_or_else(|| format!("Process {pid} not found"))?;
    if proc.kill() {
        Ok(())
    } else {
        Err(format!("Unable to terminate process {pid}"))
    }
}

pub fn read_git_branch(cwd: &str) -> String {
    let mut normalized = cwd.trim().to_string();
    if cfg!(windows) && normalized.starts_with('/') {
        let after = normalized
            .strip_prefix("/cygdrive/")
            .or_else(|| normalized.strip_prefix("/mnt/"))
            .or_else(|| normalized.strip_prefix('/'))
            .unwrap_or("");
        let ab = after.as_bytes();
        if !after.is_empty() && ab[0].is_ascii_alphabetic() && (ab.len() == 1 || ab[1] == b'/') {
            let d = (ab[0] as char).to_ascii_uppercase();
            let rest = if ab.len() > 2 { after[2..].replace('/', "\\") } else { String::new() };
            normalized = if rest.is_empty() { format!("{d}:\\") } else { format!("{d}:\\{rest}") };
        }
    }
    let mut cur = Path::new(&normalized);
    loop {
        let dot_git = cur.join(".git");
        let head_path = if dot_git.is_dir() {
            Some(dot_git.join("HEAD"))
        } else if dot_git.is_file() {
            // Support git worktrees & submodules where `.git` is a file containing `gitdir: <path>`
            fs::read_to_string(&dot_git).ok().and_then(|txt| {
                let raw = txt.lines().next()?.trim().strip_prefix("gitdir:")?.trim();
                let gd = Path::new(raw);
                let resolved = if gd.is_absolute() { gd.to_path_buf() } else { cur.join(gd) };
                Some(resolved.join("HEAD"))
            })
        } else {
            None
        };
        if let Some(head) = head_path {
            if head.is_file() {
                if let Ok(content) = fs::read_to_string(&head) {
                    let trimmed = content.trim();
                    if let Some(branch) = trimmed.strip_prefix("ref: refs/heads/") {
                        return branch.to_string();
                    }
                    return trimmed.chars().take(7).collect();
                }
            }
        }
        match cur.parent() {
            Some(p) => cur = p,
            None => return String::new(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refuses_critical_system_pids() {
        assert!(kill_process_by_pid(0).is_err());
        assert!(kill_process_by_pid(4).is_err());
        assert!(kill_process_by_pid(std::process::id()).is_err());
    }

    #[test]
    fn reads_repo_git_branch() {
        let cwd = std::env::current_dir().unwrap();
        let _branch = read_git_branch(&cwd.to_string_lossy());
    }

    #[test]
    fn samples_system_memory_and_ports_cleanly() {
        let mut sys = System::new_all();
        sys.refresh_memory();
        assert!(sys.total_memory() > 0);
        // Bind an ephemeral IPv6 loopback listener so AF_INET6 collection is also verified
        let listener = std::net::TcpListener::bind("[::1]:0").ok();
        let bound_v6_port = listener.as_ref().and_then(|l| l.local_addr().ok()).map(|a| a.port());
        let ports = collect_open_ports(&HashMap::new());
        if let Some(p) = bound_v6_port {
            assert!(
                ports.iter().any(|info| info.port == p && info.protocol.starts_with("TCP")),
                "Expected bound IPv6 listener on port {p} in collected ports"
            );
        } else {
            let _count = ports.len();
        }
        drop(listener);
    }

    #[test]
    fn parses_linux_proc_net_ipv4_and_ipv6_entries() {
        let v4 = "\
  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n\
   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 42424 1 0000000000000000 100 0 0 10 0\n\
   1: 0100007F:1F91 0100007F:C350 01 00000000:00000000 00:00000000 00000000  1000        0 42425 1 0000000000000000 100 0 0 10 0\n";
        let rows_v4 = parse_proc_net_table(v4, "TCP", false, true);
        assert_eq!(rows_v4.len(), 1);
        assert_eq!(rows_v4[0].0, "TCP");
        assert_eq!(rows_v4[0].1, "127.0.0.1");
        assert_eq!(rows_v4[0].2, 8080);
        assert_eq!(rows_v4[0].3, 42424);
        assert_eq!(rows_v4[0].4, "LISTEN");

        let v6 = "\
  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n\
   0: 00000000000000000000000001000000:0BB8 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 55555 1 0000000000000000 100 0 0 10 0\n";
        let rows_v6 = parse_proc_net_table(v6, "TCP6", true, true);
        assert_eq!(rows_v6.len(), 1);
        assert_eq!(rows_v6[0].1, "[::1]");
        assert_eq!(rows_v6[0].2, 3000);
        assert_eq!(rows_v6[0].3, 55555);
    }
}
