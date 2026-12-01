#pragma once
// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// SPDX-License-Identifier: Apache-2.0

#include <iostream>
#include <string>
#include <vector>
#include <thread>
#include <chrono>
#include <atomic>
#include <cstdint>
#include <filesystem>
#include <mutex>
#include "ipc_client.hpp"
#include "python_runtime.hpp"
#include "safe_exec.hpp"
#include <cerrno>

#if defined(_WIN32)
    #define WIN32_LEAN_AND_MEAN
    #include <windows.h>
#else
    #include <unistd.h>
    #include <fcntl.h>
    #include <sys/types.h>
    #include <sys/wait.h>
#endif

namespace NeuroShell::Daemon {

class DaemonManager {
private:
    static inline std::atomic<bool> is_spawning_{false};
    static inline std::mutex spawn_mutex_;

    struct SpawnHandle {
        bool ok = false;
#if defined(_WIN32)
        HANDLE hProcess = nullptr;
        SpawnHandle() = default;
        SpawnHandle(const SpawnHandle&) = delete;
        SpawnHandle& operator=(const SpawnHandle&) = delete;
        SpawnHandle(SpawnHandle&& other) noexcept : ok(other.ok), hProcess(other.hProcess) {
            other.hProcess = nullptr;
        }
        SpawnHandle& operator=(SpawnHandle&& other) noexcept {
            if (this != &other) {
                if (hProcess) CloseHandle(hProcess);
                ok = other.ok;
                hProcess = other.hProcess;
                other.hProcess = nullptr;
            }
            return *this;
        }
        ~SpawnHandle() { if (hProcess) CloseHandle(hProcess); }
        bool ExitedEarly() const {
            return hProcess && WaitForSingleObject(hProcess, 0) == WAIT_OBJECT_0;
        }
#else
        bool ExitedEarly() const { return false; }
#endif
    };

    static SpawnHandle SpawnProcess() {
        SpawnHandle result;
        std::vector<std::string> arguments;
        try { arguments = NeuroShell::Python::Resolve().Module("core.ipc_server"); }
        catch (const std::exception& error) {
            std::cerr << "Python runtime unavailable: " << error.what() << "\n";
            return result;
        }
#if defined(_WIN32)
        // Note: python_runtime.hpp already passes `-X utf8`; avoid mutating process env from background thread.
        std::string command;
        for (const auto& arg : arguments) {
            if (!command.empty()) command += ' ';
            command += neuroshell::safe_exec::QuoteWin(arg);
        }
        int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, command.c_str(), -1, nullptr, 0);
        if (length <= 0) return result;
        std::vector<wchar_t> cmdBuf(static_cast<size_t>(length));
        if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, command.c_str(), -1, cmdBuf.data(), length)) {
            return result;
        }
        std::vector<wchar_t> cmdBufFallback = cmdBuf;

        SECURITY_ATTRIBUTES sa;
        ZeroMemory(&sa, sizeof(sa));
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        HANDLE hNul = CreateFileW(
            L"NUL", GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
            OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL
        );

        if (hNul == INVALID_HANDLE_VALUE) return result;
        STARTUPINFOEXW si;
        PROCESS_INFORMATION pi;
        ZeroMemory(&si, sizeof(si));
        ZeroMemory(&pi, sizeof(pi));
        si.StartupInfo.cb = sizeof(si);
        si.StartupInfo.dwFlags = STARTF_USESHOWWINDOW | STARTF_USESTDHANDLES;
        si.StartupInfo.wShowWindow = SW_HIDE;
        si.StartupInfo.hStdInput = hNul;
        si.StartupInfo.hStdOutput = hNul;
        si.StartupInfo.hStdError = hNul;
        SIZE_T attributeBytes = 0;
        InitializeProcThreadAttributeList(nullptr, 1, 0, &attributeBytes);
        if (attributeBytes == 0) {
            CloseHandle(hNul);
            return result;
        }
        std::vector<uintptr_t> attributes((attributeBytes + sizeof(uintptr_t) - 1) / sizeof(uintptr_t) + 1);
        si.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(attributes.data());
        if (!InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &attributeBytes)) {
            CloseHandle(hNul);
            return result;
        }
        // Whitelist NUL. Inheriting all handles keeps the launcher's redirected
        // stdout/stderr pipes open for the daemon's entire lifetime.
        if (!UpdateProcThreadAttribute(si.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                       &hNul, sizeof(hNul), nullptr, nullptr)) {
            DeleteProcThreadAttributeList(si.lpAttributeList);
            CloseHandle(hNul);
            return result;
        }

        // NOTE: Do NOT combine CREATE_NO_WINDOW with DETACHED_PROCESS (invalid per MSDN).
        // CREATE_NO_WINDOW alone runs python.exe completely hidden with NUL stdio.
        BOOL success = CreateProcessW(
            NULL, cmdBuf.data(), NULL, NULL,
            TRUE,
            CREATE_NO_WINDOW | CREATE_BREAKAWAY_FROM_JOB | EXTENDED_STARTUPINFO_PRESENT, NULL,
            NULL,
            &si.StartupInfo, &pi
        );
        if (!success) {
            // Fallback without CREATE_BREAKAWAY_FROM_JOB using an unmutated command-line buffer.
            success = CreateProcessW(
                NULL, cmdBufFallback.data(), NULL, NULL,
                TRUE,
                CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT, NULL,
                NULL,
                &si.StartupInfo, &pi
            );
        }
        DeleteProcThreadAttributeList(si.lpAttributeList);
        CloseHandle(hNul);
        if (success) {
            CloseHandle(pi.hThread);
            result.ok = true;
            result.hProcess = pi.hProcess;
        }
        return result;
