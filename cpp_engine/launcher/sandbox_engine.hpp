// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// Licensed under the Apache License, Version 2.0 (the "License").
//
// ═══════════════════════════════════════════════════════════════════
// Phase 8 (v5.16): Kernel-Level Sandboxing for AI-Generated Commands
// ═══════════════════════════════════════════════════════════════════
//
// The Phase 4 blast-radius preview is a heuristic net — obfuscated
// commands can evade string analysis. This module adds ENFORCEMENT:
// the kernel itself confines the child process, no matter what the
// command string turned out to mean.
//
// Linux implementation (applied in the child between fork and exec):
//   1. PR_SET_NO_NEW_PRIVS      — setuid/setgid/caps can never elevate.
//   2. Landlock LSM (ABI 1+)    — filesystem confinement:
//        • whole tree ("/"):    read + execute only
//        • project dir, /tmp, ~/.neuroshell: full read-write
//        → an AI-translated `rm` outside the project dir gets EACCES
//          from the KERNEL, not from a regex.
//   3. seccomp-BPF denylist    — kernel-surface hardening: mount family,
//        pivot_root/chroot, module load/unload, reboot/kexec, swap,
//        bpf(), open_by_handle_at (a classic Landlock bypass primitive),
//        perf_event_open. Denied calls fail with EPERM (readable errors,
//        not SIGKILL). Non-native-arch syscalls are killed outright so
//        the denylist cannot be side-stepped via the 32-bit compat table.
//
// Modes (roadmap: `sandbox: strict|project|off`):
//   off      — never sandbox.
//   project  — sandbox AI-TRANSLATED commands only (the untrusted input
//              path); commands the user typed verbatim run unconfined.
//   strict   — sandbox every non-TUI command.
//
// Escalation: `!command` runs one command unsandboxed (explicit user
// intent), mirroring sudo ergonomics.
//
// Non-Linux platforms compile to stubs that report "unsupported". On
// Linux, when confinement was requested but cannot be applied,
// ApplyInChild honors fail_closed and refuses to exec — a sandbox that
// silently isn't there is worse than an error.
//
// FORK-SAFETY CONTRACT: PreparedSandbox is fully built by the PARENT
// before fork (all allocation happens there); ApplyInChild performs only
// raw syscalls (prctl/landlock/seccomp/open/close) — no allocation.

#pragma once

#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#if defined(__linux__)
  #include <fcntl.h>
  #include <unistd.h>
  #include <sys/prctl.h>
  #include <sys/stat.h>
  #include <sys/syscall.h>
  #include <linux/audit.h>
  #include <linux/filter.h>
  #include <linux/seccomp.h>
  #if __has_include(<linux/landlock.h>)
    #include <linux/landlock.h>
    #define NEUROSHELL_HAS_LANDLOCK 1
  #endif
#elif defined(_WIN32)
  #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
  #endif
  #include <windows.h>
  #include <sddl.h>
  #ifdef _MSC_VER
    #pragma comment(lib, "advapi32.lib")
  #endif
#elif defined(__APPLE__)
  #include <climits>
  #include <cstdlib>
  #include <fcntl.h>
  #include <sys/resource.h>
  #include <sys/stat.h>
  #include <unistd.h>
  #pragma clang diagnostic push
  #pragma clang diagnostic ignored "-Wdeprecated-declarations"
  #include <sandbox.h>
  #pragma clang diagnostic pop
#endif

namespace neuroshell {

// ───────────────────────────────────────────────────────────
// Modes & policy
// ───────────────────────────────────────────────────────────

enum class SandboxMode { Off, Project, Strict };

inline const char* SandboxModeName(SandboxMode m) {
    switch (m) {
        case SandboxMode::Off:     return "off";
        case SandboxMode::Project: return "project";
        case SandboxMode::Strict:  return "strict";
    }
    return "off";
}

inline bool ParseSandboxMode(const std::string& s, SandboxMode& out) {
    if (s == "off")     { out = SandboxMode::Off;     return true; }
    if (s == "project") { out = SandboxMode::Project; return true; }
    if (s == "strict")  { out = SandboxMode::Strict;  return true; }
    return false;
}

// Decide whether a given execution should be confined.
//   aiTranslated — command came from NL translation (untrusted path)
//   escalated    — user prefixed `!` to run unsandboxed
inline bool ShouldSandbox(SandboxMode mode, bool aiTranslated, bool escalated) {
    if (escalated) return false;
    switch (mode) {
        case SandboxMode::Off:     return false;
        case SandboxMode::Project: return aiTranslated;
        case SandboxMode::Strict:  return true;
    }
    return false;
}

// ───────────────────────────────────────────────────────────
// Spec & support probe
// ───────────────────────────────────────────────────────────

struct SandboxSpec {
    bool enabled = false;
    bool fail_closed = true;              // can't confine ⇒ don't exec
    bool low_integrity = false;           // Windows: drop token to Low Integrity (S-1-16-4096)
    size_t max_memory_bytes = 512ULL * 1024 * 1024; // Windows/macOS resource cap (512 MiB)
    uint32_t max_processes = 32;          // Windows Job Object active-process cap
    std::string project_dir;              // primary read-write root
    std::vector<std::string> rw_paths;    // extra RW roots (/tmp, ~/.neuroshell, …)
};

struct SandboxSupport {
    bool landlock = false;
    int  landlock_abi = 0;
    bool seccomp = false;
    bool windows_job_token = false;
    bool macos_seatbelt = false;
    std::string detail;

