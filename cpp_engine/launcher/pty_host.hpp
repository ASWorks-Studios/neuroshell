#pragma once
// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// SPDX-License-Identifier: Apache-2.0

#include <iostream>
#include <string>
#include <vector>
#include <functional>
#include <atomic>
#include <thread>
#include <cerrno>
#include <algorithm>
#include "safe_exec.hpp"

#if !defined(_WIN32)
    #include <poll.h>
#endif

#if defined(_WIN32)
    #define WIN32_LEAN_AND_MEAN
    #include <windows.h>
    #include <process.h>
#else
    #include <termios.h>
    #include <unistd.h>
    #include <sys/ioctl.h>
    #include <sys/wait.h>
    #include <sys/types.h>
    #if defined(__APPLE__)
        #include <util.h>
    #elif defined(__linux__)
        #include <pty.h>
    #endif
#endif

namespace NeuroShell::PTY {

class PseudoTerminalHost {
private:
#if defined(_WIN32)
    HPCON hPC = INVALID_HANDLE_VALUE;
    HANDLE hPipeInRead = INVALID_HANDLE_VALUE;
    HANDLE hPipeInWrite = INVALID_HANDLE_VALUE;
    HANDLE hPipeOutRead = INVALID_HANDLE_VALUE;
    HANDLE hPipeOutWrite = INVALID_HANDLE_VALUE;
    PROCESS_INFORMATION pi = { 0 };
#else
    int masterFd = -1;
    pid_t childPid = -1;
#endif
    std::atomic<bool> isRunning{ false };

public:
    PseudoTerminalHost() = default;
    ~PseudoTerminalHost() { Cleanup(); }

    bool SpawnArgv(const std::vector<std::string>& argv, short cols, short rows) {
        if (argv.empty() || argv[0].empty()) return false;
        for (const auto& arg : argv) if (arg.find('\0') != std::string::npos) return false;
        return Spawn("", cols, rows, &argv);
    }

    bool Spawn(const std::string& command, short cols, short rows,
               const std::vector<std::string>* literalArgv = nullptr) {
        if (isRunning || cols <= 0 || rows <= 0 || command.find('\0') != std::string::npos) return false;
        if (literalArgv) {
            if (literalArgv->empty() || (*literalArgv)[0].empty()) return false;
            for (const auto& arg : *literalArgv) if (arg.find('\0') != std::string::npos) return false;
        }
#if defined(_WIN32)
        // 1. Create I/O Pipes
        if (!CreatePipe(&hPipeInRead, &hPipeInWrite, NULL, 0)) return false;
        if (!CreatePipe(&hPipeOutRead, &hPipeOutWrite, NULL, 0)) {
            Cleanup(); return false;
        }

        // 2. Initialize Windows ConPTY
        COORD size = { cols, rows };
        HRESULT hr = CreatePseudoConsole(size, hPipeInRead, hPipeOutWrite, 0, &hPC);
        if (FAILED(hr)) {
            hPC = INVALID_HANDLE_VALUE;
            Cleanup(); return false;
        }

        // Clean parent copies of child handles
        CloseHandle(hPipeInRead); hPipeInRead = INVALID_HANDLE_VALUE;
        CloseHandle(hPipeOutWrite); hPipeOutWrite = INVALID_HANDLE_VALUE;

        // 3. Configure Extended Process Startup Info
        SIZE_T bytesRequired = 0;
        InitializeProcThreadAttributeList(NULL, 1, 0, &bytesRequired);
        std::vector<BYTE> attrList(bytesRequired);
        PPROC_THREAD_ATTRIBUTE_LIST pAttrList = reinterpret_cast<PPROC_THREAD_ATTRIBUTE_LIST>(attrList.data());
        if (!InitializeProcThreadAttributeList(pAttrList, 1, 0, &bytesRequired)) {
            ClosePseudoConsole(hPC); hPC = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeInWrite); hPipeInWrite = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeOutRead); hPipeOutRead = INVALID_HANDLE_VALUE;
            return false;
        }

        if (!UpdateProcThreadAttribute(
                pAttrList, 0,
                PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                hPC, sizeof(HPCON), NULL, NULL)) {
            DeleteProcThreadAttributeList(pAttrList);
            ClosePseudoConsole(hPC); hPC = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeInWrite); hPipeInWrite = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeOutRead); hPipeOutRead = INVALID_HANDLE_VALUE;
            return false;
        }

        STARTUPINFOEXW siex = { 0 };
        siex.StartupInfo.cb = sizeof(STARTUPINFOEXW);
        // Explicit console standard-handle selection prevents the Python venv
        // redirector from forwarding the caller's redirected pipes past ConPTY.
        siex.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
        siex.lpAttributeList = pAttrList;

        std::string processCommand;
        if (literalArgv) {
            for (const auto& arg : *literalArgv) {
                if (!processCommand.empty()) processCommand += ' ';
                processCommand += neuroshell::safe_exec::QuoteWin(arg);
            }
        } else {
            processCommand = "cmd.exe /d /s /c \"" + command + "\"";
        }
        int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, processCommand.c_str(), -1, nullptr, 0);
        if (!length) {
            DeleteProcThreadAttributeList(pAttrList);
            Cleanup(); return false;
        }
        std::vector<wchar_t> cmdBuf(static_cast<size_t>(length));
        MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, processCommand.c_str(), -1, cmdBuf.data(), length);

        BOOL success = CreateProcessW(
            NULL, cmdBuf.data(), NULL, NULL, FALSE,
            EXTENDED_STARTUPINFO_PRESENT,
            NULL, NULL, &siex.StartupInfo, &pi
        );

        DeleteProcThreadAttributeList(pAttrList);

        if (!success) {
            ClosePseudoConsole(hPC); hPC = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeInWrite); hPipeInWrite = INVALID_HANDLE_VALUE;
            CloseHandle(hPipeOutRead); hPipeOutRead = INVALID_HANDLE_VALUE;
            return false;
        }

        isRunning = true;
        return true;
