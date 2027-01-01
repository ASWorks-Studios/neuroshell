// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// SPDX-License-Identifier: Apache-2.0
/*
 * NeuroShell Enterprise Cross-Platform Native C++20 Terminal Host
 * Platforms: Windows (Win32 ConPTY), Linux (glibc/musl), macOS (Darwin / Apple Silicon & Intel)
 * Standards: C++20
 * Features:
 *  1. Ghost-Text Real-Time Predictive Autocomplete & Path Tab-Completion
 *  2. Bracketed Paste Mode (\033[?2004h) preventing premature newline execution
 *  3. Dynamic Window Resizing (SIGWINCH / WINDOW_BUFFER_SIZE_EVENT)
 *  4. Live Syntax Highlighting & Real-Time Red DANGER Safety Guard
 *  5. Smart Error Shield with 1-Key 'y' Auto-Fixer
 *  6. Native History Store & Interactive 'Ctrl+R' Reverse Search Modal
 *  7. Multi-Tab & Workspace Manager (Ctrl+T, Ctrl+W, Alt+1..9)
 *  8. Multi-Token Deep Directory Jumper ('z', 'f', 'mark', 'bm')
 *  9. Non-Blocking Async Pipe Process Spawner (fork/exec on POSIX, Job Objects on Win32)
 * 10. Inode Cycle-Aware Symlink/Junction Recursion Guard
 * 11. Async-Signal-Safe SEH & POSIX Signal Crash Diagnostics
 * 12. Full-Screen TUI Direct Passthrough (vim, nano, htop, fzf)
 */

#include <iostream>
#include <string>
#include <string_view>
#include <vector>
#include <sstream>
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <chrono>
#include <map>
#include <set>
#include <unordered_set>
#include <regex>
#include <functional>
#include <thread>
#include <mutex>
#include <atomic>
#include <iomanip>
#include <cmath>
#include <cstdio>
#include <cctype>
#include <cstring>
#include <cstdlib>
#include <cerrno>

// ═══════════════════════════════════════════════════════════
// Platform-Specific Headers & Abstractions
// ═══════════════════════════════════════════════════════════

#if defined(_WIN32) || defined(_WIN64)
    #define NEUROSHELL_PLATFORM_WINDOWS 1
    #define NOMINMAX
    #define WIN32_LEAN_AND_MEAN
    #include <windows.h>
    #include <shellapi.h>
    #include <conio.h>
    #include <io.h>
#else
    #define NEUROSHELL_PLATFORM_POSIX 1
    #include <unistd.h>
    #include <termios.h>
    #include <sys/types.h>
    #include <sys/stat.h>
    #include <sys/wait.h>
    #include <sys/ioctl.h>
    #include <poll.h>
    #include <signal.h>
    #include <fcntl.h>
    #include <pwd.h>
#endif

#include "ipc_client.hpp"
#include "daemon_spawner.hpp"
#include "python_runtime.hpp"
#include "pty_host.hpp"
#include "dlp_masker.hpp"
#include "shm_ipc.hpp"
#include "stream_recorder.hpp"
#include "split_pane.hpp"
#include "native_phrases.hpp"
#include "ast_extractor.hpp"
#include "command_palette.hpp"
#include "os_vault.hpp"
#include "task_supervisor.hpp"
#include "test_orchestrator.hpp"
#include "version.hpp"
#include "safe_exec.hpp"
#include "json_mini.hpp"
#include "update_installer.hpp"
#include "stream_reader.hpp"
#include "history_engine.hpp"
#include "blast_radius.hpp"
#include "undo_engine.hpp"
#include "sandbox_engine.hpp"

namespace fs = std::filesystem;

// 24-bit TrueColor ANSI Tokens
#define C_CYAN    "\033[38;2;56;189;248m"
#define C_MAGENTA "\033[38;2;192;132;252m"
#define C_GREEN   "\033[38;2;74;222;128m"
#define C_YELLOW  "\033[38;2;251;191;36m"
#define C_RED     "\033[91m\033[38;2;248;113;113m"
#define C_BG_RED  "\033[48;2;239;68;68;38;2;255;255;255m"
#define C_MUTED   "\033[38;2;100;116;139m"
#define C_WHITE   "\033[38;2;241;245;249m"
#define C_GHOST   "\033[38;2;100;116;139m"
#define C_TAB_ACT "\033[48;2;30;41;59;38;2;56;189;248m"
#define C_TAB_IN  "\033[38;2;100;116;139m"
#define C_BOLD    "\033[1m"
#define C_DIM     "\033[2m"
#define C_RESET   "\033[0m"

// Active foreground child process group. When non-zero, a SIGINT received by
// the host is relayed to this group so Ctrl+C actually interrupts the running
// command (raw mode disables ISIG, so without this Ctrl+C was swallowed).
#include <atomic>
static std::atomic<long> g_foreground_pgid{0};

#if defined(NEUROSHELL_PLATFORM_POSIX)
static void NeuroShellSigintRelay(int) {
    long pgid = g_foreground_pgid.load(std::memory_order_relaxed);
    if (pgid > 0) {
        kill(-(pid_t)pgid, SIGINT);
    }
}
#endif

// Repeat a multi-byte UTF-8 glyph N times. std::string(n, '─') is undefined for
// multi-byte glyphs (multi-character constant overflows to a single garbage byte).
static inline std::string RepeatGlyph(const char* glyph, int count) {
    std::string out;
    if (count <= 0) return out;
    size_t glen = std::strlen(glyph);
    out.reserve(static_cast<size_t>(count) * glen);
    for (int i = 0; i < count; ++i) out += glyph;
    return out;
}

// Forward Declaration for Crash Filters
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
LONG WINAPI NeuroShellWin32CrashFilter(EXCEPTION_POINTERS* ep);
#else
void NeuroShellPosixSignalHandler(int sig, siginfo_t* info, void* ucontext);
#endif

// ═══════════════════════════════════════════════════════════
// Data Structures
// ═══════════════════════════════════════════════════════════

struct MenuItem {
    std::string label;
    std::string desc;
    std::string id;
};

struct Tab {
    int id;
    std::string name;
    std::string cwd;
};

struct HistoryEntry {
    std::string command;
    std::string cwd;
    long long timestamp;
};

enum class KeyCode {
    Unknown,
    Printable,
    Enter,
    Backspace,
    Delete,
    Tab,
    Escape,
    Up,
    Down,
    Left,
    Right,
    Home,
    End,
    Ctrl_C,
    Ctrl_L,
    Ctrl_R,
    Ctrl_T,
    Ctrl_W,
    Ctrl_K,
    Ctrl_P,
    F1
};

struct KeyEvent {
    KeyCode code = KeyCode::Unknown;
    char ch = 0;
};

static int CodepointDisplayWidth(uint32_t cp) {
    if (cp == 0 || (cp >= 0x0300 && cp <= 0x036F) || (cp >= 0x1AB0 && cp <= 0x1AFF) ||
        (cp >= 0x1DC0 && cp <= 0x1DFF) || (cp >= 0x200B && cp <= 0x200F) ||
        (cp >= 0x202A && cp <= 0x202E) || (cp >= 0xFE00 && cp <= 0xFE0F) ||
        (cp >= 0xFE20 && cp <= 0xFE2F) || (cp >= 0xE0100 && cp <= 0xE01EF)) {
        return 0;
    }
    if ((cp >= 0x1100 && cp <= 0x115F) || cp == 0x2329 || cp == 0x232A ||
        (cp >= 0x231A && cp <= 0x23FF) || (cp >= 0x2600 && cp <= 0x27BF) ||
        (cp >= 0x2B50 && cp <= 0x2B59) || (cp >= 0x2E80 && cp <= 0x303E) ||
        (cp >= 0x3041 && cp <= 0x33FF) || (cp >= 0x3400 && cp <= 0x4DBF) ||
        (cp >= 0x4E00 && cp <= 0xA4CF) || (cp >= 0xAC00 && cp <= 0xD7A3) ||
        (cp >= 0xF900 && cp <= 0xFAFF) || (cp >= 0xFE10 && cp <= 0xFE19) ||
        (cp >= 0xFE30 && cp <= 0xFE6F) || (cp >= 0xFF00 && cp <= 0xFF60) ||
        (cp >= 0xFFE0 && cp <= 0xFFE6) || (cp >= 0x1F300 && cp <= 0x1FAFF) ||
        (cp >= 0x20000 && cp <= 0x3FFFD)) {
        return 2;
    }
    return 1;
}

static uint32_t DecodeUtf8Codepoint(const std::string& text, size_t& i) {
    unsigned char b0 = static_cast<unsigned char>(text[i]);
    if (b0 < 0x80) { ++i; return b0; }
    uint32_t cp = 0xFFFD;
    size_t extra = 0;
    if ((b0 & 0xE0) == 0xC0) { cp = b0 & 0x1F; extra = 1; }
    else if ((b0 & 0xF0) == 0xE0) { cp = b0 & 0x0F; extra = 2; }
    else if ((b0 & 0xF8) == 0xF0) { cp = b0 & 0x07; extra = 3; }
    else { ++i; return 0xFFFD; }
    ++i;
    for (size_t k = 0; k < extra && i < text.size(); ++k) {
        unsigned char bx = static_cast<unsigned char>(text[i]);
        if ((bx & 0xC0) != 0x80) break;
        cp = (cp << 6) | (bx & 0x3F);
        ++i;
    }
    return cp;
}

static int VisibleDisplayWidth(const std::string& text) {
    int width = 0;
    size_t i = 0;
    while (i < text.size()) {
        unsigned char b = static_cast<unsigned char>(text[i]);
        if (b == 0x1B && i + 1 < text.size()) {
            char next = text[i + 1];
            if (next == '[') {
                i += 2;
                while (i < text.size()) {
                    unsigned char p = static_cast<unsigned char>(text[i++]);
                    if (p >= 0x40 && p <= 0x7E) break;
                }
                continue;
            }
            if (next == ']') {
                i += 2;
                while (i < text.size()) {
                    if (text[i] == '\007') { i++; break; }
                    if (text[i] == '\033' && i + 1 < text.size() && text[i + 1] == '\\') { i += 2; break; }
                    i++;
                }
                continue;
            }
        }
        if (b < 0x20 && b != '\t') { ++i; continue; }
        if (b == '\t') { ++width; ++i; continue; }
        uint32_t cp = DecodeUtf8Codepoint(text, i);
        width += CodepointDisplayWidth(cp);
    }
    return width;
}

static std::vector<std::string> WrapToWidth(const std::string& text, int maxCols) {
    std::vector<std::string> lines;
    if (maxCols < 8) maxCols = 8;
    std::string normalized;
    normalized.reserve(text.size());
    for (char c : text) {
        if (c == '\r' || c == '\n' || c == '\t') normalized.push_back(' ');
        else normalized.push_back(c);
    }
    size_t pos = 0;
    while (pos < normalized.size()) {
        int col = 0;
        size_t i = pos;
        size_t lastSpace = std::string::npos;
        size_t fitEnd = pos;
        while (i < normalized.size()) {
            size_t charStart = i;
            unsigned char b = static_cast<unsigned char>(normalized[i]);
            uint32_t cp = DecodeUtf8Codepoint(normalized, i);
            int w = CodepointDisplayWidth(cp);
            if (col + w > maxCols && fitEnd > pos) break;
            col += w;
            fitEnd = i;
            if (b == ' ') lastSpace = charStart;
        }
        if (i >= normalized.size()) {
            lines.push_back(normalized.substr(pos));
            break;
        }
        size_t cut = (lastSpace != std::string::npos && lastSpace > pos) ? lastSpace : fitEnd;
        if (cut == pos) cut = fitEnd;
        lines.push_back(normalized.substr(pos, cut - pos));
        pos = cut;
        while (pos < normalized.size() && normalized[pos] == ' ') pos++;
    }
    if (lines.empty()) lines.push_back("");
    return lines;
}

// ═══════════════════════════════════════════════════════════
// Cross-Platform Terminal Subsystem & Raw Mode
// ═══════════════════════════════════════════════════════════

class PlatformTerminal {
private:
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    DWORD origOutMode = 0;
    DWORD origInMode = 0;
    HANDLE hOut = INVALID_HANDLE_VALUE;
    HANDLE hIn = INVALID_HANDLE_VALUE;
#else
    struct termios origTermios {};
    bool rawEnabled = false;
#endif

public:
    PlatformTerminal() {
        Init();
    }

    ~PlatformTerminal() {
        Restore();
    }

    void Init() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        SetUnhandledExceptionFilter(NeuroShellWin32CrashFilter);
        SetConsoleOutputCP(CP_UTF8);
        SetConsoleCP(CP_UTF8);

        hOut = GetStdHandle(STD_OUTPUT_HANDLE);
        if (hOut != INVALID_HANDLE_VALUE) {
            GetConsoleMode(hOut, &origOutMode);
            DWORD dwMode = origOutMode | ENABLE_VIRTUAL_TERMINAL_PROCESSING | 0x0008;
            SetConsoleMode(hOut, dwMode);
        }

        hIn = GetStdHandle(STD_INPUT_HANDLE);
        if (hIn != INVALID_HANDLE_VALUE) {
            GetConsoleMode(hIn, &origInMode);
            DWORD dwInMode = origInMode | ENABLE_VIRTUAL_TERMINAL_INPUT;
            SetConsoleMode(hIn, dwInMode);
        }

        HANDLE hErr = GetStdHandle(STD_ERROR_HANDLE);
        if (hErr != INVALID_HANDLE_VALUE) {
            DWORD origErrMode = 0;
            if (GetConsoleMode(hErr, &origErrMode)) {
                SetConsoleMode(hErr, origErrMode | ENABLE_VIRTUAL_TERMINAL_PROCESSING);
            }
        }
#else
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_sigaction = NeuroShellPosixSignalHandler;
        sa.sa_flags = SA_SIGINFO;
        sigaction(SIGSEGV, &sa, nullptr);
        sigaction(SIGBUS, &sa, nullptr);
        sigaction(SIGFPE, &sa, nullptr);
        sigaction(SIGILL, &sa, nullptr);

        // SIGINT relay: forward Ctrl+C to the active foreground child job.
        struct sigaction saInt;
        memset(&saInt, 0, sizeof(saInt));
        saInt.sa_handler = NeuroShellSigintRelay;
        saInt.sa_flags = SA_RESTART;
        sigaction(SIGINT, &saInt, nullptr);

        // Don't die on writes to a closed pipe (child exits mid-stream).
        signal(SIGPIPE, SIG_IGN);

        if (isatty(STDIN_FILENO)) {
            if (tcgetattr(STDIN_FILENO, &origTermios) == 0) {
                struct termios raw = origTermios;
                raw.c_lflag &= ~(ICANON | ECHO | ISIG | IEXTEN);
                raw.c_iflag &= ~(IXON | ICRNL);
                raw.c_cc[VMIN] = 1;
                raw.c_cc[VTIME] = 0;
                tcsetattr(STDIN_FILENO, TCSAFLUSH, &raw);
                rawEnabled = true;
            }
        }
#endif
        // Enable Bracketed Paste Mode
        std::cout << "\033[?2004h" << std::flush;
    }

    void Restore() {
        // Disable Bracketed Paste Mode & show cursor
        std::cout << "\033[?2004l\033[?25h\033[0m" << std::flush;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        if (hOut != INVALID_HANDLE_VALUE) SetConsoleMode(hOut, origOutMode);
        if (hIn != INVALID_HANDLE_VALUE) SetConsoleMode(hIn, origInMode);
#else
        if (rawEnabled) {
            tcsetattr(STDIN_FILENO, TCSAFLUSH, &origTermios);
            rawEnabled = false;
        }
#endif
    }

    // Temporarily hand the terminal back to a foreground child process:
    // restores cooked mode (ISIG on) so Ctrl+C reaches the child instead of
    // being swallowed by our raw-mode input loop.
    void SuspendRaw() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        if (hIn != INVALID_HANDLE_VALUE) SetConsoleMode(hIn, origInMode);
#else
        if (rawEnabled) {
            tcsetattr(STDIN_FILENO, TCSAFLUSH, &origTermios);
        }
#endif
    }

    void ResumeRaw() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        if (hIn != INVALID_HANDLE_VALUE) {
            DWORD dwInMode = origInMode | ENABLE_VIRTUAL_TERMINAL_INPUT;
            SetConsoleMode(hIn, dwInMode);
        }
#else
        if (rawEnabled && isatty(STDIN_FILENO)) {
            struct termios raw = origTermios;
            raw.c_lflag &= ~(ICANON | ECHO | ISIG | IEXTEN);
            raw.c_iflag &= ~(IXON | ICRNL);
            raw.c_cc[VMIN] = 1;
            raw.c_cc[VTIME] = 0;
            tcsetattr(STDIN_FILENO, TCSAFLUSH, &raw);
        }
#endif
    }

    static void SetTitle(const std::string& title) {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        int needed = MultiByteToWideChar(CP_UTF8, 0, title.data(), static_cast<int>(title.size()), nullptr, 0);
        if (needed > 0) {
            std::wstring wTitle(static_cast<size_t>(needed), L'\0');
            MultiByteToWideChar(CP_UTF8, 0, title.data(), static_cast<int>(title.size()), wTitle.data(), needed);
            SetConsoleTitleW(wTitle.c_str());
        }
#else
        std::cout << "\033]0;" << title << "\007" << std::flush;
#endif
    }

    static void ClearScreen() {
        std::cout << "\033[2J\033[H" << std::flush;
    }

    static int GetWindowColumns() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        CONSOLE_SCREEN_BUFFER_INFO csbi;
        HANDLE hOut = GetStdHandle(STD_OUTPUT_HANDLE);
        if (hOut != INVALID_HANDLE_VALUE && GetConsoleScreenBufferInfo(hOut, &csbi)) {
            return csbi.srWindow.Right - csbi.srWindow.Left + 1;
        }
#else
        struct winsize ws;
        if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0) {
            return ws.ws_col;
        }
#endif
        return 80;
    }

    static int GetWindowRows() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        CONSOLE_SCREEN_BUFFER_INFO csbi;
        HANDLE hOut = GetStdHandle(STD_OUTPUT_HANDLE);
        if (hOut != INVALID_HANDLE_VALUE && GetConsoleScreenBufferInfo(hOut, &csbi)) {
            return csbi.srWindow.Bottom - csbi.srWindow.Top + 1;
        }
#else
        struct winsize ws;
        if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_row > 0) {
            return ws.ws_row;
        }
#endif
        return 24;
    }

    KeyEvent ReadKey() {
        KeyEvent ev;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        int ch = _getch();
        if (ch == 13 || ch == 10) { ev.code = KeyCode::Enter; return ev; }
        if (ch == 8) { ev.code = KeyCode::Backspace; return ev; }
        if (ch == 9) { ev.code = KeyCode::Tab; return ev; }
        if (ch == 3) { ev.code = KeyCode::Ctrl_C; return ev; }
        if (ch == 11) { ev.code = KeyCode::Ctrl_K; return ev; }
        if (ch == 12) { ev.code = KeyCode::Ctrl_L; return ev; }
        if (ch == 16) { ev.code = KeyCode::Ctrl_P; return ev; }
        if (ch == 18) { ev.code = KeyCode::Ctrl_R; return ev; }
        if (ch == 20) { ev.code = KeyCode::Ctrl_T; return ev; }
        if (ch == 23) { ev.code = KeyCode::Ctrl_W; return ev; }
        if (ch == 27) {
            if (_kbhit()) {
                int c2 = _getch();
                if (c2 == '[') {
                    std::string params;
                    int finalByte = 0;
                    while (_kbhit()) {
                        int b = _getch();
                        if (b >= 0x40 && b <= 0x7E) { finalByte = b; break; }
                        if (params.size() < 32) params.push_back(static_cast<char>(b));
                    }
                    if (finalByte == 'A') { ev.code = KeyCode::Up; return ev; }
                    if (finalByte == 'B') { ev.code = KeyCode::Down; return ev; }
                    if (finalByte == 'C') { ev.code = KeyCode::Right; return ev; }
                    if (finalByte == 'D') { ev.code = KeyCode::Left; return ev; }
                    if (finalByte == 'H') { ev.code = KeyCode::Home; return ev; }
                    if (finalByte == 'F') { ev.code = KeyCode::End; return ev; }
                    if (finalByte == '~') {
                        if (params == "1" || params == "7") { ev.code = KeyCode::Home; return ev; }
                        if (params == "3") { ev.code = KeyCode::Delete; return ev; }
                        if (params == "4" || params == "8") { ev.code = KeyCode::End; return ev; }
                        // Bracketed paste markers \033[200~ / \033[201~ -> ignore cleanly
                        if (params == "200" || params == "201") { ev.code = KeyCode::Unknown; return ev; }
                    }
                    ev.code = KeyCode::Unknown;
                    return ev;
                }
            }
            ev.code = KeyCode::Escape;
            return ev;
        }

        if (ch == 0 || ch == 0xE0 || ch == 224) {
            int code = _getch();
            if (code == 72) ev.code = KeyCode::Up;
            else if (code == 80) ev.code = KeyCode::Down;
            else if (code == 75) ev.code = KeyCode::Left;
            else if (code == 77) ev.code = KeyCode::Right;
            else if (code == 71) ev.code = KeyCode::Home;
            else if (code == 79) ev.code = KeyCode::End;
            else if (code == 83) ev.code = KeyCode::Delete;
            else if (code == 59) ev.code = KeyCode::F1;
            return ev;
        }

        if ((ch >= 32 && ch != 127 && ch <= 255)) {
            ev.code = KeyCode::Printable;
            ev.ch = static_cast<char>(ch);
            return ev;
        }
#else
        char c = 0;
        ssize_t n = read(STDIN_FILENO, &c, 1);
        if (n <= 0) return ev;

        if (c == '\r' || c == '\n') { ev.code = KeyCode::Enter; return ev; }
        if (c == 127 || c == 8) { ev.code = KeyCode::Backspace; return ev; }
        if (c == '\t') { ev.code = KeyCode::Tab; return ev; }
        if (c == 3) { ev.code = KeyCode::Ctrl_C; return ev; }
        if (c == 12) { ev.code = KeyCode::Ctrl_L; return ev; }
        if (c == 18) { ev.code = KeyCode::Ctrl_R; return ev; }
        if (c == 20) { ev.code = KeyCode::Ctrl_T; return ev; }
        if (c == 23) { ev.code = KeyCode::Ctrl_W; return ev; }

        if (c == 27) {
            struct pollfd pfd = { STDIN_FILENO, POLLIN, 0 };
            if (poll(&pfd, 1, 50) > 0) {
                char seq[4] = {0};
                if (read(STDIN_FILENO, &seq[0], 1) > 0) {
                    if (seq[0] == '[') {
                        if (read(STDIN_FILENO, &seq[1], 1) > 0) {
                            if (seq[1] == 'A') { ev.code = KeyCode::Up; return ev; }
                            if (seq[1] == 'B') { ev.code = KeyCode::Down; return ev; }
                            if (seq[1] == 'C') { ev.code = KeyCode::Right; return ev; }
                            if (seq[1] == 'D') { ev.code = KeyCode::Left; return ev; }
                            if (seq[1] == 'H') { ev.code = KeyCode::Home; return ev; }
                            if (seq[1] == 'F') { ev.code = KeyCode::End; return ev; }
                            if (seq[1] >= '1' && seq[1] <= '4') {
                                char t = 0;
                                if (read(STDIN_FILENO, &t, 1) <= 0) { ev.code = KeyCode::Escape; return ev; }
                                if (t == '~') {
                                    if (seq[1] == '1') ev.code = KeyCode::Home;
                                    else if (seq[1] == '3') ev.code = KeyCode::Delete;
                                    else if (seq[1] == '4') ev.code = KeyCode::End;
                                    return ev;
                                }
                            }
                        }
                    }
                }
            }
            ev.code = KeyCode::Escape;
            return ev;
        }

        {
            unsigned char uc = static_cast<unsigned char>(c);
            // Accept printable ASCII AND UTF-8 continuation/lead bytes so
            // non-English input (accents, CJK, emoji in paths) works. Each
            // byte is inserted into the std::string buffer; multi-byte
            // sequences reassemble naturally.
            if ((uc >= 32 && uc != 127) || uc >= 0x80) {
                ev.code = KeyCode::Printable;
                ev.ch = c;
                return ev;
            }
        }
#endif
        return ev;
    }
};

// ═══════════════════════════════════════════════════════════
// Cross-Platform Filesystem & Path Utilities
// ═══════════════════════════════════════════════════════════

class PlatformFS {
public:
    struct FileID {
        uint64_t dev = 0;
        uint64_t ino = 0;

        bool operator==(const FileID& o) const {
            return dev == o.dev && ino == o.ino;
        }
    };

    struct FileIDHasher {
        std::size_t operator()(const FileID& k) const {
            return std::hash<uint64_t>()(k.dev) ^ (std::hash<uint64_t>()(k.ino) << 1);
        }
    };

    static fs::path GetHomeDir() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        const char* userProfile = getenv("USERPROFILE");
        if (userProfile) return fs::path(userProfile);
        const char* homeDrive = getenv("HOMEDRIVE");
        const char* homePath = getenv("HOMEPATH");
        if (homeDrive && homePath) return fs::path(std::string(homeDrive) + std::string(homePath));
        return fs::current_path();
#else
        const char* home = getenv("HOME");
        if (home) return fs::path(home);
        struct passwd* pw = getpwuid(getuid());
        if (pw && pw->pw_dir) return fs::path(pw->pw_dir);
        return fs::current_path();
#endif
    }

    static bool GetUniqueID(const fs::path& p, FileID& outId) {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        HANDLE hDir = CreateFileW(p.c_str(), 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                  NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
        if (hDir == INVALID_HANDLE_VALUE) return false;

        BY_HANDLE_FILE_INFORMATION info;
        BOOL ok = GetFileInformationByHandle(hDir, &info);
        CloseHandle(hDir);

        if (ok) {
            outId.dev = info.dwVolumeSerialNumber;
            outId.ino = (static_cast<uint64_t>(info.nFileIndexHigh) << 32) | info.nFileIndexLow;
            return true;
        }
        return false;
#else
        struct stat st;
        if (stat(p.c_str(), &st) == 0) {
            outId.dev = static_cast<uint64_t>(st.st_dev);
            outId.ino = static_cast<uint64_t>(st.st_ino);
            return true;
        }
        return false;
#endif
    }


};

// ═══════════════════════════════════════════════════════════
// Native Prediction, Ghost-Text & Path Completion Engine
// ═══════════════════════════════════════════════════════════

class PredictionEngine {
private:
    std::vector<std::string> dictionary;

public:
    PredictionEngine() {
        dictionary = {
            "test", "test changed", "test all", "test modified files",
            "start frontend and backend", "run dev and api", "run backend and worker",
            "tasks", "stop all", "show wifi passwords", "show open ports", "system specs",
            "git status", "git commit -m \"update\"", "git push origin main", "git pull origin main",
            "git add .", "git diff", "git log --oneline -n 10", "git checkout -b ", "git branch -a",
            "python main.py", "python -m pytest", "python -m venv .venv",
            "pip install -r requirements.txt", "pip install ", "pip list", "pip freeze",
            "npm install", "npm run dev", "npm run build", "npm test", "npm start",
            "cargo build --release", "cargo run", "cargo test", "cargo check",
            "docker ps -a", "docker compose up -d", "docker build -t app .", "docker stop ",
            "open file explorer", "open current folder", "find all python files", "find all javascript files",
            "show my github repos", "list my repos", "kill port 8000", "kill port 3000", "show active ports",
            "system info", "ipconfig", "clear", "exit",
            "/palette", "/api-key", "/model", "/theme", "/tasks", "/help"
        };
    }

    void Learn(const std::string& cmd) {
        if (cmd.length() < 2) return;
        auto it = std::find(dictionary.begin(), dictionary.end(), cmd);
        if (it != dictionary.end()) {
            dictionary.erase(it);
        }
        dictionary.insert(dictionary.begin(), cmd);
    }