    bool IsAvailable() const {
        return landlock || windows_job_token || macos_seatbelt;
    }
};

// Child-side failure step codes (distinct exit statuses for diagnosis).
enum SandboxApplyStep {
    SBX_OK = 0,
    SBX_ERR_NNP = 1,          // PR_SET_NO_NEW_PRIVS failed
    SBX_ERR_RULESET = 2,      // landlock_create_ruleset failed
    SBX_ERR_RULE = 3,         // landlock_add_rule failed
    SBX_ERR_RESTRICT = 4,     // landlock_restrict_self failed
    SBX_ERR_SECCOMP = 5,      // seccomp filter load failed
    SBX_ERR_UNSUPPORTED = 6,  // no landlock & fail_closed
};

#if defined(__linux__)

namespace sandbox_sys {
#ifdef NEUROSHELL_HAS_LANDLOCK
inline long landlock_create_ruleset(const struct landlock_ruleset_attr* attr,
                                    size_t size, uint32_t flags) {
    return syscall(SYS_landlock_create_ruleset, attr, size, flags);
}
inline long landlock_add_rule(int ruleset_fd, enum landlock_rule_type type,
                              const void* rule_attr, uint32_t flags) {
    return syscall(SYS_landlock_add_rule, ruleset_fd, type, rule_attr, flags);
}
inline long landlock_restrict_self(int ruleset_fd, uint32_t flags) {
    return syscall(SYS_landlock_restrict_self, ruleset_fd, flags);
}
#endif
inline long seccomp_load(unsigned int op, unsigned int flags, void* args) {
    return syscall(SYS_seccomp, op, flags, args);
}
} // namespace sandbox_sys

// ── Landlock access masks per ABI level ──

#ifdef NEUROSHELL_HAS_LANDLOCK
inline uint64_t LandlockFsRead() {
    return LANDLOCK_ACCESS_FS_EXECUTE |
           LANDLOCK_ACCESS_FS_READ_FILE |
           LANDLOCK_ACCESS_FS_READ_DIR;
}

inline uint64_t LandlockFsWrite(int abi) {
    uint64_t m = LANDLOCK_ACCESS_FS_WRITE_FILE |
                 LANDLOCK_ACCESS_FS_REMOVE_DIR |
                 LANDLOCK_ACCESS_FS_REMOVE_FILE |
                 LANDLOCK_ACCESS_FS_MAKE_CHAR |
                 LANDLOCK_ACCESS_FS_MAKE_DIR |
                 LANDLOCK_ACCESS_FS_MAKE_REG |
                 LANDLOCK_ACCESS_FS_MAKE_SOCK |
                 LANDLOCK_ACCESS_FS_MAKE_FIFO |
                 LANDLOCK_ACCESS_FS_MAKE_BLOCK |
                 LANDLOCK_ACCESS_FS_MAKE_SYM;
#ifdef LANDLOCK_ACCESS_FS_REFER
    if (abi >= 2) m |= LANDLOCK_ACCESS_FS_REFER;   // rename/link across dirs
#endif
#ifdef LANDLOCK_ACCESS_FS_TRUNCATE
    if (abi >= 3) m |= LANDLOCK_ACCESS_FS_TRUNCATE;
#endif
    return m;
}

// Landlock rejects rules that grant directory-only rights (MAKE_*,
// REMOVE_*, READ_DIR) on a non-directory fd — so file targets like
// /dev/null need a reduced mask.
inline uint64_t LandlockFsWriteFileOnly(int abi) {
    uint64_t m = LANDLOCK_ACCESS_FS_READ_FILE |
                 LANDLOCK_ACCESS_FS_WRITE_FILE;
#ifdef LANDLOCK_ACCESS_FS_TRUNCATE
    if (abi >= 3) m |= LANDLOCK_ACCESS_FS_TRUNCATE;
#endif
    (void)abi;
    return m;
}
#endif // NEUROSHELL_HAS_LANDLOCK

// ── Support probe (parent side) ──

inline SandboxSupport ProbeSandboxSupport() {
    SandboxSupport s;
#ifdef NEUROSHELL_HAS_LANDLOCK
    long abi = sandbox_sys::landlock_create_ruleset(
        nullptr, 0, LANDLOCK_CREATE_RULESET_VERSION);
    if (abi > 0) {
        s.landlock = true;
        s.landlock_abi = (int)abi;
    }
#endif
    errno = 0;
    long r = sandbox_sys::seccomp_load(SECCOMP_GET_ACTION_AVAIL, 0, nullptr);
    // With a null pointer: EFAULT ⇒ the seccomp syscall exists;
    // ENOSYS ⇒ it does not.
    s.seccomp = (r == 0) || (errno == EFAULT) || (errno == EINVAL);
    s.detail = std::string("landlock_abi=") + std::to_string(s.landlock_abi) +
               " seccomp=" + (s.seccomp ? "yes" : "no");
    return s;
}

// ── seccomp-BPF denylist ──

inline std::vector<int> SandboxDeniedSyscalls() {
    std::vector<int> v;
#ifdef SYS_mount
    v.push_back(SYS_mount);
#endif
#ifdef SYS_umount2
    v.push_back(SYS_umount2);
#endif
#ifdef SYS_pivot_root
    v.push_back(SYS_pivot_root);
#endif
#ifdef SYS_chroot
    v.push_back(SYS_chroot);
#endif
#ifdef SYS_init_module
    v.push_back(SYS_init_module);
#endif
#ifdef SYS_finit_module
    v.push_back(SYS_finit_module);
#endif
#ifdef SYS_delete_module
    v.push_back(SYS_delete_module);
#endif
#ifdef SYS_kexec_load
    v.push_back(SYS_kexec_load);
#endif
#ifdef SYS_kexec_file_load
    v.push_back(SYS_kexec_file_load);
#endif
#ifdef SYS_reboot
    v.push_back(SYS_reboot);
#endif
#ifdef SYS_swapon
    v.push_back(SYS_swapon);
#endif
#ifdef SYS_swapoff
    v.push_back(SYS_swapoff);
#endif
#ifdef SYS_bpf
    v.push_back(SYS_bpf);
#endif
#ifdef SYS_open_by_handle_at
    v.push_back(SYS_open_by_handle_at);
#endif
#ifdef SYS_perf_event_open
    v.push_back(SYS_perf_event_open);
#endif
#ifdef SYS_fsopen
    v.push_back(SYS_fsopen);
#endif
#ifdef SYS_fsmount
    v.push_back(SYS_fsmount);
#endif
#ifdef SYS_move_mount
    v.push_back(SYS_move_mount);
#endif
#ifdef SYS_ptrace
    v.push_back(SYS_ptrace);
#endif
#ifdef SYS_process_vm_writev
    v.push_back(SYS_process_vm_writev);
#endif
#ifdef SYS_process_vm_readv
    v.push_back(SYS_process_vm_readv);
#endif
#ifdef SYS_io_uring_setup
    v.push_back(SYS_io_uring_setup);
#endif
#ifdef SYS_io_uring_enter
    v.push_back(SYS_io_uring_enter);
#endif
#ifdef SYS_io_uring_register
    v.push_back(SYS_io_uring_register);
#endif
#ifdef SYS_unshare
    v.push_back(SYS_unshare);
#endif
#ifdef SYS_setns
    v.push_back(SYS_setns);
#endif
#ifdef SYS_userfaultfd
    v.push_back(SYS_userfaultfd);
#endif
    return v;
}

#if defined(__x86_64__)
  #define NEUROSHELL_SECCOMP_ARCH AUDIT_ARCH_X86_64
#elif defined(__aarch64__)
  #define NEUROSHELL_SECCOMP_ARCH AUDIT_ARCH_AARCH64
#elif defined(__i386__)
  #define NEUROSHELL_SECCOMP_ARCH AUDIT_ARCH_I386
#else
  #define NEUROSHELL_SECCOMP_ARCH 0
#endif

// Built in the PARENT (allocates); the child only points a sock_fprog
// at the vector's data.
//
// Layout:
//   [0]      LD arch
//   [1]      JEQ native-arch ? +1 : +0
//   [2]      RET KILL_PROCESS            (wrong architecture)
//   [3]      LD nr
//   [4..4+n) JEQ denied[i] → jump to EPERM
//   [4+n]    RET ALLOW
//   [5+n]    RET ERRNO(EPERM)
inline sock_filter BpfStmt(uint16_t code, uint32_t k) {
    sock_filter s;
    s.code = code; s.jt = 0; s.jf = 0; s.k = k;
    return s;
}
inline sock_filter BpfJump(uint16_t code, uint32_t k, uint8_t jt, uint8_t jf) {
    sock_filter s;
    s.code = code; s.jt = jt; s.jf = jf; s.k = k;
    return s;
}

inline std::vector<sock_filter> BuildSeccompProgram() {
    std::vector<sock_filter> f;
    if (NEUROSHELL_SECCOMP_ARCH == 0) return f;
    const std::vector<int> denied = SandboxDeniedSyscalls();
    const size_t n = denied.size();

    f.push_back(BpfStmt(BPF_LD | BPF_W | BPF_ABS,
                        (uint32_t)offsetof(struct seccomp_data, arch)));
    f.push_back(BpfJump(BPF_JMP | BPF_JEQ | BPF_K, NEUROSHELL_SECCOMP_ARCH, 1, 0));
    f.push_back(BpfStmt(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS));
    f.push_back(BpfStmt(BPF_LD | BPF_W | BPF_ABS,
                        (uint32_t)offsetof(struct seccomp_data, nr)));
#if defined(__x86_64__)
    // Reject x32 ABI syscalls (__X32_SYSCALL_BIT = 0x40000000) which share AUDIT_ARCH_X86_64
    // but have distinct syscall numbers and could bypass the denylist.
    f.push_back(BpfJump(BPF_JMP | BPF_JGE | BPF_K, 0x40000000u, 0, 1));
    f.push_back(BpfStmt(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS));
#endif
    for (size_t i = 0; i < n; ++i) {
        // On match, skip the remaining (n-1-i) JEQs plus the ALLOW stmt.
        uint8_t jt = (uint8_t)((n - 1 - i) + 1);
        f.push_back(BpfJump(BPF_JMP | BPF_JEQ | BPF_K,
                            (uint32_t)denied[i], jt, 0));
    }
    f.push_back(BpfStmt(BPF_RET | BPF_K, SECCOMP_RET_ALLOW));
    f.push_back(BpfStmt(BPF_RET | BPF_K,
                        SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA)));
    return f;
}

