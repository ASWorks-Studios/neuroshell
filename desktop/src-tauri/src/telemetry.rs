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
    unsafe {
        // TCP listeners (IPv4)
        let mut size: u32 = 0;
        let _ = GetExtendedTcpTable(
            std::ptr::null_mut(),
            &mut size,
            0,
            AF_INET as u32,
            TCP_TABLE_OWNER_PID_LISTENER,
            0,
        );
        if size > 0 {
            let mut buf = vec![0u8; size as usize];
            if GetExtendedTcpTable(
                buf.as_mut_ptr() as *mut _,
                &mut size,
                0,
                AF_INET as u32,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            ) == 0
            {
                let table = &*(buf.as_ptr() as *const MIB_TCPTABLE_OWNER_PID);
                let count = table.dwNumEntries as usize;
                let rows_ptr = table.table.as_ptr() as *const MIB_TCPROW_OWNER_PID;
                for i in 0..count {
                    let row = &*rows_ptr.add(i);
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = Ipv4Addr::from(u32::from_be(row.dwLocalAddr)).to_string();
                    let pid = row.dwOwningPid;
                    let proc_name = pid_names
                        .get(&pid)
                        .cloned()
                        .unwrap_or_else(|| format!("PID {pid}"));
                    ports.push(OpenPortSnapshot {
                        protocol: "TCP".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: proc_name,
                        state: "LISTEN".into(),
                    });
                }
            }
        }

        // TCP listeners (IPv6)
        let mut size6: u32 = 0;
        let _ = GetExtendedTcpTable(
            std::ptr::null_mut(),
            &mut size6,
            0,
            AF_INET6 as u32,
            TCP_TABLE_OWNER_PID_LISTENER,
            0,
        );
        if size6 > 0 {
            let mut buf = vec![0u8; size6 as usize];
            if GetExtendedTcpTable(
                buf.as_mut_ptr() as *mut _,
                &mut size6,
                0,
                AF_INET6 as u32,
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            ) == 0
            {
                let table = &*(buf.as_ptr() as *const MIB_TCP6TABLE_OWNER_PID);
                let count = table.dwNumEntries as usize;
                let rows_ptr = table.table.as_ptr() as *const MIB_TCP6ROW_OWNER_PID;
                for i in 0..count {
                    let row = &*rows_ptr.add(i);
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = format!("[{}]", Ipv6Addr::from(row.ucLocalAddr));
                    let pid = row.dwOwningPid;
                    let proc_name = pid_names
                        .get(&pid)
                        .cloned()
                        .unwrap_or_else(|| format!("PID {pid}"));
                    ports.push(OpenPortSnapshot {
                        protocol: "TCP6".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: proc_name,
                        state: "LISTEN".into(),
                    });
                }
            }
        }

        // UDP listeners (IPv4)
        let mut usize_b: u32 = 0;
        let _ = GetExtendedUdpTable(
            std::ptr::null_mut(),
            &mut usize_b,
            0,
            AF_INET as u32,
            UDP_TABLE_OWNER_PID,
            0,
        );
        if usize_b > 0 {
            let mut buf = vec![0u8; usize_b as usize];
            if GetExtendedUdpTable(
                buf.as_mut_ptr() as *mut _,
                &mut usize_b,
                0,
                AF_INET as u32,
                UDP_TABLE_OWNER_PID,
                0,
            ) == 0
            {
                let table = &*(buf.as_ptr() as *const MIB_UDPTABLE_OWNER_PID);
                let count = table.dwNumEntries as usize;
                let rows_ptr = table.table.as_ptr() as *const MIB_UDPROW_OWNER_PID;
                for i in 0..count {
                    let row = &*rows_ptr.add(i);
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = Ipv4Addr::from(u32::from_be(row.dwLocalAddr)).to_string();
                    let pid = row.dwOwningPid;
                    let proc_name = pid_names
                        .get(&pid)
                        .cloned()
                        .unwrap_or_else(|| format!("PID {pid}"));
                    ports.push(OpenPortSnapshot {
                        protocol: "UDP".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: proc_name,
                        state: "OPEN".into(),
                    });
                }
            }
        }

        // UDP listeners (IPv6)
        let mut usize_b6: u32 = 0;
        let _ = GetExtendedUdpTable(
            std::ptr::null_mut(),
            &mut usize_b6,
            0,
            AF_INET6 as u32,
            UDP_TABLE_OWNER_PID,
            0,
        );
        if usize_b6 > 0 {
            let mut buf = vec![0u8; usize_b6 as usize];
            if GetExtendedUdpTable(
                buf.as_mut_ptr() as *mut _,
                &mut usize_b6,
                0,
                AF_INET6 as u32,
                UDP_TABLE_OWNER_PID,
                0,
            ) == 0
            {
                let table = &*(buf.as_ptr() as *const MIB_UDP6TABLE_OWNER_PID);
                let count = table.dwNumEntries as usize;
                let rows_ptr = table.table.as_ptr() as *const MIB_UDP6ROW_OWNER_PID;
                for i in 0..count {
                    let row = &*rows_ptr.add(i);
                    let port = u16::from_be((row.dwLocalPort & 0xFFFF) as u16);
                    let addr = format!("[{}]", Ipv6Addr::from(row.ucLocalAddr));
                    let pid = row.dwOwningPid;
                    let proc_name = pid_names
                        .get(&pid)
                        .cloned()
                        .unwrap_or_else(|| format!("PID {pid}"));
                    ports.push(OpenPortSnapshot {
                        protocol: "UDP6".into(),
                        local_addr: addr,
                        port,
                        pid,
                        process_name: proc_name,
                        state: "OPEN".into(),
                    });
                }
            }
        }
    }
    ports.sort_by(|a, b| a.port.cmp(&b.port).then_with(|| a.protocol.cmp(&b.protocol)));
    ports.truncate(128);
    ports
}