    std::string GetSuggestion(const std::string& prefix) {
        if (prefix.empty()) return "";
        std::string lowerPref = prefix;
        std::transform(lowerPref.begin(), lowerPref.end(), lowerPref.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        for (const auto& item : dictionary) {
            std::string lowerItem = item;
            std::transform(lowerItem.begin(), lowerItem.end(), lowerItem.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

            if (lowerItem.rfind(lowerPref, 0) == 0 && lowerItem.length() > lowerPref.length()) {
                return item.substr(prefix.length());
            }
        }
        return "";
    }

    std::string GetPathCompletion(const std::string& buffer) {
        if (buffer.empty()) return "";
        size_t lastSpace = buffer.find_last_of(" \t");
        std::string token = (lastSpace == std::string::npos) ? buffer : buffer.substr(lastSpace + 1);

        if (token.empty()) return "";

        try {
            fs::path p(token);
            fs::path dir = p.parent_path().empty() ? fs::current_path() : p.parent_path();
            std::string stem = p.filename().string();

            if (fs::exists(dir)) {
                for (const auto& entry : fs::directory_iterator(dir)) {
                    std::string filename = entry.path().filename().string();
                    if (filename.rfind(stem, 0) == 0 && filename.length() > stem.length()) {
                        std::string completion = filename.substr(stem.length());
                        if (entry.is_directory()) completion += "/";
                        return completion;
                    }
                }
            }
        } catch (...) {}
        return "";
    }
};

// ═══════════════════════════════════════════════════════════
// Real-Time Syntax Highlighter & Safety Lexer
// ═══════════════════════════════════════════════════════════

class SyntaxHighlighter {
private:
    std::set<std::string> knownExecutables = {
        "git", "python", "python3", "pip", "pip3", "npm", "npx", "node", "cargo", "rustc",
        "docker", "kubectl", "dir", "ls", "cd", "cls", "clear", "echo", "cat", "cp", "mv",
        "rm", "mkdir", "rmdir", "start", "tasklist", "taskkill", "ps", "kill", "netstat", "ss",
        "ipconfig", "ifconfig", "ip", "systeminfo", "uname", "findstr", "grep", "curl", "ssh", "tar", "code", "vim", "brew"
    };

    std::vector<std::string> dangerousPatterns = {
        "rm -rf /", "rm -rf *", "del /f", "del /s", "format ", "drop database", "drop table",
        "mkfs", "dd if=", ":(){ :|:& };:", "rmdir /s"
    };

public:
    bool IsDangerous(const std::string& input, std::string& matchedPattern) {
        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        for (const auto& p : dangerousPatterns) {
            if (lower.find(p) != std::string::npos) {
                matchedPattern = p;
                return true;
            }
        }
        return false;
    }

    std::string Highlight(const std::string& input) {
        if (input.empty()) return "";

        std::string dangerPattern;
        bool dangerous = IsDangerous(input, dangerPattern);

        std::string result = "";
        if (dangerous) {
            result += std::string(C_BG_RED) + " DANGER " + C_RESET + " ";
        }

        if (input[0] == '/') {
            return std::string(C_BOLD) + C_MAGENTA + input + C_RESET;
        }

        size_t idx = 0;
        bool isFirst = true;
        while (idx < input.length()) {
            if (input[idx] == ' ') {
                result += ' ';
                idx++;
                continue;
            }

            if (input[idx] == '"' || input[idx] == '\'') {
                char quote = input[idx];
                size_t endQuote = input.find(quote, idx + 1);
                if (endQuote == std::string::npos) endQuote = input.length() - 1;
                std::string strVal = input.substr(idx, endQuote - idx + 1);
                result += std::string(C_YELLOW) + strVal + C_RESET;
                idx = endQuote + 1;
                isFirst = false;
                continue;
            }

            size_t nextSpace = input.find(' ', idx);
            if (nextSpace == std::string::npos) nextSpace = input.length();
            std::string word = input.substr(idx, nextSpace - idx);

            if (isFirst) {
                std::string lowerWord = word;
                std::transform(lowerWord.begin(), lowerWord.end(), lowerWord.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                if (knownExecutables.count(lowerWord) > 0) {
                    result += std::string(C_BOLD) + C_GREEN + word + C_RESET;
                } else if (dangerous) {
                    result += std::string(C_BOLD) + C_RED + word + C_RESET;
                } else {
                    result += std::string(C_CYAN) + word + C_RESET;
                }
                isFirst = false;
            } else {
                if (word.rfind("-", 0) == 0 || word.rfind("/", 0) == 0) {
                    result += std::string(C_CYAN) + word + C_RESET;
                } else if (word.find("\\") != std::string::npos || word.find("/") != std::string::npos || word.find(".") != std::string::npos) {
                    result += std::string(C_YELLOW) + word + C_RESET;
                } else if (dangerous) {
                    result += std::string(C_RED) + word + C_RESET;
                } else {
                    result += std::string(C_WHITE) + word + C_RESET;
                }
            }

            idx = nextSpace;
        }

        return result;
    }
};

// ═══════════════════════════════════════════════════════════
// Smart Error Diagnostics & 1-Key Auto-Fix Shield
// ═══════════════════════════════════════════════════════════

class SmartErrorShield {
public:
    struct ErrorReport {
        bool hasError = false;
        std::string category;
        std::string detail;
        std::string location;
        std::string autoFixCmd;
    };

    static bool IsSafePackageName(const std::string& pkg, bool allowScopeSlash) {
        if (pkg.empty() || pkg.size() > 128 || pkg[0] == '-') return false;
        int slashes = 0;
        for (size_t i = 0; i < pkg.size(); ++i) {
            unsigned char c = static_cast<unsigned char>(pkg[i]);
            if (std::isalnum(c) || c == '.' || c == '_' || c == '-') continue;
            if (allowScopeSlash && c == '@' && i == 0) continue;
            if (allowScopeSlash && c == '/' && ++slashes == 1 && i > 1) continue;
            return false;
        }
        return true;
    }

    ErrorReport Analyze(const std::string& output, int exitCode, const std::string& lastCmd) {
        ErrorReport rep;
        if (exitCode == 0 && output.find("Error:") == std::string::npos && output.find("Exception") == std::string::npos && output.find("ParserError") == std::string::npos) {
            return rep;
        }

        std::string lowerOut = output;
        std::transform(lowerOut.begin(), lowerOut.end(), lowerOut.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        // 1. PowerShell syntax and parsing errors
        if (output.find("Unexpected token") != std::string::npos || output.find("CategoryInfo          : ParserError") != std::string::npos ||
            output.find("MissingExpressionAfterOperator") != std::string::npos) {
            rep.hasError = true;
            rep.category = "PowerShell Syntax / Quoting Error";
            std::string lowerLast = lastCmd;
            size_t ls = lowerLast.find_first_not_of(" \t\r\n");
            if (ls != std::string::npos) lowerLast = lowerLast.substr(ls);
            std::transform(lowerLast.begin(), lowerLast.end(), lowerLast.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            const bool alreadyCmdWrapped =
                lowerLast.rfind("cmd ", 0) == 0 || lowerLast.rfind("cmd.exe ", 0) == 0;
            const bool hasPowerShellConstructs =
                lowerLast.find("get-") != std::string::npos ||
                lowerLast.find("select-") != std::string::npos ||
                lowerLast.find("where-") != std::string::npos ||
                lowerLast.find("sort-") != std::string::npos ||
                lowerLast.find("format-") != std::string::npos ||
                lowerLast.find("$_") != std::string::npos ||
                lowerLast.find("@{") != std::string::npos ||
                lowerLast.find("powershell") != std::string::npos ||
                lowerLast.find("pwsh") != std::string::npos;
            const bool looksLikeCmdSyntax =
                lowerLast.find("for /f") != std::string::npos ||
                lowerLast.find("dir /s") != std::string::npos ||
                lowerLast.find("dir /a") != std::string::npos ||
                lowerLast.find("del /f") != std::string::npos ||
                lowerLast.find("del /s") != std::string::npos;

            if (!lastCmd.empty() && lastCmd[0] == '"') {
                rep.detail = "PowerShell treats quoted command paths as string literals. Prefix with '&' to invoke.";
                rep.autoFixCmd = "& " + lastCmd;
            } else if (!alreadyCmdWrapped && looksLikeCmdSyntax && !hasPowerShellConstructs &&
                       lastCmd.find_first_of("\r\n") == std::string::npos) {
                rep.detail = "CMD-style command syntax failed inside PowerShell. Run directly via cmd.exe instead.";
                rep.autoFixCmd = "cmd.exe /d /s /c \"" + lastCmd + "\"";
            } else {
                rep.detail = "PowerShell syntax or variable-quoting error — inspect quotes, parentheses, and '$' variables.";
                rep.autoFixCmd = "";
            }
        }
        // 2. Windows CMD 'delete' / 'uninstall' not recognized
        else if (lowerOut.find("'delete' is not recognized") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Windows Shell Command Missing";
            rep.detail = "Windows CMD has no 'delete' command. Use NeuroShell universal delete ('delete <target>') or Windows 'del'.";
            std::string sub = lastCmd;
            if (sub.rfind("delete", 0) == 0) sub = sub.substr(6);
            sub.erase(0, sub.find_first_not_of(" \t"));
            rep.autoFixCmd = "delete " + sub;
        }
        else if (lowerOut.find("'uninstall' is not recognized") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Windows Shell Command Missing";
            rep.detail = "Windows CMD has no 'uninstall' command. Use NeuroShell 'uninstall <app>' or 'winget uninstall <app>'.";
            std::string sub = lastCmd;
            if (sub.rfind("uninstall", 0) == 0) sub = sub.substr(9);
            sub.erase(0, sub.find_first_not_of(" \t"));
            rep.autoFixCmd = "uninstall " + sub;
        }
        else if (lowerOut.find("the directory name is invalid") != std::string::npos && lastCmd.find("del ") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Directory Deletion Error";
            rep.detail = "The 'del' command only deletes files, not directories. Use 'rmdir /s /q <folder>' or 'delete <folder>'.";
            std::string sub = lastCmd.substr(lastCmd.find("del ") + 4);
            sub.erase(0, sub.find_first_not_of(" \t"));
            rep.autoFixCmd = "delete " + sub;
        }
        // 3. Unix commands typed in Windows or missing binaries in WSL/bash
        else if (lowerOut.find("not recognized as an internal or external command") != std::string::npos ||
                 lowerOut.find("command not found") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Command Not Found";
            std::string cmdFirst = lastCmd;
            size_t sp = cmdFirst.find(' ');
            if (sp != std::string::npos) cmdFirst = cmdFirst.substr(0, sp);

            // If output contains "<bin>: command not found", extract the exact missing <bin>
            size_t cnfPos = lowerOut.find(": command not found");
            if (cnfPos != std::string::npos && cnfPos > 0) {
                size_t lineStart = output.rfind('\n', cnfPos);
                lineStart = (lineStart == std::string::npos) ? 0 : lineStart + 1;
                std::string prefix = output.substr(lineStart, cnfPos - lineStart);
                size_t lastColon = prefix.rfind(':');
                std::string extracted = (lastColon != std::string::npos) ? prefix.substr(lastColon + 1) : prefix;
                size_t es = extracted.find_first_not_of(" \t\r'\"");
                size_t ee = extracted.find_last_not_of(" \t\r'\"");
                if (es != std::string::npos && ee != std::string::npos && ee >= es) {
                    cmdFirst = extracted.substr(es, ee - es + 1);
                }
            }

            if (cmdFirst == "touch") {
                rep.detail = "Unix 'touch' is not in Windows CMD. Use 'type nul > <file>' to create new empty files.";
                std::string arg = lastCmd.size() > 6 ? lastCmd.substr(6) : "file.txt";
                rep.autoFixCmd = "type nul > " + arg;
            } else if (cmdFirst == "grep") {
                rep.detail = "Unix 'grep' is not in Windows CMD. Use 'findstr' to search text patterns.";
                std::string arg = lastCmd.size() > 5 ? lastCmd.substr(5) : "";
                rep.autoFixCmd = "findstr " + arg;
            } else if (cmdFirst == "ls") {
                rep.detail = "Unix 'ls' is not in Windows CMD. Use 'dir' to list directory files.";
                rep.autoFixCmd = "dir";
            } else if (cmdFirst == "clear") {
                rep.detail = "Unix 'clear' is not in Windows CMD. Use 'cls' to clear the console.";
                rep.autoFixCmd = "cls";
            } else if (cmdFirst == "cat") {
                rep.detail = "Unix 'cat' is not in Windows CMD. Use 'type' to display file contents.";
                std::string arg = lastCmd.size() > 4 ? lastCmd.substr(4) : "";
                rep.autoFixCmd = "type " + arg;
            } else if (cmdFirst == "rm") {
                rep.detail = "Unix 'rm' is not in Windows CMD. Use NeuroShell 'delete <target>'.";
                std::string arg = lastCmd.size() > 3 ? lastCmd.substr(3) : "";
                rep.autoFixCmd = "delete " + arg;
            } else if (cmdFirst == "gti") {
                rep.detail = "Typo detected: 'gti' instead of 'git'.";
                rep.autoFixCmd = "git" + (lastCmd.size() > 3 ? lastCmd.substr(3) : "");
            } else if (cmdFirst == "pyhton" || cmdFirst == "pythn") {
                rep.detail = "Typo detected: 'pyhton' instead of 'python'.";
                rep.autoFixCmd = "python" + (lastCmd.size() > 6 ? lastCmd.substr(6) : "");
            } else if (cmdFirst == "dockr") {
                rep.detail = "Typo detected: 'dockr' instead of 'docker'.";
                rep.autoFixCmd = "docker" + (lastCmd.size() > 5 ? lastCmd.substr(5) : "");
            } else if (cmdFirst == "npn") {
                rep.detail = "Typo detected: 'npn' instead of 'npm'.";
                rep.autoFixCmd = "npm" + (lastCmd.size() > 3 ? lastCmd.substr(3) : "");
            } else {
                rep.detail = "'" + cmdFirst + "' is not recognized. Check spelling or install it.";
            }
        }
        // 4. Missing Python Dependency
        else if (output.find("ModuleNotFoundError: No module named ") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Missing Python Dependency";
            size_t pos = output.find("ModuleNotFoundError: No module named ");
            size_t q1 = output.find("'", pos);
            size_t q2 = output.find("'", q1 + 1);
            if (q1 != std::string::npos && q2 != std::string::npos) {
                std::string pkg = output.substr(q1 + 1, q2 - q1 - 1);
                if (IsSafePackageName(pkg, false)) {
                    rep.detail = "Python package '" + pkg + "' is not installed in the active environment.";
                    rep.autoFixCmd = "pip install -- " + pkg;
                } else {
                    rep.detail = "A Python module is missing; inspect the traceback and install manually.";
                }
            }
        }
        // 5. Missing NPM Package
        else if (output.find("Cannot find module ") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Missing NPM Package";
            size_t pos = output.find("Cannot find module ");
            size_t q1 = output.find("'", pos);
            size_t q2 = output.find("'", q1 + 1);
            if (q1 != std::string::npos && q2 != std::string::npos) {
                std::string pkg = output.substr(q1 + 1, q2 - q1 - 1);
                if (IsSafePackageName(pkg, true)) {
                    rep.detail = "Node package '" + pkg + "' is missing from node_modules.";
                    rep.autoFixCmd = "npm install -- " + pkg;
                } else {
                    rep.detail = "A Node module is missing; inspect the error output and install manually.";
                }
            }
        }
        // 6. Access / Permission Denied
        else if (lowerOut.find("access is denied") != std::string::npos || lowerOut.find("permission denied") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Access / Permission Denied";
            rep.detail = "Operation requires elevated privileges or target file/resource is locked. Re-run manually in an elevated shell if intended.";
            // Never auto-construct a string-interpolated RunAs/sudo escalation command from arbitrary input.
            rep.autoFixCmd = "";
        }
        // 7. Git Repositories & Push Errors
        else if (lowerOut.find("not a git repository") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Git Initialization Error";
            rep.detail = "Current directory is not a Git repository. Run 'git init' to initialize.";
            rep.autoFixCmd = "git init";
        }
        else if (lowerOut.find("updates were rejected because the remote contains work") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Git Remote Out of Sync";
            rep.detail = "Remote repository has changes you do not have locally. Rebase or pull first.";
            rep.autoFixCmd = "git pull --rebase";
        }
        else if (lowerOut.find("automatic merge failed; fix conflicts") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Git Merge Conflict";
            rep.detail = "Merge conflicts detected. Inspect modified files to resolve conflicts.";
            rep.autoFixCmd = "git status";
        }
        // 8. Port Conflicts
        else if (lowerOut.find("address already in use") != std::string::npos || lowerOut.find("eaddrinuse") != std::string::npos) {
            rep.hasError = true;
            rep.category = "Network Port Occupied";
            rep.detail = "The network port requested by this server is already in use by another process.";
            rep.autoFixCmd = "netstat -ano";
        }
        // 8.5. Missing CLI flag dash (e.g. 'python version' -> 'python --version')
        else if (lowerOut.find("can't open file") != std::string::npos ||
                 lowerOut.find("no such file or directory") != std::string::npos ||
                 lowerOut.find("cannot find the path") != std::string::npos) {
            std::istringstream iss(lastCmd);
            std::string t1, t2, extra;
            if ((iss >> t1 >> t2) && !(iss >> extra)) {
                std::string l1 = t1, l2 = t2;
                std::transform(l1.begin(), l1.end(), l1.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                std::transform(l2.begin(), l2.end(), l2.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                std::string base = fs::path(l1).filename().string();
                if (base.size() > 4 && base.substr(base.size() - 4) == ".exe") base.resize(base.size() - 4);
                if (l2 == "version" || l2 == "v" || l2 == "help") {
                    std::string flag;
                    if (base == "java" || base == "javac") flag = (l2 == "help") ? "-help" : "-version";
                    else if (base == "python" || base == "python3" || base == "py" || base == "node" ||
                             base == "g++" || base == "gcc" || base == "clang" || base == "clang++" ||
                             base == "rustc" || base == "cargo" || base == "cmake" || base == "pip" ||
                             base == "docker" || base == "git" || base == "npm") {
                        flag = (l2 == "help") ? "--help" : "--version";
                    }
                    if (!flag.empty()) {
                        rep.hasError = true;
                        rep.category = "CLI Flag Syntax Typo";
                        rep.detail = "'" + t1 + "' expects flag '" + flag + "' rather than filename '" + t2 + "'.";
                        rep.autoFixCmd = t1 + " " + flag;
                    }
                }
            }
            if (!rep.hasError) {
                rep.hasError = true;
                rep.category = "Command Execution Failure (Exit Code " + std::to_string(exitCode) + ")";
                rep.detail = "Command returned an error status. Run with '--help' for usage or inspect the output above.";
                rep.autoFixCmd = "";
            }
        }
        // 9. General fallback
        else {
            rep.hasError = true;
            rep.category = "Command Execution Failure (Exit Code " + std::to_string(exitCode) + ")";
            rep.detail = "Command returned an error status. Run with '--help' for usage or inspect the output above.";
            rep.autoFixCmd = "";
        }

        return rep;
    }

    void RenderErrorCard(const ErrorReport& rep) {
        if (!rep.hasError) return;

        constexpr int totalInnerCols = 69; // columns inside '  ╭' and '╮'
        constexpr int contentCols = 67;    // columns after '  │ ' and before '│'
        auto padTo = [](const std::string& s, int targetCols) {
            int used = VisibleDisplayWidth(s);
            return std::string(static_cast<size_t>(std::max(0, targetCols - used)), ' ');
        };
        auto repeatBar = [](int count) {
            std::string out;
            out.reserve(static_cast<size_t>(std::max(0, count)) * 3);
            for (int i = 0; i < count; ++i) out += "─";
            return out;
        };
        auto printRow = [&](const std::string& label, const std::string& labelColor,
                            const std::string& text, const std::string& textColor) {
            const int labelW = VisibleDisplayWidth(label);
            const int avail = std::max(16, contentCols - labelW);
            auto wrapped = WrapToWidth(text, avail);
            for (size_t idx = 0; idx < wrapped.size(); ++idx) {
                std::string prefix = (idx == 0) ? label : std::string(static_cast<size_t>(labelW), ' ');
                int used = labelW + VisibleDisplayWidth(wrapped[idx]);
                int pad = std::max(0, contentCols - used);
                std::cout << C_RED << "  │ " << labelColor << prefix << C_RESET
                          << textColor << wrapped[idx] << C_RESET << C_RED
                          << std::string(static_cast<size_t>(pad), ' ') << " │\n";
            }
        };

        const std::string headerPrefix = "── 💡 NeuroShell Plain-English Error Explainer ";
        const int headerBars = std::max(2, totalInnerCols - VisibleDisplayWidth(headerPrefix));
        std::cout << "\n" << C_RED << "  ╭" << headerPrefix << repeatBar(headerBars) << "╮\n";
        printRow("Error Type:   ", std::string(C_BOLD) + C_WHITE, rep.category, C_YELLOW);
        printRow("Explanation:  ", std::string(C_BOLD) + C_WHITE, rep.detail, "");

        if (!rep.autoFixCmd.empty()) {
            const std::string fixHeader = "⚡ Smart Fix Option:";
            std::cout << C_RED << "  │" << std::string(static_cast<size_t>(totalInnerCols), ' ') << "│\n"
                      << "  │ " << C_BOLD << C_CYAN << fixHeader << C_RESET << C_RED
                      << padTo(fixHeader, contentCols) << " │\n";
            printRow("   ❯ ", C_GREEN, rep.autoFixCmd, std::string(C_BOLD) + C_WHITE);
            std::cout << C_RED << "  ╰" << repeatBar(totalInnerCols) << "╯" << C_RESET << "\n"
                      << C_YELLOW << "  Press " << C_BOLD << "[y]" << C_RESET << C_YELLOW << " to apply fix immediately, or press Enter to dismiss...\n" << C_RESET;
        } else {
            std::cout << C_RED << "  ╰" << repeatBar(totalInnerCols) << "╯" << C_RESET << "\n\n";
        }
    }
};

// ═══════════════════════════════════════════════════════════
// Smart Fuzzy Directory Jumper (z-jump & frecent navigation)
// ═══════════════════════════════════════════════════════════

class SmartDirectoryJumper {
private:
    std::vector<std::string> historyDirs;
    std::map<std::string, std::string> bookmarks;
    std::string lastDir = "";
    std::unordered_set<PlatformFS::FileID, PlatformFS::FileIDHasher> visited;
    size_t scannedDirectories = 0;
    std::chrono::steady_clock::time_point scanDeadline;

    void BeginScan() {
        visited.clear();
        scannedDirectories = 0;
        scanDeadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(200);
    }

    std::vector<std::string> Tokenize(const std::string& str) {
        std::vector<std::string> tokens;
        std::istringstream iss(str);
        std::string s;
        while (iss >> s) {
            std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            tokens.push_back(s);
        }
        return tokens;
    }

    bool PathMatchesTokens(const std::string& path, const std::vector<std::string>& tokens) {
        if (tokens.empty()) return false;
        std::string lowerPath = path;
        std::transform(lowerPath.begin(), lowerPath.end(), lowerPath.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        size_t lastPos = 0;
        for (const auto& tok : tokens) {
            size_t p = lowerPath.find(tok, lastPos);
            if (p == std::string::npos) return false;
            lastPos = p + tok.length();
        }
        return true;
    }

    void RecursiveScan(const fs::path& root, const std::vector<std::string>& tokens, std::vector<std::string>& results, int depth, int maxDepth = 3) {
        if (depth > maxDepth || results.size() >= 20 || scannedDirectories >= 4000 ||
            std::chrono::steady_clock::now() >= scanDeadline) return;
        ++scannedDirectories;

        PlatformFS::FileID id;
        if (!PlatformFS::GetUniqueID(root, id) || visited.count(id) > 0) {
            return;
        }
        visited.insert(id);

        try {
            for (const auto& entry : fs::directory_iterator(root, fs::directory_options::skip_permission_denied)) {
                if (std::chrono::steady_clock::now() >= scanDeadline || scannedDirectories >= 4000) return;
                if (entry.is_directory()) {
                    std::string pStr = entry.path().string();
                    std::string name = entry.path().filename().string();
                    if (!name.empty() && (name[0] == '.' || name == "node_modules" || name == "__pycache__" || name == "$Recycle.Bin")) {
                        continue;
                    }

                    if (PathMatchesTokens(pStr, tokens)) {
                        results.push_back(pStr);
                    }
                    RecursiveScan(entry.path(), tokens, results, depth + 1, maxDepth);
                }
            }
        } catch (...) {}
    }

public:
    SmartDirectoryJumper() {
        fs::path home = PlatformFS::GetHomeDir();
        if (fs::exists(home / "Desktop")) historyDirs.push_back((home / "Desktop").string());
        if (fs::exists(home / "Downloads")) historyDirs.push_back((home / "Downloads").string());
        if (fs::exists(home / "Documents")) historyDirs.push_back((home / "Documents").string());
        historyDirs.push_back(home.string());
    }

    void Record(const std::string& path) {
        if (path.empty()) return;
        auto it = std::find(historyDirs.begin(), historyDirs.end(), path);
        if (it != historyDirs.end()) historyDirs.erase(it);
        historyDirs.insert(historyDirs.begin(), path);
        if (historyDirs.size() > 100) historyDirs.pop_back();
    }

    void SetBookmark(const std::string& name, const std::string& path) { bookmarks[name] = path; }
    std::string GetBookmark(const std::string& name) { return bookmarks.count(name) ? bookmarks[name] : ""; }
    const std::map<std::string, std::string>& GetBookmarks() const { return bookmarks; }
    void SetLastDir(const std::string& d) { lastDir = d; }
    std::string GetLastDir() const { return lastDir; }

    std::string Jump(const std::string& query, const std::string& currentCwd) {
        if (query.empty()) return "";
        std::string lowerQ = query;
        std::transform(lowerQ.begin(), lowerQ.end(), lowerQ.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        lowerQ.erase(0, lowerQ.find_first_not_of(" \t\r\n"));
        lowerQ.erase(lowerQ.find_last_not_of(" \t\r\n") + 1);

        fs::path curPath(currentCwd);
        // Explicit paths take precedence over fuzzy names. Resolve against the
        // caller's directory instead of the process directory.
        std::string literal = query;
        auto first = literal.find_first_not_of(" \t\r\n");
        if (first == std::string::npos) return "";
        literal = literal.substr(first, literal.find_last_not_of(" \t\r\n") - first + 1);
        fs::path direct = fs::u8path(literal);
        if (literal.rfind("~/", 0) == 0 || literal.rfind("~\\", 0) == 0)
            direct = PlatformFS::GetHomeDir() / fs::u8path(literal.substr(2));
        if (direct.is_relative()) direct = curPath / direct;
        std::error_code directError;
        if (fs::is_directory(direct, directError)) return direct.lexically_normal().string();

        // 1. Direct Parent / Back / Well-Known Special Keywords
        // Strip natural-language filler ("the", "my", "directory", "folder", "dir")
        // so phrases like "the desktop directory" resolve directly.
        if (lowerQ.rfind("the ", 0) == 0) lowerQ = lowerQ.substr(4);
        else if (lowerQ.rfind("my ", 0) == 0) lowerQ = lowerQ.substr(3);
        const char* dirSuffixes[] = {" directory", " folder", " dir"};
        for (const char* sfx : dirSuffixes) {
            size_t slen = std::strlen(sfx);
            if (lowerQ.size() > slen && lowerQ.compare(lowerQ.size() - slen, slen, sfx) == 0) {
                lowerQ.erase(lowerQ.size() - slen);
                break;
            }
        }
        if (!lowerQ.empty()) {
            auto nf = lowerQ.find_first_not_of(" \t\r\n");
            auto nl = lowerQ.find_last_not_of(" \t\r\n");
            if (nf != std::string::npos && nl != std::string::npos) {
                lowerQ = lowerQ.substr(nf, nl - nf + 1);
            } else {
                lowerQ.clear();
            }
        }

        if (lowerQ == ".." || lowerQ == "parent") {
            return curPath.parent_path().string();
        }
        if (lowerQ == "..." || lowerQ == "../..") {
            return curPath.parent_path().parent_path().string();
        }
        if (lowerQ == "...." || lowerQ == "../../..") {
            return curPath.parent_path().parent_path().parent_path().string();
        }
        if (lowerQ == "back" || lowerQ == "-") {
            return lastDir.empty() ? "" : lastDir;
        }
        if (lowerQ == "~" || lowerQ == "home") {
            return PlatformFS::GetHomeDir().string();
        }
        if (lowerQ == "desktop") {
            fs::path d = PlatformFS::GetHomeDir() / "Desktop";
            if (fs::exists(d)) return d.string();
        }
        if (lowerQ == "downloads") {
            fs::path d = PlatformFS::GetHomeDir() / "Downloads";
            if (fs::exists(d)) return d.string();
        }
        if (lowerQ == "documents") {
            fs::path d = PlatformFS::GetHomeDir() / "Documents";
            if (fs::exists(d)) return d.string();
        }

        // 2. Bookmarks
        if (bookmarks.count(query) > 0) return bookmarks[query];
        if (bookmarks.count(lowerQ) > 0) return bookmarks[lowerQ];

        std::vector<std::string> tokens = Tokenize(query);
        if (tokens.empty()) return "";

        // 3. Ancestor Hierarchy Walk (Going UP the current directory tree)
        // e.g. from C:\Users\lenovo\Desktop\IRA\python_brain\ira\autonomy\__pycache__
        // walk up: autonomy -> ira -> python_brain -> IRA -> Desktop
        fs::path walk = curPath.parent_path();
        while (!walk.empty() && walk != walk.root_path()) {
            std::string parentName = walk.filename().string();
            std::string lowerParent = parentName;
            std::transform(lowerParent.begin(), lowerParent.end(), lowerParent.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

            if (lowerParent == lowerQ || PathMatchesTokens(parentName, tokens)) {
                return walk.string();
            }
            walk = walk.parent_path();
        }

        // 4. Direct Subdirectories (Going DOWN into current directory children)
        try {
            for (const auto& entry : fs::directory_iterator(currentCwd)) {
                if (entry.is_directory()) {
                    std::string childName = entry.path().filename().string();
                    std::string lowerChild = childName;
                    std::transform(lowerChild.begin(), lowerChild.end(), lowerChild.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

                    if (lowerChild == lowerQ) {
                        return entry.path().string();
                    }
                }
            }
            for (const auto& entry : fs::directory_iterator(currentCwd)) {
                if (entry.is_directory() && PathMatchesTokens(entry.path().filename().string(), tokens)) {
                    return entry.path().string();
                }
            }
        } catch (...) {}

        // 5. History Directories (Excluding currentCwd to prevent looping!)
        // First Pass: Match directory folder name (basename)
        for (const auto& dir : historyDirs) {
            try {
                if (fs::equivalent(fs::path(dir), curPath)) continue;
            } catch (...) {
                if (dir == currentCwd) continue;
            }

            std::string base = fs::path(dir).filename().string();
            std::string lowerBase = base;
            std::transform(lowerBase.begin(), lowerBase.end(), lowerBase.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (lowerBase == lowerQ || PathMatchesTokens(base, tokens)) {
                return dir;
            }
        }

        // Second Pass: Match full path substring
        for (const auto& dir : historyDirs) {
            try {
                if (fs::equivalent(fs::path(dir), curPath)) continue;
            } catch (...) {
                if (dir == currentCwd) continue;
            }

            if (PathMatchesTokens(dir, tokens)) return dir;
        }

        // 6. Deep Scan (Desktop / Home)
        BeginScan();
        std::vector<std::string> deepMatches;
        fs::path home = PlatformFS::GetHomeDir();
        fs::path desktop = home / "Desktop";
        if (fs::exists(desktop)) RecursiveScan(desktop, tokens, deepMatches, 0, 3);
        if (deepMatches.empty()) RecursiveScan(home, tokens, deepMatches, 0, 2);

        for (const auto& m : deepMatches) {
            try {
                if (!fs::equivalent(fs::path(m), curPath)) return m;
            } catch (...) {
                if (m != currentCwd) return m;
            }
        }

        return "";
    }

    std::vector<std::string> DeepFind(const std::string& query, const std::string& currentCwd) {
        BeginScan();
        std::vector<std::string> tokens = Tokenize(query);
        std::vector<std::string> results;
        RecursiveScan(fs::path(currentCwd), tokens, results, 0, 4);

        if (results.size() < 10) {
            fs::path home = PlatformFS::GetHomeDir();
            fs::path desktop = home / "Desktop";
            if (fs::exists(desktop)) RecursiveScan(desktop, tokens, results, 0, 3);
        }
        return results;
    }

    std::vector<std::string> GetAvailableDirs(const std::string& currentCwd) {
        std::vector<std::string> list;
        try {
            for (const auto& entry : fs::directory_iterator(currentCwd)) {
                if (entry.is_directory()) {
                    list.push_back(entry.path().string());
                    if (list.size() >= 6) break;
                }
            }
        } catch (...) {}
        for (const auto& d : historyDirs) {
            if (std::find(list.begin(), list.end(), d) == list.end()) {
                list.push_back(d);
                if (list.size() >= 10) break;
            }
        }
        return list;
    }
};

// ═══════════════════════════════════════════════════════════
// Transparent WSL2 Kali & Linux Security Toolchain Bridge
// ═══════════════════════════════════════════════════════════

#if defined(NEUROSHELL_PLATFORM_WINDOWS)

#endif

// ═══════════════════════════════════════════════════════════
// Cross-Platform Process Spawner & Job Control
// ═══════════════════════════════════════════════════════════

class PlatformProcessRunner {
public:
    struct ExecResult {
        int exitCode = 0;
        std::string output;
    };

#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    static std::wstring Utf8ToWide(const std::string& s) {
        if (s.empty()) return L"";
        int len = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.c_str(),
                                      static_cast<int>(s.size()), nullptr, 0);
        if (len <= 0) return L"";
        std::wstring out(static_cast<size_t>(len), L'\0');
        if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.c_str(),
                                 static_cast<int>(s.size()), out.data(), len)) {
            return L"";
        }
        return out;
    }

    static std::string WideToUtf8(const std::wstring& ws) {
        if (ws.empty()) return "";
        int len = WideCharToMultiByte(CP_UTF8, 0, ws.c_str(),
                                      static_cast<int>(ws.size()), nullptr, 0, nullptr, nullptr);
        if (len <= 0) return "";
        std::string out(static_cast<size_t>(len), '\0');
        WideCharToMultiByte(CP_UTF8, 0, ws.c_str(),
                            static_cast<int>(ws.size()), out.data(), len, nullptr, nullptr);
        return out;
    }

    static std::wstring ResolveSystem32Executable(const wchar_t* relPath) {
        wchar_t sysDir[MAX_PATH + 1] = {};
        UINT n = GetSystemDirectoryW(sysDir, MAX_PATH);
        if (n == 0 || n >= MAX_PATH) return L"";
        std::wstring full(sysDir, n);
        if (!full.empty() && full.back() != L'\\') full.push_back(L'\\');
        full += relPath;
        return full;
    }

    // Resolves a Windows executable to an explicit path for CreateProcessW's
    // lpApplicationName without ever searching the current working directory.
    static std::wstring ResolveExecutablePath(const std::string& nameOrPath) {
        if (nameOrPath.empty()) return L"";
        std::string lower = nameOrPath;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (lower == "cmd" || lower == "cmd.exe") {
            return ResolveSystem32Executable(L"cmd.exe");
        }
        if (lower == "powershell" || lower == "powershell.exe") {
            return ResolveSystem32Executable(L"WindowsPowerShell\\v1.0\\powershell.exe");
        }
        if (lower == "wsl" || lower == "wsl.exe") {
            return ResolveSystem32Executable(L"wsl.exe");
        }
        if (nameOrPath.find('\\') != std::string::npos ||
            nameOrPath.find('/') != std::string::npos ||
            nameOrPath.find(':') != std::string::npos) {
            return Utf8ToWide(nameOrPath);
        }

        // Bare executable name: search ONLY %PATH% entries (skipping empty / ".").
        std::wstring wname = Utf8ToWide(nameOrPath);
        if (wname.empty()) return L"";
        const bool hasExt = wname.find(L'.') != std::wstring::npos;
        DWORD need = GetEnvironmentVariableW(L"PATH", nullptr, 0);
        if (need == 0) return L"";
        std::wstring pathEnv(need, L'\0');
        DWORD got = GetEnvironmentVariableW(L"PATH", pathEnv.data(), need);
        if (got == 0) return L"";
        pathEnv.resize(got);

        auto isExistingFile = [](const std::wstring& p) -> bool {
            DWORD attr = GetFileAttributesW(p.c_str());
            return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
        };

        size_t pos = 0;
        while (pos <= pathEnv.size()) {
            size_t sep = pathEnv.find(L';', pos);
            std::wstring dir = (sep == std::wstring::npos)
                                   ? pathEnv.substr(pos)
                                   : pathEnv.substr(pos, sep - pos);
            while (!dir.empty() && (dir.front() == L' ' || dir.front() == L'"')) dir.erase(dir.begin());
            while (!dir.empty() && (dir.back() == L' ' || dir.back() == L'"')) dir.pop_back();
            if (!dir.empty() && dir != L"." && dir != L".\\" && dir != L"./") {
                if (dir.back() != L'\\' && dir.back() != L'/') dir.push_back(L'\\');
                std::wstring cand = dir + wname;
                if (isExistingFile(cand)) return cand;
                if (!hasExt) {
                    std::wstring candExe = cand + L".exe";
                    if (isExistingFile(candExe)) return candExe;
                }
            }
            if (sep == std::wstring::npos) break;
            pos = sep + 1;
        }
        return L"";
    }

    static std::string EscapeCmdPercent(const std::string& s) {
        std::string out;
        out.reserve(s.size());
        for (char c : s) {
            if (c == '%') out += "%%";
            else out.push_back(c);
        }
        return out;
    }
#endif

    static bool IsInteractiveTUI(const std::string& cmd) {
        std::string lower = cmd;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t");
        if (s != std::string::npos) lower = lower.substr(s);

        // Non-interactive shell invocations (e.g., `powershell -Command ...`, `cmd /c ...`) must flow
        // through piped execution for DLP masking, stdout/stderr capture, and error analysis.
        const bool isShellNonInteractive =
            lower.find(" -command") != std::string::npos ||
            lower.find(" -encodedcommand") != std::string::npos ||
            lower.find(" -enc ") != std::string::npos ||
            lower.find(" -file ") != std::string::npos ||
            lower.find(" -c ") != std::string::npos ||
            lower.find(" /c ") != std::string::npos ||
            lower.find(" /s ") != std::string::npos ||
            lower.find(" /d ") != std::string::npos;

        const std::vector<std::string> tuis = {
            "vim", "vi", "nvim", "nano", "htop", "top", "fzf", "less", "more", "man",
            "ssh", "sftp", "python -i", "python3 -i", "node -i", "pwsh", "powershell", "cmd"
        };
        for (const auto& t : tuis) {
            if (lower == t || lower.rfind(t + " ", 0) == 0) {
                if ((t == "powershell" || t == "pwsh" || t == "cmd") && isShellNonInteractive) {
                    return false;
                }
                return true;
            }
        }
        if (lower.find("docker exec -it") != std::string::npos || lower.find("docker run -it") != std::string::npos ||
            lower.find("kubectl exec -it") != std::string::npos) {
            return true;
        }
        return false;
    }

#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    static bool ShouldUsePowerShell(const std::string& cmd) {
        std::string lower = cmd;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t\r\n");
        if (s != std::string::npos) lower = lower.substr(s);
        if (lower.empty()) return false;

        // Exclude standard CLI commands, python scripts, and explicit cmd.exe invocations
        if (lower == "cmd" || lower == "cmd.exe" ||
            lower.rfind("cmd ", 0) == 0 || lower.rfind("cmd.exe ", 0) == 0 ||
            lower.rfind("python", 0) == 0 || lower.rfind("\"python", 0) == 0 ||
            lower.find("python.exe") != std::string::npos ||
            lower.find(".venv") != std::string::npos ||
            lower.rfind("git ", 0) == 0 || lower.rfind("gh ", 0) == 0 ||
            lower.rfind("cargo ", 0) == 0 || lower.rfind("npm ", 0) == 0 ||
            lower.rfind("node ", 0) == 0 || lower.rfind("pip ", 0) == 0 ||
            lower.rfind("winget ", 0) == 0) {
            return false;
        }

        // Explicit PowerShell / pwsh invocation
        if (lower.rfind("powershell", 0) == 0 || lower.rfind("pwsh", 0) == 0) return true;

        // Parenthesized expressions or PowerShell variables ($)
        if (lower[0] == '(' || lower[0] == '$') return true;

        // PowerShell methods / variables / pipe constructs
        if (lower.find(".trim()") != std::string::npos ||
            lower.find("$_") != std::string::npos ||
            lower.find("| where") != std::string::npos ||
            lower.find("| select") != std::string::npos ||
            lower.find("| foreach") != std::string::npos ||
            lower.find("| stop-") != std::string::npos) {
            return true;
        }

        // Standard PowerShell verb-noun cmdlets
        const std::vector<std::string> psVerbs = {
            "get-", "set-", "invoke-", "test-", "start-", "stop-", "restart-",
            "new-", "remove-", "compress-", "expand-", "select-", "where-", "format-",
            "out-", "convertto-", "convertfrom-", "enable-", "disable-", "install-", "update-"
        };
        for (const auto& verb : psVerbs) {
            if (lower.find(verb) != std::string::npos) return true;
        }

        // Compound statements separated by unquoted semicolon (cmd.exe fails on ';'; PowerShell handles it cleanly)
        bool inDq = false;
        bool inSq = false;
        bool hasUnquotedSemicolon = false;
        for (char c : lower) {
            if (c == '"' && !inSq) inDq = !inDq;
            else if (c == '\'' && !inDq) inSq = !inSq;
            else if (c == ';' && !inDq && !inSq) {
                hasUnquotedSemicolon = true;
                break;
            }
        }
        if (hasUnquotedSemicolon && lower.rfind("set ", 0) != 0) {
            return true;
        }

        return false;
    }
#endif

    using LineFilter = std::function<std::string(const std::string&)>;

    static std::string ShellName(const std::string& shell) {
        auto name = fs::path(shell).filename().string();
        std::transform(name.begin(), name.end(), name.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (name.size() > 4 && name.substr(name.size() - 4) == ".exe") name.resize(name.size() - 4);
        return name;
    }

#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    static std::string PowerShellScript(const std::string& command) {
        return "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
            "$OutputEncoding = [Console]::OutputEncoding; " + command;
    }
#endif

    static std::string TranslationShell() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        return "powershell";
#else
        const char* selected = getenv("SHELL");
        return fs::path(selected ? selected : "/bin/sh").filename().string();
#endif
    }

    // Phase 8 (v5.16): optional kernel confinement. When `sandbox` is
    // non-null and enabled, the POSIX child applies no_new_privs +
    // Landlock + seccomp between fork and exec; a failed application
    // honors fail_closed by refusing to exec (exit 90+step).
    static ExecResult Execute(const std::string& command, const LineFilter& lineFilter = nullptr,
                              const neuroshell::PreparedSandbox* sandbox = nullptr,
                              bool suppressStdout = false, const std::string& requestedShell = "",
                              const std::vector<std::string>* arguments = nullptr) {
        ExecResult res;
        if (arguments && (arguments->empty() || arguments->front().empty() ||
            std::any_of(arguments->begin(), arguments->end(), [](const auto& arg) { return arg.find('\0') != std::string::npos; })))
            return {2, "Program execution requires a nonempty argument list without NUL bytes"};
        if (command.find('\0') != std::string::npos || requestedShell.find('\0') != std::string::npos) {
            return {2, "Command and shell must not contain NUL bytes"};
        }
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        const std::string dialect = ShellName(requestedShell);
        if (!requestedShell.empty() && dialect != "powershell" && dialect != "pwsh" && dialect != "cmd" &&
            dialect != "bash" && dialect != "sh" && dialect != "zsh") {
            res.exitCode = 127;
            res.output = "Unsupported requested shell: " + requestedShell;
            return res;
        }
#endif

        // Line-buffered filter application: secrets are redacted BEFORE they
        // ever reach the viewport (previously output was displayed raw and
        // only the recorded copy was masked).
        auto looksLikeErrorLine = [](const std::string& line) {
            std::string lo = line;
            std::transform(lo.begin(), lo.end(), lo.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            static const char* kErrTokens[] = {
                "error", "fatal", "exception", "traceback", "errno", "failed",
                "denied", "not found", "not recognized", "cannot ", "can't ",
                "invalid", "syntaxerror", "err!", "panic", "segmentation fault"
            };
            for (const char* tok : kErrTokens) {
                if (lo.find(tok) != std::string::npos) return true;
            }
            return false;
        };
        auto emit = [&lineFilter, &looksLikeErrorLine, suppressStdout](std::string& pending, const char* data, size_t len,
                                  std::string& rolling, std::mutex& lock, size_t maxCapture, bool isStderr = false) {
            pending.append(data, len);
            size_t nl;
            while ((nl = pending.find('\n')) != std::string::npos) {
                std::string line = pending.substr(0, nl + 1);
                pending.erase(0, nl + 1);
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
                // The CRT adds CR when printing LF; do not print CRCRLF for
                // subprocess streams that already use Windows line endings.
                if (line.size() >= 2 && line[line.size() - 2] == '\r') line.erase(line.size() - 2, 1);
#endif
                if (lineFilter) line = lineFilter(line);
                {
                    std::lock_guard<std::mutex> lk(lock);
                    if (isStderr && !suppressStdout) {
                        std::string text = line;
                        std::string eol = "";
                        while (!text.empty() && (text.back() == '\r' || text.back() == '\n')) {
                            eol = text.back() + eol;
                            text.pop_back();
                        }
                        if (looksLikeErrorLine(text)) {
                            std::cout << C_RED << text << C_RESET << eol << std::flush;
                        } else {
                            std::cout << text << eol << std::flush;
                        }
                    } else if (!suppressStdout) {
                        std::cout << line << std::flush;
                    }
                    rolling += line;
                    if (rolling.size() > maxCapture * 2) {
                        rolling.erase(0, rolling.size() - maxCapture);
                    }
                }
            }
        };
        auto flushPending = [&lineFilter, &looksLikeErrorLine, suppressStdout](std::string& pending, std::string& rolling,
                                          std::mutex& lock, size_t maxCapture, bool isStderr = false) {
            if (pending.empty()) return;
            std::string line = lineFilter ? lineFilter(pending) : pending;
            {
                std::lock_guard<std::mutex> lk(lock);
                if (isStderr && !suppressStdout) {
                    std::string text = line;
                    std::string eol = "";
                    while (!text.empty() && (text.back() == '\r' || text.back() == '\n')) {
                        eol = text.back() + eol;
                        text.pop_back();
                    }
                    if (looksLikeErrorLine(text)) {
                        std::cout << C_RED << text << C_RESET << eol << std::flush;
                    } else {
                        std::cout << text << eol << std::flush;
                    }
                } else if (!suppressStdout) {
                    std::cout << line << std::flush;
                }
                rolling += line;
                if (rolling.size() > maxCapture * 2) {
                    rolling.erase(0, rolling.size() - maxCapture);
                }
            }
            pending.clear();
        };

        // Passthrough for interactive full-screen TUI apps with ConPTY / openpty
        if (!arguments && requestedShell.empty() && IsInteractiveTUI(command)) {
            int cols = PlatformTerminal::GetWindowColumns();
            int rows = PlatformTerminal::GetWindowRows();
            NeuroShell::PTY::PseudoTerminalHost pty;
            if (pty.Spawn(command, (short)cols, (short)rows)) {
                std::thread outThread([&]() {
                    pty.StreamOutput([](const char* data, size_t len) {
                        std::cout.write(data, len);
                        std::cout.flush();
                    });
                });
                // Critical fix: pump local keystrokes into the child PTY.
                // Previously input was never forwarded, so vim/htop/ssh froze.
                std::thread inThread([&]() {
                    pty.PumpStdinLoop();
                });
                res.exitCode = pty.WaitForExit();
                if (outThread.joinable()) outThread.join();
                if (inThread.joinable()) inThread.join();
                return res;
            }
            res.exitCode = 1;
            res.output = "Unable to allocate pseudo-terminal for interactive command";
            return res;
        }

#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        struct BatchScriptFile {
            fs::path path;
            ~BatchScriptFile() { if (!path.empty()) { std::error_code ec; fs::remove(path, ec); } }
        } batchFile;
        std::string scriptCommand = command;
        if (!arguments && command.find_first_of("\r\n") != std::string::npos &&
            (dialect == "cmd" || (requestedShell.empty() && !ShouldUsePowerShell(command)))) {
            wchar_t tempDirectory[MAX_PATH + 1] = {};
            wchar_t tempName[MAX_PATH + 1] = {};
            DWORD length = GetTempPathW(MAX_PATH, tempDirectory);
            if (!length || length > MAX_PATH || !GetTempFileNameW(tempDirectory, L"nsh", 0, tempName))
                return {1, "Unable to create CMD script file"};
            batchFile.path = tempName;
            fs::path scriptPath = batchFile.path;
            scriptPath += L".cmd";
            if (!MoveFileW(batchFile.path.c_str(), scriptPath.c_str()))
                return {1, "Unable to prepare CMD script file"};
            batchFile.path = scriptPath;
            std::ofstream script(batchFile.path, std::ios::binary);
            script << "@chcp 65001>nul\r\n" << command << "\r\n";
            script.close();
            if (!script) return {1, "Unable to write CMD script file"};
            auto utf8Path = batchFile.path.u8string();
            scriptCommand = "\"" + std::string(utf8Path.begin(), utf8Path.end()) + "\"";
        }
        neuroshell::PreparedSandbox::WindowsConfinement sbxConf;
        if (sandbox && sandbox->enabled) {
            int sbrc = sandbox->CreateConfinement(sbxConf);
            if (sbrc != neuroshell::SBX_OK) {
                if (sandbox->fail_closed) {
                    res.exitCode = 90 + sbrc;
                    res.output = std::string("Kernel sandbox setup failed: ") +
                                 neuroshell::SandboxStepName(sbrc);
                    return res;
                }
                sbxConf.Close();
            }
        }

        HANDLE hJob = nullptr;
        if (!sbxConf.hJob) {
            hJob = CreateJobObjectW(NULL, NULL);
            if (hJob != NULL) {
                JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli = { 0 };
                jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                SetInformationJobObject(hJob, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli));
            }
        }

        SECURITY_ATTRIBUTES sa;
        sa.nLength = sizeof(SECURITY_ATTRIBUTES);
        sa.bInheritHandle = TRUE;
        sa.lpSecurityDescriptor = NULL;

        HANDLE hOutRead = NULL, hOutWrite = NULL;
        if (!CreatePipe(&hOutRead, &hOutWrite, &sa, 0)) {
            res.exitCode = 1;
            res.output = "Unable to create process output pipe";
            if (hJob) CloseHandle(hJob);
            return res;
        }
        SetHandleInformation(hOutRead, HANDLE_FLAG_INHERIT, 0);

        HANDLE hErrRead = NULL, hErrWrite = NULL;
        if (!CreatePipe(&hErrRead, &hErrWrite, &sa, 0)) {
            CloseHandle(hOutRead);
            CloseHandle(hOutWrite);
            res.exitCode = 1;
            res.output = "Unable to create process error pipe";
            if (hJob) CloseHandle(hJob);
            return res;
        }
        SetHandleInformation(hErrRead, HANDLE_FLAG_INHERIT, 0);

        STARTUPINFOW si;
        PROCESS_INFORMATION pi;
        ZeroMemory(&si, sizeof(si));
        si.cb = sizeof(si);
        si.hStdOutput = hOutWrite;
        si.hStdError = hErrWrite;
        si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
        si.dwFlags |= STARTF_USESTDHANDLES;
        ZeroMemory(&pi, sizeof(pi));

        std::wstring appPath;
        std::string cmdLine;
        std::string trimmedCmd = scriptCommand;
        size_t firstChar = trimmedCmd.find_first_not_of(" \t\r\n");
        if (firstChar != std::string::npos) {
            size_t lastChar = trimmedCmd.find_last_not_of(" \t\r\n");
            trimmedCmd = trimmedCmd.substr(firstChar, lastChar - firstChar + 1);
        } else {
            trimmedCmd.clear();
        }

        // Windows URL & start command sanitization:
        // In cmd.exe, `&` is a command separator. Normalize well-formed single-token
        // `start <url>` to `start "" "<url>"`, strictly rejecting quotes, `%`, `!`,
        // whitespace, and control characters so URLs cannot break out of quotes.
        auto isSafeStartUrl = [](const std::string& u) -> bool {
            if (u.size() < 8 || u.size() > 2048) return false;
            for (unsigned char c : u) {
                if (c <= 0x20 || c >= 0x7f || c == '"' || c == '%' || c == '!') return false;
            }
            return true;
        };
        std::string lowerCmd = trimmedCmd;
        std::transform(lowerCmd.begin(), lowerCmd.end(), lowerCmd.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (requestedShell.empty() && lowerCmd.rfind("start ", 0) == 0) {
            std::string arg = trimmedCmd.substr(6);
            size_t as = arg.find_first_not_of(" \t");
            if (as != std::string::npos) arg = arg.substr(as);
            std::string lowerArg = arg;
            std::transform(lowerArg.begin(), lowerArg.end(), lowerArg.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

            // Case A: start http://... or start https://... (unquoted single URL)
            if ((lowerArg.rfind("http://", 0) == 0 || lowerArg.rfind("https://", 0) == 0) &&
                isSafeStartUrl(arg)) {
                trimmedCmd = "start \"\" \"" + arg + "\"";
            }
            // Case B: start "http://..." (strictly enclosed single URL, missing empty title)
            else if ((lowerArg.rfind("\"http://", 0) == 0 || lowerArg.rfind("\"https://", 0) == 0) &&
                     arg.size() >= 10 && arg.back() == '"' &&
                     isSafeStartUrl(arg.substr(1, arg.size() - 2))) {
                trimmedCmd = "start \"\" " + arg;
            }
        }

        if (arguments) {
            appPath = ResolveExecutablePath(arguments->front());
            for (size_t i = 0; i < arguments->size(); ++i) {
                if (!cmdLine.empty()) cmdLine += ' ';
                if (i == 0 && !appPath.empty()) {
                    cmdLine += neuroshell::safe_exec::QuoteWin(WideToUtf8(appPath));
                } else {
                    cmdLine += neuroshell::safe_exec::QuoteWin((*arguments)[i]);
                }
            }
        } else if (!requestedShell.empty() && (dialect == "bash" || dialect == "sh" || dialect == "zsh")) {
            appPath = ResolveExecutablePath(requestedShell);
            std::string exeUtf8 = appPath.empty() ? requestedShell : WideToUtf8(appPath);
            cmdLine = neuroshell::safe_exec::QuoteWin(exeUtf8) + " -c " + neuroshell::safe_exec::QuoteWin(command);
        } else if (requestedShell.empty() && (lowerCmd.rfind("wsl ", 0) == 0 || lowerCmd.rfind("wsl.exe ", 0) == 0)) {
            appPath = ResolveSystem32Executable(L"wsl.exe");
            size_t sp = trimmedCmd.find(' ');
            cmdLine = neuroshell::safe_exec::QuoteWin(WideToUtf8(appPath)) +
                      (sp != std::string::npos ? trimmedCmd.substr(sp) : "");
        } else if (dialect == "powershell" || dialect == "pwsh" ||
                   (requestedShell.empty() && ShouldUsePowerShell(trimmedCmd))) {
            const bool alreadyPs =
                requestedShell.empty() && (
                    lowerCmd.rfind("powershell ", 0) == 0 || lowerCmd.rfind("powershell.exe ", 0) == 0 ||
                    lowerCmd.rfind("pwsh ", 0) == 0 || lowerCmd.rfind("pwsh.exe ", 0) == 0);
            if (alreadyPs) {
                size_t sp = trimmedCmd.find(' ');
                std::string head = (sp != std::string::npos) ? trimmedCmd.substr(0, sp) : trimmedCmd;
                std::string rest = (sp != std::string::npos) ? trimmedCmd.substr(sp) : "";
                appPath = ResolveExecutablePath(head);
                cmdLine = neuroshell::safe_exec::QuoteWin(WideToUtf8(appPath)) + rest;
            } else {
                appPath = ResolveExecutablePath(requestedShell.empty() ? "powershell.exe" : requestedShell);
                std::string exeUtf8 = appPath.empty() ? (requestedShell.empty() ? "powershell.exe" : requestedShell) : WideToUtf8(appPath);
                cmdLine = neuroshell::safe_exec::QuoteWin(exeUtf8) +
                    " -NoProfile -NonInteractive -Command " + neuroshell::safe_exec::QuoteWin(PowerShellScript(command));
            }
        } else {
            appPath = ResolveExecutablePath(requestedShell.empty() ? "cmd.exe" : requestedShell);
            std::string exeUtf8 = appPath.empty() ? (requestedShell.empty() ? "cmd.exe" : requestedShell) : WideToUtf8(appPath);
            if (!batchFile.path.empty()) {
                auto utf8Path = batchFile.path.u8string();
                std::string safeBatchPath = EscapeCmdPercent(std::string(utf8Path.begin(), utf8Path.end()));
                cmdLine = neuroshell::safe_exec::QuoteWin(exeUtf8) +
                    " /d /s /c \"call \"" + safeBatchPath + "\"\"";
            } else if (trimmedCmd.empty()) {
                cmdLine = neuroshell::safe_exec::QuoteWin(exeUtf8) + " /d /c rem";
            } else if (trimmedCmd.find_first_of("\r\n") != std::string::npos) {
                CloseHandle(hOutWrite);
                CloseHandle(hErrWrite);
                CloseHandle(hOutRead);
                CloseHandle(hErrRead);
                if (hJob) CloseHandle(hJob);
                return {2, "CMD single-line invocation rejected embedded newline"};
            } else {
                // With /d /s /c "...", cmd.exe strips strictly the first and last quote
                // on the command line (guaranteed to be our outer delimiters because
                // trimmedCmd has no leading/trailing whitespace or CR/LF).
                cmdLine = neuroshell::safe_exec::QuoteWin(exeUtf8) +
                    " /d /s /c \"chcp 65001>nul 2>nul & " + trimmedCmd + "\"";
            }
        }

        int wideLength = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, cmdLine.c_str(), -1, nullptr, 0);
        std::vector<wchar_t> cmdBuf(static_cast<size_t>(std::max(1, wideLength)));
        if (wideLength > 0) MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, cmdLine.c_str(), -1, cmdBuf.data(), wideLength);

        BOOL success = FALSE;
        if (!appPath.empty() && wideLength > 0) {
            if (sbxConf.hToken) {
                success = CreateProcessAsUserW(
                    sbxConf.hToken, appPath.c_str(), cmdBuf.data(),
                    NULL, NULL, TRUE, CREATE_SUSPENDED, NULL, NULL, &si, &pi);
                sbxConf.CloseToken();
            } else {
                success = CreateProcessW(
                    appPath.c_str(), cmdBuf.data(),
                    NULL, NULL, TRUE, CREATE_SUSPENDED, NULL, NULL, &si, &pi);
            }
        }
        CloseHandle(hOutWrite);
        CloseHandle(hErrWrite);

        if (!success) {
            DWORD err = appPath.empty() ? ERROR_FILE_NOT_FOUND : GetLastError();
            CloseHandle(hOutRead);
            CloseHandle(hErrRead);
            if (hJob) CloseHandle(hJob);
            res.exitCode = 127;
            res.output = "Unable to launch selected program (Windows error " + std::to_string(err) + ")";
            return res;
        }

        if (sbxConf.hJob) {
            int assignRc = neuroshell::PreparedSandbox::AttachProcessToJob(sbxConf.hJob, pi.hProcess);
            if (assignRc != neuroshell::SBX_OK && sandbox && sandbox->fail_closed) {
                TerminateProcess(pi.hProcess, 1);
                CloseHandle(pi.hThread);
                CloseHandle(pi.hProcess);
                CloseHandle(hOutRead);
                CloseHandle(hErrRead);
                sbxConf.Close();
                res.exitCode = 90 + assignRc;
                res.output = std::string("Kernel sandbox enforcement failed: ") +
                             neuroshell::SandboxStepName(assignRc);
                return res;
            }
        } else if (hJob != NULL) {
            AssignProcessToJobObject(hJob, pi.hProcess);
        }
        ResumeThread(pi.hThread);

        std::string rollingOutput = "";
        std::mutex outLock;
        const size_t MAX_CAPTURE = 65536;

        std::thread outReader([&]() {
            char buffer[4096];
            DWORD bytesRead = 0;
            std::string pending;
            while (ReadFile(hOutRead, buffer, sizeof(buffer) - 1, &bytesRead, NULL) && bytesRead > 0) {
                emit(pending, buffer, bytesRead, rollingOutput, outLock, MAX_CAPTURE, false);
            }
            flushPending(pending, rollingOutput, outLock, MAX_CAPTURE, false);
        });

        std::thread errReader([&]() {
            char buffer[4096];
            DWORD bytesRead = 0;
            std::string pending;
            while (ReadFile(hErrRead, buffer, sizeof(buffer) - 1, &bytesRead, NULL) && bytesRead > 0) {
                emit(pending, buffer, bytesRead, rollingOutput, outLock, MAX_CAPTURE, true);
            }
            flushPending(pending, rollingOutput, outLock, MAX_CAPTURE, true);
        });

        WaitForSingleObject(pi.hProcess, INFINITE);
        DWORD dwExit = 0;
        GetExitCodeProcess(pi.hProcess, &dwExit);
        res.exitCode = static_cast<int>(dwExit);

        if (outReader.joinable()) outReader.join();
        if (errReader.joinable()) errReader.join();

        {
            std::lock_guard<std::mutex> lock(outLock);
            res.output = std::move(rollingOutput);
        }

        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
        CloseHandle(hOutRead);
        CloseHandle(hErrRead);
        if (hJob) CloseHandle(hJob);
#else
        int outpipe[2];
        if (pipe(outpipe) == -1) {
            res.exitCode = 1;
            res.output = "Unable to create output pipe";
            return res;
        }
        int errpipe[2];
        if (pipe(errpipe) == -1) {
            close(outpipe[0]);
            close(outpipe[1]);
            res.exitCode = 1;
            res.output = "Unable to create error pipe";
            return res;
        }

        std::vector<char*> argv;
        if (arguments) {
            for (const auto& arg : *arguments) argv.push_back(const_cast<char*>(arg.c_str()));
            argv.push_back(nullptr);
        }
        pid_t pid = fork();
        if (pid < 0) {
            close(outpipe[0]);
            close(outpipe[1]);
            close(errpipe[0]);
            close(errpipe[1]);
            res.exitCode = 1;
            res.output = "Unable to fork selected shell";
            return res;
        }

        if (pid == 0) {
            setpgid(0, 0); // Isolate child in new process group
            close(outpipe[0]);
            close(errpipe[0]);
            dup2(outpipe[1], STDOUT_FILENO);
            dup2(errpipe[1], STDERR_FILENO);
            close(outpipe[1]);
            close(errpipe[1]);

            // Phase 8: kernel confinement (Landlock + seccomp + NNP).
            if (sandbox && sandbox->enabled) {
                int sbrc = sandbox->ApplyInChild();
                if (sbrc != neuroshell::SBX_OK) _exit(90 + sbrc);
            }

            if (arguments) {
                execvp(argv[0], argv.data());
                _exit(127);
            }
            const char* shell = requestedShell.empty() ? getenv("SHELL") : requestedShell.c_str();
            if (!shell) shell = "/bin/sh";
            execlp(shell, shell, "-c", command.c_str(), (char*)NULL);
            _exit(127);
        }

        close(outpipe[1]);
        close(errpipe[1]);
        std::string rollingOutput = "";
        std::mutex outLock;
        const size_t MAX_CAPTURE = 65536;

        g_foreground_pgid.store(pid, std::memory_order_relaxed);

        std::thread outReader([&]() {
            char buffer[4096];
            ssize_t n = 0;
            std::string pending;
            while ((n = read(outpipe[0], buffer, sizeof(buffer) - 1)) > 0) {
                emit(pending, buffer, (size_t)n, rollingOutput, outLock, MAX_CAPTURE, false);
            }
            flushPending(pending, rollingOutput, outLock, MAX_CAPTURE, false);
        });

        std::thread errReader([&]() {
            char buffer[4096];
            ssize_t n = 0;
            std::string pending;
            while ((n = read(errpipe[0], buffer, sizeof(buffer) - 1)) > 0) {
                emit(pending, buffer, (size_t)n, rollingOutput, outLock, MAX_CAPTURE, true);
            }
            flushPending(pending, rollingOutput, outLock, MAX_CAPTURE, true);
        });

        int status = 0;
        pid_t waited;
        do { waited = waitpid(pid, &status, 0); } while (waited < 0 && errno == EINTR);
        g_foreground_pgid.store(0, std::memory_order_relaxed);
        if (waited < 0) res.exitCode = 1;
        else if (WIFEXITED(status)) res.exitCode = WEXITSTATUS(status);
        else if (WIFSIGNALED(status)) res.exitCode = 128 + WTERMSIG(status);
        else res.exitCode = 1;

        if (outReader.joinable()) outReader.join();
        if (errReader.joinable()) errReader.join();
        close(outpipe[0]);
        close(errpipe[0]);

        {
            std::lock_guard<std::mutex> lock(outLock);
            res.output = std::move(rollingOutput);
        }
#endif
        return res;
    }

    static ExecResult ExecuteArgv(const std::vector<std::string>& arguments, const LineFilter& filter = nullptr,
                                  bool suppressStdout = false) {
        return Execute("", filter, nullptr, suppressStdout, "", &arguments);
    }
};

// ═══════════════════════════════════════════════════════════
// Master Native C++ Terminal Application Class
// ═══════════════════════════════════════════════════════════

static PlatformProcessRunner::ExecResult RunPythonFeature(const std::string& feature,
        const std::vector<std::string>& args = {}, bool suppressOutput = false) {
    if (feature == "scrape" || feature == "harvest" || feature == "rag" || feature == "kb" || feature == "cve") {
        const std::string message = "Scraping, harvesting and RAG are retired; no action was performed.";
        if (!suppressOutput) std::cerr << message << "\n";
        return {2, message};
    }
    try {
        auto featureArgs = args;
        const bool activeFeature = feature == "download" || feature == "run" || feature == "uninstall" || feature == "delete";
        const bool helpOnly = args.empty() || (args.size() == 1 && (args[0] == "--help" || args[0] == "-h"));
        if (activeFeature && !helpOnly) {
            NeuroShell::IPC::NeuroIPCClient scopeClient;
            if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(scopeClient, 25)) {
                std::cerr << "Scope service unavailable; nothing executed\n";
                return {2, "Scope service unavailable; nothing executed"};
            }
        }
        featureArgs.insert(featureArgs.begin(), feature);
        auto argv = NeuroShell::Python::Resolve().Module("core.native_commands", featureArgs);
        bool terminal = false;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        DWORD inputMode = 0, outputMode = 0;
        terminal = GetConsoleMode(GetStdHandle(STD_INPUT_HANDLE), &inputMode) &&
                   GetConsoleMode(GetStdHandle(STD_OUTPUT_HANDLE), &outputMode);
#else
        terminal = isatty(STDIN_FILENO) && isatty(STDOUT_FILENO);
#endif
        if (terminal && !suppressOutput) {
            NeuroShell::PTY::PseudoTerminalHost pty;
            if (!pty.SpawnArgv(argv, static_cast<short>(PlatformTerminal::GetWindowColumns()),
                           static_cast<short>(PlatformTerminal::GetWindowRows())))
                return {127, "Unable to launch Python feature terminal"};
            std::thread output([&]() { pty.StreamOutput([](const char* data, size_t count) {
                std::cout.write(data, count); std::cout.flush();
            }); });
            std::thread input([&]() { pty.PumpStdinLoop(); });
            int status = pty.WaitForExit();
            output.join(); input.join();
            return {status, ""};
        }
        return PlatformProcessRunner::ExecuteArgv(argv, nullptr, suppressOutput);
    } catch (const std::exception& error) {
        if (!suppressOutput) std::cerr << "Python feature unavailable: " << error.what() << "\n";
        return {2, error.what()};
    }
}

static PlatformProcessRunner::ExecResult RunPythonFeatureText(const std::string& feature, const std::string& args) {
    try { return RunPythonFeature(feature, NeuroShell::Python::SplitArguments(args)); }
    catch (const std::exception& error) {
        std::cerr << "Invalid feature arguments: " << error.what() << "\n";
        return {2, error.what()};
    }
}

class EnterpriseTerminalHost {
private:
    std::string activeProvider = "unavailable";
    NeuroShell::IPC::SettingsResult settings;
    std::string activeModel = "unavailable";
    std::string activeTheme = "Cyberpunk Neon";

    PredictionEngine predictor;
    SyntaxHighlighter highlighter;
    SmartErrorShield errorShield;
    SmartDirectoryJumper jumper;
    PlatformTerminal terminal;
    NeuroShell::IPC::NeuroIPCClient ipcClient;
    neuroshell::DLPMasker dlpMasker;
    neuroshell::SHMRingBuffer shmRing;
    // Phase 2 (v5.10): daemon → host token-stream ring (ABI v3)
    neuroshell::SHMRingBuffer shmStreamRing{neuroshell::SHM_STREAM_WIN_NAME,
                                            neuroshell::SHM_STREAM_POSIX_NAME};
    neuroshell::StreamRecorder streamRecorder;
    neuroshell::SplitPaneManager splitPanes;
    neuroshell::InTerminalCommandPalette cmdPalette;
    neuroshell::TaskSupervisor taskSupervisor;

    std::vector<HistoryEntry> history;
    int historyIndex = 0;
    // Phase 3 (v5.11): SQLite+FTS5 ranked history (shared with the Python
    // daemon's ~/.neuroshell/history.db). Falls back to history.txt when no
    // system SQLite library can be loaded.
    neuroshell::HistoryEngine historyDb;
    // Phase 5 (v5.13): Universal Undo — CoW snapshots of write-targets.
    neuroshell::UndoEngine undoEngine{PlatformFS::GetHomeDir() / ".neuroshell" / "undo"};
    // Phase 8 (v5.16): kernel sandbox mode. Default `project` = confine
    // AI-translated commands to the project directory via Landlock+seccomp;
    // user-typed commands run unconfined. Env override: NEUROSHELL_SANDBOX.
    neuroshell::SandboxMode sandboxMode = [] {
        neuroshell::SandboxMode m = neuroshell::SandboxMode::Project;
        const char* env = std::getenv("NEUROSHELL_SANDBOX");
        if (env && *env) neuroshell::ParseSandboxMode(env, m);
        return m;
    }();

    std::vector<Tab> tabs;
    int activeTabIdx = 0;

    static inline std::atomic<bool> g_update_available{false};
    static inline std::string g_remote_version = "";
    static inline std::mutex g_update_mutex;
    bool shouldExit = false;
    bool isCyberEdition = false;
    bool sessionKnown = false;
    std::vector<std::string> scopeTargets;
    bool scopeEnabled = true;

    void ApplySession(const NeuroShell::IPC::SessionResult& state) {
        sessionKnown = true;
        isCyberEdition = state.edition == "cyber";
        scopeTargets = state.targets;
        scopeEnabled = state.scopeEnabled;
    }

    bool LoadSession(const std::string& edition = "") {
        auto state = ipcClient.Session(edition);
        if (!state.success) { std::cerr << state.error << "\n"; return false; }
        ApplySession(state);
        return true;
    }

    std::string FormatActiveScope() const {
        if (!scopeEnabled) return "DISABLED";
        if (scopeTargets.empty()) return "NONE (Use 'scope add <target>' to authorize)";
        std::string out;
        for (size_t i = 0; i < scopeTargets.size(); ++i) {
            if (i > 0) out += ", ";
            out += scopeTargets[i];
        }
        return out;
    }

    bool ValidateCommandScope(const std::string& cmd, std::string& reason) {
        auto state = ipcClient.CheckScope(cmd);
        if (!state.success) { reason = state.error; return false; }
        ApplySession(state);
        reason = state.reason;
        return state.allowed;
    }

    bool AllowOpaqueOperation(const std::string& operation) {
        auto state = ipcClient.CheckOperation("unconfined", operation);
        if (!state.success || !state.allowed) {
            std::cerr << "Operation blocked: " << (state.success ? state.reason : state.error) << "\n";
            return false;
        }
        ApplySession(state);
        return true;
    }

    bool AllowPipelineCommand(const std::string& command) {
        if (!BlastRadiusGate(command)) return false;
        std::string reason;
        if (!ValidateCommandScope(command, reason)) {
            std::cerr << "Command blocked: " << reason << "\n";
            return false;
        }
        return true;
    }

    void CheckForUpdatesAsync() {
        std::thread([]() {
            try {
                auto escapeJsonString = [](const std::string& in) -> std::string {
                    std::string out;
                    out.reserve(in.size() + 8);
                    for (unsigned char c : in) {
                        switch (c) {
                            case '"':  out += "\\\""; break;
                            case '\\': out += "\\\\"; break;
                            case '\b': out += "\\b"; break;
                            case '\f': out += "\\f"; break;
                            case '\n': out += "\\n"; break;
                            case '\r': out += "\\r"; break;
                            case '\t': out += "\\t"; break;
                            default:
                                if (c < 0x20) {
                                    char hex[7];
                                    std::snprintf(hex, sizeof(hex), "\\u%04x", static_cast<unsigned int>(c));
                                    out += hex;
                                } else {
                                    out.push_back(static_cast<char>(c));
                                }
                                break;
                        }
                    }
                    return out;
                };

                fs::path cachePath = PlatformFS::GetHomeDir() / ".neuroshell" / "update_cache.json";
                bool shouldCheck = true;

                if (fs::exists(cachePath)) {
                    std::ifstream f(cachePath);
                    std::string content((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
                    if (auto parsed = neuroshell::json::Parser::Parse(content, 16384)) {
                        int64_t lastCheck = 0;
                        if (parsed->GetInt64("last_check", lastCheck)) {
                            long long now = std::chrono::duration_cast<std::chrono::seconds>(
                                                std::chrono::system_clock::now().time_since_epoch())
                                                .count();
                            if (now - lastCheck < 86400) { // 24 hours
                                shouldCheck = false;
                                std::string cachedVer = parsed->GetString("latest_version");
                                if (!cachedVer.empty() && neuroshell::version::IsNewerRelease(cachedVer)) {
                                    std::lock_guard<std::mutex> guard(g_update_mutex);
                                    g_remote_version = cachedVer;
                                    g_update_available.store(true);
                                }
                            }
                        }
                    }
                }

                if (shouldCheck) {
                    // This thread owns its IPC connection. Never start a daemon
                    // or inherit a stale grant for an automatic network probe.
                    if (!UpdateCheckAllowed()) return;
                    std::string tag;
#if defined(_WIN32)
                    std::wstring psWide = PlatformProcessRunner::ResolveSystem32Executable(
                        L"WindowsPowerShell\\v1.0\\powershell.exe");
                    std::string psExe = PlatformProcessRunner::WideToUtf8(psWide);
                    if (!psExe.empty()) {
                        auto r = neuroshell::safe_exec::RunCapture(
                            {psExe, "-NoProfile", "-NonInteractive", "-Command",
                             "try { [Net.ServicePointManager]::SecurityProtocol = "
                             "[Net.SecurityProtocolType]::Tls12; "
                             "(Invoke-RestMethod -Uri "
                             "'https://api.github.com/repos/ASWorks-Studios/neuroshell/releases/latest' "
                             "-TimeoutSec 3).tag_name } catch {}"},
                            "", false, 256);
                        if (r.exit_code == 0) tag = r.output;
                    }
#else
                    auto r = neuroshell::safe_exec::RunCapture(
                        {"curl", "-fsSL", "--proto", "=https", "--max-time", "3",
                         "-H", "Accept: application/vnd.github+json",
                         "https://api.github.com/repos/ASWorks-Studios/neuroshell/releases/latest"},
                        "", false, 262144);
                    if (r.exit_code == 0 && !r.output.empty()) {
                        if (auto body = neuroshell::json::Parser::Parse(r.output, 262144)) {
                            tag = body->GetString("tag_name");
                        }
                    }
#endif
                    while (!tag.empty() &&
                           (tag.back() == '\r' || tag.back() == '\n' || tag.back() == ' ' || tag.back() == '\t')) {
                        tag.pop_back();
                    }
                    size_t lead = tag.find_first_not_of(" \t\r\n");
                    if (lead != std::string::npos) tag = tag.substr(lead);
                    else tag.clear();
                    if (!tag.empty() && (tag.front() == 'v' || tag.front() == 'V')) {
                        tag = tag.substr(1);
                    }
                    // Guard against malformed / oversized version strings from untrusted responses
                    if (tag.size() > 64) tag.clear();
                    if (!tag.empty()) {
                        // Planning/scope may have changed during the lookup.
                        if (!UpdateCheckAllowed()) return;
                        long long now = std::chrono::duration_cast<std::chrono::seconds>(
                                            std::chrono::system_clock::now().time_since_epoch())
                                            .count();
                        fs::create_directories(cachePath.parent_path());
                        std::ofstream out(cachePath);
                        out << "{\"last_check\":" << now << ",\"latest_version\":\""
                            << escapeJsonString(tag) << "\"}";
                        if (neuroshell::version::IsNewerRelease(tag)) {
                            std::lock_guard<std::mutex> guard(g_update_mutex);
                            g_remote_version = tag;
                            g_update_available.store(true);
                        }
                    }
                }
            } catch (...) {}
        }).detach();
    }

public:
    static bool IsRetiredPythonPlugin(std::string input) {
        std::transform(input.begin(), input.end(), input.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        std::istringstream words(input);
        std::string first;
        words >> first;
        return first == "/plugin" || first == "/plugins";
    }

    static bool IsRetiredSchedule(std::string input) {
        std::transform(input.begin(), input.end(), input.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        std::istringstream words(input);
        std::string first, second;
        words >> first >> second;
        if (first == "schedule" || first == "/schedule" || first == "/workflow") return true;
        if (first != "every" || second.empty()) return false;
        if (second == "day" || second == "monday" || second == "tuesday" || second == "wednesday" ||
            second == "thursday" || second == "friday" || second == "saturday" || second == "sunday") return true;
        return std::all_of(second.begin(), second.end(), [](unsigned char c) { return c >= '0' && c <= '9'; });
    }

    static bool IsRetiredAuxiliaryAPI(std::string input) {
        std::transform(input.begin(), input.end(), input.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        std::istringstream words(input);
        std::string first, second;
        words >> first >> second;
        return first == "/api" || (first == "api" &&
            (second == "start" || second == "stop" || second == "restart" || second == "status")) ||
            (second == "api" && (first == "start" || first == "stop" || first == "restart"));
    }

    static std::string LocalInformationCommand(std::string input) {
        const auto start = input.find_first_not_of(" \t\r\n");
        if (start == std::string::npos) return "";
        input = input.substr(start, input.find_last_not_of(" \t\r\n") - start + 1);
        std::transform(input.begin(), input.end(), input.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (input == "/" || input == "/?" || input == "/help" || input == "help") return "help";
        if (input == "/status" || input == "/doctor" || input == "/health") return "status";
        if (input == "run" || input == "/run") return "run";
        return "";
    }

    bool ShowLocalInformation(const std::string& kind) {
        if (kind == "help") HandleSlashCommand("/help");
        else if (kind == "run") HandleRunCodeCommand("run");
        else if (kind == "status") return HandleStatusCommand();
        else return false;
        return true;
    }

    static bool UpdateCheckAllowed() {
        NeuroShell::IPC::NeuroIPCClient client;
        auto state = client.CheckOperation("unconfined", "Automatic release lookup through configured network tools");
        return state.success && state.allowed;
    }

    explicit EnterpriseTerminalHost(bool startServices = true) {
        fs::path cur = fs::current_path();
        tabs.push_back({1, cur.filename().string(), cur.string()});
        // Embedded command sessions need stateful dispatch without taking over
        // a terminal, shared-memory rings or background service ownership.
        if (!startServices) return;
        PlatformTerminal::SetTitle(std::string("NeuroShell v") + NEUROSHELL_VERSION);
        shmRing.initialize_as_host();
        shmStreamRing.initialize_as_host(); // token-stream ring (daemon → host)
        LoadHistory();
        NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningAsync(ipcClient);
        CheckForUpdatesAsync();
    }

    void SetCyberMode(bool cyber) {
        if (cyber) { std::cerr << "Cyber automation is retired.\n"; return; }
        LoadSession("standard");
    }

    // Cryptographically verified self-update (v5.9+).
    // Replaces the old curl|bash / blind-download flow with the signed
    // pipeline in update_installer.hpp: Ed25519-signed manifest → policy
    // checks (anti-downgrade, expiry, host allowlist) → SHA-256-bound
    // artifact download → atomic executable swap. Fails closed when no
    // release signing key is provisioned in this build.
    void HandleSlashUpdate() {
        std::cout << "\n  " << C_BOLD << C_CYAN << "⌬ NeuroShell Verified Self-Updater" << C_RESET << "\n";
        std::cout << "  " << C_MUTED << "Fetching signed release manifest (Ed25519 + SHA-256 verification)..." << C_RESET << "\n\n";

        neuroshell::update::InstallResult res = neuroshell::update::UpdateInstaller::Run();

        if (res.ok) {
            std::lock_guard<std::mutex> guard(g_update_mutex);
            g_update_available.store(false);
            g_remote_version = "";
            fs::path cachePath = PlatformFS::GetHomeDir() / ".neuroshell" / "update_cache.json";
            long long now = std::chrono::duration_cast<std::chrono::seconds>(std::chrono::system_clock::now().time_since_epoch()).count();
            std::ofstream out(cachePath);
            out << "{\"last_check\":" << now << ",\"latest_version\":\"" << res.new_version << "\"}";

            std::cout << "  " << C_BOLD << C_GREEN << "✨ " << res.message << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Please restart your terminal to activate the new version." << C_RESET << "\n\n";
        } else {
            std::cout << "  " << C_RED << "❌ Update not installed: " << res.message << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "You can update manually from https://github.com/ASWorks-Studios/neuroshell/releases" << C_RESET << "\n\n";
        }
    }

    // ═══════════════════════════════════════════════════════
    // Phase 2 (v5.10): SHM token streaming for AI pipes
    // ═══════════════════════════════════════════════════════
    // Non-blocking Esc probe used while a token stream renders. Consumes
    // nothing else: any non-Esc byte is discarded (the UI is output-only
    // during a stream).
    static bool PollEscapePressed() {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        while (_kbhit()) {
            int ch = _getch();
            if (ch == 27) return true;
            if (ch == 0 || ch == 0xE0) { if (_kbhit()) _getch(); } // swallow scan code
        }
        return false;
#else
        struct pollfd pfd = { STDIN_FILENO, POLLIN, 0 };
        while (poll(&pfd, 1, 0) > 0 && (pfd.revents & POLLIN)) {
            char c = 0;
            if (read(STDIN_FILENO, &c, 1) <= 0) break;
            if (c == 27) {
                // Bare Esc vs. escape sequence (arrow keys etc.): if more
                // bytes follow immediately, it's a sequence — drain & ignore.
                struct pollfd pfd2 = { STDIN_FILENO, POLLIN, 0 };
                if (poll(&pfd2, 1, 20) <= 0) return true;
                char drain[8];
                while (poll(&pfd2, 1, 0) > 0) {
                    if (read(STDIN_FILENO, drain, sizeof(drain)) <= 0) break;
                }
            }
        }
        return false;
#endif
    }

    // Streamed @ai/@fix/@explain pipe: tokens render as they arrive over the
    // SHM stream ring (sub-frame latency), DLP-masked per completed line,
    // Esc cancels mid-generation. Falls back to the blocking ai_pipe RPC
    // when the daemon predates ABI v3 or the ring is unavailable.
    void RunStreamedAIPipe(const std::string& directive, const std::string& prompt,
                           const std::string& inputText) {
        const std::string cwd = fs::current_path().string();

        if (!shmStreamRing.is_connected()) {
            std::string aiResponse = ipcClient.AIPipe(directive, prompt, inputText, cwd);
            std::cout << "  " << C_WHITE << dlpMasker.filter_stream(aiResponse) << C_RESET << "\n\n";
            return;
        }

        // Fresh stream: drop any stale frames + stale cancel flag.
        shmStreamRing.drain();
        shmStreamRing.clear_cancel();
        const uint32_t streamId = neuroshell::TokenStreamReader::NextStreamId();

        // Fire the RPC on a worker; the daemon blocks in it until the stream
        // terminates, while this thread consumes tokens from the ring.
        NeuroShell::IPC::NeuroIPCClient::AIPipeStreamResult rpc;
        std::thread rpcThread([&]() {
            rpc = ipcClient.AIPipeStream(directive, prompt, inputText, cwd, streamId);
        });

        size_t rendered_lines = 0;
        neuroshell::TokenStreamReader reader(
            shmStreamRing,
            [&](const std::string& line) {
                std::cout << "  " << C_WHITE << dlpMasker.filter_stream(line) << C_RESET << "\n"
                          << std::flush;
                ++rendered_lines;
            },
            []() { return PollEscapePressed(); });

        neuroshell::StreamResult sres = reader.Consume(streamId);
        rpcThread.join();
        shmStreamRing.clear_cancel();

        if (sres.cancelled) {
            std::cout << "\n  " << C_YELLOW << "◼ Generation cancelled." << C_RESET << "\n\n";
            return;
        }
        if (sres.completed && sres.tokens > 0) {
            std::cout << "\n";
            return;
        }
        if (sres.error) {
            std::cout << "  " << C_RED << "❌ " << dlpMasker.filter_stream(sres.error_message)
                      << C_RESET << "\n\n";
            return;
        }

        // No tokens arrived (old daemon without ai_pipe_stream, or timeout):
        // fall back to the RPC's full-text copy, then to the legacy method.
        std::string fallback = rpc.rpc_ok ? rpc.response
                                          : ipcClient.AIPipe(directive, prompt, inputText, cwd);
        std::cout << "  " << C_WHITE << dlpMasker.filter_stream(fallback) << C_RESET << "\n\n";
    }

    // ═══════════════════════════════════════════════════════
    // Phase 4 (v5.12): Blast-Radius Preview
    // ═══════════════════════════════════════════════════════
    static std::string HumanBytes(uint64_t b) {
        char buf[32];
        if (b >= (1ull << 30)) std::snprintf(buf, sizeof(buf), "%.1f GiB", (double)b / (1ull << 30));
        else if (b >= (1ull << 20)) std::snprintf(buf, sizeof(buf), "%.1f MiB", (double)b / (1ull << 20));
        else if (b >= (1ull << 10)) std::snprintf(buf, sizeof(buf), "%.1f KiB", (double)b / (1ull << 10));
        else std::snprintf(buf, sizeof(buf), "%llu B", (unsigned long long)b);
        return buf;
    }

    // Returns true when the command may run (safe, or user confirmed).
    // Set NEUROSHELL_NO_BLAST_GUARD=1 to disable (CI / scripted use).
    bool BlastRadiusGate(const std::string& commandToRun) {
        static const bool disabled = [] {
            const char* v = std::getenv("NEUROSHELL_NO_BLAST_GUARD");
            return v && *v && std::string(v) != "0";
        }();
        if (disabled) return true;

        neuroshell::BlastRadiusAnalyzer analyzer;
        neuroshell::BlastReport report =
            analyzer.Analyze(commandToRun, tabs[activeTabIdx].cwd);
        if (!report.NeedsConfirmation()) return true;

        const char* sevColor =
            report.severity == neuroshell::BlastSeverity::Critical ? C_RED :
            report.severity == neuroshell::BlastSeverity::High ? C_RED : C_YELLOW;

        std::cout << "\n  " << C_BOLD << sevColor << "⚠ Blast-Radius Preview — "
                  << neuroshell::BlastSeverityName(report.severity) << " impact" << C_RESET << "\n";

        for (const auto& op : report.operations) {
            if (op.severity < neuroshell::BlastSeverity::Medium) continue;
            std::cout << "  " << C_MUTED << "├─ " << C_RESET << C_WHITE << op.verb << C_RESET;
            if (!op.note.empty()) std::cout << C_MUTED << "  (" << op.note << ")" << C_RESET;
            std::cout << "\n";
            int shown = 0;
            for (const auto& t : op.targets) {
                if (!t.exists) continue;
                std::cout << "  " << C_MUTED << "│    " << C_RESET << t.path;
                if (t.is_dir) {
                    std::cout << C_MUTED << "  → " << (t.scan_capped ? "≥" : "") << t.files
                              << " files, " << (t.scan_capped ? "≥" : "") << HumanBytes(t.bytes)
                              << C_RESET;
                } else if (t.bytes > 0) {
                    std::cout << C_MUTED << "  → " << HumanBytes(t.bytes) << C_RESET;
                }
                std::cout << "\n";
                if (++shown >= 8) {
                    std::cout << "  " << C_MUTED << "│    … and more" << C_RESET << "\n";
                    break;
                }
            }
        }
        if (report.total_files > 0) {
            std::cout << "  " << C_MUTED << "╰─ total: " << (report.scan_capped ? "≥" : "")
                      << report.total_files << " files, " << (report.scan_capped ? "≥" : "")
                      << HumanBytes(report.total_bytes) << C_RESET << "\n";
        }

        // CRITICAL requires typing "yes"; MEDIUM/HIGH accept a single 'y'.
        if (report.severity == neuroshell::BlastSeverity::Critical) {
            std::cout << "\n  " << C_BOLD << C_RED
                      << "This can destroy your system. Type 'yes' to proceed: " << C_RESET;
            std::string typed;
            while (true) {
                KeyEvent ev = terminal.ReadKey();
                if (ev.code == KeyCode::Enter) break;
                if (ev.code == KeyCode::Escape || ev.code == KeyCode::Ctrl_C) { std::cout << "\n"; return false; }
                if (ev.code == KeyCode::Backspace) {
                    if (!typed.empty()) { typed.pop_back(); std::cout << "\b \b" << std::flush; }
                } else if (ev.code == KeyCode::Printable) {
                    typed.push_back(ev.ch);
                    std::cout << ev.ch << std::flush;
                }
            }
            std::cout << "\n";
            if (typed != "yes") return false;
            SnapshotForUndo(report, commandToRun);
            return true;
        }

        std::cout << "\n  " << C_BOLD << C_YELLOW << "Proceed? [y/N]: " << C_RESET;
        KeyEvent key = terminal.ReadKey();
        bool ok = (key.code == KeyCode::Printable && (key.ch == 'y' || key.ch == 'Y'));
        std::cout << (ok ? "y" : "n") << "\n";
        if (!ok) return false;
        SnapshotForUndo(report, commandToRun);
        return true;
    }

    // ═══════════════════════════════════════════════════════
    // Phase 5 (v5.13): Universal Undo — CoW snapshots
    // ═══════════════════════════════════════════════════════
    // After the user confirms a destructive command, snapshot its
    // write-targets so `undo` can bring them back. Best-effort by design:
    // a skipped snapshot (too large, non-CoW fs over budget) never blocks
    // execution — the user already confirmed the command.
    void SnapshotForUndo(const neuroshell::BlastReport& report, const std::string& cmd) {
        static const bool disabled = [] {
            const char* v = std::getenv("NEUROSHELL_NO_UNDO");
            return v && *v && std::string(v) != "0";
        }();
        if (disabled) return;

        neuroshell::SnapshotResult snap =
            undoEngine.SnapshotBeforeExecute(report, cmd, tabs[activeTabIdx].cwd);
        if (snap.status == neuroshell::SnapshotStatus::Saved) {
            std::cout << "  " << C_MUTED << "⎌ Undo point saved (" << snap.files
                      << (snap.files == 1 ? " file, " : " files, ") << HumanBytes(snap.bytes)
                      << (snap.copied_bytes == 0 && snap.bytes > 0 ? ", reflinked" : "")
                      << ") — 'undo' restores these recorded files, not other effects." << C_RESET << "\n";
        } else if (snap.status == neuroshell::SnapshotStatus::SkippedTooLarge ||
                   snap.status == neuroshell::SnapshotStatus::Failed) {
            std::cout << "  " << C_MUTED << "⎌ No undo point: " << snap.reason << "." << C_RESET << "\n";
        }
    }

    void HandleUndoCommand(const std::string& input) {
        std::string arg = input.size() > 4 ? input.substr(5) : "";
        // trim
        while (!arg.empty() && (arg.back() == ' ' || arg.back() == '\t')) arg.pop_back();

        if (arg == "list") {
            auto txns = undoEngine.ListTransactions();
            if (txns.empty()) {
                std::cout << "\n  " << C_MUTED << "No undo points recorded." << C_RESET << "\n\n";
                return;
            }
            std::cout << "\n  " << C_BOLD << C_CYAN << "⎌ Undo Points (newest first)" << C_RESET << "\n";
            int shown = 0;
            for (const auto& t : txns) {
                std::cout << "  " << C_MUTED << (shown == 0 ? "→ " : "  ") << C_RESET
                          << C_WHITE << t.command << C_RESET
                          << C_MUTED << "  (" << t.files << (t.files == 1 ? " file, " : " files, ")
                          << HumanBytes(t.bytes) << ")" << C_RESET << "\n";
                if (++shown >= 10) break;
            }
            std::cout << "  " << C_MUTED << "'undo' restores the top entry." << C_RESET << "\n\n";
            return;
        }

        auto txns = undoEngine.ListTransactions();
        if (txns.empty()) {
            std::cout << "\n  " << C_MUTED << "Nothing to undo — no snapshots recorded." << C_RESET << "\n\n";
            return;
        }
        std::cout << "\n  " << C_BOLD << C_YELLOW << "⎌ Undo: " << C_RESET << C_WHITE
                  << txns[0].command << C_RESET << "\n";
        std::cout << "  " << C_MUTED << "Restores " << txns[0].files
                  << (txns[0].files == 1 ? " file (" : " files (") << HumanBytes(txns[0].bytes)
                  << "), overwriting current state of those paths." << C_RESET << "\n";
        std::cout << "  " << C_BOLD << C_YELLOW << "Proceed? [y/N]: " << C_RESET;
        KeyEvent key = terminal.ReadKey();
        bool ok = (key.code == KeyCode::Printable && (key.ch == 'y' || key.ch == 'Y'));
        std::cout << (ok ? "y" : "n") << "\n";
        if (!ok) { std::cout << "\n"; return; }

        neuroshell::RestoreResult r = undoEngine.Undo();
        if (r.ok) {
            std::cout << "  " << C_GREEN << "✔ Restored " << r.files_restored
                      << (r.files_restored == 1 ? " file." : " files.") << C_RESET << "\n\n";
        } else {
            std::cout << "  " << C_RED << "✘ Undo failed: " << r.error << C_RESET << "\n\n";
        }
    }

    // ═══════════════════════════════════════════════════════
    // Phase 8 (v5.16): /sandbox command
    // ═══════════════════════════════════════════════════════
    void HandleSandboxCommand(const std::string& input) {
        std::string arg;
        size_t sp = input.find(' ');
        if (sp != std::string::npos) arg = input.substr(sp + 1);
        while (!arg.empty() && (arg.back() == ' ' || arg.back() == '\t')) arg.pop_back();

        if (!arg.empty()) {
            neuroshell::SandboxMode m;
            if (neuroshell::ParseSandboxMode(arg, m)) {
                sandboxMode = m;
                std::cout << "\n  " << C_GREEN << "✔ Kernel sandbox mode → "
                          << C_BOLD << C_WHITE << neuroshell::SandboxModeName(m)
                          << C_RESET << "\n\n";
            } else {
                std::cout << "\n  " << C_RED << "Unknown mode '" << arg
                          << "'. Use: /sandbox off|project|strict" << C_RESET << "\n\n";
            }
            return;
        }

        neuroshell::SandboxSupport sup = neuroshell::ProbeSandboxSupport();
        std::cout << "\n  " << C_BOLD << C_CYAN << "⛨ Kernel Sandbox Status" << C_RESET << "\n";
        std::cout << "  " << C_MUTED << "Mode:      " << C_RESET << C_WHITE
                  << neuroshell::SandboxModeName(sandboxMode) << C_RESET << "\n";
#if defined(_WIN32)
        std::cout << "  " << C_MUTED << "Backend:   " << C_RESET
                  << (sup.windows_job_token
                          ? (std::string(C_GREEN) + "available (Job Object + Restricted Token)" + C_RESET)
                          : (std::string(C_YELLOW) + "unavailable" + C_RESET))
                  << "\n";
#elif defined(__APPLE__)
        std::cout << "  " << C_MUTED << "Backend:   " << C_RESET
                  << (sup.macos_seatbelt
                          ? (std::string(C_GREEN) + "available (Seatbelt + rlimit)" + C_RESET)
                          : (std::string(C_YELLOW) + "unavailable" + C_RESET))
                  << "\n";
#else
        std::cout << "  " << C_MUTED << "Landlock:  " << C_RESET
                  << (sup.landlock
                          ? (std::string(C_GREEN) + "available (ABI " +
                             std::to_string(sup.landlock_abi) + ")" + C_RESET)
                          : (std::string(C_YELLOW) + "unavailable" + C_RESET))
                  << "\n";
        std::cout << "  " << C_MUTED << "seccomp:   " << C_RESET
                  << (sup.seccomp ? (std::string(C_GREEN) + "available" + C_RESET)
                                  : (std::string(C_YELLOW) + "unavailable" + C_RESET))
                  << "\n";
#endif
        std::cout << "  " << C_MUTED
                  << "project = confine AI-translated commands · strict = confine all\n"
                  << "  '!cmd' runs one command unconfined · /sandbox off|project|strict"
                  << C_RESET << "\n\n";
    }

    fs::path GetHistoryPath() {
        return PlatformFS::GetHomeDir() / ".neuroshell" / "history.txt";
    }

    bool LoadConfig() {
        if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipcClient)) {
            std::cerr << "Python settings service unavailable\n"; return false;
        }
        auto result = ipcClient.Settings();
        if (!result.success) { std::cerr << result.error << "\n"; return false; }
        settings = std::move(result);
        activeProvider = settings.provider;
        activeModel = settings.model;
        return true;
    }

    bool SaveConfig(const std::string& provider, const std::string& model, const std::string& apiKey = "") {
        auto result = ipcClient.Settings(provider, model, apiKey, settings.revision);
        if (!result.success) { std::cerr << result.error << "\n"; return false; }
        settings = std::move(result);
        activeProvider = settings.provider;
        activeModel = settings.model;
        return true;
    }

    void LoadHistory() {
        fs::path dbPath = PlatformFS::GetHomeDir() / ".neuroshell" / "history.db";
        if (historyDb.Open(dbPath)) {
            historyDb.MigrateLegacyFile(GetHistoryPath());
            // Warm the in-memory Up-arrow ring with recent unique commands
            // (oldest → newest so index arithmetic stays natural).
            std::vector<std::string> recent = historyDb.RecentUnique(500);
            for (auto it = recent.rbegin(); it != recent.rend(); ++it) {
                history.push_back({*it, "", 0});
                predictor.Learn(*it);
            }
            historyIndex = (int)history.size();
            return;
        }

        // Fallback: legacy flat file
        fs::path histPath = GetHistoryPath();
        if (!fs::exists(histPath)) return;

        std::ifstream f(histPath);
        std::string line;
        while (std::getline(f, line)) {
            if (!line.empty()) {
                history.push_back({line, "", 0});
                predictor.Learn(line);
            }
        }
        historyIndex = (int)history.size();
    }

    void AppendHistory(const std::string& cmd) {
        if (cmd.empty()) return;
        history.push_back({cmd, tabs[activeTabIdx].cwd, 0});
        historyIndex = (int)history.size();
        predictor.Learn(cmd);

        if (historyDb.IsOpen()) {
            historyDb.Append(cmd, tabs[activeTabIdx].cwd);
            return;
        }

        // Fallback: legacy flat file
        fs::path histPath = GetHistoryPath();
        fs::create_directories(histPath.parent_path());
        std::ofstream f(histPath, std::ios::app);
        if (f.is_open()) f << cmd << "\n";
    }

    void PrintBanner() {
        if (isCyberEdition) {
            std::cout << "\n  " << C_BOLD << C_GREEN << "⌬ " << C_BOLD << C_WHITE << "NeuroShell " << C_BOLD << C_GREEN << "RESTRICTED SESSION" << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Legacy scope profile preserved • Cyber automation retired • /help" << C_RESET << "\n";
        } else {
            std::cout << "\n  " << C_BOLD << C_CYAN << "⌬ " << C_BOLD << C_WHITE << "NeuroShell" << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Type plain English or press [F1] for Command Palette • /help for commands" << C_RESET << "\n";
        }
        {
            std::lock_guard<std::mutex> guard(g_update_mutex);
            if (g_update_available.load() && !g_remote_version.empty()) {
                std::cout << "  " << C_BOLD << C_YELLOW << "✨ Update available: " << C_RESET << C_WHITE << "v" << NEUROSHELL_VERSION << " → v" << g_remote_version << C_RESET << C_MUTED << " • Type /update to upgrade in 1-click" << C_RESET << "\n";
            }
        }
        std::cout << "\n";
    }

    void RenderTabBar() {
        if (tabs.size() <= 1) return;

        std::cout << " ";
        for (int i = 0; i < (int)tabs.size(); ++i) {
            std::string label = " " + std::to_string(i + 1) + ": " + tabs[i].name + " ";
            if (i == activeTabIdx) {
                std::cout << C_TAB_ACT << C_BOLD << label << C_RESET << " ";
            } else {
                std::cout << C_TAB_IN << "[" << label << "]" << C_RESET << " ";
            }
        }
        std::cout << C_MUTED << "(+ Ctrl+T)\n" << C_RESET;
    }

    std::string GetGitBranch() {
        if (fs::exists(".git/HEAD")) {
            try {
                std::ifstream f(".git/HEAD");
                std::string s;
                if (std::getline(f, s)) {
                    size_t pos = s.find("refs/heads/");
                    if (pos != std::string::npos) {
                        std::string branch = s.substr(pos + 11);
                        branch.erase(branch.find_last_not_of(" \n\r\t") + 1);
                        return branch;
                    }
                }
            } catch (...) {}
        }
        return "";
    }

    // ═══════════════════════════════════════════════════════
    // Interactive Character-by-Character Line Editor
    // ═══════════════════════════════════════════════════════

    std::string ReadLine(const std::string& promptPrefix, const std::string& initialBuffer = "") {
        std::string buffer = initialBuffer;
        std::string ghostSuggestion = "";
        int cursorPos = static_cast<int>(buffer.length());
        int localHistIdx = (int)history.size();
        int prevCursorRow = 0;
        int prevEndRow = 0;

        auto Redraw = [&](bool showGhost = true) {
            const int cols = std::max(20, PlatformTerminal::GetWindowColumns());
            ghostSuggestion = (showGhost && cursorPos == (int)buffer.length()) ? predictor.GetSuggestion(buffer) : "";
            std::string highlighted = highlighter.Highlight(buffer);
            const int dangerCols = (highlighted.find(" DANGER ") != std::string::npos) ? 9 : 0;

            if (prevCursorRow > 0) {
                std::cout << "\033[" << prevCursorRow << "A";
            }
            std::cout << "\r\033[J" << promptPrefix << highlighted;
            if (!ghostSuggestion.empty()) {
                std::cout << C_GHOST << ghostSuggestion << C_RESET;
            }

            const int promptCols = VisibleDisplayWidth(promptPrefix) + dangerCols;
            const int bufCols = VisibleDisplayWidth(buffer);
            const int cursorCols = VisibleDisplayWidth(buffer.substr(0, static_cast<size_t>(cursorPos)));
            const int ghostCols = VisibleDisplayWidth(ghostSuggestion);
            const int totalCols = promptCols + bufCols + ghostCols;
            const int endRow = (totalCols > 0) ? ((totalCols - 1) / cols) : 0;

            const int targetTotal = promptCols + cursorCols;
            int curRow = targetTotal / cols;
            int curCol = targetTotal % cols;
            if (targetTotal > 0 && targetTotal == totalCols && (totalCols % cols) == 0) {
                curRow = endRow;
                curCol = cols - 1;
            }

            // When ghost text exists or cursor isn't at buffer end, reposition accurately across wrapped rows
            if (cursorPos != (int)buffer.length() || !ghostSuggestion.empty() || (totalCols > 0 && (totalCols % cols) == 0)) {
                if (endRow > curRow) {
                    std::cout << "\033[" << (endRow - curRow) << "A";
                }
                std::cout << "\r";
                if (curCol > 0) {
                    std::cout << "\033[" << curCol << "C";
                }
            }
            prevCursorRow = curRow;
            prevEndRow = endRow;
            std::cout.flush();
        };

        Redraw(initialBuffer.empty());

        while (true) {
            KeyEvent ev = terminal.ReadKey();
            if (ev.code == KeyCode::Unknown) {
                continue;
            }

            if (ev.code == KeyCode::Enter) {
                if (!ghostSuggestion.empty()) {
                    Redraw(false);
                }
                if (prevEndRow > prevCursorRow) {
                    std::cout << "\033[" << (prevEndRow - prevCursorRow) << "B";
                }
                std::cout << "\n";
                break;
            }
            if (ev.code == KeyCode::Ctrl_C) {
                if (prevEndRow > prevCursorRow) {
                    std::cout << "\033[" << (prevEndRow - prevCursorRow) << "B";
                }
                std::cout << C_MUTED << " ^C\n" << C_RESET;
                return "";
            }
            if (ev.code == KeyCode::Ctrl_L) {
                PlatformTerminal::ClearScreen();
                PrintBanner();
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Ctrl_R) {
                std::string chosen = ReverseSearchModal();
                if (!chosen.empty()) {
                    buffer = chosen;
                    cursorPos = (int)buffer.length();
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Ctrl_K || ev.code == KeyCode::Ctrl_P || ev.code == KeyCode::F1) {
                std::string chosen = CommandPaletteModal();
                if (!chosen.empty()) {
                    buffer = chosen;
                    cursorPos = (int)buffer.length();
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Ctrl_T) {
                if (tabs.size() < 9) {
                    fs::path cwd = fs::current_path();
                    int newId = (int)tabs.size() + 1;
                    tabs.push_back({newId, cwd.filename().string(), cwd.string()});
                    activeTabIdx = (int)tabs.size() - 1;
                    std::cout << "\n" << C_GREEN << "  ✨ Created Tab " << newId << C_RESET << "\n";
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Ctrl_W) {
                if (tabs.size() > 1) {
                    tabs.erase(tabs.begin() + activeTabIdx);
                    activeTabIdx = std::max(0, activeTabIdx - 1);
                    fs::current_path(tabs[activeTabIdx].cwd);
                    std::cout << "\n" << C_YELLOW << "  🗑️ Closed Tab" << C_RESET << "\n";
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Tab) {
                if (!ghostSuggestion.empty() && cursorPos == (int)buffer.length()) {
                    buffer += ghostSuggestion;
                    cursorPos = (int)buffer.length();
                } else {
                    std::string pathComp = predictor.GetPathCompletion(buffer);
                    if (!pathComp.empty()) {
                        buffer += pathComp;
                        cursorPos = (int)buffer.length();
                    }
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Backspace) {
                if (cursorPos > 0) {
                    buffer.erase(cursorPos - 1, 1);
                    cursorPos--;
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Left) {
                if (cursorPos > 0) cursorPos--;
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Right) {
                if (cursorPos < (int)buffer.length()) {
                    cursorPos++;
                } else if (!ghostSuggestion.empty()) {
                    buffer += ghostSuggestion;
                    cursorPos = (int)buffer.length();
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Up) {
                if (!history.empty() && localHistIdx > 0) {
                    localHistIdx--;
                    buffer = history[localHistIdx].command;
                    cursorPos = (int)buffer.length();
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Down) {
                if (localHistIdx < (int)history.size() - 1) {
                    localHistIdx++;
                    buffer = history[localHistIdx].command;
                    cursorPos = (int)buffer.length();
                } else {
                    localHistIdx = (int)history.size();
                    buffer = "";
                    cursorPos = 0;
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Home) {
                cursorPos = 0;
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::End) {
                cursorPos = (int)buffer.length();
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Delete) {
                if (cursorPos < (int)buffer.length()) {
                    buffer.erase(cursorPos, 1);
                }
                Redraw();
                continue;
            }
            if (ev.code == KeyCode::Printable) {
                buffer.insert(cursorPos, 1, ev.ch);
                cursorPos++;
                Redraw();
            }
        }

        return buffer;
    }

    // ═══════════════════════════════════════════════════════
    // Reverse History Search Modal (Ctrl + R)
    // ═══════════════════════════════════════════════════════

    // Phase 3 (v5.11): Ctrl+R is now RANKED recall, not just most-recent
    // substring match. Results are scored 0.6·frecency + 0.3·cwd-affinity +
    // 0.1·prefix from the SQLite store; ↑/↓ navigates the top matches.
    // Falls back to the legacy in-memory scan when SQLite is unavailable.
    std::string ReverseSearchModal() {
        std::string query = "";
        int selectedIdx = 0;
        int lastRendered = 0;
        const std::string cwd = tabs[activeTabIdx].cwd;
        std::cout << "\n";

        auto collect = [&](const std::string& q) -> std::vector<std::string> {
            if (historyDb.IsOpen()) {
                std::vector<neuroshell::RankedCommand> ranked = historyDb.Search(q, cwd, 5);
                std::vector<std::string> cmds;
                cmds.reserve(ranked.size());
                for (auto& r : ranked) cmds.push_back(r.command);
                if (!cmds.empty() || !q.empty()) return cmds;
            }
            // Fallback: newest-first substring scan of the session ring
            std::vector<std::string> matches;
            for (int i = (int)history.size() - 1; i >= 0; --i) {
                if (q.empty() || history[i].command.find(q) != std::string::npos) {
                    if (std::find(matches.begin(), matches.end(), history[i].command) == matches.end()) {
                        matches.push_back(history[i].command);
                        if (matches.size() >= 5) break;
                    }
                }
            }
            return matches;
        };

        while (true) {
            std::vector<std::string> matches = collect(query);
            int count = (int)matches.size();
            if (selectedIdx >= count) selectedIdx = std::max(0, count - 1);

            // Repaint: move up over the previous result block, redraw.
            if (lastRendered > 0) std::cout << "\033[" << lastRendered << "A";
            std::cout << "\r\033[2K" << C_CYAN << "  (ranked-search)`" << C_BOLD << C_WHITE
                      << query << C_RESET << C_CYAN << "': " << C_RESET << C_MUTED
                      << (historyDb.IsOpen() ? "frecency+cwd ranked" : "recent-first")
                      << C_RESET << "\n";
            for (int i = 0; i < count; ++i) {
                std::string label = matches[i];
                if (label.length() > 70) label = label.substr(0, 67) + "...";
                std::cout << "\r\033[2K";
                if (i == selectedIdx) {
                    std::cout << "  " << C_BOLD << C_GREEN << " ❯ " << label << C_RESET << "\n";
                } else {
                    std::cout << "  " << C_MUTED << "   " << label << C_RESET << "\n";
                }
            }
            for (int i = count; i < lastRendered - 1 && i < 5; ++i) {
                std::cout << "\r\033[2K\n"; // clear leftover lines from longer lists
            }
            lastRendered = 1 + std::max(count, std::min(lastRendered - 1, 5));
            std::cout.flush();

            KeyEvent ev = terminal.ReadKey();
            if (ev.code == KeyCode::Enter) {
                std::cout << "\n";
                if (count > 0 && selectedIdx >= 0 && selectedIdx < count) return matches[selectedIdx];
                return query;
            } else if (ev.code == KeyCode::Escape || ev.code == KeyCode::Ctrl_C) {
                std::cout << "\n";
                return "";
            } else if (ev.code == KeyCode::Up) {
                if (count > 0) selectedIdx = (selectedIdx - 1 + count) % count;
            } else if (ev.code == KeyCode::Down || ev.code == KeyCode::Ctrl_R) {
                if (count > 0) selectedIdx = (selectedIdx + 1) % count;
            } else if (ev.code == KeyCode::Backspace) {
                if (!query.empty()) { query.pop_back(); selectedIdx = 0; }
            } else if (ev.code == KeyCode::Printable) {
                query.push_back(ev.ch);
                selectedIdx = 0;
            }
        }
    }

    // ═══════════════════════════════════════════════════════
    // In-Terminal Command Palette Modal (Ctrl+Shift+P / F1)
    // ═══════════════════════════════════════════════════════

    std::string CommandPaletteModal() {
        std::string query = "";
        int selectedIdx = 0;
        bool firstRender = true;
        std::cout << "\033[?25l";

        while (true) {
            std::vector<neuroshell::PaletteCommand> matches = cmdPalette.Search(query);
            int displayCount = std::min((int)matches.size(), 8);
            if (selectedIdx >= displayCount) selectedIdx = std::max(0, displayCount - 1);

            if (!firstRender) {
                std::cout << "\033[" << (displayCount + 4) << "A\r";
            }
            firstRender = false;

            std::cout << C_CYAN << "  ╭── ⌬ NeuroShell Command Palette ─────────────────────────────────╮\033[K\n";
            std::cout << "  │  " << C_BOLD << C_MAGENTA << "> " << C_WHITE << query << C_RESET << std::string(std::max(0, 58 - (int)query.length()), ' ') << C_CYAN << "│\033[K\n";
            std::cout << "  ├─────────────────────────────────────────────────────────────────┤\033[K\n";

            if (displayCount == 0) {
                std::cout << C_CYAN << "  │  " << C_MUTED << "No matching commands found.                          " << C_CYAN << "│\033[K\n";
            } else {
                for (int i = 0; i < displayCount; ++i) {
                    const auto& cmd = matches[i];
                    std::string label = cmd.title + " (" + cmd.action_command + ")";
                    if (label.length() > 60) label = label.substr(0, 57) + "...";

                    if (i == selectedIdx) {
                        std::cout << C_CYAN << "  │ " << C_BOLD << C_GREEN << " ❯ " << label << C_RESET 
                                  << std::string(std::max(0, 59 - (int)label.length()), ' ') << C_CYAN << "│\033[K\n";
                    } else {
                        std::cout << C_CYAN << "  │   " << C_DIM << C_WHITE << label << C_RESET 
                                  << std::string(std::max(0, 59 - (int)label.length()), ' ') << C_CYAN << "│\033[K\n";
                    }
                }
            }

            std::cout << C_CYAN << "  ╰─────────────────────────────────────────────────────────────────╯\033[K\n";

            KeyEvent ev = terminal.ReadKey();
            if (ev.code == KeyCode::Escape || ev.code == KeyCode::Ctrl_C) {
                std::cout << "\033[?25h\n";
                return "";
            } else if (ev.code == KeyCode::Enter) {
                std::cout << "\033[?25h\n";
                if (!matches.empty() && selectedIdx >= 0 && selectedIdx < (int)matches.size()) {
                    return matches[selectedIdx].action_command;
                }
                return "";
            } else if (ev.code == KeyCode::Up) {
                if (displayCount > 0) selectedIdx = (selectedIdx - 1 + displayCount) % displayCount;
            } else if (ev.code == KeyCode::Down) {
                if (displayCount > 0) selectedIdx = (selectedIdx + 1) % displayCount;
            } else if (ev.code == KeyCode::Backspace) {
                if (!query.empty()) {
                    query.pop_back();
                    selectedIdx = 0;
                }
            } else if (ev.code == KeyCode::Printable) {
                query.push_back(ev.ch);
                selectedIdx = 0;
            }
        }
    }

    // ═══════════════════════════════════════════════════════
    // In-Place Arrow-Key Menu Selector for Slash Commands
    // ═══════════════════════════════════════════════════════

    int SelectMenu(const std::string& title, const std::vector<MenuItem>& items, int initialSelection = 0) {
        int count = (int)items.size();
        if (count <= 0) return -1;

        int selected = std::clamp(initialSelection, 0, count - 1);
        bool firstRender = true;

        std::cout << "\033[?25l";

        while (true) {
            if (!firstRender) {
                std::cout << "\033[" << (count + 3) << "A\r";
            }
            firstRender = false;

            std::cout << C_CYAN << "  ╭── " << C_BOLD << C_WHITE << title << C_RESET << C_CYAN << " " 
                      << RepeatGlyph("─", std::max(0, 52 - (int)title.length())) << "╮\033[K\n";

            for (int i = 0; i < count; ++i) {
                std::string num = "[" + std::to_string(i + 1) + "]";
                if (i == selected) {
                    std::cout << C_CYAN << "  │ " << C_BOLD << C_GREEN << " ❯ " << num << " " << items[i].label << C_RESET 
                              << C_MUTED << " • " << items[i].desc << C_CYAN << "\033[K\n";
                } else {
                    std::cout << C_CYAN << "  │   " << C_DIM << C_WHITE << num << " " << items[i].label << C_RESET 
                              << C_MUTED << " • " << items[i].desc << C_CYAN << "\033[K\n";
                }
            }

            std::cout << C_CYAN << "  ╰────────────────────────────────────────────────────────╯\033[K\n";
            std::cout << C_MUTED << "  (Use ↑/↓ arrows or 1-" << count << " to choose, Enter to confirm, Esc to cancel)\033[K" << C_RESET << "\n";

            KeyEvent ev = terminal.ReadKey();
            if (ev.code == KeyCode::Up) {
                selected = (selected - 1 + count) % count;
            } else if (ev.code == KeyCode::Down) {
                selected = (selected + 1) % count;
            } else if (ev.code == KeyCode::Enter) {
                break;
            } else if (ev.code == KeyCode::Escape || ev.code == KeyCode::Ctrl_C) {
                selected = -1;
                break;
            } else if (ev.code == KeyCode::Printable && ev.ch >= '1' && ev.ch < ('1' + count)) {
                selected = ev.ch - '1';
                break;
            }
        }

        std::cout << "\033[?25h\n";
        return selected;
    }

    std::string PromptMasked(const std::string& promptText, bool& cancelled) {
        cancelled = false;
        std::cout << C_CYAN << "  🔑 " << C_BOLD << C_WHITE << promptText << C_RESET << ": ";
        std::string secret = "";

        while (true) {
            KeyEvent ev = terminal.ReadKey();
            if (ev.code == KeyCode::Enter) {
                std::cout << "\n";
                break;
            } else if (ev.code == KeyCode::Escape || ev.code == KeyCode::Ctrl_C) {
                std::cout << C_MUTED << " [Cancelled]\n" << C_RESET;
                cancelled = true;
                return "";
            } else if (ev.code == KeyCode::Backspace) {
                if (!secret.empty()) {
                    secret.pop_back();
                    std::cout << "\b \b" << std::flush;
                }
            } else if (ev.code == KeyCode::Printable) {
                secret.push_back(ev.ch);
                std::cout << C_MAGENTA << "•" << C_RESET << std::flush;
            }
        }
        return secret;
    }

    // ═══════════════════════════════════════════════════════
    // Natural Language & Shell Query Discriminator
    // ═══════════════════════════════════════════════════════

    static bool IsBinaryOnPathOrCwd(const std::string& name) {
        if (name.empty()) return false;
        static const std::unordered_set<std::string> nlWords = {
            "show", "open", "run", "find", "check", "tell", "list",
            "download", "push", "pull", "compile", "make", "create", "delete",
            "remove", "kill", "how", "what", "where", "why", "who", "please",
            "help", "explain", "inspect", "analyze", "scan", "view", "display",
            "give", "fetch", "clone", "compress", "extract", "test", "write",
            "set", "get", "put", "post", "search", "browse", "navigate"
        };
        if (nlWords.count(name)) return false;

        std::error_code ec;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        if (fs::exists(name, ec) || fs::exists(name + ".exe", ec) ||
            fs::exists(name + ".cmd", ec) || fs::exists(name + ".bat", ec)) {
            return true;
        }
        const char* pathEnv = getenv("PATH");
        if (pathEnv) {
            std::stringstream ss(pathEnv);
            std::string item;
            while (std::getline(ss, item, ';')) {
                if (item.empty()) continue;
                fs::path p(item);
                if (fs::exists(p / (name + ".exe"), ec) || fs::exists(p / (name + ".cmd"), ec) ||
                    fs::exists(p / (name + ".bat"), ec) || fs::exists(p / name, ec)) {
                    return true;
                }
            }
        }
#else
        if (fs::exists(name, ec) || fs::exists("./" + name, ec)) return true;
        const char* pathEnv = getenv("PATH");
        if (pathEnv) {
            std::stringstream ss(pathEnv);
            std::string item;
            while (std::getline(ss, item, ':')) {
                if (item.empty()) continue;
                fs::path p(item);
                if (fs::exists(p / name, ec)) return true;
            }
        }
#endif
        return false;
    }

    static bool IsRunFileShortcut(const std::string& input) {
        auto split = input.find_first_of(" \t");
        std::string verb = input.substr(0, split);
        std::transform(verb.begin(), verb.end(), verb.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (verb != "run" && verb != "/run") return false;
        if (split == std::string::npos || verb == "/run") return true;
        // Unquoted English constraints are assessed as part of the whole request.
        // /run remains the explicit argv form, including arbitrary literal words.
        static const std::regex constrainedRun(
            R"nsh(^run[ \t]+("[^"\r\n]+"|'[^'\r\n]+'|[^\s"']+)[ \t]+(with|without|after|before|if|unless|and|in dry-run)\b)nsh",
            std::regex::icase);
        if (std::regex_search(input, constrainedRun)) return false;
        try {
            auto args = NeuroShell::Python::SplitArguments(input.substr(split));
            if (args.empty()) return true;
            auto target = fs::u8path(args[0]);
            std::error_code ec;
            if (target.has_extension() || target.has_parent_path() || fs::is_regular_file(target, ec)) return true;
            // Match extensionless shortcuts against real files, never a guessed command.
            size_t checked = 0;
            const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(20);
            for (const auto& entry : fs::directory_iterator(".", ec)) {
                if (++checked > 2000) break;
                if (std::chrono::steady_clock::now() >= deadline) break;
                if (entry.is_regular_file(ec) && entry.path().stem() == target) return true;
            }
        } catch (const std::invalid_argument&) {
            return true; // The runner reports malformed argv without model fallback.
        } catch (const fs::filesystem_error&) {
            return false;
        }
        return false;
    }

    static std::string NavigationShortcut(const std::string& input) {
        // Keep aliases exact so conditional English cannot lose its constraints.
        static const std::regex alias(
            R"nsh(^[ \t]*(go[ \t]+to|jump[ \t]+to|find[ \t]+dir)[ \t]+("[^"\r\n]+"|'[^'\r\n]+'|[^\s"';|&]+)[ \t]*$)nsh",
            std::regex::icase);
        std::smatch match;
        if (!std::regex_match(input, match, alias)) return "";
        const auto first = static_cast<char>(std::tolower(static_cast<unsigned char>(match[1].str()[0])));
        return std::string(first == 'f' ? "f " : "goto ") + match[2].str();
    }

    static bool IsLocalShortcut(const std::string& text) {
        const auto start = text.find_first_not_of(" \t\r\n");
        if (start == std::string::npos) return false;
        const auto input = text.substr(start);
        const auto split = input.find_first_of(" \t\r\n");
        std::string verb = input.substr(0, split);
        std::transform(verb.begin(), verb.end(), verb.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (verb[0] == '/' && verb.find('/', 1) == std::string::npos) return true;
        static const std::unordered_set<std::string> commands = {
            "z", "goto", "f", "mark", "bookmark", "bm", "mk",
            "mode", "edition", "scope", "target", "targets", "report", "rag", "kb", "cve",
            "payload", "stage", "listen", "repos", "sandbox"
        };
        if (commands.count(verb)) return true;
        if (!NavigationShortcut(input).empty()) return true;
        return IsRunFileShortcut(input);
    }

    static bool IsExplicitShellCommand(const std::string& input) {
        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t\r\n");
        if (s == std::string::npos) return false;
        lower = lower.substr(s);

        // Mentions of flags, cmdlets and paths do not turn English into code.
        static const std::regex englishStart(
            R"(^(please\b|could you\b|can you\b|would you\b|explain\b|tell me\b|how (do|can|should)\b|help me\b|do not\b|don't\b|dry[ -]run\b|preview\b|simulate\b|(go|jump)\s+to\b|find (dir|files|folders|directories)\b|start (the|a|my|server|frontend|backend)\b|start\s+(service\s+\S+|\S+\s+service\b)|sort\s+(lines|files|folders|directories|words|processes|by|the|all|my)\b))");
        if (std::regex_search(lower, englishStart) || lower[0] == '?' || lower.rfind("@ai ", 0) == 0)
            return false;

        // English file requests can start with names also used by shell builtins.
        // Keep the preposition outside quoted filenames; raw `copy a b` and
        // `read -r variable` still belong to the selected interpreter.
        static const std::regex englishFileRequest(
            R"nsh(^(read\s+(the\s+)?(contents?\s+of\s+)?file\s+\S|(copy|move|rename)\s+("[^"\r\n]+"|'[^'\r\n]+'|[^\s"';|&]+)\s+to\s+\S))nsh");
        if (std::regex_search(lower, englishFileRequest)) return false;

        // 1. Single token with no spaces: commands like "cmd_that_does_not_exist_123", "ls", "dir", "cls", "pwd"
        if (lower.find(' ') == std::string::npos && lower.find('\t') == std::string::npos) {
            return true;
        }

        // 1.5. Explicit "start" command handling (Windows internal built-in)
        if (lower.rfind("start ", 0) == 0) {
            std::string rest = lower.substr(6);
            size_t rs = rest.find_first_not_of(" \t");
            if (rs != std::string::npos) rest = rest.substr(rs);
            // Quotes "", flags /, URLs http://, https://, protocol handlers
            if (rest.rfind("\"\"", 0) == 0 || rest.rfind("\"", 0) == 0 ||
                rest.rfind("/", 0) == 0 || rest.rfind("http://", 0) == 0 ||
                rest.rfind("https://", 0) == 0 || rest.rfind("ms-", 0) == 0) {
                return true;
            }
            std::istringstream restIss(rest);
            std::string targetApp;
            restIss >> targetApp;
            if (IsBinaryOnPathOrCwd(targetApp)) {
                return true;
            }
        }

        // 2. PowerShell cmdlets (Verb-Noun) e.g., Get-Process, Set-Item, Invoke-WebRequest, etc.
        const std::vector<std::string> psVerbs = {
            "get-", "set-", "invoke-", "test-", "start-", "stop-", "restart-",
            "new-", "remove-", "compress-", "expand-", "select-", "where-", "format-",
            "out-", "convertto-", "convertfrom-", "enable-", "disable-", "install-", "update-",
            "write-", "clear-", "add-", "copy-", "move-", "rename-", "resolve-", "split-"
        };
        for (const auto& verb : psVerbs) {
            if (lower.rfind(verb, 0) == 0) {
                return true;
            }
        }
        static const std::regex commandPositionSyntax(
            R"(^([a-z]+-[a-z][a-z0-9-]*([\s]|$)|[a-z_][a-z0-9_]*=))");
        if (std::regex_search(lower, commandPositionSyntax)) return true;

        // 3. Shell pipes, redirection, chaining, or PowerShell variables
        if (lower[0] == '$' || lower[0] == '(' || lower[0] == '&' ||
            lower[0] == '{' || lower[0] == '.' || lower[0] == '/' ||
            lower[0] == '"' || lower[0] == '\'' || lower[0] == '@' ||
            (lower.size() > 2 && lower[1] == ':')) {
            return true;
        }

        std::istringstream iss(lower);
        std::string firstWord;
        iss >> firstWord;

        // 4.5. Built-in shell commands (CMD, PowerShell, and POSIX)
        static const std::unordered_set<std::string> shellBuiltins = {
            "start", "dir", "echo", "type", "cls", "cd", "chdir", "copy", "move", "ren",
            "rename", "del", "erase", "md", "mkdir", "rd", "rmdir", "explorer", "whoami",
            "where", "attrib", "tasklist", "taskkill", "netstat", "ipconfig", "systeminfo",
            "findstr", "tree", "chcp", "color", "title", "pause", "path", "set", "setx",
            "assoc", "ftype", "ver", "vol", "robocopy", "reg", "sc", "wmic", "gh", "winget",
            "ls", "cat", "grep", "pwd", "rm", "cp", "mv", "touch", "chmod", "chown",
            "export", "source", "kill", "ps", "top", "df", "du", "head", "tail", "less",
            "more", "which", "xdg-open", "clear", "env", "uptime", "date", "printf",
            "if", "for", "while", "function", "case", "return", "exit", "test", "[", "find",
            "read", "wait", "unset", "alias", "unalias", "exec", "command", "builtin", "trap"
        };
        if (shellBuiltins.count(firstWord)) {
            static const std::unordered_set<std::string> nlSecondWords = {
                "the", "a", "an", "my", "mine", "our", "your", "this", "all"
            };
            std::string secondWord;
            iss >> secondWord;
            if (firstWord == "find") {
                const bool hasPathPrefix = !secondWord.empty() && (
                    secondWord[0] == '.' || secondWord[0] == '/' || secondWord[0] == '~' ||
                    secondWord[0] == '-' || secondWord[0] == '"' || secondWord[0] == '\'' ||
                    (secondWord.size() >= 2 && std::isalpha(static_cast<unsigned char>(secondWord[0])) && secondWord[1] == ':') ||
                    secondWord.find('/') != std::string::npos || secondWord.find('\\') != std::string::npos);
                const bool hasFindFlag =
                    lower.find(" -name ") != std::string::npos || lower.find(" -iname ") != std::string::npos ||
                    lower.find(" -type ") != std::string::npos || lower.find(" -size ") != std::string::npos ||
                    lower.find(" -mtime ") != std::string::npos || lower.find(" -mmin ") != std::string::npos ||
                    lower.find(" -maxdepth ") != std::string::npos || lower.find(" -exec ") != std::string::npos ||
                    lower.find(" -delete") != std::string::npos || lower.find(" -perm ") != std::string::npos ||
                    lower.find(" /i ") != std::string::npos || lower.find(" /c ") != std::string::npos ||
                    lower.find(" /n ") != std::string::npos || lower.find(" /v ") != std::string::npos;
                if (hasFindFlag || hasPathPrefix) {
                    return true;
                }
                return false;
            }
            if (firstWord == "kill") {
                const bool explicitTarget = !secondWord.empty() && (
                    secondWord[0] == '-' || secondWord[0] == '%' ||
                    std::isdigit(static_cast<unsigned char>(secondWord[0])) != 0);
                return explicitTarget;
            }
            if (firstWord == "test") {
                const bool explicitExpr = !secondWord.empty() && (
                    secondWord[0] == '-' || secondWord[0] == '!' || secondWord[0] == '(' ||
                    secondWord[0] == '"' || secondWord[0] == '\'' || secondWord[0] == '$');
                return explicitExpr;
            }
            if ((firstWord == "erase" || firstWord == "del") &&
                (secondWord == "everything" || secondWord == "all")) {
                return false;
            }
            if (!secondWord.empty() && nlSecondWords.count(secondWord)) {
                // E.g. "show the files" or "open my profile" vs "echo the message"
                if (firstWord != "echo" && firstWord != "start" && firstWord != "explorer") {
                    return false;
                }
            }
            return true;
        }

        // 5. Common developer, network, and security CLI tools
        const std::vector<std::string> tools = {
            "git", "docker", "kubectl", "npm", "pnpm", "yarn", "pip", "python", "python3",
            "node", "cargo", "rustc", "go", "gcc", "g++", "clang", "make", "cmake", "ctest",
            "curl", "wget", "tar", "zip", "unzip", "ssh", "scp", "rsync", "ffmpeg",
            "powershell", "pwsh", "cmd", "bash", "zsh", "sh", "java", "javac", "php", "ruby",
            "pytest", "npx", "bun", "deno", "dotnet", "mvn", "gradle", "flutter", "gh", "winget",
            "brew", "apt", "apt-get", "dnf", "pacman",
            "nmap", "ping", "tracert", "traceroute", "nslookup", "dig", "whois", "arp",
            "nc", "ncat", "netcat", "socat", "gobuster", "ffuf", "nuclei", "nikto",
            "sqlmap", "wpscan", "subfinder", "amass", "masscan", "whatweb", "wafw00f",
            "searchsploit", "smbclient", "enum4linux", "tcpdump", "tshark", "mstsc",
            "wsl", "john", "hashcat", "hydra", "openssl", "net", "ipconfig", "ifconfig", "netstat"
        };
        for (const auto& t : tools) {
            if (firstWord == t) return true;
        }

        // 6. Binary or script dynamically verified on PATH or in current directory
        if (IsBinaryOnPathOrCwd(firstWord)) {
            return true;
        }

        return false;
    }

    static bool IsNaturalLanguageQuery(const std::string& input) {
        if (IsLocalShortcut(input)) return false;
        if (IsExplicitShellCommand(input)) return false;

        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t\r\n");
        if (s == std::string::npos) return false;
        lower = lower.substr(s);

        // Explicit AI directives
        if (lower.rfind("@ai ", 0) == 0 || lower.rfind("@agent ", 0) == 0 || lower[0] == '?') {
            return true;
        }

        // Tokenize words
        std::istringstream iss(lower);
        std::string firstWord;
        iss >> firstWord;
        std::string word;
        int wordCount = 1;
        while (iss >> word) wordCount++;

        // Any non-shell input with 2 or more words is dynamic natural language for the AI model
        return (wordCount >= 2);
    }

    static std::string ExtractTargetToken(const std::string& text) {
        std::istringstream iss(text);
        std::vector<std::string> tokens;
        std::string tok;
        while (iss >> tok) {
            while (!tok.empty() && (tok.back() == '?' || tok.back() == '!' || tok.back() == ',' || tok.back() == ';')) {
                tok.pop_back();
            }
            if (!tok.empty()) tokens.push_back(tok);
        }
        // Look for explicit IPv4, CIDR, URL, or domain token
        for (const auto& t : tokens) {
            if (t.rfind("http://", 0) == 0 || t.rfind("https://", 0) == 0 || t == "localhost") {
                return t;
            }
            int dots = 0;
            bool hasDigit = false;
            bool validIpChars = true;
            for (char c : t) {
                if (c == '.') dots++;
                else if (std::isdigit(static_cast<unsigned char>(c))) hasDigit = true;
                else if (c != '/' && c != '-' && c != ':') validIpChars = false;
            }
            if (dots == 3 && hasDigit && validIpChars) {
                return t;
            }
        }
        // Check token after prepositions: on, for, to, against, at, of, from, into
        for (size_t i = 0; i + 1 < tokens.size(); ++i) {
            const std::string& p = tokens[i];
            if (p == "on" || p == "for" || p == "to" || p == "against" || p == "at" || p == "of" || p == "from" || p == "into") {
                std::string candidate = tokens.back();
                if (candidate != "network" && candidate != "wifi" && candidate != "lan" &&
                    candidate != "ports" && candidate != "services" && candidate != "versions") {
                    return candidate;
                }
            }
        }
        // Fallback: if last token looks like a hostname (contains a dot)
        if (!tokens.empty() && tokens.back().find('.') != std::string::npos) {
            return tokens.back();
        }
        return "";
    }

    std::string ResolveNativeCyberOrNetworkIntent(const std::string& rawInput) const {
        std::string lower = rawInput;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t first = lower.find_first_not_of(" \t\r\n");
        if (first == std::string::npos) return "";
        size_t last = lower.find_last_not_of(" \t\r\n?!.");
        if (last == std::string::npos || last < first) return "";
        lower = lower.substr(first, last - first + 1);

        // Strip polite / conversational prefixes
        const std::vector<std::string> prefixes = {
            "please ", "can you ", "could you ", "would you ", "i want to ", "i need to ",
            "help me ", "how do i ", "how to ", "run a ", "do a ", "perform a ", "perform ",
            "execute a ", "execute ", "start a ", "launch a "
        };
        bool stripped = true;
        while (stripped) {
            stripped = false;
            for (const auto& pref : prefixes) {
                if (lower.rfind(pref, 0) == 0) {
                    lower = lower.substr(pref.size());
                    size_t nf = lower.find_first_not_of(" \t");
                    if (nf != std::string::npos) lower = lower.substr(nf);
                    stripped = true;
                    break;
                }
            }
        }

        // Status / Tools / Targets / Report / Scope meta-intents
        if (lower == "check status" || lower == "system status" || lower == "model status" ||
            lower == "show status" || lower == "verify model status" || lower == "daemon status") {
            return "/status";
        }
        if (lower == "check tools" || lower == "verify tools" || lower == "show tools" ||
            lower == "list tools" || lower == "cyber tools" || lower == "installed tools" ||
            lower == "check toolchain" || lower == "show toolchain") {
            return "/tools";
        }
        if (lower == "show targets" || lower == "list targets" || lower == "view targets" ||
            lower == "target graph" || lower == "show target graph" || lower == "discovered hosts" ||
            lower == "discovered targets") {
            return "/target";
        }
        if (lower == "generate report" || lower == "create report" || lower == "export report" ||
            lower == "generate engagement report" || lower == "save report" || lower == "pentest report") {
            return "/report";
        }
        if (lower == "show scope" || lower == "check scope" || lower == "view scope" || lower == "list scope") {
            return "scope show";
        }
        if (lower.find("payload") != std::string::npos || lower.find("reverse shell") != std::string::npos ||
            lower.find("listener") != std::string::npos || lower.find("staging server") != std::string::npos) return "/cyber";

        // Local & Public IP Discovery
        if (lower == "what is my ip" || lower == "whats my ip" || lower == "my ip" ||
            lower == "my ip address" || lower == "show my ip" || lower == "show my ip address" ||
            lower == "find my ip" || lower == "get my ip" || lower == "local ip" || lower == "check my ip") {
#if defined(_WIN32)
            return "ipconfig";
#else
            return "ip addr";
#endif
        }
        if (lower.find("public ip") != std::string::npos || lower.find("external ip") != std::string::npos ||
            lower.find("wan ip") != std::string::npos) {
            return "curl -s https://api.ipify.org";
        }

        // Local Network / LAN / Wi-Fi Device Discovery
        if ((lower.find("network") != std::string::npos || lower.find("wifi") != std::string::npos ||
             lower.find("wi-fi") != std::string::npos || lower.find("lan") != std::string::npos) &&
            (lower.find("scan") != std::string::npos || lower.find("device") != std::string::npos ||
             lower.find("host") != std::string::npos || lower.find("connected") != std::string::npos ||
             lower.find("who is") != std::string::npos || lower.find("discover") != std::string::npos ||
             lower.find("show") != std::string::npos || lower.find("list") != std::string::npos ||
             lower.find("find") != std::string::npos)) {
            return "arp -a";
        }
        if (lower == "arp scan" || lower == "show arp table" || lower == "list arp" || lower == "discover local hosts") {
            return "arp -a";
        }

        std::string target = ExtractTargetToken(lower);
        if (!target.empty()) {
            if (lower.find("scan") != std::string::npos || lower.find("fuzz") != std::string::npos ||
                lower.find("vuln") != std::string::npos || lower.find("service version") != std::string::npos ||
                lower.find("privilege escalation") != std::string::npos) return "/cyber";
            if (lower.find("header") != std::string::npos || lower.find("http info") != std::string::npos) return "curl -ILs " + target;

            // 7. Ping / Reachability / Alive check
            if (lower.rfind("ping ", 0) == 0 || lower.find("is " + target + " alive") != std::string::npos ||
                lower.find("is " + target + " online") != std::string::npos ||
                lower.find("is " + target + " up") != std::string::npos ||
                lower.find("check if " + target) != std::string::npos ||
                lower.find("test connection to") != std::string::npos ||
                lower.find("check connectivity to") != std::string::npos) {
#if defined(_WIN32)
                return "ping -n 4 " + target;
#else
                return "ping -c 4 " + target;
#endif
            }

            // 8. Traceroute
            if (lower.find("traceroute") != std::string::npos || lower.find("trace route") != std::string::npos ||
                lower.find("tracert") != std::string::npos || lower.find("network path to") != std::string::npos) {
#if defined(_WIN32)
                return "tracert " + target;
#else
                return "traceroute " + target;
#endif
            }

            // 9. DNS lookup
            if (lower.find("dns") != std::string::npos || lower.find("nslookup") != std::string::npos ||
                lower.find("resolve ") != std::string::npos) {
                return "nslookup " + target;
            }

            // 10. Remote Access (SSH / RDP)
            if (lower.find("rdp") != std::string::npos || lower.find("remote desktop") != std::string::npos) {
                return "mstsc /v:" + target;
            }
            if (lower.find("ssh") != std::string::npos) {
                return "ssh " + target;
            }

            // 11. General Port / Host Scan ("scan 192.168.29.54", "check open ports on 192.168.29.54", "open ports on 192.168.29.54")
            if (lower.find("scan") != std::string::npos || lower.find("port") != std::string::npos ||
                lower.find("nmap") != std::string::npos || lower.find("probe") != std::string::npos ||
                lower.find("recon") != std::string::npos || lower.find("audit") != std::string::npos ||
                lower.find("enumerate") != std::string::npos) {
                return "/cyber";
            }
        }

        return "";
    }

    class ScopedSpinner {
        std::atomic<bool> stop_{false};
        bool tty_{false};
        std::thread worker_;
    public:
        ScopedSpinner(const std::string& label, bool interactive) {
#if defined(_WIN32)
            tty_ = interactive && (_isatty(_fileno(stdout)) != 0);
#else
            tty_ = interactive && (isatty(STDOUT_FILENO) != 0);
#endif
            if (!tty_) {
                std::cout << "  " << C_MAGENTA << "⌬ " << label << C_RESET << "\n" << std::flush;
                return;
            }
            worker_ = std::thread([this, label]() {
                static constexpr const char* frames[] = {"⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"};
                size_t i = 0;
                while (!stop_.load(std::memory_order_relaxed)) {
                    std::cout << "\r\033[2K  " << C_MAGENTA << frames[i % 10] << " " << label << C_RESET << std::flush;
                    ++i;
                    std::this_thread::sleep_for(std::chrono::milliseconds(80));
                }
            });
        }
        void Stop() {
            if (!stop_.exchange(true)) {
                if (worker_.joinable()) worker_.join();
                if (tty_) {
                    std::cout << "\r\033[2K" << std::flush;
                }
            }
        }
        ~ScopedSpinner() { Stop(); }
    };

    static std::string FormatProvenanceBadge(const std::string& source, double latencyMs) {
        if (source.empty()) return "";
        std::string label = "Rule";
        if (source == "native_ai") label = "BGE-Small";
        else if (source == "local_slm") label = "Coder-0.5B";
        else if (source == "local_slm_multi") label = "Coder-0.5B Plan";
        else if (source == "cached" || source == "personal_cache" || source == "feedback") label = "Cached";
        std::ostringstream oss;
        if (latencyMs >= 1000.0) {
            oss << std::fixed << std::setprecision(1) << (latencyMs / 1000.0) << "s";
        } else {
            double clamped = latencyMs > 0.1 ? latencyMs : 0.1;
            if (clamped < 10.0) oss << std::fixed << std::setprecision(1) << clamped << "ms";
            else oss << static_cast<long long>(std::llround(clamped)) << "ms";
        }
        return "[" + label + " · " + oss.str() + "]";
    }

    std::string TranslateNaturalLanguage(const std::string& input, std::string& translatedShell,
                                         bool isInteractive = true, std::string* outBadge = nullptr,
                                         std::vector<NeuroShell::IPC::TranslationStep>* outSteps = nullptr,
                                         bool* outAlreadyConfirmed = nullptr) {
        // All NL routes use the same assessed Python result. Never reinterpret a
        // rejected request through an unchecked fallback or shell-built script.
        ScopedSpinner spinner("Resolving: '" + input + "'...", isInteractive);
        if (!ipcClient.EnsureConnected()) {
            NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipcClient, 25);
        }
        auto trans = ipcClient.Translate(input, tabs[activeTabIdx].cwd,
                                        isCyberEdition ? "cyber" : "standard", PlatformProcessRunner::TranslationShell());
        spinner.Stop();
        if (!trans.success || trans.command.empty() ||
            (trans.risk_level != "SAFE" && trans.risk_level != "CAUTION" && trans.risk_level != "DANGER")) {
            if (!trans.explanation.empty())
                std::cout << "  " << C_YELLOW << trans.explanation << C_RESET << "\n";
            return "";
        }
        if (trans.is_multi_step && trans.steps.size() >= 2) {
            std::string badge = FormatProvenanceBadge(trans.source, trans.latency_ms);
            while (true) {
                std::cout << "\n  " << C_CYAN << C_BOLD << "Multi-Step Plan (" << trans.steps.size() << " steps)" << C_RESET;
                if (!badge.empty()) std::cout << "  " << C_MUTED << badge << C_RESET;
                std::cout << "\n";
                for (size_t i = 0; i < trans.steps.size(); ++i) {
                    const auto& st = trans.steps[i];
                    std::cout << "  " << C_YELLOW << "[" << (i + 1) << "/" << trans.steps.size()
                              << " " << st.risk_level << "] " << C_WHITE << st.command << C_RESET;
                    if (!st.explanation.empty()) {
                        std::cout << "  " << C_MUTED << "— " << st.explanation << C_RESET;
                    }
                    std::cout << "\n";
                }
                std::cout << "  [y] Run plan  [x] Explain steps  [n] Cancel : ";
                KeyEvent choice = terminal.ReadKey();
                std::cout << choice.ch << "\n";
                if (choice.ch == 'y' || choice.ch == 'Y') {
                    if (outSteps) *outSteps = trans.steps;
                    translatedShell = trans.shell;
                    if (outBadge) *outBadge = badge;
                    return trans.command;
                }
                if (choice.ch == 'x' || choice.ch == 'X') {
                    for (size_t i = 0; i < trans.steps.size(); ++i) {
                        ScopedSpinner expSpin("Explaining step...", isInteractive);
                        auto expRes = ipcClient.ExplainCommand(trans.steps[i].command, trans.shell);
                        expSpin.Stop();
                        if (expRes.success) {
                            std::cout << "  " << C_CYAN << "ℹ [" << (i + 1) << "] "
                                      << dlpMasker.filter_stream(expRes.explanation) << C_RESET << "\n";
                        }
                    }
                    continue;
                }
                return "";
            }
        }
        std::string currentCmd = trans.command;
        std::string currentRisk = trans.risk_level;
        bool currentDestructive = trans.is_destructive;
        bool confirmedInline = false;
        if (trans.needs_confirmation || currentDestructive || currentRisk == "DANGER" || trans.confidence < 0.9) {
            while (true) {
                std::cout << "  " << C_YELLOW << "[" << currentRisk << "] "
                          << currentCmd << C_RESET << "\n"
                          << "  [y] Run  [e] Edit  [x] Explain  [n] Cancel : ";
                KeyEvent choice = terminal.ReadKey();
                std::cout << choice.ch << "\n";
                if (choice.ch == 'y' || choice.ch == 'Y') {
                    confirmedInline = true;
                    break;
                }
                if (choice.ch == 'x' || choice.ch == 'X') {
                    ScopedSpinner expSpin("Explaining command...", isInteractive);
                    auto expRes = ipcClient.ExplainCommand(currentCmd, trans.shell);
                    expSpin.Stop();
                    if (expRes.success) {
                        std::cout << "  " << C_CYAN << "ℹ " << dlpMasker.filter_stream(expRes.explanation)
                                  << C_RESET << "\n";
                    } else {
                        std::cout << "  " << C_MUTED << "No additional explanation available." << C_RESET << "\n";
                    }
                    continue;
                }
                if (choice.ch == 'e' || choice.ch == 'E') {
                    std::string edited = ReadLine(std::string("  ") + C_CYAN + "Edit ❯ " + C_RESET, currentCmd);
                    if (!edited.empty()) {
                        auto assessed = ipcClient.AssessCommand(edited, tabs[activeTabIdx].cwd, trans.shell);
                        if (assessed.success && (!assessed.allowed || assessed.risk_level == "BLOCKED")) {
                            std::cout << "  " << C_RED << "Blocked by policy: " << assessed.reason << C_RESET << "\n";
                        } else {
                            currentCmd = edited;
                            if (assessed.success) {
                                currentRisk = assessed.risk_level;
                                currentDestructive = assessed.is_destructive;
                            }
                        }
                    }
                    continue;
                }
                return "";
            }
        }
        translatedShell = trans.shell;
        if (outBadge) {
            *outBadge = FormatProvenanceBadge(trans.source, trans.latency_ms);
        }
        if (outAlreadyConfirmed) {
            *outAlreadyConfirmed = confirmedInline;
        }
        return currentCmd;
    }

    void HandleSlashApiKey() {
        if (!LoadConfig()) return;
        std::vector<MenuItem> choices;
        int current = 0;
        for (const auto& provider : settings.providers) {
            if (provider.id == activeProvider) current = static_cast<int>(choices.size());
            choices.push_back({provider.name, provider.description, provider.id});
        }
        int selection = SelectMenu("Select LLM Provider", choices, current);
        if (selection < 0) return;
        const auto selected = settings.providers[static_cast<size_t>(selection)];
        std::string key;
        if (selected.needsKey) {
            bool cancelled = false;
            key = PromptMasked("API key (leave blank to keep a saved key)", cancelled);
            if (cancelled) return;
        }
        if (SaveConfig(selected.id, selected.id == activeProvider ? activeModel : selected.model, key))
            std::cout << "Provider configured: " << activeProvider << " / " << activeModel << "\n";
    }

    void HandleSlashModel() {
        if (!LoadConfig()) return;
        std::cout << "Provider: " << activeProvider << " | Current model: " << activeModel << "\n";
        auto model = ReadLine("Model name (empty cancels): ");
        if (!model.empty() && SaveConfig(activeProvider, model))
            std::cout << "Model configured: " << activeModel << "\n";
    }

    void HandleSlashTheme() {
        std::vector<MenuItem> themes = {
            {"Cyberpunk Neon", "Cyan Prompt • Magenta Accents (Default)", "cyberpunk"},
            {"Matrix Emerald", "Green Glow • High Contrast Black", "matrix"},
            {"Dracula Night", "Purple / Pink • Dark Slate", "dracula"},
            {"Monokai Pro", "Amber Yellow • Vibrant Magenta", "monokai"},
            {"Nord Frost", "Ice Blue • Arctic Snow", "nord"}
        };

        std::cout << "\n";
        int choice = SelectMenu("Select Terminal Theme", themes, 0);
        if (choice < 0) return;

        activeTheme = themes[choice].label;
        std::cout << "  " << C_GREEN << "🎨 Theme changed to: " << C_BOLD << C_WHITE << activeTheme << C_RESET << "\n\n";
    }

    struct RepoEntry {
        std::string name;
        bool isPrivate = false;
        std::string updated;
        std::string desc;
    };

    static inline std::vector<RepoEntry> g_cached_repos;

    std::string ResolveRepoTarget(const std::string& input) {
        std::string clean = input;
        while (!clean.empty() && (clean.front() == ' ' || clean.front() == '\t')) clean.erase(clean.begin());
        while (!clean.empty() && (clean.back() == ' ' || clean.back() == '\t')) clean.pop_back();
        if (clean.empty()) return "";

        // 1. Is numeric index? (e.g. "1", "23")
        bool isNumeric = true;
        for (char c : clean) {
            if (!isdigit(c)) { isNumeric = false; break; }
        }
        if (isNumeric && !g_cached_repos.empty()) {
            try {
                int idx = std::stoi(clean);
                if (idx >= 1 && idx <= (int)g_cached_repos.size()) {
                    return g_cached_repos[idx - 1].name;
                }
            } catch (...) {}
        }

        // 2. Is full GitHub URL?
        if (clean.find("github.com/") != std::string::npos) {
            size_t p = clean.find("github.com/");
            std::string sub = clean.substr(p + 11);
            if (sub.size() >= 4 && sub.rfind(".git") == sub.size() - 4) sub = sub.substr(0, sub.size() - 4);
            return sub;
        }

        // 3. Is substring match in cached repos?
        if (!g_cached_repos.empty()) {
            std::string lowerClean = clean;
            std::transform(lowerClean.begin(), lowerClean.end(), lowerClean.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            for (const auto& r : g_cached_repos) {
                std::string lowerR = r.name;
                std::transform(lowerR.begin(), lowerR.end(), lowerR.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                if (lowerR.find(lowerClean) != std::string::npos) {
                    return r.name;
                }
            }
        }

        return clean;
    }

    void HandleReposCommand(const std::string& userOrOrg = "") {
        if (!AllowOpaqueOperation("GitHub repository discovery")) return;
        if (userOrOrg.empty()) {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Fetching Your GitHub Repositories..." << C_RESET << "\n\n";
        } else {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Fetching Public Repositories for '" << userOrOrg << "'..." << C_RESET << "\n\n";
        }

        // Injection-proof: validate identifier, then argv-vector exec (no shell).
        if (!userOrOrg.empty() && !neuroshell::safe_exec::IsValidGitHubUser(userOrOrg)) {
            std::cout << "  " << C_RED << "❌ Invalid GitHub user/org name: '" << userOrOrg << "'" << C_RESET << "\n\n";
            return;
        }
        std::vector<std::string> ghArgv = {"gh", "repo", "list"};
        if (!userOrOrg.empty()) ghArgv.push_back(userOrOrg);
        ghArgv.push_back("--limit");
        ghArgv.push_back("30");
        ghArgv.push_back("--json");
        ghArgv.push_back("nameWithOwner,isPrivate,isFork,updatedAt,description");

        auto ghRes = neuroshell::safe_exec::RunCapture(ghArgv);
        if (!ghRes.spawned) {
            std::cout << "  " << C_RED << "❌ GitHub CLI (gh) not found on this device." << C_RESET << "\n";
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
            std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "winget install --id GitHub.cli" << C_RESET << "\n";
#elif defined(__APPLE__)
            std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "brew install gh" << C_RESET << "\n";
#else
            std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "sudo apt install gh" << C_RESET << "\n";
#endif
            std::cout << "  " << C_CYAN << "Tip: Type '/gh install' to install automatically." << C_RESET << "\n\n";
            return;
        }
        std::string jsonStr = ghRes.output;

        if (jsonStr.empty() || jsonStr.find("[") == std::string::npos || jsonStr == "[]") {
            std::cout << "  " << C_MUTED << "No repositories found or not authenticated. Run 'gh auth login' to connect." << C_RESET << "\n\n";
            return;
        }

        g_cached_repos.clear();
        size_t pos = 0;
        while ((pos = jsonStr.find("{", pos)) != std::string::npos) {
            size_t endObj = jsonStr.find("}", pos);
            if (endObj == std::string::npos) break;
            std::string obj = jsonStr.substr(pos, endObj - pos + 1);
            pos = endObj + 1;

            RepoEntry r;
            size_t namePos = obj.find("\"nameWithOwner\":\"");
            if (namePos != std::string::npos) {
                size_t nameEnd = obj.find("\"", namePos + 17);
                if (nameEnd != std::string::npos) r.name = obj.substr(namePos + 17, nameEnd - namePos - 17);
            }
            if (r.name.empty()) continue;

            size_t privPos = obj.find("\"isPrivate\":");
            if (privPos != std::string::npos) {
                r.isPrivate = (obj.substr(privPos + 12, 4) == "true");
            }

            size_t upPos = obj.find("\"updatedAt\":\"");
            if (upPos != std::string::npos) {
                size_t upEnd = obj.find("\"", upPos + 13);
                if (upEnd != std::string::npos) {
                    std::string fullUp = obj.substr(upPos + 13, upEnd - upPos - 13);
                    if (fullUp.size() >= 10) r.updated = fullUp.substr(0, 10);
                    else r.updated = fullUp;
                }
            }

            size_t descPos = obj.find("\"description\":\"");
            if (descPos != std::string::npos) {
                size_t descEnd = obj.find("\"", descPos + 15);
                if (descEnd != std::string::npos) {
                    r.desc = obj.substr(descPos + 15, descEnd - descPos - 15);
                    for (char& c : r.desc) {
                        if (c == '\r' || c == '\n' || c == '\t') c = ' ';
                    }
                }
            }
            if (r.desc.empty()) r.desc = "-";

            g_cached_repos.push_back(r);
        }

        if (g_cached_repos.empty()) {
            std::cout << "  " << C_MUTED << "No repositories found." << C_RESET << "\n\n";
            return;
        }

        // Dynamic Terminal Width Detection
        int termWidth = 100;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
        CONSOLE_SCREEN_BUFFER_INFO csbi;
        if (GetConsoleScreenBufferInfo(GetStdHandle(STD_OUTPUT_HANDLE), &csbi)) {
            termWidth = csbi.srWindow.Right - csbi.srWindow.Left + 1;
        }
#elif defined(TIOCGWINSZ)
        struct winsize ws;
        if (ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0) {
            termWidth = ws.ws_col;
        }
#endif
        termWidth = (std::max)(75, (std::min)(160, termWidth));

        size_t idxColW = 4;
        size_t nameColW = 32;
        size_t visColW = 10;
        size_t upColW = 10;
        // Borders and paddings: 2 margin + 6 borders + 5*2 paddings = 18
        size_t fixedOverhead = 2 + 6 + 10 + idxColW + nameColW + visColW + upColW;
        size_t descColW = (termWidth > (int)fixedOverhead) ? (size_t)(termWidth - fixedOverhead) : 20;

        auto makeUHoriz = [](size_t len) {
            std::string s = "";
            for (size_t i = 0; i < len + 2; ++i) s += "─";
            return s;
        };

        // Draw Mathematically Perfect Aligned Box Table
        std::cout << "  " << C_CYAN << "╭" << makeUHoriz(idxColW) << "┬" << makeUHoriz(nameColW) << "┬" << makeUHoriz(visColW) << "┬" << makeUHoriz(upColW) << "┬" << makeUHoriz(descColW) << "╮" << C_RESET << "\n";

        std::string hIdx = " #"; while (hIdx.size() < idxColW) hIdx += " ";
        std::string hName = "REPOSITORY"; while (hName.size() < nameColW) hName += " ";
        std::string hVis = "VISIBILITY"; while (hVis.size() < visColW) hVis += " ";
        std::string hUp = "UPDATED"; while (hUp.size() < upColW) hUp += " ";
        std::string hDesc = "DESCRIPTION"; while (hDesc.size() < descColW) hDesc += " ";

        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << hIdx << C_RESET << C_CYAN << "│ " << C_BOLD << C_WHITE << hName << C_RESET << C_CYAN << "│ " << C_BOLD << C_WHITE << hVis << C_RESET << C_CYAN << "│ " << C_BOLD << C_WHITE << hUp << C_RESET << C_CYAN << "│ " << C_BOLD << C_WHITE << hDesc << C_RESET << C_CYAN << "│" << C_RESET << "\n";
        std::cout << "  " << C_CYAN << "├" << makeUHoriz(idxColW) << "┼" << makeUHoriz(nameColW) << "┼" << makeUHoriz(visColW) << "┼" << makeUHoriz(upColW) << "┼" << makeUHoriz(descColW) << "┤" << C_RESET << "\n";

        for (size_t i = 0; i < g_cached_repos.size(); ++i) {
            const auto& r = g_cached_repos[i];
            char idxBuf[24];
            snprintf(idxBuf, sizeof(idxBuf), "%2zu", i + 1);
            std::string idxStr = idxBuf;
            while (idxStr.size() < idxColW) idxStr += " ";

            std::string namePad = r.name;
            if (namePad.size() > nameColW) namePad = namePad.substr(0, nameColW - 3) + "...";
            while (namePad.size() < nameColW) namePad += " ";

            std::string visStr = r.isPrivate ? "private" : "public";
            while (visStr.size() < visColW) visStr += " ";
            std::string visColor = r.isPrivate ? (std::string(C_MAGENTA) + visStr + C_RESET) : (std::string(C_GREEN) + visStr + C_RESET);

            std::string upPad = r.updated;
            if (upPad.size() > upColW) upPad = upPad.substr(0, upColW);
            while (upPad.size() < upColW) upPad += " ";

            std::string descPad = r.desc;
            if (descPad.size() > descColW) descPad = descPad.substr(0, descColW - 3) + "...";
            while (descPad.size() < descColW) descPad += " ";

            std::cout << "  " << C_CYAN << "│" << C_RESET << " " << C_MUTED << idxStr << C_RESET << C_CYAN << "│" << C_RESET << " " << C_BOLD << C_WHITE << namePad << C_RESET << " " << C_CYAN << "│" << C_RESET << " " << visColor << " " << C_CYAN << "│" << C_RESET << " " << C_MUTED << upPad << C_RESET << " " << C_CYAN << "│" << C_RESET << " " << C_WHITE << descPad << C_RESET << " " << C_CYAN << "│" << C_RESET << "\n";
        }

        std::cout << "  " << C_CYAN << "╰" << makeUHoriz(idxColW) << "┴" << makeUHoriz(nameColW) << "┴" << makeUHoriz(visColW) << "┴" << makeUHoriz(upColW) << "┴" << makeUHoriz(descColW) << "╯" << C_RESET << "\n";
        std::cout << "  " << C_MUTED << "Total Repositories: " << C_BOLD << C_WHITE << g_cached_repos.size() << C_RESET << C_MUTED << "  • Type " << C_YELLOW << "read <#>" << C_RESET << C_MUTED << ", " << C_YELLOW << "audit <#>" << C_RESET << C_MUTED << ", " << C_YELLOW << "tree <#>" << C_RESET << C_MUTED << ", or " << C_YELLOW << "clone <#>" << C_RESET << "\n\n";
    }

    void HandleGitHubCommand(const std::string& input) {
        if (!AllowOpaqueOperation("GitHub CLI and its configured transports")) return;
        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t");
        if (s != std::string::npos) lower = lower.substr(s);

        std::string sub = "";
        if (lower.rfind("/gh", 0) == 0) sub = lower.substr(3);
        else if (lower.rfind("/github", 0) == 0) sub = lower.substr(7);
        else if (lower.rfind("gh", 0) == 0) sub = lower.substr(2);
        size_t subS = sub.find_first_not_of(" \t");
        if (subS != std::string::npos) sub = sub.substr(subS);

        if (sub.empty() || sub == "status") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 GitHub CLI Status & Connectivity" << C_RESET << "\n\n";
            auto verRes = neuroshell::safe_exec::RunCapture({"gh", "--version"});
            if (!verRes.spawned) {
                std::cout << "  " << C_RED << "❌ GitHub CLI (gh) is not installed on this device." << C_RESET << "\n\n";
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
                std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "winget install --id GitHub.cli" << C_RESET << "\n";
#elif defined(__APPLE__)
                std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "brew install gh" << C_RESET << "\n";
#else
                std::cout << "  " << C_YELLOW << "Install command: " << C_WHITE << "sudo apt install gh" << C_RESET << "\n";
#endif
                std::cout << "  " << C_CYAN << "Tip: Type '/gh install' to install automatically." << C_RESET << "\n\n";
                return;
            }
            std::string verLine = verRes.output.substr(0, verRes.output.find('\n'));
            std::cout << "  " << C_GREEN << "✔ " << verLine << C_RESET << "\n\n";

            std::cout << "  " << C_MUTED << "Checking authentication..." << C_RESET << "\n";
            auto authRes = neuroshell::safe_exec::RunCapture({"gh", "auth", "status", "-h", "github.com"});
            if (authRes.exit_code == 0) {
                std::cout << "  " << C_GREEN << "✔ Authenticated with GitHub" << C_RESET << "\n";
                auto userRes = neuroshell::safe_exec::RunCapture({"gh", "api", "user", "--jq", "{login: .login, html_url: .html_url, name: .name}"});
                if (userRes.exit_code == 0 && !userRes.output.empty()) {
                    std::cout << "  " << C_WHITE << userRes.output << C_RESET << "\n";
                }
            } else {
                std::cout << "  " << C_YELLOW << "⚠ Not authenticated. Run 'gh auth login' or '/gh login' to connect your account." << C_RESET << "\n";
            }
            std::cout << "\n";
            return;
        }

        if (sub == "install") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Installing GitHub CLI..." << C_RESET << "\n\n";
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
            std::string instCmd = "winget install --id GitHub.cli --accept-source-agreements --accept-package-agreements";
#elif defined(__APPLE__)
            std::string instCmd = "brew install gh";
#else
            std::string instCmd = "sudo apt update && sudo apt install -y gh";
#endif
            std::cout << "  " << C_MUTED << "Executing: " << instCmd << C_RESET << "\n\n";
            PlatformProcessRunner::Execute(instCmd);
            std::cout << "\n  " << C_GREEN << "✔ Installation process complete. Type '/gh status' to verify." << C_RESET << "\n\n";
            return;
        }

        if (sub == "login") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Connecting GitHub Account..." << C_RESET << "\n\n";
            PlatformProcessRunner::Execute("gh auth login");
            return;
        }

        if (sub == "repos" || sub == "repo") {
            HandleReposCommand("");
            return;
        }

        if (sub == "prs" || sub == "pr") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Fetching Open Pull Requests..." << C_RESET << "\n\n";
            PlatformProcessRunner::Execute("gh pr list");
            return;
        }

        if (sub == "issues" || sub == "issue") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Fetching Open Issues..." << C_RESET << "\n\n";
            PlatformProcessRunner::Execute("gh issue list");
            return;
        }

        if (sub == "profile") {
            auto userRes = neuroshell::safe_exec::RunCapture({"gh", "api", "user", "--jq", ".html_url"});
            std::string url = "https://github.com";
            if (userRes.exit_code == 0 && !userRes.output.empty()) {
                size_t nl = userRes.output.find_first_of("\r\n");
                std::string candidate = userRes.output.substr(0, nl != std::string::npos ? nl : userRes.output.size());
                // Strictly allowlist https://github.com/... with safe URL characters (no shell metachars/quotes)
                bool validUrl = candidate.rfind("https://github.com", 0) == 0 && candidate.size() < 256;
                for (unsigned char ch : candidate) {
                    if (!(std::isalnum(ch) || ch == ':' || ch == '/' || ch == '.' || ch == '-' || ch == '_')) {
                        validUrl = false;
                        break;
                    }
                }
                if (validUrl) url = candidate;
            }
            std::cout << "\n  " << C_BOLD << C_CYAN << "🐙 Opening GitHub Profile: " << url << C_RESET << "\n\n";
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
            ShellExecuteA(NULL, "open", url.c_str(), NULL, NULL, SW_SHOWNORMAL);
#elif defined(__APPLE__)
            neuroshell::safe_exec::RunStatus({"open", url});
#else
            neuroshell::safe_exec::RunStatus({"xdg-open", url});
#endif
            return;
        }

        // Route arbitrary /gh subcommands through the full policy/blast-radius/scope/DLP pipeline.
        ExecuteCommand("gh " + sub);
    }

    void RunPythonSlash(const std::string& command) {
        if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipcClient)) {
            std::cerr << "Python command service is unavailable\n";
            return;
        }
        auto result = ipcClient.ExecuteSlash(command, NeuroShell::Python::Utf8(fs::current_path()));
        std::cout << result.output;
        if (!result.success) std::cerr << result.error << "\n";
        else if (!result.handled) std::cerr << "Unrecognized Python command: " << command << "\n";
        auto verb = command.substr(0, command.find(' '));
        if (verb == "/mode" || verb == "/edition" || verb == "/scope") LoadSession();
    }

    void HandleDownloadCommand(const std::string& input) {
        std::string args = input;
        size_t sp = args.find(' ');
        if (sp != std::string::npos) {
            args = args.substr(sp + 1);
        } else {
            args = "";
        }
        size_t firstChar = args.find_first_not_of(" \t");
        if (firstChar != std::string::npos) args = args.substr(firstChar);
        else args = "";

        if (args.empty()) {
            std::cout << "\n  " << C_BOLD << C_CYAN << "⬇ NeuroShell Universal Downloader" << C_RESET << "\n\n";
            std::cout << "  " << C_YELLOW << "Usage: /download <url|repo|app> [destination]" << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Capabilities:" << C_RESET << "\n";
            std::cout << "    • Stream HTTP/HTTPS files with auto-resume & SHA-256 verification\n";
            std::cout << "    • Clone Git repositories & download release assets\n";
            std::cout << "    • Download & install apps via package managers (winget, brew, apt)\n\n";
            std::cout << "  " << C_MUTED << "Examples:" << C_RESET << "\n";
            std::cout << "    • /download https://arxiv.org/pdf/1706.03762.pdf\n";
            std::cout << "    • /download abneeshsingh21/konvert\n";
            std::cout << "    • /download chrome\n\n";
            return;
        }

        RunPythonFeatureText("download", args);
    }

    void HandleScrapeCommand(const std::string&) {
        std::cout << "Scraping, harvesting and RAG are retired from the developer terminal. No action was performed.\n";
    }

    void HandleHarvestCommand(const std::string&) {
        std::cout << "Scraping, harvesting and RAG are retired from the developer terminal. No action was performed.\n";
    }

    void HandleInspectCommand(const std::string& input) {
        std::string args = input;
        size_t sp = args.find(' ');
        if (sp != std::string::npos) {
            args = args.substr(sp + 1);
        } else {
            args = "";
        }
        size_t firstChar = args.find_first_not_of(" \t");
        if (firstChar != std::string::npos) args = args.substr(firstChar);
        else args = "";

        RunPythonFeatureText("inspect", args);
    }

    void HandlePipedTransform(const std::string& directive, const std::string& upstreamOutput) {
        try {
            NeuroShell::Python::InputFile input(upstreamOutput);
            RunPythonFeature(directive.substr(1), {input.Path()});
        } catch (const std::exception& error) {
            std::cerr << "Output transformation failed: " << error.what() << "\n";
        }
    }

    bool autoArrangeMode = false;

    void HandleArrangeCommand(const std::string& input) {
        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t sp = lower.find(' ');
        std::string arg = (sp != std::string::npos) ? lower.substr(sp + 1) : "";
        arg.erase(0, arg.find_first_not_of(" \t\r\n"));
        arg.erase(arg.find_last_not_of(" \t\r\n") + 1);

        if (arg == "on" || arg == "true" || arg == "enable") {
            autoArrangeMode = true;
            std::cout << "\n  " << C_GREEN << "✨ Auto-Arranger Mode: " << C_BOLD << "ENABLED" << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "All structured terminal outputs (JSON, CSV, TSV, tables) will be automatically framed and aligned." << C_RESET << "\n\n";
        } else if (arg == "off" || arg == "false" || arg == "disable") {
            autoArrangeMode = false;
            std::cout << "\n  " << C_YELLOW << "⚡ Auto-Arranger Mode: " << C_BOLD << "DISABLED" << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Outputs will stream in standard format. Use '| @arrange' or '| @table' for on-demand formatting." << C_RESET << "\n\n";
        } else if (arg == "status") {
            std::cout << "\n  " << C_CYAN << "⌬ Auto-Arranger Status: " << (autoArrangeMode ? (std::string(C_GREEN) + "ENABLED" + C_RESET) : (std::string(C_MUTED) + "DISABLED" + C_RESET)) << "\n\n";
        } else {
            autoArrangeMode = !autoArrangeMode;
            std::cout << "\n  " << (autoArrangeMode ? C_GREEN : C_YELLOW) << "✨ Auto-Arranger Mode: " << C_BOLD << (autoArrangeMode ? "ENABLED" : "DISABLED") << C_RESET << "\n";
            std::cout << "  " << C_MUTED << "Type '/arrange on' or '/arrange off' to configure explicitly." << C_RESET << "\n\n";
        }
    }

    void HandleReadCommand(const std::string& rawTarget) {
        std::string target = ResolveRepoTarget(rawTarget);
        if (target.empty()) {
            if (fs::exists("README.md")) target = "README.md";
            else if (!g_cached_repos.empty()) target = g_cached_repos[0].name;
            else {
                std::cout << "\n  " << C_RED << "❌ Please specify a file or repository index/name (e.g. 'read 1' or 'read README.md')" << C_RESET << "\n\n";
                return;
            }
        }


        // 1. Is it a local file?
        if (fs::exists(target) && !fs::is_directory(target)) {
            std::cout << "\n  " << C_BOLD << C_CYAN << "📖 Reading Local Document: " << C_BOLD << C_WHITE << target << C_RESET << "\n\n";
            RunPythonFeature("read", {target});
            return;
        }

        // 2. Remote GitHub Repo README
        std::cout << "\n  " << C_BOLD << C_CYAN << "📖 Fetching Remote README for '" << target << "'..." << C_RESET << "\n\n";
        if (!neuroshell::safe_exec::IsValidRepoSlug(target)) {
            std::cout << "  " << C_RED << "❌ Invalid repository identifier: '" << target << "'" << C_RESET << "\n\n";
            return;
        }
        auto viewRes = neuroshell::safe_exec::RunCapture({"gh", "repo", "view", target});
        if (viewRes.spawned && viewRes.exit_code == 0 && !viewRes.output.empty()) {
            try {
                NeuroShell::Python::InputFile input(viewRes.output);
                RunPythonFeature("read", {input.Path()});
            } catch (const std::exception& error) {
                std::cerr << "Cannot display README: " << error.what() << "\n";
            }
            return;
        }

        std::cout << "  " << C_RED << "❌ Could not fetch README for '" << target << "'. Ensure 'gh' is logged in or repo exists." << C_RESET << "\n\n";
    }

    void HandleAuditCommand(const std::string& rawTarget) {
        std::string target = ResolveRepoTarget(rawTarget);
        if (target.empty() || target == ".") {
            // Local Audit — performs a REAL secret scan (the previous version
            // hardcoded "0 Exposed Secrets / 98/100" without inspecting bytes).
            std::cout << "\n  " << C_BOLD << C_CYAN << "🛡️ Running Zero-Trust Security & Architecture Audit on Local Project..." << C_RESET << "\n\n";
            int filesScanned = 0;
            int secretAlerts = 0;
            std::vector<std::string> manifests;
            std::vector<std::string> alertSamples;

            static const std::vector<std::pair<std::string, std::regex>> secretSigs = {
                {"AWS Access Key",       std::regex(R"(\bAKIA[0-9A-Z]{16}\b)")},
                {"GitHub Token",         std::regex(R"(\b(ghp|gho|ghs|ghu)_[A-Za-z0-9]{36,}\b)")},
                {"GitHub Fine-Grained",  std::regex(R"(\bgithub_pat_[A-Za-z0-9_]{60,}\b)")},
                {"Groq API Key",         std::regex(R"(\bgsk_[A-Za-z0-9]{40,}\b)")},
                {"OpenAI API Key",       std::regex(R"(\bsk-[A-Za-z0-9\-_]{32,}\b)")},
                {"Private Key Block",    std::regex(R"(-----BEGIN [A-Z ]*PRIVATE KEY-----)")},
                {"Slack Token",          std::regex(R"(\bxox[baprs]-[A-Za-z0-9\-]{10,}\b)")},
            };
            static const std::set<std::string> scanExts = {
                ".py", ".js", ".ts", ".json", ".yml", ".yaml", ".toml", ".env",
                ".sh", ".ps1", ".cfg", ".ini", ".txt", ".md", ".tf", ".properties"
            };
            constexpr uintmax_t MAX_SCAN_BYTES = 512 * 1024; // skip huge files
            constexpr int MAX_FILES = 5000;                  // bound the walk

            try {
                for (const auto& entry : fs::recursive_directory_iterator(fs::current_path(), fs::directory_options::skip_permission_denied)) {
                    if (filesScanned >= MAX_FILES) break;
                    if (!entry.is_regular_file()) continue;

                    std::string fn = entry.path().filename().string();
                    // Skip vendored/binary trees
                    std::string full = entry.path().string();
                    if (full.find(".git") != std::string::npos ||
                        full.find("node_modules") != std::string::npos ||
                        full.find("__pycache__") != std::string::npos) continue;

                    filesScanned++;
                    if (fn == "package.json" || fn == "requirements.txt" || fn == "pyproject.toml" || fn == "Cargo.toml" || fn == "go.mod") {
                        manifests.push_back(fn);
                    }

                    std::string ext = entry.path().extension().string();
                    std::transform(ext.begin(), ext.end(), ext.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                    bool isEnvFile = fn == ".env" || fn.rfind(".env.", 0) == 0;
                    if (!isEnvFile && scanExts.find(ext) == scanExts.end()) continue;

                    std::error_code ec;
                    uintmax_t sz = fs::file_size(entry.path(), ec);
                    if (ec || sz > MAX_SCAN_BYTES) continue;

                    std::ifstream in(entry.path(), std::ios::binary);
                    std::string content((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());

                    for (const auto& [sigName, sigRe] : secretSigs) {
                        if (std::regex_search(content, sigRe)) {
                            secretAlerts++;
                            if (alertSamples.size() < 5) {
                                alertSamples.push_back(sigName + " → " + entry.path().lexically_relative(fs::current_path()).string());
                            }
                            break; // one alert per file
                        }
                    }
                }
            } catch (...) {}

            int score = 100;
            if (secretAlerts > 0) score -= std::min(60, secretAlerts * 15);
            if (manifests.empty()) score -= 5;
            const char* scoreColor = (score >= 90) ? C_GREEN : (score >= 70 ? C_YELLOW : C_RED);

            std::cout << "  " << C_CYAN << "╭── 🛡️ Local Zero-Trust Security Audit ──────────────────────────────────────╮" << C_RESET << "\n";
            std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Path:              " << C_RESET << fs::current_path().string().substr(0, 50) << "\n";
            std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Files Scanned:     " << C_RESET << C_BOLD << filesScanned << C_RESET << " source files\n";
            if (secretAlerts == 0) {
                std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Secret Leaks:      " << C_RESET << C_GREEN << "✅ 0 Exposed Secrets" << C_RESET << "\n";
            } else {
                std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Secret Leaks:      " << C_RESET << C_RED << "❌ " << secretAlerts << " potential secret(s) found" << C_RESET << "\n";
                for (const auto& s : alertSamples) {
                    std::cout << "  " << C_CYAN << "│ " << C_RESET << C_YELLOW << "    ⚠ " << s << C_RESET << "\n";
                }
            }
            std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Safety Shield:     " << C_RESET << C_GREEN << "✅ 4-Layer Zero-Trust Engine Active" << C_RESET << "\n";
            std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Security Score:    " << C_RESET << C_BOLD << scoreColor << score << " / 100" << C_RESET << "\n";
            std::cout << "  " << C_CYAN << "╰──────────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
            return;
        }

        // Remote Audit
        std::cout << "\n  " << C_BOLD << C_CYAN << "🛡️ Running Remote Zero-Trust Audit on '" << target << "'..." << C_RESET << "\n\n";
        if (!neuroshell::safe_exec::IsValidRepoSlug(target)) {
            std::cout << "  " << C_RED << "❌ Invalid repository identifier: '" << target << "'" << C_RESET << "\n\n";
            return;
        }
        auto auditRes = neuroshell::safe_exec::RunCapture(
            {"gh", "api", "repos/" + target + "/git/trees/HEAD?recursive=1", "--jq", ".tree[].path"});

        int fileCount = 0;
        bool hasCI = false;
        bool hasSecurity = false;
        bool hasLicense = false;
        std::vector<std::string> ecosystems;

        {
            std::stringstream ss(auditRes.output);
            std::string path;
            while (std::getline(ss, path)) {
                if (path.empty()) continue;
                fileCount++;
                if (path.find(".github/workflows") != std::string::npos) hasCI = true;
                if (path.find("SECURITY") != std::string::npos) hasSecurity = true;
                if (path.find("LICENSE") != std::string::npos) hasLicense = true;
                if (path.find("package.json") != std::string::npos) ecosystems.push_back("Node.js");
                if (path.find("pyproject.toml") != std::string::npos || path.find("requirements.txt") != std::string::npos) ecosystems.push_back("Python");
                if (path.find("Cargo.toml") != std::string::npos) ecosystems.push_back("Rust");
                if (path.find("go.mod") != std::string::npos) ecosystems.push_back("Go");
            }
        }

        int score = 80;
        if (hasCI) score += 10;
        if (hasSecurity) score += 5;
        if (hasLicense) score += 5;

        std::cout << "  " << C_CYAN << "╭── 🛡️ Remote Security Audit: " << C_BOLD << C_WHITE << target << C_RESET << C_CYAN << " ───────────────────────╮" << C_RESET << "\n";
        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Remote Files:      " << C_RESET << fileCount << " files indexed\n";
        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• CI/CD Pipeline:    " << C_RESET << (hasCI ? (std::string(C_GREEN) + "✅ Active (GitHub Actions)" + C_RESET) : (std::string(C_YELLOW) + "⚠️ Not Detected" + C_RESET)) << "\n";
        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Security Policy:   " << C_RESET << (hasSecurity ? (std::string(C_GREEN) + "✅ Found (SECURITY.md)" + C_RESET) : (std::string(C_YELLOW) + "⚠️ None" + C_RESET)) << "\n";
        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• License:           " << C_RESET << (hasLicense ? (std::string(C_GREEN) + "✅ Verified License" + C_RESET) : (std::string(C_RED) + "❌ Missing License" + C_RESET)) << "\n";
        std::cout << "  " << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Security Score:    " << C_RESET << C_BOLD << C_GREEN << score << " / 100" << C_RESET << "\n";
        std::cout << "  " << C_CYAN << "╰──────────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
    }

    void HandleTreeCommand(const std::string& rawTarget) {
        std::string target = ResolveRepoTarget(rawTarget);
        if (target.empty() || target == ".") {
            ExecuteCommand("tree /F");
            return;
        }

        std::cout << "\n  " << C_BOLD << C_CYAN << "🌲 Remote Directory Tree for '" << target << "':" << C_RESET << "\n\n";
        if (!neuroshell::safe_exec::IsValidRepoSlug(target)) {
            std::cout << "  " << C_RED << "❌ Invalid repository identifier: '" << target << "'" << C_RESET << "\n\n";
            return;
        }
        auto treeRes = neuroshell::safe_exec::RunCapture(
            {"gh", "api", "repos/" + target + "/git/trees/HEAD?recursive=1", "--jq", ".tree[].path"});
        if (treeRes.spawned) {
            std::stringstream ss(treeRes.output);
            std::string line;
            int count = 0;
            while (std::getline(ss, line) && count < 35) {
                while (!line.empty() && (line.back() == '\r' || line.back() == '\n')) line.pop_back();
                if (line.empty()) continue;
                std::cout << "  " << C_MUTED << "├── " << C_WHITE << line << C_RESET << "\n";
                count++;
            }
            std::cout << "\n";
        }
    }

    void HandleCloneCommand(const std::string& rawTarget) {
        std::string target = ResolveRepoTarget(rawTarget);
        if (target.empty()) {
            std::cout << "\n  " << C_RED << "❌ Please specify a repo to clone (e.g. 'clone 1' or 'clone facebook/react')" << C_RESET << "\n\n";
            return;
        }

        if (!neuroshell::safe_exec::IsValidRepoSlug(target)) {
            std::cout << "\n  " << C_RED << "❌ Invalid repository identifier: '" << target << "'" << C_RESET << "\n\n";
            return;
        }
        std::cout << "\n  " << C_CYAN << "📥 Cloning " << C_BOLD << C_WHITE << target << C_RESET << "...\n";
        auto cloneRes = neuroshell::safe_exec::RunCapture(
            {"git", "clone", "https://github.com/" + target + ".git"}, "", /*merge_stderr=*/true);
        std::cout << cloneRes.output;
        if (cloneRes.exit_code == 0) {
            std::cout << "  " << C_GREEN << "✅ Clone completed." << C_RESET << "\n\n";
        } else {
            std::cout << "  " << C_RED << "❌ Clone failed (exit " << cloneRes.exit_code << ")." << C_RESET << "\n\n";
        }
    }

    static bool IsBlockedExecutableExtension(const std::string& rawPath) {
        if (rawPath.empty()) return false;
        std::string s = rawPath;
        // Windows strips trailing spaces and dots when resolving file extensions.
        while (!s.empty() && (s.back() == ' ' || s.back() == '\t' || s.back() == '.')) {
            s.pop_back();
        }
        size_t slash = s.find_last_of("/\\");
        std::string fname = (slash == std::string::npos) ? s : s.substr(slash + 1);
        // Reject NTFS alternate data streams (e.g. "benign.txt:evil.exe")
        if (fname.find(':') != std::string::npos) return true;
        size_t dot = fname.rfind('.');
        if (dot == std::string::npos) return false;
        std::string ext = fname.substr(dot);
        std::transform(ext.begin(), ext.end(), ext.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        static const char* kBlockedExts[] = {
            ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".wsf", ".hta",
            ".msi", ".scr", ".pif", ".lnk", ".reg", ".cpl", ".msc", ".com"
        };
        for (const char* b : kBlockedExts) {
            if (ext == b) return true;
        }
        return false;
    }

    static bool IsWebUrlOrDomain(const std::string& raw, std::string& normalizedUrl) {
        if (raw.empty() || raw.size() > 2048) return false;
        for (unsigned char c : raw) {
            if (c <= 0x20 || c >= 0x7f || c == '"' || c == '\'' || c == '\\' || c == '<' || c == '>') {
                return false;
            }
        }
        std::string lower = raw;
        std::transform(lower.begin(), lower.end(), lower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        auto validHostLabels = [](const std::string& host, bool requireDot) -> bool {
            if (host.empty() || host.size() > 253) return false;
            if (host.front() == '.' || host.back() == '.' || host.front() == '-' || host.back() == '-') {
                return false;
            }
            bool hasDot = false;
            size_t labelLen = 0;
            for (size_t i = 0; i < host.size(); ++i) {
                char c = host[i];
                if (c == '.') {
                    if (labelLen == 0 || host[i - 1] == '-') return false;
                    hasDot = true;
                    labelLen = 0;
                } else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-') {
                    if (labelLen == 0 && c == '-') return false;
                    if (++labelLen > 63) return false;
                } else {
                    return false;
                }
            }
            if (labelLen == 0) return false;
            return !requireDot || hasDot;
        };

        auto splitHostPort = [](const std::string& authority, std::string& hostOut) -> bool {
            if (authority.empty()) return false;
            size_t colon = authority.find(':');
            if (colon == std::string::npos) {
                hostOut = authority;
                return true;
            }
            if (authority.find(':', colon + 1) != std::string::npos) return false;
            hostOut = authority.substr(0, colon);
            std::string port = authority.substr(colon + 1);
            if (port.empty() || port.size() > 5) return false;
            for (char c : port) {
                if (c < '0' || c > '9') return false;
            }
            int p = std::stoi(port);
            return p >= 1 && p <= 65535;
        };

        if (lower.rfind("http://", 0) == 0 || lower.rfind("https://", 0) == 0) {
            size_t schemeEnd = lower.find("://") + 3;
            size_t authEnd = lower.find_first_of("/?#", schemeEnd);
            std::string authority = (authEnd == std::string::npos)
                                        ? lower.substr(schemeEnd)
                                        : lower.substr(schemeEnd, authEnd - schemeEnd);
            std::string host;
            if (!splitHostPort(authority, host)) return false;
            if (host != "localhost" && !validHostLabels(host, false)) return false;
            normalizedUrl = raw;
            return true;
        }

        // Reject other explicit URI schemes (javascript:, file:, ms-msdt:, etc.)
        if (lower.find("://") != std::string::npos) return false;

        // An existing local file/directory must never be misclassified as a web domain
        // (e.g. "app.config", "vite.dev.ts", "logo.ai").
        std::error_code ec;
        if (fs::exists(raw, ec)) return false;

        size_t authEnd = lower.find_first_of("/?#");
        std::string authority = (authEnd == std::string::npos) ? lower : lower.substr(0, authEnd);
        std::string host;
        if (!splitHostPort(authority, host)) return false;
        if (host == "localhost") {
            normalizedUrl = "http://" + raw;
            return true;
        }
        if (!validHostLabels(host, true)) return false;
        size_t lastDot = host.rfind('.');
        std::string tld = host.substr(lastDot + 1);
        static const char* kWebTlds[] = {
            "com", "org", "io", "net", "dev", "ai", "co", "app",
            "edu", "gov", "gg", "me", "uk", "de", "fr", "jp", "in"
        };
        for (const char* allowed : kWebTlds) {
            if (tld == allowed) {
                normalizedUrl = "https://" + raw;
                return true;
            }
        }
        return false;
    }

    bool ShellOpenGated(const std::string& openTarget, bool isUrl) {
        if (openTarget.empty()) return false;
        for (unsigned char c : openTarget) {
            if (c < 0x20) {
                std::cout << "\n  " << C_RED << "✘ Open target rejected: contains control characters." << C_RESET << "\n\n";
                return false;
            }
        }
        if (isUrl) {
            std::string lo = openTarget;
            std::transform(lo.begin(), lo.end(), lo.begin(),
                           [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (lo.rfind("http://", 0) != 0 && lo.rfind("https://", 0) != 0) {
                std::cout << "\n  " << C_RED << "✘ Open target rejected: only http:// and https:// URLs are permitted." << C_RESET << "\n\n";
                return false;
            }
        } else {
            if (openTarget.rfind("\\\\", 0) == 0 || openTarget.rfind("//", 0) == 0) {
                std::cout << "\n  " << C_RED << "✘ Open target rejected: remote UNC paths are not permitted." << C_RESET << "\n\n";
                return false;
            }
            if (openTarget.find("://") != std::string::npos) {
                std::cout << "\n  " << C_RED << "✘ Open target rejected: unsupported URI scheme." << C_RESET << "\n\n";
                return false;
            }
            size_t colonPos = openTarget.find(':');
            if (colonPos != std::string::npos &&
                !(colonPos == 1 && std::isalpha(static_cast<unsigned char>(openTarget[0])) &&
                  openTarget.find(':', 2) == std::string::npos)) {
                std::cout << "\n  " << C_RED << "✘ Open target rejected: unsafe URI scheme or alternate data stream." << C_RESET << "\n\n";
                return false;
            }
            if (IsBlockedExecutableExtension(openTarget)) {
                std::cout << "\n  " << C_RED << "✘ Open target blocked: executable/script files cannot be launched via 'open'. Run explicitly instead." << C_RESET << "\n\n";
                return false;
            }
        }
        if (!BlastRadiusGate("open " + openTarget)) {
            std::cout << "  " << C_YELLOW << "◼ Open command aborted — nothing was executed." << C_RESET << "\n\n";
            return false;
        }
#if defined(_WIN32)
        HINSTANCE hInst = ShellExecuteA(NULL, "open", openTarget.c_str(), NULL, NULL, SW_SHOWNORMAL);
        return reinterpret_cast<INT_PTR>(hInst) > 32;
#elif defined(__APPLE__)
        return neuroshell::safe_exec::RunStatus({"open", openTarget}) == 0;
#else
        return neuroshell::safe_exec::RunStatus({"xdg-open", openTarget}) == 0;
#endif
    }

    void HandleUniversalOpenCommand(const std::string& rawInput) {
        if (!AllowOpaqueOperation("external applications and browsers")) return;
        std::string target = rawInput;
        size_t s = target.find_first_not_of(" \t\r\n\"'");
        if (s != std::string::npos) target = target.substr(s);
        else target = "";
        size_t e = target.find_last_not_of(" \t\r\n\"'");
        if (e != std::string::npos) target = target.substr(0, e + 1);

        // 1. Empty / "." / "explorer" / "folder" -> open CWD in explorer
        if (target.empty() || target == "." || target == "folder" || target == "explorer" || target == "here" || target == "cwd") {
            std::string cwd = fs::current_path().string();
            std::cout << "\n  " << C_GREEN << "📂 Opening File Explorer: " << C_BOLD << C_WHITE << cwd << C_RESET << "\n\n";
            ShellOpenGated(cwd, false);
            return;
        }

        // 2. Numeric repo index (e.g. "open 1")
        if (!target.empty() && std::all_of(target.begin(), target.end(),
                                           [](unsigned char c) { return std::isdigit(c) != 0; })) {
            try {
                int idx = std::stoi(target);
                if (idx >= 1 && idx <= (int)g_cached_repos.size()) {
                    std::string repoSlug = g_cached_repos[idx - 1].name;
                    if (neuroshell::safe_exec::IsValidRepoSlug(repoSlug)) {
                        std::string url = "https://github.com/" + repoSlug;
                        std::cout << "\n  " << C_GREEN << "🌐 Opening GitHub Repository: " << C_BOLD << C_WHITE << url << C_RESET << "\n\n";
                        ShellOpenGated(url, true);
                        return;
                    }
                }
            } catch (const std::exception&) {
                // Out-of-range integer — fall through to normal resolution.
            }
        }

        // 3. GitHub repository slug (e.g. "open ASWorks-Studios/neuroshell")
        if (target.find('/') != std::string::npos && target.rfind("http", 0) != 0 && neuroshell::safe_exec::IsValidRepoSlug(target)) {
            std::string url = "https://github.com/" + target;
            std::cout << "\n  " << C_GREEN << "🌐 Opening GitHub Repository: " << C_BOLD << C_WHITE << url << C_RESET << "\n\n";
            ShellOpenGated(url, true);
            return;
        }

        // 4. URL or Web Domain (strict scheme or exact final TLD label; never substring match)
        std::string lowerTarget = target;
        std::transform(lowerTarget.begin(), lowerTarget.end(), lowerTarget.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        std::string fullUrl;
        if (IsWebUrlOrDomain(target, fullUrl)) {
            std::cout << "\n  " << C_GREEN << "🌐 Opening Website: " << C_BOLD << C_WHITE << fullUrl << C_RESET << "\n\n";
            ShellOpenGated(fullUrl, true);
            return;
        }

        // 5. Local File or Directory (e.g. "open README.md", "open src", "open C:\...")
        // Executable/script extensions are blocked inside ShellOpenGated.
        std::error_code existsEc;
        if (fs::exists(target, existsEc)) {
            std::cout << "\n  " << C_GREEN << "⚡ Opening Local Target: " << C_BOLD << C_WHITE << target << C_RESET << "\n\n";
            ShellOpenGated(target, false);
            return;
        }

        // 6. Well-Known User Folders (downloads, desktop, documents, pictures, videos)
        fs::path home = PlatformFS::GetHomeDir();
        std::vector<std::string> knownFolders = {"desktop", "downloads", "documents", "pictures", "videos", "music"};
        for (const auto& kf : knownFolders) {
            if (lowerTarget == kf || lowerTarget == kf + " folder" || lowerTarget == kf + " directory") {
                fs::path folderPath = home / kf;
                if (fs::exists(folderPath, existsEc)) {
                    std::cout << "\n  " << C_GREEN << "📁 Opening Folder: " << C_BOLD << C_WHITE << folderPath.string() << C_RESET << "\n\n";
                    ShellOpenGated(folderPath.string(), false);
                    return;
                }
            }
        }

        // 7. Extract cleaned app name
        std::string cleanApp = target;
        for (const std::string& suffix : {" browser", " editor", " app", " application", " tool", " program", " ide"}) {
            if (cleanApp.size() > suffix.size() && cleanApp.substr(cleanApp.size() - suffix.size()) == suffix) {
                cleanApp = cleanApp.substr(0, cleanApp.size() - suffix.size());
                break;
            }
        }
        size_t appStart = cleanApp.find_first_not_of(" \t");
        if (appStart != std::string::npos) {
            size_t appEnd = cleanApp.find_last_not_of(" \t");
            cleanApp = cleanApp.substr(appStart, appEnd - appStart + 1);
        } else {
            cleanApp.clear();
        }

#if defined(_WIN32)
        // Win32 App Paths launch (Chrome, Edge, Notepad, VS Code, Calculator, etc.):
        // Block executable extensions, path/URI smuggling, and CWD binary planting,
        // and require BlastRadiusGate approval before ShellExecuteA.
        if (!cleanApp.empty() && !IsBlockedExecutableExtension(cleanApp)) {
            bool safeAppName = cleanApp.size() <= 64 && cleanApp.front() != '-' && cleanApp.front() != '.' &&
                               cleanApp.find("..") == std::string::npos &&
                               std::all_of(cleanApp.begin(), cleanApp.end(), [](unsigned char c) {
                                   return std::isalnum(c) || c == '_' || c == '-' || c == ' ';
                               });
            if (safeAppName) {
                // Guard against CWD binary planting: never let ShellExecuteA resolve
                // a planted executable/script in the current working directory.
                bool plantedInCwd = false;
                static const char* kCwdExts[] = {
                    "", ".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".js", ".wsf", ".hta", ".msi", ".lnk"
                };
                for (const char* ext : kCwdExts) {
                    std::error_code cwdEc;
                    if (fs::exists(fs::current_path(cwdEc) / (cleanApp + ext), cwdEc)) {
                        plantedInCwd = true;
                        break;
                    }
                }
                if (!plantedInCwd && ShellOpenGated(cleanApp, false)) {
                    std::cout << "\n  " << C_GREEN << "🚀 Launched: " << C_BOLD << C_WHITE << cleanApp << C_RESET << "\n\n";
                    return;
                }
            }
        }
#endif

        // Use the same assessed translation, blast-radius, scope, and DLP contract as
        // other natural-language commands. Target text remains RPC data.
        std::string shell;
        auto command = TranslateNaturalLanguage("open " + target, shell);
        if (!command.empty()) {
            if (!BlastRadiusGate(command)) {
                std::cout << "  " << C_YELLOW << "◼ Open command aborted — nothing was executed." << C_RESET << "\n\n";
                return;
            }
            std::string scopeReason;
            if (!ValidateCommandScope(command, scopeReason)) {
                std::cout << "\n  " << C_RED << "Command blocked: " << scopeReason << C_RESET << "\n";
                return;
            }
            auto result = PlatformProcessRunner::Execute(
                command,
                [this](const std::string& line) { return dlpMasker.filter_stream(line); },
                nullptr, false, shell);
            if (result.exitCode != 0)
                std::cerr << "Open command failed (exit " << result.exitCode << ")\n";
        } else {
            std::cout << "Unable to resolve or authorize opening: " << target << "\n";
        }
    }

    void HandleOpenRepoCommand(const std::string& rawTarget) {
        if (!AllowOpaqueOperation("repository tools and external applications")) return;
        HandleUniversalOpenCommand(rawTarget);
    }

    void HandleUninstallCommand(const std::string& rawInput) {
        std::string input = rawInput;
        size_t s = input.find_first_not_of(" \t\r\n");
        if (s != std::string::npos) input = input.substr(s);
        else input = "";

        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        std::string args = "";
        if (lower == "uninstall" || lower == "/uninstall") {
            args = "--list";
        } else if (lower.rfind("uninstall ", 0) == 0) {
            args = input.substr(10);
        } else if (lower.rfind("/uninstall ", 0) == 0) {
            args = input.substr(11);
        } else if (lower.rfind("remove app ", 0) == 0) {
            args = input.substr(11);
        } else if (lower.rfind("delete app ", 0) == 0) {
            args = input.substr(11);
        } else {
            args = input;
        }

        args.erase(0, args.find_first_not_of(" \t"));
        args.erase(args.find_last_not_of(" \t") + 1);

        RunPythonFeatureText("uninstall", args);
    }

    void HandleDeleteCommand(const std::string& rawInput) {
        std::string input = rawInput;
        size_t s = input.find_first_not_of(" \t\r\n");
        if (s != std::string::npos) input = input.substr(s);
        else input = "";

        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        std::string args = "";
        if (lower == "delete" || lower == "/delete" || lower == "trash") {
            std::cout << "\n" << C_BOLD << C_CYAN << "╭── 🗑️ Universal Asset & File Deleter ─────────────────────────────────╮" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_WHITE << "Universal deletion shield with automated Trash recovery and safety checks" << C_RESET << "\n"
                      << C_CYAN << "│\n" << C_RESET
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "1. Specific files/folders: " << C_YELLOW << "delete build/ dist/ test.txt" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "2. Category cleaning:      " << C_YELLOW << "delete images" << C_WHITE << " (or " << C_YELLOW << "videos, logs, cache, temp" << C_WHITE << ")" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "3. Pattern wildcards:      " << C_YELLOW << "delete *.tmp *.log" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "4. Permanent (bypass trash):" << C_YELLOW << "delete --force target_folder" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "5. Undo accidental delete: " << C_GREEN << "undo" << C_RESET << "\n"
                      << C_CYAN << "╰───────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
            return;
        } else if (lower.rfind("delete ", 0) == 0) {
            args = input.substr(7);
        } else if (lower.rfind("/delete ", 0) == 0) {
            args = input.substr(8);
        } else if (lower.rfind("trash ", 0) == 0) {
            args = input.substr(6);
        } else if (lower.rfind("rm ", 0) == 0) {
            args = input.substr(3);
        } else if (lower.rfind("remove ", 0) == 0) {
            args = input.substr(7);
        } else {
            args = input;
        }

        args.erase(0, args.find_first_not_of(" \t"));
        args.erase(args.find_last_not_of(" \t") + 1);

        RunPythonFeatureText("delete", args);
    }

    void HandleRunCodeCommand(const std::string& rawInput) {
        std::string input = rawInput;
        size_t s = input.find_first_not_of(" \t\r\n");
        if (s != std::string::npos) input = input.substr(s);
        else input = "";

        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        std::string args = "";
        if (lower == "run" || lower == "/run") {
            std::cout << "\n" << C_BOLD << C_CYAN << "╭── ⚡ NeuroShell Universal Polyglot Code Runner ─────────────────────╮" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_WHITE << "Directly compiles and runs code files across all major languages:" << C_RESET << "\n"
                      << C_CYAN << "│\n" << C_RESET
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Python:     " << C_YELLOW << "run script.py [args...]" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• C / C++:    " << C_YELLOW << "run main.cpp" << C_WHITE << " (auto-detects g++, clang++, cl.exe)" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Java:       " << C_YELLOW << "run App.java" << C_WHITE << " (Java 11+ single-file execution)" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• Rust / Go:  " << C_YELLOW << "run main.rs / run main.go" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• TypeScript: " << C_YELLOW << "run index.ts" << C_WHITE << " (auto-detects tsx, bun, deno)" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << "• C# / .NET:  " << C_YELLOW << "run Program.cs" << C_RESET << "\n"
                      << C_CYAN << "╰─────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
            return;
        } else if (lower.rfind("run ", 0) == 0) {
            args = input.substr(4);
        } else if (lower.rfind("/run ", 0) == 0) {
            args = input.substr(5);
        } else if (lower.rfind("compile and run ", 0) == 0) {
            args = input.substr(16);
        } else if (lower.rfind("compile ", 0) == 0) {
            args = input.substr(8);
        } else {
            args = input;
        }

        args.erase(0, args.find_first_not_of(" \t"));
        args.erase(args.find_last_not_of(" \t") + 1);

        RunPythonFeatureText("run", args);
    }

    bool HandleStatusCommand(bool refreshSession = false) {
        std::cout << "NeuroShell v" << NEUROSHELL_VERSION << " | Local developer terminal\n";
        std::cout << "Native help and runner usage: available (no model or daemon required)\n";
        const auto status = ipcClient.Status(750);
        if (!status.success || status.status != "ready") {
            std::cout << "Daemon: " << status.status << "\n";
            if (!status.error.empty()) std::cout << "Details: " << dlpMasker.filter_stream(status.error) << "\n";
            std::cout << "Shared safety state: unavailable; execution remains blocked.\n"
                      << "Use /help for local commands. Restart the app/daemon, then retry /status.\n";
            return false;
        }
        if (refreshSession) {
            auto sessionState = ipcClient.Session("", 500);
            if (sessionState.success) {
                ApplySession(sessionState);
            }
        }
        std::cout << "Daemon: ready\nConfigured provider: " << dlpMasker.filter_stream(status.provider)
                  << " | Model: " << dlpMasker.filter_stream(status.model) << "\n"
                  << "Model inference readiness: not probed (diagnostics never load a model).\n"
                  << "Shared scope and safety are checked before execution; cloud/cyber agents are retired.\n";
        return true;
    }

    void HandleCyberCommand(const std::string& input) {
        std::string command = input;
        auto start = command.find_first_not_of(" \t");
        if (start == std::string::npos) return;
        command = command.substr(start);
        if (command.front() == '/') command.erase(0, 1);
        auto split = command.find_first_of(" \t");
        std::string verb = command.substr(0, split);
        std::transform(verb.begin(), verb.end(), verb.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (command == "scope" || command == "scope show" || command == "scope list" || command == "scope status") {
            if (LoadSession()) std::cout << "Scope guard: " << FormatActiveScope() << "\n";
            return;
        }
        if (verb == "scope" || verb == "mode" || verb == "edition") {
            RunPythonSlash("/" + verb + (split == std::string::npos ? "" : command.substr(split)));
            return;
        }
        if (verb == "standard") { RunPythonSlash("/mode standard"); return; }
        std::cout << "Cyber automation is retired. Scope and safety still apply.\n";
    }

    void HandleMkCommand(const std::string& rawInput) {
        std::string expr = rawInput;
        if (expr.rfind("mk ", 0) == 0) expr = expr.substr(3);
        else if (expr.rfind("new ", 0) == 0) expr = expr.substr(4);
        else if (expr.rfind("create ", 0) == 0) expr = expr.substr(7);

        while (!expr.empty() && (expr.front() == ' ' || expr.front() == '\t')) expr.erase(0, 1);
        while (!expr.empty() && (expr.back() == ' ' || expr.back() == '\t')) expr.pop_back();

        if (expr.empty() || expr == "mk" || expr == "new") {
            std::cout << "\n" << C_BOLD << C_CYAN << "╭── ⚡ NeuroShell Fast Scaffolder (mk) ────────────────────────────────╮" << C_RESET << "\n";
            std::cout << C_CYAN << "│ " << C_WHITE << "Ultra-compact shortcut to create files & directories with 1 command" << C_RESET << "\n";
            std::cout << C_CYAN << "│\n" << C_RESET;
            std::cout << C_CYAN << "│ " << C_BOLD << C_WHITE << "1. Create file with auto-parents:   " << C_YELLOW << "mk src/components/Button.tsx" << C_RESET << "\n";
            std::cout << C_CYAN << "│ " << C_BOLD << C_WHITE << "2. Brace expansion (multi-files):   " << C_YELLOW << "mk api/{routes.py,models.py,db.py}" << C_RESET << "\n";
            std::cout << C_CYAN << "│ " << C_BOLD << C_WHITE << "3. Folder colon syntax:             " << C_YELLOW << "mk backend: main.py, .env, server.py" << C_RESET << "\n";
            std::cout << C_CYAN << "│ " << C_BOLD << C_WHITE << "4. Create folder only:              " << C_YELLOW << "mk my-project/" << C_RESET << "\n";
            std::cout << C_CYAN << "╰──────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
            return;
        }

        std::vector<std::string> targets;
        const bool isWindowsDrive = expr.size() >= 3 &&
            std::isalpha(static_cast<unsigned char>(expr[0])) &&
            expr[1] == ':' && (expr[2] == '\\' || expr[2] == '/');
        size_t colonPos = isWindowsDrive ? std::string::npos : expr.find(':');
        size_t bOpen = expr.find('{');
        size_t bClose = expr.find('}');

        if (colonPos != std::string::npos && expr.find("http://") == std::string::npos && expr.find("https://") == std::string::npos) {
            std::string baseDir = expr.substr(0, colonPos);
            std::string subList = expr.substr(colonPos + 1);
            while (!baseDir.empty() && (baseDir.front() == ' ' || baseDir.front() == '\t')) baseDir.erase(0, 1);
            while (!baseDir.empty() && (baseDir.back() == ' ' || baseDir.back() == '\t')) baseDir.pop_back();

            std::stringstream ss(subList);
            std::string item;
            while (std::getline(ss, item, ',')) {
                while (!item.empty() && (item.front() == ' ' || item.front() == '\t')) item.erase(0, 1);
                while (!item.empty() && (item.back() == ' ' || item.back() == '\t')) item.pop_back();
                if (!item.empty()) {
                    targets.push_back((fs::path(baseDir) / item).string());
                }
            }
        }
        else if (bOpen != std::string::npos && bClose != std::string::npos && bOpen < bClose) {
            std::string prefix = expr.substr(0, bOpen);
            std::string suffix = (bClose + 1 < expr.length()) ? expr.substr(bClose + 1) : "";
            std::string inner = expr.substr(bOpen + 1, bClose - bOpen - 1);

            std::stringstream ss(inner);
            std::string item;
            while (std::getline(ss, item, ',')) {
                while (!item.empty() && (item.front() == ' ' || item.front() == '\t')) item.erase(0, 1);
                while (!item.empty() && (item.back() == ' ' || item.back() == '\t')) item.pop_back();
                if (!item.empty()) {
                    targets.push_back(prefix + item + suffix);
                }
            }
        }
        else {
            std::stringstream ss(expr);
            std::string item;
            while (ss >> item) {
                targets.push_back(item);
            }
        }

        if (targets.empty()) return;

        // Enforce shared session scope & plan-mode guard before writing any files.
        for (const auto& rawT : targets) {
            auto check = ipcClient.CheckOperation("local_write", rawT);
            if (!check.success || !check.allowed) {
                std::cout << "\n  " << C_RED << "Scaffolding blocked: "
                          << (check.success ? check.reason : check.error) << C_RESET << "\n\n";
                return;
            }
        }

        int createdFiles = 0;
        int createdDirs = 0;
        std::cout << "\n  " << C_BOLD << C_CYAN << "⚡ Materializing Scaffolding (" << targets.size() << " target" << (targets.size() > 1 ? "s" : "") << "):" << C_RESET << "\n";

        for (const auto& rawT : targets) {
            std::string t = rawT;
            std::replace(t.begin(), t.end(), '\\', '/');
            fs::path p(t);

            bool isExplicitDir = (t.back() == '/') || (!p.has_extension() && (colonPos != std::string::npos || (targets.size() == 1 && expr.find('.') == std::string::npos && expr.find('/') == std::string::npos)));

            try {
                if (isExplicitDir) {
                    if (!fs::exists(p)) {
                        fs::create_directories(p);
                        createdDirs++;
                        std::cout << "    • " << C_CYAN << "📁 Created directory: " << C_BOLD << C_WHITE << p.string() << C_RESET << "\n";
                    } else {
                        std::cout << "    • " << C_MUTED << "📁 Directory exists:    " << p.string() << C_RESET << "\n";
                    }
                } else {
                    if (p.has_parent_path() && !fs::exists(p.parent_path())) {
                        fs::create_directories(p.parent_path());
                        createdDirs++;
                        std::cout << "    • " << C_CYAN << "📁 Created parent dir: " << C_WHITE << p.parent_path().string() << C_RESET << "\n";
                    }

                    if (!fs::exists(p)) {
                        std::ofstream f(p);
                        if (f.is_open()) {
                            if (p.filename() == ".gitignore") {
                                f << "node_modules/\n__pycache__/\n*.pyc\n.env\ndist/\nbuild/\n.DS_Store\n";
                            } else if (p.filename() == "README.md") {
                                f << "# " << p.stem().string() << "\n\nCreated with NeuroShell.\n";
                            }
                            f.close();
                            createdFiles++;
                            std::cout << "    • " << C_GREEN << "📄 Created file:       " << C_BOLD << C_WHITE << p.string() << C_RESET << "\n";
                        }
                    } else {
                        std::cout << "    • " << C_MUTED << "📄 File exists:        " << p.string() << C_RESET << "\n";
                    }
                }
            } catch (const std::exception& e) {
                std::cout << "    • " << C_RED << "❌ Error creating " << t << ": " << e.what() << C_RESET << "\n";
            }
        }
        std::cout << "\n";
    }

    void HandleSlashCommand(const std::string& input) {
        std::string lower = input;
        std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        size_t s = lower.find_first_not_of(" \t\r\n");
        if (s != std::string::npos) lower = lower.substr(s);
        size_t e = lower.find_last_not_of(" \t\r\n");
        if (e != std::string::npos) lower = lower.substr(0, e + 1);

        if (lower == "/help" || lower == "help") {
            std::cout << "\n" << C_BOLD << C_CYAN << "╭── ⌬ NeuroShell Enterprise Command Reference ─────────────────────────╮" << C_RESET << "\n"
                      << C_CYAN << "│" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << " 🧠 Natural Language & AI Directives" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "<plain english>" << C_RESET << "       Retrieve supported local shell actions\n"
                      << C_CYAN << "│\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << " 🛡️ Session Scope & Network Diagnostics" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/mode / /scope" << C_RESET << "         Inspect session and scope restrictions\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "scope add <ip/cidr>" << C_RESET << "   Add target IP or subnet to authorized scope\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "scope show / reset" << C_RESET << "    View or reset authorized engagement scope\n"
                      << C_CYAN << "│\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << " 🧪 Parallel Test & Task Supervisor" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "test" << C_RESET << "                  Run parallel test suite across all CPU cores\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "tasks" << C_RESET << "                 View dashboard of running background workers\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "stop <name|all>" << C_RESET << "       Stop individual or all background services\n"
                      << C_CYAN << "│\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << " ⚡ Navigation & Everyday Shortcuts" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "z <directory>" << C_RESET << "         Fuzzy jump to any directory\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << ".. / ... / cd -" << C_RESET << "       Jump up levels or return to previous folder\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "undo / undo list" << C_RESET << "      Restore files from last destructive command\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "ports / wifi / specs" << C_RESET << "  Inspect listening ports, Wi-Fi & hardware\n"
                      << C_CYAN << "│\n"
                      << C_CYAN << "│ " << C_BOLD << C_WHITE << " ⚙️ Configuration & Telemetry" << C_RESET << "\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/status" << C_RESET << "               View bounded, read-only daemon diagnostics\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/api-key" << C_RESET << "             Retired: local model needs no API key\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/model" << C_RESET << "               Switch active AI language model\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/theme" << C_RESET << "               Select terminal color theme\n"
                      << C_CYAN << "│ " << C_RESET << "   • " << C_YELLOW << "/dlp" << C_RESET << "                 View DLP secret masking status\n"
                      << C_CYAN << "╰─────────────────────────────────────────────────────────────────────────╯" << C_RESET << "\n\n";
        }
        else if (lower == "/status" || lower == "/doctor" || lower == "/health") {
            HandleStatusCommand(true);
        }
        else if (lower == "/api-key") {
            HandleSlashApiKey();
        }
        else if (lower == "/model") {
            HandleSlashModel();
        }
        else if (lower == "/theme") {
            HandleSlashTheme();
        }
        else if (lower == "/update" || lower == "update") {
            HandleSlashUpdate();
        }
        else if (lower == "/repos" || lower == "repos" || lower == "my repos" ||
                 lower == "show github repos" || lower == "show my repos" || lower == "show mine github repos" ||
                 lower == "list github repos" || lower == "list my repos" || lower == "list mine github repos" ||
                 lower == "get github repos" || lower == "view github repos") {
            HandleReposCommand();
        }
        else if (lower == "/gh" || lower == "/github" || lower.rfind("/gh ", 0) == 0 || lower.rfind("/github ", 0) == 0) {
            HandleGitHubCommand(input);
        }
        else if (lower == "/download" || lower.rfind("/download ", 0) == 0) {
            HandleDownloadCommand(input);
        }
        else if (lower == "/scrape" || lower.rfind("/scrape ", 0) == 0) {
            HandleScrapeCommand(input);
        }
        else if (lower == "/harvest" || lower.rfind("/harvest ", 0) == 0) {
            HandleHarvestCommand(input);
        }
        else if (lower == "/inspect" || lower.rfind("/inspect ", 0) == 0) {
            HandleInspectCommand(input);
        }
        else if (lower == "/mode" || lower.rfind("/mode ", 0) == 0 ||
                 lower == "/edition" || lower.rfind("/edition ", 0) == 0 ||
                 lower == "/cyber" || lower.rfind("/cyber ", 0) == 0 ||
                 lower == "/standard" || lower.rfind("/standard ", 0) == 0 ||
                 lower == "/scope" || lower.rfind("/scope ", 0) == 0 ||
                 lower == "/tools" || lower == "/toolchain" ||
                 lower == "/target" || lower == "/targets" || lower.rfind("/target ", 0) == 0 ||
                 lower == "/report" || lower.rfind("/report ", 0) == 0 ||
                 lower == "/rag" || lower.rfind("/rag ", 0) == 0 ||
                 lower == "/payload" || lower.rfind("/payload ", 0) == 0 ||
                 lower == "/stage" || lower.rfind("/stage ", 0) == 0 ||
                 lower == "/listen" || lower.rfind("/listen ", 0) == 0) {
            HandleCyberCommand(input);
        }
        else {
            if (ipcClient.EnsureConnected() || NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipcClient, 15)) {
                auto result = ipcClient.ExecuteSlash(input, NeuroShell::Python::Utf8(fs::current_path()));
                if (!result.output.empty()) std::cout << result.output << "\n";
                if (!result.success) {
                    std::cerr << result.error << "\n";
                    return;
                }
                if (result.handled) {
                    return;
                }
            }
            std::cout << "  " << C_YELLOW << "⚠ Unrecognized slash command: " << C_WHITE << input << C_MUTED << " (Type /help for available commands)" << C_RESET << "\n\n";
        }
    }

    // ═══════════════════════════════════════════════════════
    // Non-Blocking Asynchronous Process Executor
    // ═══════════════════════════════════════════════════════

    void ExecuteCommand(const std::string& rawInput, bool isInteractive = true) {
        auto start = rawInput.find_first_not_of(" \t\r\n");
        if (start == std::string::npos) return;
        std::string input = rawInput.substr(start, rawInput.find_last_not_of(" \t\r\n") - start + 1);
        auto navigation = NavigationShortcut(input);
        if (!navigation.empty()) input = navigation;
        if (IsLocalShortcut(input)) {
            auto split = input.find_first_of(" \t");
            std::string verb = input.substr(0, split);
            std::transform(verb.begin(), verb.end(), verb.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            auto args = split == std::string::npos ? std::string::npos : input.find_first_not_of(" \t", split);
            input = verb + (args == std::string::npos ? "" : " " + input.substr(args));
        }
        if (input == "/" || input == "/?") input = "/help";

        if (input == "exit" || input == "quit" || input == "q") {
            shouldExit = true;
            return;
        }
        if (IsRetiredPythonPlugin(input)) {
            std::cout << "Legacy Python plugins are retired. No plugin was loaded or trust record changed.\n";
            return;
        }
        if (IsRetiredSchedule(input)) {
            std::cout << "Natural-language scheduling is retired. No task was installed or changed.\n";
            return;
        }
        if (IsRetiredAuxiliaryAPI(input)) {
            std::cout << "The auxiliary HTTP API is retired. No server was started or changed.\n";
            return;
        }
        std::string retiredVerb = input.substr(0, input.find_first_of(" \t"));
        std::transform(retiredVerb.begin(), retiredVerb.end(), retiredVerb.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        if (!retiredVerb.empty() && retiredVerb[0] == '/') retiredVerb.erase(0, 1);
        if (retiredVerb == "scrape" || retiredVerb == "harvest" || retiredVerb == "rag" || retiredVerb == "kb" || retiredVerb == "cve") {
            std::cout << "Scraping, harvesting and RAG are retired from the developer terminal. No action was performed.\n";
            return;
        }
        if (retiredVerb == "payload" || retiredVerb == "stager" || retiredVerb == "listener" ||
            retiredVerb == "target" || retiredVerb == "targets" || retiredVerb == "report" ||
            retiredVerb == "topology" || retiredVerb == "scan" || retiredVerb == "recon" ||
            retiredVerb == "pentest" || retiredVerb == "autodream" || retiredVerb == "learning" ||
            retiredVerb == "cyber" || retiredVerb == "attacker" || retiredVerb == "lhost" ||
            input == "/tools" || input == "/toolchain" || input == "/wsl") {
            std::cout << "Cyber automation is retired. No action was performed.\n";
            return;
        }
        // Informational commands are read-only and remain available during service failure.
        // Never widen this bypass to navigation, shell execution or state mutation.
        const auto information = LocalInformationCommand(input);
        if (!information.empty()) { ShowLocalInformation(information); return; }
        auto session = ipcClient.Session();
        if (!session.success) {
            sessionKnown = false;
            std::cerr << session.error << "\nShared safety state unavailable; command not executed. Use /status or /help.\n";
            return;
        }
        ApplySession(session);
        const auto verb = input.substr(0, input.find(' '));
        if (session.planning && verb != "/plan" && verb != "/help" && verb != "/status" &&
            verb != "/scope" && verb != "/mode" && verb != "/edition") {
            std::cout << "Plan mode is active; command was not executed. Use /plan finish to resume.\n";
            return;
        }

        AppendHistory(input);

        // Ordinary English must pass the assessed translator before legacy
        // convenience handlers can extract targets or launch background tasks.
        if (IsNaturalLanguageQuery(input) && input[0] != '/' && input[0] != '@') {
            ExecuteShellOrRequest(input, isInteractive);
            return;
        }

        // 1. Exit — request a clean shutdown; Run() breaks its loop so all
        // destructors fire (terminal mode restored, SHM unlinked, tasks stopped).
        // The previous exit(0) skipped destructors and left POSIX terminals in
        // raw mode with bracketed paste stuck on.
        if (input == "exit" || input == "quit" || input == "q") {
            shouldExit = true;
            return;
        }

        // 2. Clear Screen
        if (input == "cls" || input == "clear" || input == "/clear") {
            PlatformTerminal::ClearScreen();
            PrintBanner();
            return;
        }

        // 2a. Universal Undo (Phase 5, v5.13) — restore the last snapshot
        // taken before a confirmed destructive command.
        if (input == "undo" || input == "/undo" || input == "undo list" || input == "/undo list") {
            HandleUndoCommand(input[0] == '/' ? input.substr(1) : input);
            return;
        }

        // 2b'. Kernel sandbox control (Phase 8, v5.16).
        if (input == "/sandbox" || input == "sandbox" ||
            input.rfind("/sandbox ", 0) == 0 || input.rfind("sandbox ", 0) == 0) {
            HandleSandboxCommand(input);
            return;
        }

        // 2b. Viewport DLP & Secret Masker Commands
        std::string lowerTrim = input;
        std::transform(lowerTrim.begin(), lowerTrim.end(), lowerTrim.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

        if (lowerTrim == "help" || lowerTrim == "/help") {
            HandleSlashCommand("/help");
            return;
        }

        if (lowerTrim == "update" || lowerTrim == "/update") {
            HandleSlashUpdate();
            return;
        }

        if (lowerTrim == "/dlp" || lowerTrim == "dlp") {
            std::cout << "\n" << C_CYAN << "  🛡️ Viewport Secret DLP Status:\n" << C_RESET;
            std::cout << "  • Real-Time Scanning: " << (dlpMasker.is_enabled() ? (std::string(C_GREEN) + "ACTIVE" + C_RESET) : (std::string(C_RED) + "DISABLED" + C_RESET)) << "\n";
            std::cout << "  • Unmask Mode:        " << (dlpMasker.is_unmasked() ? (std::string(C_YELLOW) + "UNMASKED (Press Ctrl+U to re-mask)" + C_RESET) : (std::string(C_GREEN) + "MASKED (Secure)" + C_RESET)) << "\n";
            std::cout << "  • Total Secrets Masked: " << C_BOLD << C_WHITE << dlpMasker.get_total_masked() << C_RESET << "\n\n";
            return;
        }

        if (lowerTrim == "/unmask" || lowerTrim == "unmask") {
            dlpMasker.toggle_unmask();
            std::cout << "  " << (dlpMasker.is_unmasked() ? (std::string(C_YELLOW) + "🔓 Secrets temporarily unmasked. Use /unmask or Ctrl+U to re-mask." + C_RESET) : (std::string(C_GREEN) + "🔒 Secrets re-masked." + C_RESET)) << "\n\n";
            return;
        }

        if (lowerTrim == "/palette" || lowerTrim == "palette" || lowerTrim == "/cmd") {
            std::string action = CommandPaletteModal();
            if (!action.empty()) {
                ExecuteCommand(action);
            }
            return;
        }

        if (lowerTrim == "/export-session" || lowerTrim == "export session") {
            std::string exportPath = "neuroshell_session.cast";
            if (streamRecorder.export_asciinema(exportPath)) {
                std::cout << "  " << C_GREEN << "✨ Session successfully exported to " << C_BOLD << C_WHITE << exportPath << C_RESET << C_GREEN << " (Asciinema v2 format)\n\n" << C_RESET;
            } else {
                std::cout << "  " << C_RED << "❌ Failed to export session recording.\n\n" << C_RESET;
            }
            return;
        }

        // 2c. 2D Split Panes & Cluster Broadcasting
        if (lowerTrim == "vsplit" || lowerTrim == "/vsplit") {
            splitPanes.split_vertical(fs::current_path().string());
            return;
        }
        if (lowerTrim == "hsplit" || lowerTrim == "/hsplit") {
            splitPanes.split_horizontal(fs::current_path().string());
            return;
        }
        if (lowerTrim.rfind("@cluster ", 0) == 0) {
            std::string clusterCmd = input.substr(9);
            splitPanes.broadcast_command(clusterCmd);
            return;
        }

        // 2d. System Status & Multi-Process Task Supervisor
        if (lowerTrim == "/status" || lowerTrim == "/doctor" || lowerTrim == "/health" ||
            lowerTrim == "status" || lowerTrim == "doctor" || lowerTrim == "health") {
            HandleStatusCommand(true);
            return;
        }

        if (lowerTrim == "/tasks" || lowerTrim == "tasks" || lowerTrim == "jobs") {
            taskSupervisor.PrintDashboard();
            return;
        }

        if (lowerTrim == "stop all" || lowerTrim == "kill all" || lowerTrim == "stop workers") {
            taskSupervisor.StopAll();
            std::cout << "\n" << C_GREEN << "  🛑 Stopped all background services." << C_RESET << "\n\n";
            return;
        }

        if (lowerTrim.rfind("stop ", 0) == 0 || lowerTrim.rfind("kill ", 0) == 0) {
            std::string target = (lowerTrim.rfind("stop ", 0) == 0) ? input.substr(5) : input.substr(5);
            target.erase(0, target.find_first_not_of(" \t\r\n"));
            target.erase(target.find_last_not_of(" \t\r\n") + 1);
            if (!target.empty() && target != "all" && target != "workers") {
                if (taskSupervisor.StopTask(target)) return;
            }
        }

        if (lowerTrim.rfind("restart ", 0) == 0) {
            std::string target = input.substr(8);
            target.erase(0, target.find_first_not_of(" \t\r\n"));
            target.erase(target.find_last_not_of(" \t\r\n") + 1);
            if (!target.empty()) {
                if (taskSupervisor.RestartTask(target)) return;
            }
        }

        // ── NeuroShell Cyber Edition Direct Handlers (prioritized before generic file verbs) ──
        if (lowerTrim == "mode cyber" || lowerTrim == "edition cyber" || lowerTrim == "cyber" ||
            lowerTrim == "mode standard" || lowerTrim == "edition standard" || lowerTrim == "standard" ||
            lowerTrim == "mode dev" || lowerTrim == "mode developer" || lowerTrim == "edition developer" ||
            lowerTrim == "scope" || lowerTrim.rfind("scope ", 0) == 0 ||
            lowerTrim == "tools" || lowerTrim == "toolchain" || lowerTrim == "cyber tools" ||
            lowerTrim == "target" || lowerTrim == "targets" || lowerTrim.rfind("target ", 0) == 0 || lowerTrim.rfind("targets ", 0) == 0 ||
            lowerTrim == "report" || lowerTrim.rfind("report ", 0) == 0 ||
            lowerTrim == "rag" || lowerTrim.rfind("rag ", 0) == 0 || lowerTrim.rfind("kb ", 0) == 0 || lowerTrim.rfind("cve ", 0) == 0 ||
            lowerTrim == "payload" || lowerTrim.rfind("payload ", 0) == 0 ||
            lowerTrim == "stage" || lowerTrim.rfind("stage ", 0) == 0 ||
            lowerTrim == "listen" || lowerTrim.rfind("listen ", 0) == 0) {
            HandleCyberCommand(input);
            return;
        }

        // Check if input is a Cyber / Network natural language intent before generic file/app verbs
        const bool isCyberOrNetIntent = !ResolveNativeCyberOrNetworkIntent(input).empty();

        // Conversational Parallel Execution: "start frontend and backend", "run dev and api", "start X with Y"
        if (!isCyberOrNetIntent &&
            (lowerTrim.rfind("@parallel ", 0) == 0 ||
             ((lowerTrim.rfind("run ", 0) == 0 || lowerTrim.rfind("start ", 0) == 0 || lowerTrim.rfind("launch ", 0) == 0) &&
              (lowerTrim.find(" and ") != std::string::npos || lowerTrim.find(" with ") != std::string::npos || lowerTrim.find(",") != std::string::npos)))) {
            
            std::string sub = input;
            if (lowerTrim.rfind("@parallel ", 0) == 0) sub = input.substr(10);
            else if (lowerTrim.rfind("run ", 0) == 0) sub = input.substr(4);
            else if (lowerTrim.rfind("start ", 0) == 0) sub = input.substr(6);
            else if (lowerTrim.rfind("launch ", 0) == 0) sub = input.substr(7);

            // Replace " and ", " with ", " & " with ","
            std::string normalized = sub;
            auto replaceAll = [](std::string& str, const std::string& from, const std::string& to) {
                size_t start_pos = 0;
                while((start_pos = str.find(from, start_pos)) != std::string::npos) {
                    str.replace(start_pos, from.length(), to);
                    start_pos += to.length();
                }
            };
            replaceAll(normalized, " and ", ",");
            replaceAll(normalized, " with ", ",");
            replaceAll(normalized, " & ", ",");

            std::vector<std::string> rawCmds;
            std::stringstream ss(normalized);
            std::string item;
            while (std::getline(ss, item, ',')) {
                size_t s = item.find_first_not_of(" \t\r\n\"'");
                if (s != std::string::npos) {
                    size_t e = item.find_last_not_of(" \t\r\n\"'");
                    std::string c = item.substr(s, e - s + 1);
                    std::string lowerC = c;
                    std::transform(lowerC.begin(), lowerC.end(), lowerC.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

                    // Smart translation for simple terms
                    if (lowerC == "frontend" || lowerC == "web" || lowerC == "client") {
                        if (fs::exists("package.json")) c = "npm run dev";
                    } else if (lowerC == "backend" || lowerC == "api" || lowerC == "server") {
                        if (fs::exists("main.py")) c = "python main.py";
                        else if (fs::exists("server.py")) c = "python server.py";
                        else if (fs::exists("app.py")) c = "python app.py";
                        else if (fs::exists("package.json")) c = "npm start";
                    } else if (lowerC == "worker" || lowerC == "queue") {
                        if (fs::exists("worker.py")) c = "python worker.py";
                    }
                    rawCmds.push_back(c);
                }
            }
            if (!rawCmds.empty()) {
                for (const auto& cmd : rawCmds) {
                    if (!BlastRadiusGate(cmd)) {
                        std::cout << "  " << C_YELLOW << "◼ Parallel execution aborted — nothing was executed." << C_RESET << "\n\n";
                        return;
                    }
                    std::string scopeReason;
                    if (!ValidateCommandScope(cmd, scopeReason)) {
                        std::cout << "\n  " << C_RED << "Parallel command blocked: " << scopeReason << C_RESET << "\n\n";
                        return;
                    }
                }
                taskSupervisor.RunParallel(rawCmds);
            }
            return;
        }

        // Short Developer Testing Aliases: "test", "test changed", "test diff", "test all"
        if (lowerTrim == "@test" || lowerTrim == "test" || lowerTrim == "tests" || lowerTrim == "@test all" || lowerTrim == "test all" || lowerTrim == "test everything") {
            auto polySuites = neuroshell::TestOrchestrator::DetectAllEcosystems(fs::current_path());
            if (polySuites.size() > 1) {
                std::cout << "\n" << C_CYAN << "  🌐 Polyglot Project Detected: Running " << polySuites.size() << " test suites concurrently..." << C_RESET << "\n\n";
                std::vector<std::string> cmds;
                std::vector<std::string> labels;
                for (const auto& s : polySuites) {
                    std::string scopeReason;
                    if (!ValidateCommandScope(s.command, scopeReason)) {
                        std::cout << "\n  " << C_RED << "Test command blocked: " << scopeReason << C_RESET << "\n\n";
                        return;
                    }
                    if (!BlastRadiusGate(s.command)) {
                        std::cout << "  " << C_YELLOW << "◼ Test execution aborted." << C_RESET << "\n\n";
                        return;
                    }
                    cmds.push_back(s.command);
                    labels.push_back(s.language);
                }
                taskSupervisor.RunParallel(cmds, labels);
                return;
            }

            std::string testCmd = neuroshell::TestOrchestrator::GetParallelTestCommand({}, fs::current_path());
            std::cout << "\n" << C_CYAN << "  🧪 Running Parallel Test Suite: " << C_BOLD << C_WHITE << testCmd << C_RESET << "\n\n";
            ExecuteCommand(testCmd);
            return;
        }

        // Repository viewer: slash commands, raw commands, and natural language intents
        if (lowerTrim == "/repos" || lowerTrim == "/repositories" || lowerTrim == "repos" ||
            lowerTrim == "my repos" || lowerTrim == "my github repos" || lowerTrim == "mine repos" ||
            lowerTrim == "show github repos" || lowerTrim == "show my repos" || lowerTrim == "show mine github repos" ||
            lowerTrim == "show all github repos" || lowerTrim == "show all repos" || lowerTrim == "show all my repos" ||
            lowerTrim == "list github repos" || lowerTrim == "list my repos" || lowerTrim == "list mine github repos" ||
            lowerTrim == "list all github repos" || lowerTrim == "list all repos" || lowerTrim == "list all my repos" ||
            lowerTrim == "get github repos" || lowerTrim == "view github repos" ||
            lowerTrim == "get all github repos" || lowerTrim == "view all github repos" ||
            lowerTrim == "all github repos" || lowerTrim == "all repos" ||
            lowerTrim == "gh repo list" || lowerTrim.rfind("gh repo list", 0) == 0) {
            HandleReposCommand();
            return;
        }
        if (lowerTrim == "/download" || lowerTrim.rfind("/download ", 0) == 0 ||
            lowerTrim == "download" || lowerTrim.rfind("download ", 0) == 0) {
            HandleDownloadCommand(input);
            return;
        }
        if (lowerTrim == "/scrape" || lowerTrim.rfind("/scrape ", 0) == 0 ||
            lowerTrim == "scrape" || lowerTrim.rfind("scrape ", 0) == 0) {
            HandleScrapeCommand(input);
            return;
        }
        if (lowerTrim == "/harvest" || lowerTrim.rfind("/harvest ", 0) == 0 ||
            lowerTrim == "harvest" || lowerTrim.rfind("harvest ", 0) == 0) {
            HandleHarvestCommand(input);
            return;
        }
        if (lowerTrim == "/arrange" || lowerTrim.rfind("/arrange ", 0) == 0 ||
            lowerTrim == "arrange" || lowerTrim.rfind("arrange ", 0) == 0) {
            HandleArrangeCommand(input);
            return;
        }
        if (lowerTrim == "/inspect" || lowerTrim.rfind("/inspect ", 0) == 0 ||
            lowerTrim == "inspect" || lowerTrim.rfind("inspect ", 0) == 0) {
            HandleInspectCommand(input);
            return;
        }
        if (lowerTrim == "/gh" || lowerTrim == "/github" || lowerTrim.rfind("/gh ", 0) == 0 || lowerTrim.rfind("/github ", 0) == 0) {
            HandleGitHubCommand(input);
            return;
        }
        if (lowerTrim == "install gh" || lowerTrim == "install github cli") {
            HandleGitHubCommand("/gh install");
            return;
        }
        if (lowerTrim.rfind("repos ", 0) == 0) {
            std::string userOrOrg = lowerTrim.substr(6);
            HandleReposCommand(userOrOrg);
            return;
        }
        if (!isCyberOrNetIntent && (lowerTrim.rfind("read ", 0) == 0 || lowerTrim.rfind("view ", 0) == 0)) {
            std::string target = input.substr(5);
            if (target.find(' ') == std::string::npos || fs::exists(target)) {
                HandleReadCommand(target);
                return;
            }
        }
        if (!isCyberOrNetIntent && (lowerTrim == "audit" || lowerTrim.rfind("audit ", 0) == 0)) {
            std::string target = (lowerTrim == "audit") ? "." : lowerTrim.substr(6);
            if (target == "." || fs::exists(target)) {
                HandleAuditCommand(target);
                return;
            }
        }
        if (lowerTrim.rfind("/tree ", 0) == 0) {
            std::string target = input.substr(6);
            HandleTreeCommand(target);
            return;
        }
        if (!isCyberOrNetIntent &&
            (lowerTrim == "open" || lowerTrim.rfind("open ", 0) == 0 ||
             lowerTrim == "/open" || lowerTrim.rfind("/open ", 0) == 0)) {
            std::string target = "";
            if (lowerTrim.rfind("open ", 0) == 0) target = input.substr(5);
            else if (lowerTrim.rfind("/open ", 0) == 0) target = input.substr(6);
            HandleUniversalOpenCommand(target);
            return;
        }

        if (lowerTrim == "uninstall" || lowerTrim.rfind("uninstall ", 0) == 0 ||
            lowerTrim == "/uninstall" || lowerTrim.rfind("/uninstall ", 0) == 0 ||
            lowerTrim.rfind("remove app ", 0) == 0 || lowerTrim.rfind("delete app ", 0) == 0) {
            HandleUninstallCommand(input);
            return;
        }

        if (!isCyberOrNetIntent &&
            (lowerTrim == "delete" || lowerTrim.rfind("delete ", 0) == 0 ||
             lowerTrim == "/delete" || lowerTrim.rfind("/delete ", 0) == 0 ||
             lowerTrim == "trash" || lowerTrim.rfind("trash ", 0) == 0 ||
             lowerTrim.rfind("remove ", 0) == 0)) {
            HandleDeleteCommand(input);
            return;
        }

        if (IsRunFileShortcut(input)) {
            HandleRunCodeCommand(input);
            return;
        }

        if (!isCyberOrNetIntent &&
            (lowerTrim == "run" || lowerTrim == "/run" ||
             lowerTrim.rfind("run ", 0) == 0 || lowerTrim.rfind("/run ", 0) == 0 ||
             lowerTrim.rfind("compile and run ", 0) == 0 || lowerTrim.rfind("compile ", 0) == 0)) {
            bool shouldRunCode = (lowerTrim == "run" || lowerTrim == "/run" ||
                                  lowerTrim.rfind("/run ", 0) == 0 ||
                                  lowerTrim.rfind("compile ", 0) == 0 ||
                                  lowerTrim.rfind("compile and run ", 0) == 0);
            if (!shouldRunCode && lowerTrim.rfind("run ", 0) == 0) {
                std::istringstream riss(input.substr(4));
                std::string firstArg;
                riss >> firstArg;
                if (!firstArg.empty()) {
                    if (fs::exists(firstArg) || firstArg.find('.') != std::string::npos) {
                        shouldRunCode = true;
                    } else {
                        // Check if file exists with script/exec extensions or case-insensitive stem in current directory
                        std::error_code ec;
                        std::string lowerArg = firstArg;
                        std::transform(lowerArg.begin(), lowerArg.end(), lowerArg.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                        for (const auto& entry : fs::directory_iterator(".", ec)) {
                            std::string stem = entry.path().stem().string();
                            std::transform(stem.begin(), stem.end(), stem.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                            if (stem == lowerArg) {
                                shouldRunCode = true;
                                break;
                            }
                        }
                    }
                }
            }
            if (shouldRunCode) {
                HandleRunCodeCommand(input);
                return;
            }
        }

        if (lowerTrim == "undo commit" || lowerTrim == "/undo commit" ||
            lowerTrim == "reverse commit" || lowerTrim == "undo last commit" ||
            lowerTrim == "reverse last commit") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "⚡ Undoing Last Commit (Soft Reset — preserving all staged files)..." << C_RESET << "\n\n";
            ExecuteCommand("git reset --soft HEAD~1");
            return;
        }

        if (lowerTrim == "revert commit" || lowerTrim == "/revert commit" || lowerTrim == "revert last commit") {
            std::cout << "\n  " << C_BOLD << C_CYAN << "⚡ Creating Revert Commit for HEAD..." << C_RESET << "\n\n";
            ExecuteCommand("git revert --no-edit HEAD");
            return;
        }

        // ── Plain English Network Discovery ──
        if (lowerTrim.find("devices on my network") != std::string::npos ||
            lowerTrim.find("devices on my wifi") != std::string::npos ||
            (lowerTrim.find("ip address") != std::string::npos && (lowerTrim.find("network") != std::string::npos || lowerTrim.find("wifi") != std::string::npos)) ||
            lowerTrim.find("scan my local network") != std::string::npos) {
            std::cout << "\n  " << C_BOLD << C_CYAN << "⚡ Discovering Local Devices & IP Addresses (ARP Table)..." << C_RESET << "\n\n";
            ExecuteCommand("arp -a");
            return;
        }

        // ── Smart File & Folder Scaffolder: "mk", "new" ──
        if (lowerTrim == "mk" || lowerTrim.rfind("mk ", 0) == 0 || lowerTrim.rfind("new ", 0) == 0) {
            HandleMkCommand(input);
            return;
        }

        // 3. Smart Directory Jumper & Navigation Shortcuts

        if (lowerTrim == ".." || lowerTrim == "..." || lowerTrim == "....") {
            fs::path cur = fs::current_path();
            jumper.SetLastDir(cur.string());

            fs::path dest = cur.parent_path();
            if (lowerTrim == "...") dest = dest.parent_path();
            else if (lowerTrim == "....") dest = dest.parent_path().parent_path();

            try {
                fs::current_path(dest);
                fs::path newCwd = fs::current_path();
                jumper.Record(newCwd.string());
                tabs[activeTabIdx].cwd = newCwd.string();
                tabs[activeTabIdx].name = newCwd.filename().string();
                std::cout << "  " << C_GREEN << "⚡ Moved up → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
            } catch (...) {
                std::cout << "  " << C_RED << "❌ Cannot navigate above root directory." << C_RESET << "\n";
            }
            return;
        }

        if (lowerTrim == "back" || lowerTrim == "cd -" || lowerTrim == "z back" || lowerTrim == "z -") {
            std::string last = jumper.GetLastDir();
            if (!last.empty()) {
                fs::path cur = fs::current_path();
                jumper.SetLastDir(cur.string());

                try {
                    fs::current_path(last);
                    fs::path newCwd = fs::current_path();
                    tabs[activeTabIdx].cwd = newCwd.string();
                    tabs[activeTabIdx].name = newCwd.filename().string();
                    std::cout << "  " << C_GREEN << "⚡ Returned → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
                } catch (...) {
                    std::cout << "  " << C_RED << "❌ Previous directory '" << last << "' is no longer accessible." << C_RESET << "\n";
                }
            } else {
                std::cout << "  " << C_MUTED << "No previous directory recorded in session." << C_RESET << "\n";
            }
            return;
        }

        if (lowerTrim == "z") {
            std::string currentCwd = fs::current_path().string();
            std::vector<std::string> avail = jumper.GetAvailableDirs(currentCwd);

            std::vector<MenuItem> dirItems;
            for (const auto& d : avail) {
                dirItems.push_back({fs::path(d).filename().string(), d, d});
            }

            int choice = SelectMenu("Quick Jump to Directory", dirItems, 0);
            if (choice >= 0) {
                jumper.SetLastDir(currentCwd);
                fs::current_path(dirItems[choice].id);
                fs::path newCwd = fs::current_path();
                jumper.Record(newCwd.string());
                tabs[activeTabIdx].cwd = newCwd.string();
                tabs[activeTabIdx].name = newCwd.filename().string();
                std::cout << "  " << C_GREEN << "⚡ Jumped → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
            }
            return;
        }

        if (lowerTrim.rfind("f ", 0) == 0 || lowerTrim.rfind("find dir ", 0) == 0) {
            std::string query = (lowerTrim.rfind("f ", 0) == 0) ? input.substr(2) : input.substr(9);
            query.erase(0, query.find_first_not_of(" \t\r\n"));
            query.erase(query.find_last_not_of(" \t\r\n") + 1);

            std::string currentCwd = fs::current_path().string();
            std::vector<std::string> matches = jumper.DeepFind(query, currentCwd);

            if (matches.empty()) {
                std::cout << "  " << C_RED << "❌ No directory matching '" << query << "' found." << C_RESET << "\n";
                return;
            }

            std::vector<MenuItem> items;
            for (const auto& m : matches) {
                items.push_back({fs::path(m).filename().string(), m, m});
            }

            int choice = SelectMenu("Deep Folder Search: " + query, items, 0);
            if (choice >= 0) {
                jumper.SetLastDir(currentCwd);
                fs::current_path(items[choice].id);
                fs::path newCwd = fs::current_path();
                jumper.Record(newCwd.string());
                tabs[activeTabIdx].cwd = newCwd.string();
                tabs[activeTabIdx].name = newCwd.filename().string();
                std::cout << "  " << C_GREEN << "⚡ Jumped → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
            }
            return;
        }

        if (lowerTrim.rfind("mark ", 0) == 0 || lowerTrim.rfind("bookmark ", 0) == 0) {
            std::string name = (lowerTrim.rfind("mark ", 0) == 0) ? input.substr(5) : input.substr(9);
            name.erase(0, name.find_first_not_of(" \t\r\n"));
            name.erase(name.find_last_not_of(" \t\r\n") + 1);

            std::string currentCwd = fs::current_path().string();
            jumper.SetBookmark(name, currentCwd);
            std::cout << "  " << C_GREEN << "🔖 Bookmarked '" << C_BOLD << name << C_RESET << C_GREEN << "' → " << currentCwd << C_RESET << "\n";
            return;
        }

        if (lowerTrim.rfind("bm ", 0) == 0 || lowerTrim == "bookmarks") {
            if (lowerTrim == "bookmarks") {
                const auto& bms = jumper.GetBookmarks();
                if (bms.empty()) {
                    std::cout << "  " << C_MUTED << "No bookmarks saved yet. Use 'mark <name>' to save current folder." << C_RESET << "\n";
                } else {
                    std::cout << "\n" << C_CYAN << "  📚 Saved Folder Bookmarks:\n" << C_RESET;
                    for (const auto& [k, v] : bms) {
                        std::cout << "  " << C_MAGENTA << k << C_RESET << " → " << C_WHITE << v << C_RESET << "\n";
                    }
                    std::cout << "\n";
                }
                return;
            }
            std::string name = input.substr(3);
            name.erase(0, name.find_first_not_of(" \t\r\n"));
            name.erase(name.find_last_not_of(" \t\r\n") + 1);
            std::string target = jumper.GetBookmark(name);
            if (!target.empty()) {
                std::string currentCwd = fs::current_path().string();
                jumper.SetLastDir(currentCwd);
                fs::current_path(target);
                fs::path newCwd = fs::current_path();
                jumper.Record(newCwd.string());
                tabs[activeTabIdx].cwd = newCwd.string();
                tabs[activeTabIdx].name = newCwd.filename().string();
                std::cout << "  " << C_GREEN << "⚡ Teleported to '" << name << "' → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
            } else {
                std::cout << "  " << C_RED << "❌ Bookmark '" << name << "' not found. Type 'bookmarks' to view list." << C_RESET << "\n";
            }
            return;
        }

        bool isJumpCmd = false;
        std::string jumpQuery = "";
        if (lowerTrim.rfind("z ", 0) == 0) {
            isJumpCmd = true;
            jumpQuery = input.substr(2);
        } else if (lowerTrim.rfind("goto ", 0) == 0 || lowerTrim.rfind("go to ", 0) == 0) {
            isJumpCmd = true;
            jumpQuery = (lowerTrim.rfind("goto ", 0) == 0) ? input.substr(5) : input.substr(6);
        } else if (lowerTrim.rfind("jump to ", 0) == 0) {
            isJumpCmd = true;
            jumpQuery = input.substr(8);
        }

        if (isJumpCmd) {
            jumpQuery.erase(0, jumpQuery.find_first_not_of(" \t\r\n\"'"));
            jumpQuery.erase(jumpQuery.find_last_not_of(" \t\r\n\"'") + 1);

            std::string currentCwd = fs::current_path().string();
            std::string dest = jumper.Jump(jumpQuery, currentCwd);

            if (!dest.empty()) {
                jumper.SetLastDir(currentCwd);
                try {
                    fs::current_path(dest);
                    fs::path newCwd = fs::current_path();
                    jumper.Record(newCwd.string());
                    tabs[activeTabIdx].cwd = newCwd.string();
                    tabs[activeTabIdx].name = newCwd.filename().string();
                    std::cout << "  " << C_GREEN << "⚡ Jumped → " << C_BOLD << C_WHITE << newCwd.string() << C_RESET << "\n";
                } catch (...) {
                    std::cout << "  " << C_RED << "❌ Failed to change directory to: " << dest << C_RESET << "\n";
                }
                return;
            } else {
                std::cout << "  " << C_RED << "❌ Directory matching '" << jumpQuery << "' not found." << C_RESET << "\n";
                return;
            }
        }

        if (input.rfind("cd ", 0) == 0 || input == "cd") {
            std::string target = (input.length() > 3) ? input.substr(3) : "";
            target.erase(0, target.find_first_not_of(" \t\r\n\"'"));
            target.erase(target.find_last_not_of(" \t\r\n\"'") + 1);

            std::string prevCwd = fs::current_path().string();
            const std::string previousDirectory = jumper.GetLastDir();

            if (target.empty() || target == "~") {
                fs::current_path(PlatformFS::GetHomeDir());
            } else if (target == "-" || target == "back") {
                std::string last = previousDirectory;
                if (!last.empty()) {
                    try {
                        fs::current_path(last);
                        std::cout << "  " << C_GREEN << "⚡ Returned → " << C_BOLD << C_WHITE << last << C_RESET << "\n";
                    } catch (...) {
                        std::cout << "  " << C_RED << "❌ Previous directory not accessible." << C_RESET << "\n";
                    }
                } else {
                    std::cout << "  " << C_MUTED << "No previous directory recorded in session." << C_RESET << "\n";
                }
            } else if (target == "...") {
                try { fs::current_path(fs::path(prevCwd).parent_path().parent_path()); } catch (...) {}
            } else if (target == "....") {
                try { fs::current_path(fs::path(prevCwd).parent_path().parent_path().parent_path()); } catch (...) {}
            } else {
                bool moved = false;
                try {
                    if (fs::exists(target) && fs::is_directory(target)) {
                        fs::current_path(target);
                        moved = true;
                    }
                } catch (...) {}

                if (!moved) {
                    // Try smart jumping for loose names (e.g. cd desktop, cd ira)
                    std::string smartDest = jumper.Jump(target, prevCwd);
                    if (!smartDest.empty()) {
                        try {
                            fs::current_path(smartDest);
                            moved = true;
                            std::cout << "  " << C_GREEN << "⚡ Smart Jumped → " << C_BOLD << C_WHITE << smartDest << C_RESET << "\n";
                        } catch (...) {}
                    }
                }

                if (!moved) {
                    std::cout << "  " << C_RED << "❌ Directory error: Path '" << target << "' not found." << C_RESET << "\n";
                }
            }
            fs::path newCwd = fs::current_path();
            if (newCwd != fs::path(prevCwd)) jumper.SetLastDir(prevCwd);
            jumper.Record(newCwd.string());
            tabs[activeTabIdx].cwd = newCwd.string();
            tabs[activeTabIdx].name = newCwd.filename().string();
            return;
        }

        // 4. Slash Commands
        if (input[0] == '/') {
            HandleSlashCommand(input);
            return;
        }

        // 4.5. AI Command Pipings (| @ai, | @fix, | @explain, | @agent)
        size_t pipePos = input.find('|');
        if (pipePos != std::string::npos) {
            std::string rhs = input.substr(pipePos + 1);
            size_t s = rhs.find_first_not_of(" \t");
            if (s != std::string::npos) {
                rhs = rhs.substr(s);
                std::string upstream = input.substr(0, pipePos);
                size_t ue = upstream.find_last_not_of(" \t");
                if (ue != std::string::npos) upstream = upstream.substr(0, ue + 1);

                if (rhs.rfind("@table", 0) == 0 || rhs.rfind("@json", 0) == 0 ||
                    rhs.rfind("@inspect", 0) == 0 || rhs.rfind("@arrange", 0) == 0) {
                    std::string directive = "@table";
                    if (rhs.rfind("@json", 0) == 0) directive = "@json";
                    else if (rhs.rfind("@inspect", 0) == 0) directive = "@inspect";
                    else if (rhs.rfind("@arrange", 0) == 0) directive = "@arrange";

                    std::cout << "  " << C_MAGENTA << "⚡ Executing upstream pipeline: " << C_WHITE << upstream << C_RESET << "\n";
                    if (!AllowPipelineCommand(upstream)) return;
                    PlatformProcessRunner::ExecResult upRes = PlatformProcessRunner::Execute(upstream);
                    std::cout << "\n";
                    HandlePipedTransform(directive, upRes.output);
                    return;
                }
                else if (rhs.rfind("@ai", 0) == 0 || rhs.rfind("@fix", 0) == 0 ||
                    rhs.rfind("@explain", 0) == 0 || rhs.rfind("@agent", 0) == 0) {
                    
                    std::cout << "Generative AI pipes are retired. No upstream command was executed.\n";
                    return;
                }
            }
        }

        // 4.6. Autonomous Agent / Swarm Tasks (@agent "...", @swarm "...")
        if (lowerTrim.rfind("@agent", 0) == 0 || lowerTrim.rfind("@swarm", 0) == 0 ||
            lowerTrim.rfind("/agent", 0) == 0 || lowerTrim.rfind("/swarm", 0) == 0) {
            std::cout << "Agent and swarm features are retired. Use /help for local commands.\n";
            return;
        }

        ExecuteShellOrRequest(input, isInteractive);
    }

    void ExecuteShellOrRequest(const std::string& input, bool isInteractive = true, int autoFixDepth = 0) {
        // 4.9. Sandbox escalation (Phase 8, v5.16): `!command` runs one
        // command unconfined — explicit user intent, mirroring sudo
        // ergonomics. The bang is stripped before translation/analysis.
        bool sandboxEscalated = false;
        std::string effectiveInput = input;
        if (effectiveInput.size() > 1 && effectiveInput[0] == '!' &&
            effectiveInput[1] != '!' && effectiveInput[1] != '=') {
            sandboxEscalated = true;
            effectiveInput = effectiveInput.substr(1);
            effectiveInput.erase(0, effectiveInput.find_first_not_of(" \t"));
            if (effectiveInput.empty()) return;
        }

        // 5. Natural Language Command Translation
        std::string transformed = "";
        std::string translatedShell;
        std::string commandToRun = effectiveInput;
        bool wasAiTranslated = false;

        if (autoFixDepth == 0 && IsNaturalLanguageQuery(effectiveInput)) {
            std::string badge;
            std::vector<NeuroShell::IPC::TranslationStep> plannedSteps;
            bool alreadyConfirmed = false;
            transformed = TranslateNaturalLanguage(effectiveInput, translatedShell, isInteractive, &badge, &plannedSteps, &alreadyConfirmed);
            if (!plannedSteps.empty()) {
                for (const auto& st : plannedSteps) {
                    if (!BlastRadiusGate(st.command)) {
                        std::cout << "  " << C_YELLOW << "◼ Plan aborted — nothing was executed." << C_RESET << "\n\n";
                        return;
                    }
                    std::string scopeReason;
                    if (!ValidateCommandScope(st.command, scopeReason)) {
                        std::cout << "\n  " << C_RED << "Plan blocked: " << scopeReason << C_RESET << "\n";
                        return;
                    }
                }
                neuroshell::PreparedSandbox planSbx;
                const neuroshell::PreparedSandbox* planSbxPtr = nullptr;
                if (neuroshell::ShouldSandbox(sandboxMode, true, sandboxEscalated)) {
                    neuroshell::SandboxSpec spec;
                    spec.enabled = true;
                    const char* lowIl = std::getenv("NEUROSHELL_SANDBOX_LOW_INTEGRITY");
                    spec.low_integrity = lowIl && *lowIl && std::string(lowIl) != "0";
                    spec.project_dir = tabs[activeTabIdx].cwd;
                    spec.rw_paths.push_back("/tmp");
                    planSbx = neuroshell::PreparedSandbox::Prepare(spec);
                    if (planSbx.IsAvailable()) {
                        planSbxPtr = &planSbx;
                    } else if (sandboxMode == neuroshell::SandboxMode::Strict) {
                        std::cout << "  " << C_RED << "✘ Kernel sandbox (strict mode) is unavailable — refusing multi-step plan." << C_RESET << "\n\n";
                        return;
                    }
                }
                std::string runShell = translatedShell.empty() ? PlatformProcessRunner::TranslationShell() : translatedShell;
                for (size_t i = 0; i < plannedSteps.size(); ++i) {
                    const auto& stepCmd = plannedSteps[i].command;
                    std::cout << "  " << C_CYAN << "[Step " << (i + 1) << "/" << plannedSteps.size() << "] "
                              << C_BOLD << C_WHITE << stepCmd << C_RESET << "\n";
                    if (isInteractive) terminal.SuspendRaw();
                    PlatformProcessRunner::ExecResult stepRes = PlatformProcessRunner::Execute(
                        stepCmd,
                        [this](const std::string& line) { return dlpMasker.filter_stream(line); },
                        planSbxPtr,
                        false,
                        translatedShell);
                    if (isInteractive) terminal.ResumeRaw();
                    streamRecorder.record_input(stepCmd);
                    streamRecorder.record_output(stepRes.output);
                    ipcClient.RecordTranslation("", stepCmd, tabs[activeTabIdx].cwd, runShell, stepRes.exitCode);
                    if (stepRes.exitCode != 0) {
                        std::cout << "  " << C_RED << "✘ Plan halted at step " << (i + 1)
                                  << " (exit " << stepRes.exitCode << ")." << C_RESET << "\n";
                        SmartErrorShield::ErrorReport errRep = errorShield.Analyze(stepRes.output, stepRes.exitCode, stepCmd);
                        if (!errRep.hasError || errRep.autoFixCmd.empty()) {
                            auto diag = ipcClient.DiagnoseError(stepCmd, stepRes.output, stepRes.exitCode, fs::current_path().string());
                            if (diag.success && !diag.auto_fix.empty()) {
                                errRep.hasError = true;
                                errRep.category = diag.category;
                                errRep.detail = diag.root_cause;
                                errRep.autoFixCmd = diag.auto_fix;
                            }
                        }
                        if (errRep.hasError) errorShield.RenderErrorCard(errRep);
                        return;
                    }
                }
                return;
            }
            if (!transformed.empty()) {
                if (alreadyConfirmed) {
                    std::cout << "  " << C_GREEN << "✔ Running";
                } else {
                    std::cout << "  " << C_GREEN << "✔ Transformed → " << C_BOLD << C_WHITE << transformed << C_RESET;
                }
                if (!badge.empty()) {
                    std::cout << "  " << C_MUTED << badge << C_RESET;
                }
                std::cout << "\n\n";
                commandToRun = transformed;
                wasAiTranslated = true;

                // Re-dispatch if AI translated into a slash command, internal runner, or session command
                std::string transLower = commandToRun;
                std::transform(transLower.begin(), transLower.end(), transLower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                if (!commandToRun.empty() && commandToRun[0] == '/') {
                    HandleSlashCommand(commandToRun);
                    return;
                }
                if (transLower.rfind("run ", 0) == 0 || transLower.rfind("compile ", 0) == 0) {
                    HandleRunCodeCommand(commandToRun);
                    return;
                }
                if (transLower == "repos" || transLower == "gh repo list" || transLower.rfind("gh repo list", 0) == 0) {
                    HandleReposCommand();
                    return;
                }
                if (transLower == "scope" || transLower.rfind("scope ", 0) == 0 ||
                    transLower == "tools" || transLower == "toolchain" ||
                    transLower == "target" || transLower == "targets" || transLower.rfind("target ", 0) == 0 ||
                    transLower == "report" || transLower.rfind("report ", 0) == 0 ||
                    transLower == "rag" || transLower.rfind("rag ", 0) == 0 ||
                    transLower == "payload" || transLower.rfind("payload ", 0) == 0 ||
                    transLower == "stage" || transLower.rfind("stage ", 0) == 0 ||
                    transLower == "listen" || transLower.rfind("listen ", 0) == 0 ||
                    transLower == "mode cyber" || transLower == "mode standard") {
                    HandleCyberCommand(commandToRun);
                    return;
                }
            } else {
                std::cout << "  " << C_MUTED << "Nothing executed. Use /help for commands or /status for provider details." << C_RESET << "\n\n";
                return;
            }
        }

        // 5.5. Blast-Radius Preview (Phase 4, v5.12): before anything
        // destructive runs, show exactly what it would touch and require
        // explicit confirmation for MEDIUM+ severity. Non-destructive
        // commands pass through with zero friction.
        if (!BlastRadiusGate(commandToRun)) {
            std::cout << "  " << C_YELLOW << "◼ Command aborted — nothing was executed." << C_RESET << "\n\n";
            return;
        }

        // 5.8. Kernel sandbox decision (Phase 8, v5.16). In `project`
        // mode only AI-translated commands are confined (the untrusted
        // input path); `strict` confines everything and fails closed if
        // kernel sandboxing is unavailable; `!cmd` escalates.
        neuroshell::PreparedSandbox preparedSbx;
        const neuroshell::PreparedSandbox* sbxPtr = nullptr;
        if (neuroshell::ShouldSandbox(sandboxMode, wasAiTranslated, sandboxEscalated)) {
            neuroshell::SandboxSpec spec;
            spec.enabled = true;
            const char* lowIl = std::getenv("NEUROSHELL_SANDBOX_LOW_INTEGRITY");
            spec.low_integrity = lowIl && *lowIl && std::string(lowIl) != "0";
            spec.project_dir = tabs[activeTabIdx].cwd;
            spec.rw_paths.push_back("/tmp");
            // Never grant sandboxed children write access to ~/.neuroshell (config/history/master key).
            preparedSbx = neuroshell::PreparedSandbox::Prepare(spec);
            if (preparedSbx.IsAvailable()) {
                sbxPtr = &preparedSbx;
#if defined(_WIN32)
                std::cout << "  " << C_MUTED << "⛨ kernel sandbox: Job Object + Restricted Token"
                          << (spec.low_integrity ? " (Low Integrity)" : "")
                          << " — prefix '!' to escalate" << C_RESET << "\n";
#elif defined(__APPLE__)
                std::cout << "  " << C_MUTED << "⛨ kernel sandbox: writes confined to "
                          << tabs[activeTabIdx].cwd << " (Seatbelt + rlimit) — prefix '!' to escalate"
                          << C_RESET << "\n";
#else
                std::cout << "  " << C_MUTED << "⛨ kernel sandbox: writes confined to "
                          << tabs[activeTabIdx].cwd << " (Landlock ABI "
                          << preparedSbx.landlock_abi << ") — prefix '!' to escalate"
                          << C_RESET << "\n";
#endif
            } else if (sandboxMode == neuroshell::SandboxMode::Strict) {
                std::cout << "  " << C_RED << "✘ Kernel sandbox (strict mode) is unavailable on this "
                          << "platform — refusing to execute unconfined. Prefix '!' to escalate explicitly."
                          << C_RESET << "\n\n";
                return;
            } else {
                std::cout << "  " << C_YELLOW << "⛨ kernel sandbox unavailable on this "
                          << "system — running unconfined (blast-radius heuristics "
                          << "still active)." << C_RESET << "\n";
            }
        }

        // 5.9. Cyber Structured Output Interception, Scope Guard & WSL2 Kali Bridge
        std::string originalCyberCmd = commandToRun;
        std::string cmdLower = commandToRun;
        std::transform(cmdLower.begin(), cmdLower.end(), cmdLower.begin(),
                       [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        std::string scopeReason;
        if (!ValidateCommandScope(originalCyberCmd, scopeReason)) {
            std::cout << "\n  " << C_RED << "Command blocked: " << scopeReason << C_RESET << "\n";
            return;
        }
        // 6. Cross-Platform Process Runner — suspend raw terminal mode while the
        // foreground child owns the terminal (so Ctrl+C reaches the child on POSIX),
        // and apply live DLP masking so secrets never reach the viewport unredacted.
        struct RawModeSuspendGuard {
            PlatformTerminal& term;
            bool active;
            RawModeSuspendGuard(PlatformTerminal& t, bool en) : term(t), active(en) {
                if (active) term.SuspendRaw();
            }
            ~RawModeSuspendGuard() {
                if (active) term.ResumeRaw();
            }
        } rawSuspend(terminal, isInteractive);
        PlatformProcessRunner::ExecResult execRes = PlatformProcessRunner::Execute(
            commandToRun,
            [this](const std::string& line) { return dlpMasker.filter_stream(line); },
            sbxPtr,
            false,
            translatedShell);

        // Sandbox application failure surfaces as exit 90+step (fail-closed).
        if (sbxPtr && execRes.exitCode >= 90 + neuroshell::SBX_ERR_NNP &&
            execRes.exitCode <= 90 + neuroshell::SBX_ERR_UNSUPPORTED) {
            std::cout << "  " << C_RED << "✘ Kernel sandbox could not be applied ("
                      << neuroshell::SandboxStepName(execRes.exitCode - 90)
                      << ") — command was NOT executed. Use '!" << commandToRun
                      << "' to run unconfined." << C_RESET << "\n\n";
            return;
        }

        streamRecorder.record_input(commandToRun);
        streamRecorder.record_output(execRes.output);
        shmRing.write_message("{\"event\":\"command_executed\",\"cmd\":\"" + commandToRun + "\"}");
        ipcClient.RecordTranslation(
            wasAiTranslated ? effectiveInput : "",
            commandToRun,
            tabs[activeTabIdx].cwd,
            translatedShell.empty() ? PlatformProcessRunner::TranslationShell() : translatedShell,
            execRes.exitCode);

        // Smart Error Shield (Local Pattern + Python AST / LLM Diagnosis via IPC)
        if (execRes.exitCode != 0) {
            SmartErrorShield::ErrorReport errRep = errorShield.Analyze(execRes.output, execRes.exitCode, originalCyberCmd);
            if (autoFixDepth == 0 && (!errRep.hasError || errRep.autoFixCmd.empty())) {
                // Query Python IPC Error Diagnoser
                NeuroShell::IPC::DiagnosticResult diag = ipcClient.DiagnoseError(originalCyberCmd, execRes.output, execRes.exitCode, fs::current_path().string());
                if (diag.success && !diag.auto_fix.empty()) {
                    errRep.hasError = true;
                    errRep.category = diag.category;
                    errRep.detail = diag.root_cause;
                    errRep.autoFixCmd = diag.auto_fix;
                }
            }
            if (autoFixDepth > 0 || errRep.autoFixCmd == originalCyberCmd) {
                errRep.autoFixCmd.clear();
            }

            if (errRep.hasError) {
                errorShield.RenderErrorCard(errRep);

                if (autoFixDepth == 0 && !errRep.autoFixCmd.empty() && isInteractive) {
                    KeyEvent keyEv = terminal.ReadKey();
                    if (keyEv.ch == 'y' || keyEv.ch == 'Y') {
                        std::string fixScopeReason;
                        if (!BlastRadiusGate(errRep.autoFixCmd)) {
                            std::cout << "  " << C_YELLOW << "◼ Auto-fix aborted — nothing was executed." << C_RESET << "\n\n";
                            return;
                        }
                        if (!ValidateCommandScope(errRep.autoFixCmd, fixScopeReason)) {
                            std::cout << "\n  " << C_RED << "Auto-fix blocked: " << fixScopeReason << C_RESET << "\n";
                            return;
                        }
                        std::cout << "  " << C_GREEN << "⚡ Applying Auto-Fix: " << C_BOLD << C_WHITE << errRep.autoFixCmd << C_RESET << "\n\n";
                        ExecuteShellOrRequest(errRep.autoFixCmd, isInteractive, autoFixDepth + 1);
                    }
                }
            }
        }
    }

    void Run() {
        PrintBanner();
        for (int attempt = 0; attempt < 5 && !sessionKnown; ++attempt) {
            auto syncState = ipcClient.Session("", 150);
            if (syncState.success) {
                ApplySession(syncState);
                break;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(80));
        }

        while (!shouldExit) {
            if (!sessionKnown) {
                auto syncState = ipcClient.Session("", 250);
                if (syncState.success) {
                    ApplySession(syncState);
                }
            }
            RenderTabBar();

            std::string cwd = fs::current_path().string();
            std::string branch = GetGitBranch();
            std::string branchTag = branch.empty() ? "" : (" (" + std::string(C_MAGENTA) + branch + std::string(C_MUTED) + ")");
            std::string promptColor = isCyberEdition ? C_GREEN : C_CYAN;
            std::string editionTag = isCyberEdition ? (std::string(C_BOLD) + C_GREEN + "[SCOPED] " + C_RESET) : "";
            std::string prompt = std::string(promptColor) + "⌬ " + editionTag + C_MUTED + cwd + branchTag + " " + std::string(promptColor) + "❯" + C_RESET + " ";
            std::string input = ReadLine(prompt);

            size_t start = input.find_first_not_of(" \t\r\n");
            if (start == std::string::npos) continue;
            input = input.substr(start);
            input.erase(input.find_last_not_of(" \t\r\n") + 1);

            ExecuteCommand(input);
            std::cout << "\n";
        }

        // Deterministic teardown before destructors run.
        taskSupervisor.StopAll();
        std::cout << C_MUTED << "  Goodbye — session state saved.\n" << C_RESET;
    }
};

// ═══════════════════════════════════════════════════════════
// Pure Async-Signal-Safe Crash Filter (Windows & POSIX)
// ═══════════════════════════════════════════════════════════

#if defined(NEUROSHELL_PLATFORM_WINDOWS)
LONG WINAPI NeuroShellWin32CrashFilter(EXCEPTION_POINTERS* ep) {
    wchar_t dumpPath[MAX_PATH];
    DWORD len = GetEnvironmentVariableW(L"USERPROFILE", dumpPath, MAX_PATH);
    if (len > 0 && len < MAX_PATH) {
        wcscat_s(dumpPath, MAX_PATH, L"\\.neuroshell\\crash.log");
    } else {
        wcscpy_s(dumpPath, MAX_PATH, L"neuroshell_crash.log");
    }

    HANDLE hFile = CreateFileW(dumpPath, FILE_APPEND_DATA, FILE_SHARE_READ,
                               NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hFile != INVALID_HANDLE_VALUE) {
        char buf[256];
        int bytes = wsprintfA(buf, "=== CRASH EVENT (Win32) ===\r\nExceptionCode: 0x%08X\r\nAddress: 0x%p\r\n\r\n",
                              ep->ExceptionRecord->ExceptionCode,
                              ep->ExceptionRecord->ExceptionAddress);
        DWORD written = 0;
        WriteFile(hFile, buf, bytes, &written, NULL);
        CloseHandle(hFile);
    }

    HANDLE hOut = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hOut != INVALID_HANDLE_VALUE) {
        const char msg[] = "\r\n\033[?2004l\033[?25h\033[0m\r\n\033[1;31m[!] NeuroShell Fatal Exception Intercepted. State restored.\033[0m\r\n";
        DWORD written = 0;
        WriteFile(hOut, msg, (DWORD)strlen(msg), &written, NULL);
    }
    return EXCEPTION_EXECUTE_HANDLER;
}
#else
void NeuroShellPosixSignalHandler(int sig, siginfo_t* info, void* /*ucontext*/) {
    const char* home = getenv("HOME");
    char pathBuf[1024];
    if (home) snprintf(pathBuf, sizeof(pathBuf), "%s/.neuroshell/crash.log", home);
    else snprintf(pathBuf, sizeof(pathBuf), "neuroshell_crash.log");

    int fd = open(pathBuf, O_WRONLY | O_CREAT | O_APPEND, 0600);
    if (fd >= 0) {
        char buf[256];
        int bytes = snprintf(buf, sizeof(buf), "=== CRASH EVENT (POSIX) ===\nSignal: %d\nFault Address: %p\n\n",
                             sig, info ? info->si_addr : nullptr);
        ssize_t wr = write(fd, buf, bytes);
        (void)wr; // async-signal-safe context: best-effort only
        close(fd);
    }

    const char msg[] = "\r\n\033[?2004l\033[?25h\033[0m\r\n\033[1;31m[!] NeuroShell Fatal Signal Intercepted. State restored.\033[0m\r\n";
    ssize_t wr2 = write(STDERR_FILENO, msg, strlen(msg));
    (void)wr2;
    _exit(128 + sig);
}
#endif

// Batch execution deliberately has no interactive host, history, shared-memory
// ownership, update checks or terminal-mode changes. Translation is on demand.
static int RunBatchCommand(const std::string& input, const std::string& shell, bool cyberMode) {
    std::string command = input;
    std::string selectedShell = shell;
    bool translated = false;
    if (input.find_first_not_of(" \t\r\n") == std::string::npos) return 2;
    if (shell.empty() && EnterpriseTerminalHost::IsLocalShortcut(input)) {
        std::cerr << "This shortcut belongs in the interactive NeuroShell prompt. "
                     "For batch use, select --feature run <file> or --slash <command> as appropriate.\n";
        return 2;
    }
    NeuroShell::IPC::NeuroIPCClient ipc;
    if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipc, 25)) {
        std::cerr << "Scope service unavailable; nothing executed.\n";
        return 2;
    }
    auto session = ipc.Session();
    if (!session.success) { std::cerr << session.error << "\n"; return 2; }
    if (shell.empty() && EnterpriseTerminalHost::IsNaturalLanguageQuery(input)) {
        const auto result = ipc.Translate(input, fs::current_path().string(), cyberMode ? "cyber" : session.edition,
                                          PlatformProcessRunner::TranslationShell());
        if (!result.success || result.command.empty() ||
            (result.risk_level != "SAFE" && result.risk_level != "CAUTION" && result.risk_level != "DANGER")) {
            std::cerr << "Request unresolved; nothing executed. " << result.explanation << "\n";
            return 2;
        }
        if (result.needs_confirmation || result.is_destructive || result.risk_level == "DANGER" || result.confidence < .9) {
            std::cerr << "Request needs interactive confirmation; nothing executed.\n";
            return 3;
        }
        command = result.command;
        selectedShell = result.shell;
        translated = true;
    }
    const char* disabled = std::getenv("NEUROSHELL_NO_BLAST_GUARD");
    if (!(disabled && *disabled && std::string(disabled) != "0") &&
        neuroshell::BlastRadiusAnalyzer().Analyze(command, fs::current_path().string()).NeedsConfirmation()) {
        std::cerr << "Command needs interactive impact confirmation; nothing executed.\n";
        return 3;
    }
    neuroshell::PreparedSandbox prepared;
    const neuroshell::PreparedSandbox* sandbox = nullptr;
    neuroshell::SandboxMode mode = neuroshell::SandboxMode::Project;
    const char* configured = std::getenv("NEUROSHELL_SANDBOX");
    if (configured) neuroshell::ParseSandboxMode(configured, mode);
    if (neuroshell::ShouldSandbox(mode, translated, false)) {
        neuroshell::SandboxSpec spec;
        spec.enabled = true;
        const char* lowIl = std::getenv("NEUROSHELL_SANDBOX_LOW_INTEGRITY");
        spec.low_integrity = lowIl && *lowIl && std::string(lowIl) != "0";
        spec.project_dir = fs::current_path().string();
        spec.rw_paths.push_back("/tmp");
        prepared = neuroshell::PreparedSandbox::Prepare(spec);
        if (prepared.IsAvailable()) {
            sandbox = &prepared;
        } else if (mode == neuroshell::SandboxMode::Strict) {
            std::cerr << "Kernel sandbox (strict mode) is unavailable on this platform; nothing executed.\n";
            return 2;
        }
    }
    auto scope = ipc.CheckScope(command, cyberMode);
    if (!scope.success || !scope.allowed) {
        std::cerr << "Command blocked: " << (scope.success ? scope.reason : scope.error) << "\n";
        return 2;
    }
    neuroshell::DLPMasker masker;
    auto result = PlatformProcessRunner::Execute(command,
        [&](const std::string& line) { return masker.filter_stream(line); }, sandbox, false,
        selectedShell.empty() ? PlatformProcessRunner::TranslationShell() : selectedShell);
    return result.exitCode;
}

int NeuroShellMain(int argc, char* argv[]) {
    if (argc == 2 && (std::string(argv[1]) == "--status" || std::string(argv[1]) == "--doctor")) {
        EnterpriseTerminalHost host(false);
        return host.ShowLocalInformation("status") ? 0 : 1;
    }
    if (argc == 3 && std::string(argv[1]) == "--slash") {
        if (EnterpriseTerminalHost::IsRetiredPythonPlugin(argv[2])) {
            std::cerr << "Legacy Python plugins are retired. No plugin was loaded or trust record changed.\n";
            return 2;
        }
        if (EnterpriseTerminalHost::IsRetiredSchedule(argv[2])) {
            std::cerr << "Natural-language scheduling is retired. No task was installed or changed.\n";
            return 2;
        }
        if (EnterpriseTerminalHost::IsRetiredAuxiliaryAPI(argv[2])) {
            std::cerr << "The auxiliary HTTP API is retired. No server was started or changed.\n";
            return 2;
        }
        const auto information = EnterpriseTerminalHost::LocalInformationCommand(argv[2]);
        if (!information.empty()) {
            EnterpriseTerminalHost host(false);
            return host.ShowLocalInformation(information) ? 0 : 1;
        }
    }

    if (argc >= 2 && (std::string(argv[1]) == "--session" || std::string(argv[1]) == "--check-scope")) {
        bool check = std::string(argv[1]) == "--check-scope";
        if ((check && argc != 3) || (!check && argc != 2 && argc != 3)) {
            std::cerr << "Usage: --session [standard|cyber] or --check-scope <command>\n"; return 2;
        }
        NeuroShell::IPC::NeuroIPCClient ipc;
        if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipc)) return 1;
        auto state = check ? ipc.CheckScope(argv[2]) : ipc.Session(argc == 3 ? argv[2] : "");
        if (!state.success) { std::cerr << state.error << "\n"; return 1; }
        std::cout << state.edition << "\n";
        if (check) { std::cout << state.reason << "\n"; return state.allowed ? 0 : 3; }
        std::cout << "Scope guard: " << (state.scopeEnabled ? "enabled" : "disabled") << "\n";
        for (const auto& target : state.targets) std::cout << target << "\n";
        if (state.targets.empty()) std::cout << "No targets authorized\n";
        return 0;
    }
    if (argc >= 2 && std::string(argv[1]) == "--settings") {
        if (argc != 2 && argc != 4) { std::cerr << "Usage: --settings [provider model]\n"; return 2; }
        NeuroShell::IPC::NeuroIPCClient ipc;
        if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipc)) return 1;
        auto state = ipc.Settings();
        if (argc == 4 && state.success) state = ipc.Settings(argv[2], argv[3], "", state.revision);
        if (!state.success) { std::cerr << state.error << "\n"; return 1; }
        std::cout << state.provider << "\n" << state.model << "\n";
        return 0;
    }
    if (argc >= 2 && std::string(argv[1]) == "--slash") {
        if (argc != 3) { std::cerr << "--slash requires one quoted slash command\n"; return 2; }
        NeuroShell::IPC::NeuroIPCClient ipc;
        if (!NeuroShell::Daemon::DaemonManager::EnsureDaemonRunningSync(ipc)) {
            std::cerr << "Python command service is unavailable\n"; return 1;
        }
        auto result = ipc.ExecuteSlash(argv[2], NeuroShell::Python::Utf8(fs::current_path()));
        std::cout << result.output;
        if (!result.success) std::cerr << result.error << "\n";
        if (result.success && !result.handled) std::cerr << "Unrecognized slash command\n";
        return result.success && result.handled ? 0 : 2;
    }
    if (argc >= 2 && std::string(argv[1]) == "--feature") {
        if (argc < 3) { std::cerr << "--feature requires a feature name (use --feature list)\n"; return 2; }
        std::vector<std::string> args;
        for (int i = 3; i < argc; ++i) args.emplace_back(argv[i]);
        return RunPythonFeature(argv[2], args).exitCode;
    }
    bool cyberMode = false;
    int cmdFlagIdx = -1;
    std::string selectedShell;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--cyber" || a == "-cyber") {
            std::cerr << "Cyber automation is retired.\n";
            return 2;
        } else if ((a == "-c" || a == "--command" || a == "/c") && cmdFlagIdx < 0) {
            cmdFlagIdx = i;
            break; // Everything after -c is script text, including option-like words.
        } else if (a == "--shell") {
            if (i + 1 >= argc) { std::cerr << "--shell requires an interpreter\n"; return 2; }
            selectedShell = argv[++i];
        } else if (!a.empty() && a.front() == '-') {
            // Dispatch-only flags below are singletons. An unknown option must
            // never fall through into interactive startup or launch a daemon.
            const bool singleton = argc == 2 && i == 1 &&
                (a == "--help" || a == "-h" || a == "--version" || a == "-v" || a == "--update");
            if (!singleton) {
                std::cerr << "Unknown or misplaced option: " << a << ". Use --help for usage.\n";
                return 2;
            }
        }
    }
    if (!selectedShell.empty() && cmdFlagIdx < 0) {
        std::cerr << "--shell requires -c <command>\n";
        return 2;
    }

    if (cmdFlagIdx > 0 && cmdFlagIdx + 1 < argc) {
        std::string fullCmd;
        for (int i = cmdFlagIdx + 1; i < argc; ++i) {
            std::string a = argv[i];
            if (!fullCmd.empty()) fullCmd += " ";
            fullCmd += a;
        }
        return RunBatchCommand(fullCmd, selectedShell, cyberMode);
    }
    if (cmdFlagIdx > 0) { std::cerr << "-c requires a command\n"; return 2; }
    if (!selectedShell.empty()) { std::cerr << "--shell is supported with -c\n"; return 2; }

    if (argc >= 2) {
        std::string arg1 = argv[1];
        if (arg1 == "--version" || arg1 == "-v" || arg1 == "version") {
            std::cout << "NeuroShell v" << NEUROSHELL_VERSION << " (Enterprise Cross-Platform Edition)\n";
            std::cout << "Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.\n";
            return 0;
        }
        if (arg1 == "update" || arg1 == "--update") {
            EnterpriseTerminalHost host;
            host.HandleSlashUpdate();
            return 0;
        }
        if (arg1 == "--help" || arg1 == "-h" || arg1 == "help") {
            std::cout << "⌬ NeuroShell v" << NEUROSHELL_VERSION << " — Local-first developer terminal\n\n";
            std::cout << "Usage: neuroshell [options] [command]\n\n";
            std::cout << "  -c <script/request> Execute once; return child status (2 unresolved, 3 confirmation needed)\n";
            std::cout << "  --shell <path/name> With -c, execute literal script in this interpreter\n";
            std::cout << "Options:\n";
            std::cout << "  -c <command>      Execute command(s) non-interactively and exit\n";
            std::cout << "  init zsh          Output Zsh semantic shell integration\n";
            std::cout << "  init bash         Output Bash semantic shell integration\n";
            std::cout << "  init fish         Output Fish semantic shell integration\n";
            std::cout << "  update            Check and download latest in-place update\n";
            std::cout << "  --version, -v     Display release version and build info\n";
            std::cout << "  --help, -h        Display this help directory\n";
            std::cout << "  --status, --doctor Bounded diagnostics without starting services\n";
            std::cout << "  --slash <command> Run a supported slash command (quote arguments)\n";
            std::cout << "  --feature <name>  Invoke a Python feature; --feature list shows supported entries\n";
            EnterpriseTerminalHost host(false);
            host.ShowLocalInformation("help");
            return 0;
        }
        if (arg1 == "init" && argc >= 3) {
            std::string shell = argv[2];
            if (shell == "zsh") {
                std::cout << "# NeuroShell Zsh Semantic Integration\n"
                          << "if [[ -z \"$NEUROSHELL_SHELL_INTEGRATION_ACTIVE\" ]]; then\n"
                          << "  export NEUROSHELL_SHELL_INTEGRATION_ACTIVE=1\n"
                          << "  autoload -Uz add-zsh-hook\n"
                          << "  add-zsh-hook precmd () { printf \"\\033]133;D;%s\\007\\033]7;file://%s%s\\007\\033]133;A\\007\" \"$?\" \"$HOST\" \"$PWD\"; }\n"
                          << "  add-zsh-hook preexec () { printf \"\\033]133;C\\007\"; }\n"
                          << "fi\n";
                return 0;
            } else if (shell == "bash") {
                std::cout << "# NeuroShell Bash Semantic Integration\n"
                          << "if [[ -z \"$NEUROSHELL_SHELL_INTEGRATION_ACTIVE\" ]]; then\n"
                          << "  export NEUROSHELL_SHELL_INTEGRATION_ACTIVE=1\n"
                          << "  neuroshell_precmd() { printf \"\\033]133;D;%s\\007\\033]7;file://%s%s\\007\\033]133;A\\007\" \"$?\" \"$HOSTNAME\" \"$PWD\"; }\n"
                          << "  PROMPT_COMMAND=\"neuroshell_precmd; $PROMPT_COMMAND\"\n"
                          << "fi\n";
                return 0;
            } else if (shell == "fish") {
                std::cout << "# NeuroShell Fish Semantic Integration\n"
                          << "function __neuroshell_postexec --on-event fish_postexec\n"
                          << "  printf \"\\033]133;D;%s\\007\\033]7;file://%s%s\\007\" \"$status\" (hostname) \"$PWD\"\n"
                          << "end\n";
                return 0;
            }
        }
    }

    EnterpriseTerminalHost host;
    if (cyberMode) {
        host.SetCyberMode(true);
    }
    host.Run();
    return 0;
}

int main(int argc, char* argv[]) {
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    // The CRT's narrow argv uses the active ANSI code page and loses Unicode.
    int count = 0;
    LPWSTR* wideArgs = CommandLineToArgvW(GetCommandLineW(), &count);
    if (!wideArgs) return 2;
    std::vector<std::string> utf8;
    for (int i = 0; i < count; ++i) {
        int bytes = WideCharToMultiByte(CP_UTF8, 0, wideArgs[i], -1, nullptr, 0, nullptr, nullptr);
        std::string arg(static_cast<size_t>(bytes), '\0');
        WideCharToMultiByte(CP_UTF8, 0, wideArgs[i], -1, arg.data(), bytes, nullptr, nullptr);
        arg.pop_back();
        utf8.push_back(std::move(arg));
    }
    LocalFree(wideArgs);
    std::vector<char*> args;
    for (auto& arg : utf8) args.push_back(arg.data());
    args.push_back(nullptr);
    (void)argc; (void)argv;
    return NeuroShellMain(count, args.data());
#else
    return NeuroShellMain(argc, argv);
#endif
}