// ───────────────────────────────────────────────────────────
// PreparedSandbox — parent builds, child applies
// ───────────────────────────────────────────────────────────

struct PreparedSandbox {
    bool enabled = false;
    bool fail_closed = true;
    bool landlock_available = false;
    int  landlock_abi = 0;
    std::vector<std::string> rw_paths;    // resolved, deduplicated
    std::vector<sock_filter> bpf;

    bool IsAvailable() const { return landlock_available; }

    static PreparedSandbox Prepare(const SandboxSpec& spec) {
        PreparedSandbox p;
        p.enabled = spec.enabled;
        p.fail_closed = spec.fail_closed;
        if (!spec.enabled) return p;

        SandboxSupport sup = ProbeSandboxSupport();
        p.landlock_available = sup.landlock;
        p.landlock_abi = sup.landlock_abi;

        auto add_unique = [&p](const std::string& path) {
            if (path.empty()) return;
            for (const auto& e : p.rw_paths)
                if (e == path) return;
            p.rw_paths.push_back(path);
        };
        add_unique(spec.project_dir);
        for (const auto& e : spec.rw_paths) add_unique(e);
        // Device files every shell pipeline needs. These get a reduced
        // file-only mask in ApplyInChild (Landlock rejects directory
        // rights on non-directory fds).
        add_unique("/dev/null");
        add_unique("/dev/zero");
        add_unique("/dev/tty");
        add_unique("/dev/full");

        if (sup.seccomp) p.bpf = BuildSeccompProgram();
        return p;
    }