#else
        std::vector<char*> argv;
        argv.reserve(arguments.size() + 1);
        for (const auto& arg : arguments) argv.push_back(const_cast<char*>(arg.c_str()));
        argv.push_back(nullptr);
        long maxFd = sysconf(_SC_OPEN_MAX);
        if (maxFd < 3 || maxFd > 4096) maxFd = 1024;
        pid_t pid = fork();
        if (pid < 0) return result;
        if (pid == 0) {
            if (setsid() < 0) _exit(127);
            pid_t pid2 = fork();
            if (pid2 < 0) _exit(127);
            if (pid2 > 0) _exit(0);

            int devNull = open("/dev/null", O_RDWR);
            if (devNull >= 0) {
                if (devNull != STDIN_FILENO) dup2(devNull, STDIN_FILENO);
                if (devNull != STDOUT_FILENO) dup2(devNull, STDOUT_FILENO);
                if (devNull != STDERR_FILENO) dup2(devNull, STDERR_FILENO);
                if (devNull > STDERR_FILENO) close(devNull);
            }
            for (int fd = 3; fd < static_cast<int>(maxFd); ++fd) {
                close(fd);
            }
            execvp(argv[0], argv.data());
            _exit(1);
        }
        int status = 0;
        pid_t waited;
        do { waited = waitpid(pid, &status, 0); } while (waited < 0 && errno == EINTR);
        result.ok = (waited == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
        return result;
#endif
    }

public:
    static bool EnsureDaemonRunningSync(NeuroShell::IPC::NeuroIPCClient& ipc, int timeoutSeconds = 60) {
        SpawnHandle spawned;
        {
            std::lock_guard<std::mutex> lock(spawn_mutex_);
            if (!ipc.Ping()) {
                spawned = SpawnProcess();
                if (!spawned.ok) return false;
            }
        }

        auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(timeoutSeconds);
        int pollMs = 15;
        while (std::chrono::steady_clock::now() < deadline) {
            auto state = ipc.Readiness();
            if (state == "ready") return true;
            if (state == "failed" || state == "unsupported") {
                std::cerr << (state == "failed" ? "Python module initialization failed\n" :
                    "Python service needs to be restarted with the updated application\n");
                return false;
            }
            if (spawned.ExitedEarly()) {
                // Re-check once in case another competing daemon won the pipe race and is ready.
                if (ipc.Readiness() == "ready") return true;
                std::cerr << "Python daemon exited unexpectedly during startup\n";
                return false;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(pollMs));
            if (pollMs < 100) pollMs = (std::min)(100, pollMs * 2);
        }
        std::cerr << "Python modules did not become ready within the startup deadline\n";
        return false;
    }

    static void EnsureDaemonRunningAsync(NeuroShell::IPC::NeuroIPCClient& ipc) {
        if (is_spawning_.exchange(true)) {
            return;
        }

        auto endpoint = ipc.Endpoint();
        std::thread([endpoint]() {
            // Own the probe: the terminal can close before startup finishes.
            try {
                NeuroShell::IPC::NeuroIPCClient probe(endpoint);
                if (!probe.Ping()) EnsureDaemonRunningSync(probe, 20);
            } catch (...) {}
            is_spawning_.store(false);
        }).detach();
    }
};

} // namespace NeuroShell::Daemon