#else
        std::vector<char*> argv;
        if (literalArgv) {
            for (const auto& arg : *literalArgv) argv.push_back(const_cast<char*>(arg.c_str()));
            argv.push_back(nullptr);
        }
        struct winsize ws = { (unsigned short)rows, (unsigned short)cols, 0, 0 };
        childPid = forkpty(&masterFd, NULL, NULL, &ws);

        if (childPid < 0) return false;

        if (childPid == 0) {
            if (literalArgv) {
                execvp(argv[0], argv.data());
                _exit(127);
            }
            const char* shell = getenv("SHELL");
            if (!shell) shell = "/bin/bash";
            execlp(shell, shell, "-c", command.c_str(), (char*)NULL);
            _exit(127);
        }

        isRunning = true;
        return true;
#endif
    }

    void Resize(short cols, short rows) {
#if defined(_WIN32)
        if (hPC != INVALID_HANDLE_VALUE) {
            COORD size = { cols, rows };
            ResizePseudoConsole(hPC, size);
        }
#else
        if (masterFd >= 0) {
            struct winsize ws = { (unsigned short)rows, (unsigned short)cols, 0, 0 };
            ioctl(masterFd, TIOCSWINSZ, &ws);
        }
#endif
    }

    bool IsActive() const { return isRunning.load(); }

    void WriteInput(const char* data, size_t len) {
#if defined(_WIN32)
        if (hPipeInWrite != INVALID_HANDLE_VALUE) {
            size_t offset = 0;
            while (offset < len) {
                DWORD written = 0;
                DWORD count = static_cast<DWORD>(std::min<size_t>(len - offset, MAXDWORD));
                if (!WriteFile(hPipeInWrite, data + offset, count, &written, NULL) || written == 0) break;
                offset += written;
            }
        }
#else
        if (masterFd >= 0) {
            size_t off = 0;
            while (off < len) {
                ssize_t n = write(masterFd, data + off, len - off);
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) break; // child gone / EIO — stop forwarding
                off += (size_t)n;
            }
        }
#endif
    }

    void WriteInput(const std::string& data) {
        WriteInput(data.data(), data.size());
    }

    void StreamOutput(std::function<void(const char*, size_t)> onData) {
        char buffer[8192];
#if defined(_WIN32)
        DWORD bytesRead = 0;
        while (ReadFile(hPipeOutRead, buffer, sizeof(buffer), &bytesRead, NULL) && bytesRead > 0) {
            onData(buffer, bytesRead);
        }
#else
        ssize_t n = 0;
        while ((n = read(masterFd, buffer, sizeof(buffer))) > 0) {
            onData(buffer, (size_t)n);
        }
#endif
    }

    // Forward local stdin keystrokes into the child PTY until the child exits.
    // Without this pump, full-screen apps (vim, htop, ssh) rendered but never
    // received input — the terminal appeared frozen.
#if defined(_WIN32)
    static std::string EncodeKey(const KEY_EVENT_RECORD& key, wchar_t& pendingSurrogate) {
        if (!key.bKeyDown) return "";
        std::string encoded;
        wchar_t character = key.uChar.UnicodeChar;
        if (character) {
            if (character >= 0xD800 && character <= 0xDBFF) {
                pendingSurrogate = character; return "";
            }
            wchar_t text[2] = {character, 0};
            int units = 1;
            if (pendingSurrogate && character >= 0xDC00 && character <= 0xDFFF) {
                text[0] = pendingSurrogate; text[1] = character; units = 2;
            }
            pendingSurrogate = 0;
            char bytes[8];
            int count = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text, units, bytes, sizeof(bytes), nullptr, nullptr);
            if (count > 0) encoded.assign(bytes, static_cast<size_t>(count));
            const bool altGr = (key.dwControlKeyState & RIGHT_ALT_PRESSED) && (key.dwControlKeyState & LEFT_CTRL_PRESSED);
            if (!altGr && (key.dwControlKeyState & (LEFT_ALT_PRESSED | RIGHT_ALT_PRESSED))) encoded.insert(0, "\x1b");
        } else {
            switch (key.wVirtualKeyCode) {
                case VK_UP: encoded = "\x1b[A"; break;
                case VK_DOWN: encoded = "\x1b[B"; break;
                case VK_RIGHT: encoded = "\x1b[C"; break;
                case VK_LEFT: encoded = "\x1b[D"; break;
                case VK_HOME: encoded = "\x1b[H"; break;
                case VK_END: encoded = "\x1b[F"; break;
                case VK_INSERT: encoded = "\x1b[2~"; break;
                case VK_DELETE: encoded = "\x1b[3~"; break;
                case VK_PRIOR: encoded = "\x1b[5~"; break;
                case VK_NEXT: encoded = "\x1b[6~"; break;
            }
        }
        std::string repeated;
        for (WORD count = 0; count < key.wRepeatCount; ++count) repeated += encoded;
        return repeated;
    }