    // CHILD side: raw syscalls only. Returns SBX_OK or a step code.
    int ApplyInChild() const {
        if (!enabled) return SBX_OK;

        if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0)
            return SBX_ERR_NNP;

#ifdef NEUROSHELL_HAS_LANDLOCK
        if (landlock_available) {
            struct landlock_ruleset_attr attr;
            memset(&attr, 0, sizeof(attr));
            attr.handled_access_fs = LandlockFsRead() | LandlockFsWrite(landlock_abi);

            int ruleset_fd = (int)sandbox_sys::landlock_create_ruleset(
                &attr, sizeof(attr), 0);
            if (ruleset_fd < 0) return SBX_ERR_RULESET;

            // Whole tree: read + execute.
            {
                struct landlock_path_beneath_attr pb;
                memset(&pb, 0, sizeof(pb));
                pb.allowed_access = LandlockFsRead();
                pb.parent_fd = open("/", O_PATH | O_CLOEXEC);
                if (pb.parent_fd < 0) { close(ruleset_fd); return SBX_ERR_RULE; }
                long r = sandbox_sys::landlock_add_rule(
                    ruleset_fd, LANDLOCK_RULE_PATH_BENEATH, &pb, 0);
                close(pb.parent_fd);
                if (r != 0) { close(ruleset_fd); return SBX_ERR_RULE; }
            }

            // RW roots: project dir + extras. Missing paths are skipped
            // (e.g. ~/.neuroshell on a fresh machine) — they'd be
            // unwritable anyway, which is the safe direction. Directories
            // get the full write mask; files (/dev/null, /dev/tty, …) get
            // a file-only mask because Landlock rejects directory rights
            // (MAKE_*, REMOVE_*, READ_DIR) on non-directory fds.
            for (const auto& path : rw_paths) {
                struct landlock_path_beneath_attr pb;
                memset(&pb, 0, sizeof(pb));
                pb.parent_fd = open(path.c_str(), O_PATH | O_CLOEXEC);
                if (pb.parent_fd < 0) continue;
                struct stat st;
                if (fstat(pb.parent_fd, &st) != 0) {
                    close(pb.parent_fd);
                    close(ruleset_fd);
                    return SBX_ERR_RULE;
                }
                pb.allowed_access = S_ISDIR(st.st_mode)
                    ? LandlockFsRead() | LandlockFsWrite(landlock_abi)
                    : LandlockFsWriteFileOnly(landlock_abi);
                long r = sandbox_sys::landlock_add_rule(
                    ruleset_fd, LANDLOCK_RULE_PATH_BENEATH, &pb, 0);
                close(pb.parent_fd);
                if (r != 0) { close(ruleset_fd); return SBX_ERR_RULE; }
            }

            if (sandbox_sys::landlock_restrict_self(ruleset_fd, 0) != 0) {
                close(ruleset_fd);
                return SBX_ERR_RESTRICT;
            }
            close(ruleset_fd);
        } else if (fail_closed) {
            return SBX_ERR_UNSUPPORTED;
        }
#else
        if (fail_closed) return SBX_ERR_UNSUPPORTED;
#endif