#[cfg(not(windows))]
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
            let mut sys = System::new_all();
            let mut disks = Disks::new_with_refreshed_list();
            let mut networks = Networks::new_with_refreshed_list();
            sys.refresh_cpu_all();
            thread::sleep(Duration::from_millis(250));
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

                let mut rx_sec: u64 = 0;
                let mut tx_sec: u64 = 0;
                for (_name, net) in networks.iter() {
                    rx_sec = rx_sec.saturating_add(net.received());
                    tx_sec = tx_sec.saturating_add(net.transmitted());
                }

                let mut pid_names = HashMap::new();
                let procs: Vec<ProcessSnapshot> = if poll_procs {
                    let mut list: Vec<ProcessSnapshot> = sys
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
                    list.sort_by(|a, b| b.memory_bytes.cmp(&a.memory_bytes));
                    list.truncate(24);
                    list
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
                let elapsed = tick_start.elapsed();
                if elapsed < Duration::from_millis(1000) {
                    thread::sleep(Duration::from_millis(1000) - elapsed);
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
        let after = normalized.strip_prefix("/cygdrive/").or_else(|| normalized.strip_prefix('/')).unwrap_or("");
        let ab = after.as_bytes();
        if !after.is_empty() && ab[0].is_ascii_alphabetic() && (ab.len() == 1 || ab[1] == b'/') {
            let d = (ab[0] as char).to_ascii_uppercase();
            let rest = if ab.len() > 2 { after[2..].replace('/', "\\") } else { String::new() };
            normalized = if rest.is_empty() { format!("{d}:\\") } else { format!("{d}:\\{rest}") };
        }
    }
    let mut cur = Path::new(&normalized);
    loop {
        let head = cur.join(".git").join("HEAD");
        if head.is_file() {
            if let Ok(content) = fs::read_to_string(&head) {
                let trimmed = content.trim();
                if let Some(branch) = trimmed.strip_prefix("ref: refs/heads/") {
                    return branch.to_string();
                }
                return trimmed.chars().take(7).collect();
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
}