#endif
    void PumpStdinLoop() {
#if defined(_WIN32)
        HANDLE hStdin = GetStdHandle(STD_INPUT_HANDLE);
        if (hStdin == INVALID_HANDLE_VALUE || hStdin == NULL) return;
        // Avoid 100% CPU busy-spin when stdin is redirected from a pipe or file.
        DWORD conMode = 0;
        if (GetFileType(hStdin) != FILE_TYPE_CHAR || !GetConsoleMode(hStdin, &conMode)) return;
        wchar_t pendingSurrogate = 0;
        while (isRunning.load()) {
            DWORD waitRes = WaitForSingleObject(hStdin, 50);
            if (waitRes != WAIT_OBJECT_0) continue;

            INPUT_RECORD records[64];
            DWORD count = 0;
            if (!PeekConsoleInputW(hStdin, records, 64, &count)) break;
            if (count == 0) continue;

            DWORD readCount = 0;
            if (!ReadConsoleInputW(hStdin, records, 64, &readCount)) break;

            for (DWORD i = 0; i < readCount; ++i) {
                if (records[i].EventType == KEY_EVENT)
                    WriteInput(EncodeKey(records[i].Event.KeyEvent, pendingSurrogate));
            }
        }
#else
        if (!isatty(STDIN_FILENO)) return;
        char buf[512];
        while (isRunning.load()) {
            struct pollfd pfd = { STDIN_FILENO, POLLIN, 0 };
            int pr = poll(&pfd, 1, 50);
            if (pr <= 0) continue;
            if (pfd.revents & (POLLHUP | POLLERR | POLLNVAL)) break;
            ssize_t n = read(STDIN_FILENO, buf, sizeof(buf));
            if (n <= 0) break;
            WriteInput(buf, (size_t)n);
        }
#endif
    }

    int WaitForExit() {
        int exitCode = 0;
#if defined(_WIN32)
        if (pi.hProcess != INVALID_HANDLE_VALUE && pi.hProcess != NULL) {
            DWORD wait = WaitForSingleObject(pi.hProcess, INFINITE);
            DWORD dwCode = 1;
            exitCode = (wait == WAIT_OBJECT_0 && GetExitCodeProcess(pi.hProcess, &dwCode)) ? (int)dwCode : 1;
            CloseHandle(pi.hProcess);
            CloseHandle(pi.hThread);
            pi.hProcess = NULL;
            pi.hThread = NULL;
        }
#else
        if (childPid > 0) {
            int status = 0;
            pid_t waited;
            do { waited = waitpid(childPid, &status, 0); } while (waited < 0 && errno == EINTR);
            if (waited < 0) exitCode = 1;
            else if (WIFEXITED(status)) exitCode = WEXITSTATUS(status);
            else if (WIFSIGNALED(status)) exitCode = 128 + WTERMSIG(status);
            else exitCode = 1;
            childPid = -1;
        }
#endif
        Cleanup();
        return exitCode;
    }

    void Cleanup() {
        isRunning = false;
#if defined(_WIN32)
        if (hPipeInRead != INVALID_HANDLE_VALUE) { CloseHandle(hPipeInRead); hPipeInRead = INVALID_HANDLE_VALUE; }
        if (hPipeOutWrite != INVALID_HANDLE_VALUE) { CloseHandle(hPipeOutWrite); hPipeOutWrite = INVALID_HANDLE_VALUE; }
        if (hPipeInWrite != INVALID_HANDLE_VALUE) { CloseHandle(hPipeInWrite); hPipeInWrite = INVALID_HANDLE_VALUE; }
        // Close output read end before or alongside ClosePseudoConsole so ConPTY does not block waiting on full buffer.
        if (hPipeOutRead != INVALID_HANDLE_VALUE) { CloseHandle(hPipeOutRead); hPipeOutRead = INVALID_HANDLE_VALUE; }
        if (hPC != INVALID_HANDLE_VALUE) { ClosePseudoConsole(hPC); hPC = INVALID_HANDLE_VALUE; }
        if (pi.hProcess != INVALID_HANDLE_VALUE && pi.hProcess != NULL) { CloseHandle(pi.hProcess); pi.hProcess = NULL; }
        if (pi.hThread != INVALID_HANDLE_VALUE && pi.hThread != NULL) { CloseHandle(pi.hThread); pi.hThread = NULL; }
#else
        if (masterFd >= 0) { close(masterFd); masterFd = -1; }
#endif
    }
};

} // namespace NeuroShell::PTY