        // seccomp last: it must not interfere with landlock syscalls above.
        if (!bpf.empty()) {
            struct sock_fprog prog;
            prog.len = (unsigned short)bpf.size();
            prog.filter = const_cast<sock_filter*>(bpf.data());
            if (sandbox_sys::seccomp_load(SECCOMP_SET_MODE_FILTER, 0, &prog) != 0)
                return SBX_ERR_SECCOMP;
        }
        return SBX_OK;
    }
};

#elif defined(_WIN32) // ── Windows Job Object + Restricted Token ──

inline SandboxSupport ProbeSandboxSupport() {
    SandboxSupport s;
    bool job_ok = false;
    bool tok_ok = false;

    HANDLE hJob = CreateJobObjectW(nullptr, nullptr);
    if (hJob) {
        job_ok = true;
        CloseHandle(hJob);
    }

    HANDLE hTok = nullptr;
    if (OpenProcessToken(GetCurrentProcess(),
                         TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY | TOKEN_QUERY,
                         &hTok)) {
        tok_ok = true;
        CloseHandle(hTok);
    }

    s.windows_job_token = job_ok && tok_ok;
    s.detail = std::string("windows_job_object=") + (job_ok ? "yes" : "no") +
               " restricted_token=" + (tok_ok ? "yes" : "no");
    return s;
}

struct PreparedSandbox {
    bool enabled = false;
    bool fail_closed = true;
    bool landlock_available = false;
    int  landlock_abi = 0;
    bool windows_job_available = false;
    bool windows_token_available = false;
    bool low_integrity = false;
    size_t max_memory_bytes = 512ULL * 1024 * 1024;
    uint32_t max_processes = 32;
    std::vector<std::string> rw_paths;

    bool IsAvailable() const {
        return windows_job_available && windows_token_available;
    }

    struct WindowsConfinement {
        HANDLE hJob = nullptr;
        HANDLE hToken = nullptr;

        WindowsConfinement() = default;
        WindowsConfinement(const WindowsConfinement&) = delete;
        WindowsConfinement& operator=(const WindowsConfinement&) = delete;
        WindowsConfinement(WindowsConfinement&& o) noexcept
            : hJob(o.hJob), hToken(o.hToken) {
            o.hJob = nullptr;
            o.hToken = nullptr;
        }
        WindowsConfinement& operator=(WindowsConfinement&& o) noexcept {
            if (this != &o) {
                Close();
                hJob = o.hJob;
                hToken = o.hToken;
                o.hJob = nullptr;
                o.hToken = nullptr;
            }
            return *this;
        }
        void CloseToken() {
            if (hToken) { CloseHandle(hToken); hToken = nullptr; }
        }
        void Close() {
            CloseToken();
            if (hJob) { CloseHandle(hJob); hJob = nullptr; }
        }
        ~WindowsConfinement() { Close(); }
    };

    static PreparedSandbox Prepare(const SandboxSpec& spec) {
        PreparedSandbox p;
        p.enabled = spec.enabled;
        p.fail_closed = spec.fail_closed;
        p.low_integrity = spec.low_integrity;
        p.max_memory_bytes = spec.max_memory_bytes;
        p.max_processes = spec.max_processes;
        if (!spec.enabled) return p;

        SandboxSupport sup = ProbeSandboxSupport();
        p.windows_job_available = sup.windows_job_token;
        p.windows_token_available = sup.windows_job_token;

        auto add_unique = [&p](const std::string& path) {
            if (path.empty()) return;
            for (const auto& e : p.rw_paths)
                if (e == path) return;
            p.rw_paths.push_back(path);
        };
        add_unique(spec.project_dir);
        for (const auto& e : spec.rw_paths) add_unique(e);
        add_unique("/dev/null");
        add_unique("/dev/zero");
        add_unique("/dev/tty");
        add_unique("/dev/full");
        return p;
    }

