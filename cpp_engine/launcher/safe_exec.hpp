// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// Licensed under the Apache License, Version 2.0 (the "License").
//
// SafeExec — injection-proof subprocess primitives for the native host.
//
// Historically the host built shell command lines by string concatenation and
// passed them to system()/popen(). Any user-controlled token (repo names, URLs,
// secrets, SSIDs) could break out of quoting and execute arbitrary commands.
//
// This header provides:
//   * RunCapture(argv)      — fork/exec (posix_spawn-style) with NO shell, captures stdout
//   * RunStatus(argv)       — same, returns exit status only
//   * QuotePosix()/QuoteWin()— last-resort strict quoting when a shell is unavoidable
//   * Validators             — allowlist checks for repo slugs, hosts, filenames
#pragma once

#include <algorithm>
#include <cctype>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace neuroshell::safe_exec {

// ─────────────────────────────────────────────────────────────
// Input validators (allowlist > blocklist)
// ─────────────────────────────────────────────────────────────

// GitHub "owner/repo" slug: alnum, '-', '_', '.', exactly one '/', no leading '-'
inline bool IsValidRepoSlug(const std::string& s) {
    if (s.empty() || s.size() > 140) return false;
    if (s.front() == '-' || s.front() == '/' || s.back() == '/') return false;
    int slashes = 0;
    for (char c : s) {
        if (c == '/') { ++slashes; continue; }
        if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '-' || c == '_' || c == '.')) {
            return false;
        }
    }
    if (slashes != 1) return false;
    if (s.find("..") != std::string::npos) return false;
    return true;
}

// GitHub username / org
inline bool IsValidGitHubUser(const std::string& s) {
    if (s.empty() || s.size() > 39) return false;
    for (char c : s) {
        if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '-')) return false;
    }
    return s.front() != '-' && s.back() != '-';
}

// Hostname / IP for ping-style commands (rejects leading '-' option injection)
inline bool IsValidHost(const std::string& s) {
    if (s.empty() || s.size() > 253 || s.front() == '-') return false;
    for (char c : s) {
        if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '-' || c == '.' || c == ':')) {
            return false;
        }
    }
    return true;
}

// Secret-vault key names ("groq_api_key", ...) — rejects leading '-' option injection
inline bool IsValidVaultKey(const std::string& s) {
    if (s.empty() || s.size() > 64 || s.front() == '-') return false;
    for (char c : s) {
        if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '-' || c == '_' || c == '.')) {
            return false;
        }
    }
    return true;
}

// ─────────────────────────────────────────────────────────────
// Strict shell quoting (only for cases where a shell is required)
// ─────────────────────────────────────────────────────────────

inline std::string QuotePosix(const std::string& arg) {
    // Wrap in single quotes; embedded single quotes become '\''
    std::string out = "'";
    for (char c : arg) {
        if (c == '\'') out += "'\\''";
        else out += c;
    }
    out += "'";
    return out;
}

inline std::string QuoteWin(const std::string& arg) {
    // Standard MSVC CommandLineToArgvW-compatible quoting
    if (!arg.empty() && arg.find_first_of(" \t\r\n\"^&|<>()%!") == std::string::npos) return arg;
    std::string out = "\"";
    size_t backslashes = 0;
    for (char c : arg) {
        if (c == '\\') { ++backslashes; continue; }
        if (c == '"') {
            out.append(backslashes * 2 + 1, '\\');
            out += '"';
            backslashes = 0;
            continue;
        }
        out.append(backslashes, '\\');
        backslashes = 0;
        out += c;
    }
    out.append(backslashes * 2, '\\');
    out += "\"";
    return out;
}

struct ExecCaptureResult {
    int exit_code = -1;
    bool spawned = false;
    std::string output;   // combined stdout (stderr suppressed unless merge_stderr)
};