    // Parent-side Windows confinement setup: creates a configured Job Object
    // (KILL_ON_JOB_CLOSE, active-process cap, memory cap, UI restrictions) and
    // a Restricted Token (DISABLE_MAX_PRIVILEGE | LUA_TOKEN, plus optional Low
    // Integrity SID S-1-16-4096) for use with CreateProcessAsUserW +
    // AssignProcessToJobObject.
    int CreateConfinement(WindowsConfinement& out) const {
        out.Close();
        if (!enabled) return SBX_OK;
        if (!IsAvailable()) {
            return fail_closed ? SBX_ERR_UNSUPPORTED : SBX_OK;
        }

        // 1. Job Object with hard resource + UI restrictions
        HANDLE hJob = CreateJobObjectW(nullptr, nullptr);
        if (!hJob) return SBX_ERR_RULESET;

        JOBOBJECT_EXTENDED_LIMIT_INFORMATION eli{};
        eli.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
            JOB_OBJECT_LIMIT_ACTIVE_PROCESS |
            JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION;
        eli.BasicLimitInformation.ActiveProcessLimit =
            (max_processes > 0) ? max_processes : 32;

        if (max_memory_bytes > 0) {
            eli.BasicLimitInformation.LimitFlags |=
                JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_JOB_MEMORY;
            eli.ProcessMemoryLimit = max_memory_bytes;
            const size_t jobLimit = (max_memory_bytes <= (SIZE_MAX / 2))
                                        ? (max_memory_bytes * 2)
                                        : max_memory_bytes;
            eli.JobMemoryLimit = jobLimit;
        }

        if (!SetInformationJobObject(
                hJob, JobObjectExtendedLimitInformation, &eli, sizeof(eli))) {
            CloseHandle(hJob);
            return SBX_ERR_RULE;
        }

        JOBOBJECT_BASIC_UI_RESTRICTIONS ui{};
        ui.UIRestrictionsClass =
            JOB_OBJECT_UILIMIT_DESKTOP |
            JOB_OBJECT_UILIMIT_DISPLAYSETTINGS |
            JOB_OBJECT_UILIMIT_EXITWINDOWS |
            JOB_OBJECT_UILIMIT_GLOBALATOMS |
            JOB_OBJECT_UILIMIT_HANDLES |
            JOB_OBJECT_UILIMIT_READCLIPBOARD |
            JOB_OBJECT_UILIMIT_SYSTEMPARAMETERS |
            JOB_OBJECT_UILIMIT_WRITECLIPBOARD;
        if (!SetInformationJobObject(
                hJob, JobObjectBasicUIRestrictions, &ui, sizeof(ui))) {
            CloseHandle(hJob);
            return SBX_ERR_RULE;
        }

        // 2. Restricted primary token (strips privileges and admin elevation)
        HANDLE hProcTok = nullptr;
        if (!OpenProcessToken(GetCurrentProcess(),
                              TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY |
                                  TOKEN_QUERY | TOKEN_ADJUST_DEFAULT,
                              &hProcTok)) {
            CloseHandle(hJob);
            return SBX_ERR_NNP;
        }

        HANDLE hRestricted = nullptr;
        BOOL tokOk = CreateRestrictedToken(
            hProcTok,
            DISABLE_MAX_PRIVILEGE | LUA_TOKEN,
            0, nullptr,
            0, nullptr,
            0, nullptr,
            &hRestricted);
        CloseHandle(hProcTok);
        if (!tokOk || !hRestricted) {
            CloseHandle(hJob);
            return SBX_ERR_NNP;
        }

        // 3. Optional Low Integrity Level (S-1-16-4096) — blocks writes to
        //    Medium/High integrity files, registry keys, and processes.
        if (low_integrity) {
            PSID lowSid = nullptr;
            if (!ConvertStringSidToSidW(L"S-1-16-4096", &lowSid) || !lowSid) {
                CloseHandle(hRestricted);
                CloseHandle(hJob);
                return SBX_ERR_NNP;
            }
            TOKEN_MANDATORY_LABEL tml{};
            tml.Label.Attributes = SE_GROUP_INTEGRITY;
            tml.Label.Sid = lowSid;
            BOOL ilOk = SetTokenInformation(
                hRestricted,
                TokenIntegrityLevel,
                &tml,
                static_cast<DWORD>(sizeof(TOKEN_MANDATORY_LABEL) + GetLengthSid(lowSid)));
            LocalFree(lowSid);
            if (!ilOk) {
                CloseHandle(hRestricted);
                CloseHandle(hJob);
                return SBX_ERR_NNP;
            }
        }

        out.hJob = hJob;
        out.hToken = hRestricted;
        return SBX_OK;
    }

    static int AttachProcessToJob(HANDLE hJob, HANDLE hProcess) {
        if (!hJob || !hProcess) return SBX_ERR_RESTRICT;
        return AssignProcessToJobObject(hJob, hProcess) ? SBX_OK : SBX_ERR_RESTRICT;
    }

    int ApplyInChild() const {
        if (!enabled) return SBX_OK;
        // On Windows, confinement is applied at process creation via
        // CreateConfinement() + CreateProcessAsUserW() + AttachProcessToJob().
        BOOL inJob = FALSE;
        if (IsProcessInJob(GetCurrentProcess(), nullptr, &inJob) && inJob) {
            return SBX_OK;
        }
        return fail_closed ? SBX_ERR_UNSUPPORTED : SBX_OK;
    }
};

#elif defined(__APPLE__) // ── macOS Seatbelt + rlimit ────────

inline SandboxSupport ProbeSandboxSupport() {
    SandboxSupport s;
    s.macos_seatbelt = true;
    s.detail = "macos_seatbelt=yes rlimit=yes";
    return s;
}

inline bool EscapeSbplPath(const std::string& path, std::string& out) {
    if (path.empty()) return false;
    out.clear();
    out.reserve(path.size() + 8);
    for (char c : path) {
        if (c == '\0' || c == '\r' || c == '\n') return false;
        if (c == '\\' || c == '"') out.push_back('\\');
        out.push_back(c);
    }
    return true;
}

struct PreparedSandbox {
    bool enabled = false;
    bool fail_closed = true;
    bool landlock_available = false;
    int  landlock_abi = 0;
    bool seatbelt_available = false;
    size_t max_memory_bytes = 512ULL * 1024 * 1024;
    std::vector<std::string> rw_paths;
    std::string seatbelt_profile;

    bool IsAvailable() const { return seatbelt_available; }

    static PreparedSandbox Prepare(const SandboxSpec& spec) {
        PreparedSandbox p;
        p.enabled = spec.enabled;
        p.fail_closed = spec.fail_closed;
        p.max_memory_bytes = spec.max_memory_bytes;
        if (!spec.enabled) return p;

        p.seatbelt_available = true;

        auto add_unique = [&p](const std::string& path) {
            if (path.empty()) return;
            for (const auto& e : p.rw_paths)
                if (e == path) return;
            p.rw_paths.push_back(path);
        };
        add_unique(spec.project_dir);
        for (const auto& e : spec.rw_paths) add_unique(e);
        add_unique("/dev/null");
        add_unique("/dev/zero");
        add_unique("/dev/tty");
        add_unique("/dev/full");

        // Build the SBPL profile in the parent before fork() so ApplyInChild()
        // performs zero heap allocations.
        std::string prof;
        prof.reserve(2048);
        prof += "(version 1)\n";
        prof += "(allow default)\n";
        prof += "(deny file-write*)\n";
        prof += "(deny sysctl-write)\n";
        prof += "(allow file-write*\n";
        prof += "    (literal \"/dev/null\")\n";
        prof += "    (literal \"/dev/zero\")\n";
        prof += "    (literal \"/dev/tty\")\n";
        prof += "    (literal \"/dev/full\")\n";
        prof += "    (literal \"/dev/dtracehelper\")\n";

        std::vector<std::string> emitted;
        auto emit_path = [&](const std::string& rawPath) {
            if (rawPath.empty()) return;
            auto add_rule = [&](const std::string& cand) {
                std::string esc;
                if (!EscapeSbplPath(cand, esc)) return;
                struct stat st{};
                bool isDir = true;
                if (stat(cand.c_str(), &st) == 0 && !S_ISDIR(st.st_mode)) {
                    isDir = false;
                }
                std::string rule = isDir ? ("    (subpath \"" + esc + "\")\n")
                                         : ("    (literal \"" + esc + "\")\n");
                for (const auto& prev : emitted) {
                    if (prev == rule) return;
                }
                emitted.push_back(rule);
                prof += rule;
            };

            add_rule(rawPath);
            // Resolve symlinks (macOS /tmp -> /private/tmp, /var -> /private/var)
            char resolved[PATH_MAX];
            if (realpath(rawPath.c_str(), resolved) != nullptr) {
                add_rule(std::string(resolved));
            } else if (rawPath == "/tmp" || rawPath.rfind("/tmp/", 0) == 0) {
                add_rule("/private" + rawPath);
            } else if (rawPath == "/var" || rawPath.rfind("/var/", 0) == 0) {
                add_rule("/private" + rawPath);
            }
        };

        for (const auto& path : p.rw_paths) {
            emit_path(path);
        }
        prof += ")\n";
        p.seatbelt_profile = std::move(prof);
        return p;
    }