// ─────────────────────────────────────────────────────────────
// No-shell argv execution with stdout capture (deadlock-free, UTF-8 safe)
// ─────────────────────────────────────────────────────────────
inline ExecCaptureResult RunCapture(const std::vector<std::string>& argv,
                                    const std::string& stdin_data = "",
                                    bool merge_stderr = false,
                                    size_t max_output = 4 * 1024 * 1024) {
    ExecCaptureResult res;
    if (argv.empty()) return res;
    for (const auto& a : argv) {
        if (a.find('\0') != std::string::npos) return res;
    }

#if defined(_WIN32)
    // Build a properly-quoted UTF-8 command line and convert to UTF-16 for CreateProcessW.
    std::string cmdline;
    for (size_t i = 0; i < argv.size(); ++i) {
        if (i) cmdline += ' ';
        cmdline += QuoteWin(argv[i]);
    }
    int wideLen = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, cmdline.c_str(), -1, nullptr, 0);
    if (wideLen <= 0) return res;
    std::vector<wchar_t> wbuf(static_cast<size_t>(wideLen));
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, cmdline.c_str(), -1, wbuf.data(), wideLen)) {
        return res;
    }

    SECURITY_ATTRIBUTES sa{ sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE };
    HANDLE outR = nullptr, outW = nullptr, inR = nullptr, inW = nullptr, hNul = INVALID_HANDLE_VALUE;
    if (!CreatePipe(&outR, &outW, &sa, 0)) return res;
    SetHandleInformation(outR, HANDLE_FLAG_INHERIT, 0);
    if (!stdin_data.empty()) {
        if (!CreatePipe(&inR, &inW, &sa, 0)) {
            CloseHandle(outR);
            CloseHandle(outW);
            return res;
        }
        SetHandleInformation(inW, HANDLE_FLAG_INHERIT, 0);
    }
    if (!inR || !merge_stderr) {
        hNul = CreateFileW(
            L"NUL", GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
            OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr
        );
        if (hNul == INVALID_HANDLE_VALUE) {
            CloseHandle(outR);
            CloseHandle(outW);
            if (inR) CloseHandle(inR);
            if (inW) CloseHandle(inW);
            return res;
        }
    }

    std::vector<HANDLE> inheritHandles;
    inheritHandles.push_back(outW);
    if (inR) inheritHandles.push_back(inR);
    if (hNul != INVALID_HANDLE_VALUE) inheritHandles.push_back(hNul);

    STARTUPINFOEXW si{};
    si.StartupInfo.cb = sizeof(si);
    si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    si.StartupInfo.hStdOutput = outW;
    si.StartupInfo.hStdError = merge_stderr ? outW : hNul;
    si.StartupInfo.hStdInput = inR ? inR : hNul;

    SIZE_T attrBytes = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &attrBytes);
    std::vector<uintptr_t> attrStorage((attrBytes + sizeof(uintptr_t) - 1) / sizeof(uintptr_t) + 1);
    bool attrReady = false;
    if (attrBytes > 0) {
        si.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(attrStorage.data());
        if (InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &attrBytes) &&
            UpdateProcThreadAttribute(si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                      inheritHandles.data(), inheritHandles.size() * sizeof(HANDLE),
                                      nullptr, nullptr)) {
            attrReady = true;
        } else {
            si.lpAttributeList = nullptr;
        }
    }

    PROCESS_INFORMATION pi{};
    DWORD flags = CREATE_NO_WINDOW | (attrReady ? EXTENDED_STARTUPINFO_PRESENT : 0);
    BOOL ok = CreateProcessW(nullptr, wbuf.data(), nullptr, nullptr, TRUE,
                             flags, nullptr, nullptr, &si.StartupInfo, &pi);
    if (attrReady) DeleteProcThreadAttributeList(si.lpAttributeList);
    CloseHandle(outW);
    if (inR) CloseHandle(inR);
    if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);

    if (!ok) {
        CloseHandle(outR);
        if (inW) CloseHandle(inW);
        return res;
    }
    res.spawned = true;

    // Write stdin asynchronously on a worker thread so large stdin + stdout cannot deadlock.
    std::thread stdinWriter;
    if (inW) {
        stdinWriter = std::thread([inW, &stdin_data]() {
            size_t off = 0;
            while (off < stdin_data.size()) {
                DWORD chunkLen = static_cast<DWORD>((std::min)(stdin_data.size() - off, static_cast<size_t>(65536)));
                DWORD written = 0;
                if (!WriteFile(inW, stdin_data.data() + off, chunkLen, &written, nullptr) || written == 0) {
                    break;
                }
                off += static_cast<size_t>(written);
            }
            CloseHandle(inW);
        });
    }

    char chunk[4096];
    DWORD n = 0;
    while (ReadFile(outR, chunk, sizeof(chunk), &n, nullptr) && n > 0) {
        if (res.output.size() < max_output) {
            size_t take = (std::min)(static_cast<size_t>(n), max_output - res.output.size());
            res.output.append(chunk, take);
        }
    }
    CloseHandle(outR);
    if (stdinWriter.joinable()) stdinWriter.join();

    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    res.exit_code = static_cast<int>(code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
#else
    auto setCloexec = [](int fd) {
        if (fd >= 0) fcntl(fd, F_SETFD, fcntl(fd, F_GETFD) | FD_CLOEXEC);
    };

    int outPipe[2] = { -1, -1 };
    int inPipe[2]  = { -1, -1 };
    if (pipe(outPipe) != 0) return res;
    setCloexec(outPipe[0]);
    setCloexec(outPipe[1]);
    if (!stdin_data.empty()) {
        if (pipe(inPipe) != 0) {
            close(outPipe[0]); close(outPipe[1]);
            return res;
        }
        setCloexec(inPipe[0]);
        setCloexec(inPipe[1]);
    }

    // Pre-build argv BEFORE fork() so child never allocates heap memory post-fork.
    std::vector<char*> cargv;
    cargv.reserve(argv.size() + 1);
    for (const auto& a : argv) cargv.push_back(const_cast<char*>(a.c_str()));
    cargv.push_back(nullptr);

    pid_t pid = fork();
    if (pid < 0) {
        close(outPipe[0]); close(outPipe[1]);
        if (inPipe[0] >= 0) { close(inPipe[0]); close(inPipe[1]); }
        return res;
    }

    if (pid == 0) {
        // Child: async-signal-safe setup only (no heap allocation).
        if (outPipe[0] >= 0) close(outPipe[0]);
        if (outPipe[1] != STDOUT_FILENO) dup2(outPipe[1], STDOUT_FILENO);
        if (merge_stderr) {
            if (outPipe[1] != STDERR_FILENO) dup2(outPipe[1], STDERR_FILENO);
        } else {
            int devnull = open("/dev/null", O_WRONLY);
            if (devnull >= 0) {
                if (devnull != STDERR_FILENO) dup2(devnull, STDERR_FILENO);
                if (devnull > STDERR_FILENO) close(devnull);
            }
        }
        if (outPipe[1] > STDERR_FILENO) close(outPipe[1]);

        if (inPipe[0] >= 0) {
            if (inPipe[1] >= 0) close(inPipe[1]);
            if (inPipe[0] != STDIN_FILENO) dup2(inPipe[0], STDIN_FILENO);
            if (inPipe[0] > STDERR_FILENO) close(inPipe[0]);
        } else {
            int devnull = open("/dev/null", O_RDONLY);
            if (devnull >= 0) {
                if (devnull != STDIN_FILENO) dup2(devnull, STDIN_FILENO);
                if (devnull > STDERR_FILENO) close(devnull);
            }
        }

        execvp(cargv[0], cargv.data());
        _exit(127);
    }

    close(outPipe[1]);
    res.spawned = true;
    if (inPipe[0] >= 0) close(inPipe[0]);

    // Block SIGPIPE on this thread while writing to child stdin so early exit never kills host.
    sigset_t pipeMask, oldMask;
    sigemptyset(&pipeMask);
    sigaddset(&pipeMask, SIGPIPE);
    bool pipeBlocked = (pthread_sigmask(SIG_BLOCK, &pipeMask, &oldMask) == 0);
    bool wasBlocked = pipeBlocked && sigismember(&oldMask, SIGPIPE);

    fcntl(outPipe[0], F_SETFL, fcntl(outPipe[0], F_GETFL) | O_NONBLOCK);
    if (inPipe[1] >= 0) {
        fcntl(inPipe[1], F_SETFL, fcntl(inPipe[1], F_GETFL) | O_NONBLOCK);
    }

    size_t writeOff = 0;
    int readFd = outPipe[0];
    int writeFd = inPipe[1];
    char chunk[4096];

    while (readFd >= 0 || writeFd >= 0) {
        struct pollfd fds[2];
        nfds_t nfds = 0;
        int readIdx = -1, writeIdx = -1;
        if (readFd >= 0) {
            readIdx = static_cast<int>(nfds);
            fds[nfds++] = { readFd, POLLIN, 0 };
        }
        if (writeFd >= 0) {
            writeIdx = static_cast<int>(nfds);
            fds[nfds++] = { writeFd, POLLOUT, 0 };
        }
        int pr = poll(fds, nfds, -1);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (writeIdx >= 0 && (fds[writeIdx].revents & (POLLOUT | POLLERR | POLLHUP))) {
            ssize_t w = write(writeFd, stdin_data.data() + writeOff, stdin_data.size() - writeOff);
            if (w > 0) {
                writeOff += static_cast<size_t>(w);
                if (writeOff >= stdin_data.size()) {
                    close(writeFd);
                    writeFd = -1;
                }
            } else if (w < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) {
                // retry on next poll
            } else {
                close(writeFd);
                writeFd = -1;
            }
        }
        if (readIdx >= 0 && (fds[readIdx].revents & (POLLIN | POLLERR | POLLHUP))) {
            ssize_t n = read(readFd, chunk, sizeof(chunk));
            if (n > 0) {
                if (res.output.size() < max_output) {
                    size_t take = (std::min)(static_cast<size_t>(n), max_output - res.output.size());
                    res.output.append(chunk, take);
                }
            } else if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) {
                // retry on next poll
            } else {
                close(readFd);
                readFd = -1;
            }
        }
    }
    if (readFd >= 0) close(readFd);
    if (writeFd >= 0) close(writeFd);

    if (pipeBlocked) {
        if (!wasBlocked) {
            sigset_t pending;
            if (sigpending(&pending) == 0 && sigismember(&pending, SIGPIPE)) {
                int sig = 0;
                sigwait(&pipeMask, &sig);
            }
        }
        pthread_sigmask(SIG_SETMASK, &oldMask, nullptr);
    }

    int status = 0;
    pid_t waited = -1;
    do { waited = waitpid(pid, &status, 0); } while (waited < 0 && errno == EINTR);
    if (waited == pid) {
        if (WIFEXITED(status)) res.exit_code = WEXITSTATUS(status);
        else if (WIFSIGNALED(status)) res.exit_code = 128 + WTERMSIG(status);
        else res.exit_code = 1;
    }
#endif
    return res;
}

inline int RunStatus(const std::vector<std::string>& argv, const std::string& stdin_data = "") {
    return RunCapture(argv, stdin_data, /*merge_stderr=*/false, /*max_output=*/64 * 1024).exit_code;
}

// Trim helper shared by callers
inline std::string Trim(const std::string& s) {
    size_t b = s.find_first_not_of(" \t\r\n");
    if (b == std::string::npos) return "";
    size_t e = s.find_last_not_of(" \t\r\n");
    return s.substr(b, e - b + 1);
}

} // namespace neuroshell::safe_exec