    // CHILD side: fork-safe rlimit + Seatbelt sandbox_init.
    int ApplyInChild() const {
        if (!enabled) return SBX_OK;
        if (!seatbelt_available || seatbelt_profile.empty()) {
            return fail_closed ? SBX_ERR_UNSUPPORTED : SBX_OK;
        }

        // Clamp soft resource limits (never raise above rlim_max).
        auto clamp_rlimit = [](int resource, rlim_t cap) {
            struct rlimit rl{};
            if (getrlimit(resource, &rl) != 0) return;
            if (rl.rlim_cur == RLIM_INFINITY || rl.rlim_cur > cap) {
                rl.rlim_cur = (rl.rlim_max != RLIM_INFINITY && cap > rl.rlim_max)
                                  ? rl.rlim_max
                                  : cap;
                (void)setrlimit(resource, &rl);
            }
        };
        clamp_rlimit(RLIMIT_CORE, 0);
        clamp_rlimit(RLIMIT_NOFILE, 1024);
        clamp_rlimit(RLIMIT_FSIZE, static_cast<rlim_t>(512ULL * 1024 * 1024));
        if (max_memory_bytes > 0) {
            clamp_rlimit(RLIMIT_DATA, static_cast<rlim_t>(max_memory_bytes));
        }

        char* errbuf = nullptr;
        #pragma clang diagnostic push
        #pragma clang diagnostic ignored "-Wdeprecated-declarations"
        int rc = sandbox_init(seatbelt_profile.c_str(), 0, &errbuf);
        if (rc != 0) {
            if (errbuf) sandbox_free_error(errbuf);
            #pragma clang diagnostic pop
            return SBX_ERR_RESTRICT;
        }
        if (errbuf) sandbox_free_error(errbuf);
        #pragma clang diagnostic pop
        return SBX_OK;
    }
};

#else  // ── other unsupported platforms ──────────────────────

inline SandboxSupport ProbeSandboxSupport() {
    SandboxSupport s;
    s.detail = "kernel sandboxing unsupported on this platform";
    return s;
}

struct PreparedSandbox {
    bool enabled = false;
    bool fail_closed = true;
    bool landlock_available = false;
    int  landlock_abi = 0;
    std::vector<std::string> rw_paths;

    bool IsAvailable() const { return false; }

    static PreparedSandbox Prepare(const SandboxSpec& spec) {
        PreparedSandbox p;
        p.enabled = spec.enabled;
        p.fail_closed = spec.fail_closed;
        if (!spec.enabled) return p;

        auto add_unique = [&p](const std::string& path) {
            if (path.empty()) return;
            for (const auto& e : p.rw_paths)
                if (e == path) return;
            p.rw_paths.push_back(path);
        };
        add_unique(spec.project_dir);
        for (const auto& e : spec.rw_paths) add_unique(e);
        add_unique("/dev/null");
        add_unique("/dev/zero");
        add_unique("/dev/tty");
        add_unique("/dev/full");
        return p;
    }
    int ApplyInChild() const {
        if (!enabled) return SBX_OK;
        return fail_closed ? SBX_ERR_UNSUPPORTED : SBX_OK;
    }
};

#endif // __linux__ / _WIN32 / __APPLE__

inline const char* SandboxStepName(int step) {
    switch (step) {
        case SBX_OK:              return "ok";
#if defined(_WIN32)
        case SBX_ERR_NNP:         return "restricted token creation failed";
        case SBX_ERR_RULESET:     return "job object creation failed";
        case SBX_ERR_RULE:        return "job object limit configuration failed";
        case SBX_ERR_RESTRICT:    return "job object process assignment failed";
        case SBX_ERR_SECCOMP:     return "sandbox limit enforcement failed";
#elif defined(__APPLE__)
        case SBX_ERR_NNP:         return "privilege drop failed";
        case SBX_ERR_RULESET:     return "seatbelt profile preparation failed";
        case SBX_ERR_RULE:        return "seatbelt rule configuration failed";
        case SBX_ERR_RESTRICT:    return "seatbelt sandbox_init failed";
        case SBX_ERR_SECCOMP:     return "rlimit enforcement failed";
#else
        case SBX_ERR_NNP:         return "no_new_privs failed";
        case SBX_ERR_RULESET:     return "landlock ruleset creation failed";
        case SBX_ERR_RULE:        return "landlock rule installation failed";
        case SBX_ERR_RESTRICT:    return "landlock restrict_self failed";
        case SBX_ERR_SECCOMP:     return "seccomp filter load failed";
#endif
        case SBX_ERR_UNSUPPORTED: return "kernel sandboxing unavailable";
    }
    return "unknown";
}

} // namespace neuroshell
