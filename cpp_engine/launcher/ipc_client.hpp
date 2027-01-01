#pragma once
// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// SPDX-License-Identifier: Apache-2.0

#include <string>
#include <vector>
#include <mutex>
#include <chrono>
#include <sstream>
#include <iostream>
#include <cstdlib>
#include <cstring>
#include <cerrno>
#include <cmath>
#include <algorithm>
#include "json_mini.hpp"

#if defined(_WIN32)
    #ifndef NOMINMAX
    #define NOMINMAX
    #endif
    #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
    #endif
    #include <windows.h>
    #include <aclapi.h>
    #pragma comment(lib, "advapi32.lib")
#else
    #include <sys/types.h>
    #include <sys/socket.h>
    #include <sys/stat.h>
    #include <sys/un.h>
    #include <unistd.h>
    #include <poll.h>
    #include <fcntl.h>
#endif

namespace NeuroShell::IPC {

struct TranslationStep {
    int order = 1;
    std::string command;
    std::string explanation;
    std::string risk_level = "BLOCKED";
    bool is_destructive = false;
};

struct TranslationResult {
    std::string command;
    std::string explanation;
    std::string shell;
    std::string cwd;
    std::string source;
    std::string risk_level = "BLOCKED";
    double confidence = 0.0;
    double latency_ms = 0.0;
    bool needs_confirmation = true;
    bool is_destructive = false;
    bool is_multi_step = false;
    std::vector<TranslationStep> steps;
    bool success = false;
};

struct ExplainResult {
    std::string explanation;
    std::string source;
    double latency_ms = 0.0;
    bool success = false;
};

struct AssessResult {
    bool allowed = false;
    bool needs_confirmation = true;
    bool is_destructive = false;
    std::string risk_level = "BLOCKED";
    std::string reason;
    bool success = false;
};

struct StatusResult {
    bool success = false;
    std::string status = "unavailable";
    std::string provider;
    std::string model;
    std::string error = "Daemon unavailable or response deadline exceeded";
};

struct DiagnosticResult {
    std::string category = "general_error";
    std::string root_cause;
    std::string auto_fix;
    double confidence = 0.0;
    bool success = false;
};

struct SlashResult {
    bool success = false;
    bool handled = false;
    std::string output;
    std::string error;
};

struct ProviderOption {
    std::string id, name, description, model;
    bool needsKey = false;
};

struct SettingsResult {
    bool success = false;
    std::string provider, model, error;
    int64_t revision = 0;
    std::vector<ProviderOption> providers;
};

struct SessionResult {
    bool success = false, allowed = false, scopeEnabled = true, scopeStrict = true, planning = false;
    int64_t revision = 0;
    std::string edition, reason, error;
    std::vector<std::string> targets;
};

struct AgentPlanStep {
    int order = 1;
    std::string command;
    std::string description;
    std::string risk = "BLOCKED";
    std::string shell;
    std::string cwd;
    bool needs_confirmation = true;
};

struct AgentPlanResult {
    std::string plan_id;
    std::string task;
    std::vector<AgentPlanStep> steps;
    bool success = false;
};

class NeuroIPCClient {
private:
#if defined(_WIN32)
    HANDLE hPipe = INVALID_HANDLE_VALUE;
    std::wstring pipeName = L"\\\\.\\pipe\\neuroshell_ipc";
#else
    int sockFd = -1;
    std::string socketPath;
#endif
    std::mutex clientMutex;
    bool isConnected = false;

    using Deadline = std::chrono::steady_clock::time_point;
    static int Remaining(Deadline deadline) {
        auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - std::chrono::steady_clock::now()).count();
        return static_cast<int>(std::max<int64_t>(0, std::min<int64_t>(ms, 2147483647)));
    }

#if defined(_WIN32)
    bool PipeIO(bool writing, void* data, DWORD length, DWORD& count, bool& more, Deadline deadline) {
        OVERLAPPED ov{};
        ov.hEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!ov.hEvent) return false;
        BOOL ok = writing ? WriteFile(hPipe, data, length, nullptr, &ov)
                          : ReadFile(hPipe, data, length, nullptr, &ov);
        DWORD error = ok ? ERROR_SUCCESS : GetLastError();
        if (error == ERROR_IO_PENDING) {
            DWORD waited = WaitForSingleObject(ov.hEvent, static_cast<DWORD>(Remaining(deadline)));
            if (waited != WAIT_OBJECT_0) {
                CancelIoEx(hPipe, &ov);
                GetOverlappedResult(hPipe, &ov, &count, TRUE);
                CloseHandle(ov.hEvent);
                return false;
            }
        }
        if (ok || error == ERROR_IO_PENDING || error == ERROR_MORE_DATA) {
            ok = GetOverlappedResult(hPipe, &ov, &count, FALSE);
            error = ok ? ERROR_SUCCESS : GetLastError();
        }
        more = error == ERROR_MORE_DATA;
        CloseHandle(ov.hEvent);
        return ok || (!writing && more);
    }
#else
    bool WaitSocket(short events, Deadline deadline) {
        while (Remaining(deadline) > 0) {
            pollfd fd{sockFd, events, 0};
            int result = poll(&fd, 1, Remaining(deadline));
            if (result > 0) return (fd.revents & events) != 0;
            if (result == 0 || errno != EINTR) return false;
        }
        return false;
    }
#endif

    static void AppendUTF8Codepoint(std::string& out, uint32_t cp) {
        if (cp <= 0x7F) {
            out += static_cast<char>(cp);
        } else if (cp <= 0x7FF) {
            out += static_cast<char>(0xC0 | ((cp >> 6) & 0x1F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else if (cp <= 0xFFFF) {
            out += static_cast<char>(0xE0 | ((cp >> 12) & 0x0F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else if (cp <= 0x10FFFF) {
            out += static_cast<char>(0xF0 | ((cp >> 18) & 0x07));
            out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        }
    }

    // Fast lightweight JSON string extractor with full RFC 8259 escape decoding
    static std::string ExtractStringField(const std::string& json, const std::string& key) {
        std::string pattern = "\"" + key + "\"";
        size_t pos = json.find(pattern);
        if (pos == std::string::npos) return "";

        size_t colon = json.find(':', pos + pattern.length());
        if (colon == std::string::npos) return "";

        size_t startQuote = json.find('"', colon + 1);
        if (startQuote == std::string::npos) return "";

        std::string res;
        for (size_t i = startQuote + 1; i < json.length(); ++i) {
            if (json[i] == '\\' && i + 1 < json.length()) {
                char esc = json[i + 1];
                switch (esc) {
                case 'n':  res += '\n'; ++i; break;
                case 'r':  res += '\r'; ++i; break;
                case 't':  res += '\t'; ++i; break;
                case 'b':  res += '\b'; ++i; break;
                case 'f':  res += '\f'; ++i; break;
                case '"':  res += '"';  ++i; break;
                case '\\': res += '\\'; ++i; break;
                case '/':  res += '/';  ++i; break;
                case 'u':
                    if (i + 5 < json.length()) {
                        try {
                            uint32_t cp = static_cast<uint32_t>(std::stoul(json.substr(i + 2, 4), nullptr, 16));
                            // Handle UTF-16 surrogate pairs (\uD83D\uDEE1 etc.)
                            if (cp >= 0xD800 && cp <= 0xDBFF && i + 11 < json.length() &&
                                json[i + 6] == '\\' && json[i + 7] == 'u') {
                                uint32_t low = static_cast<uint32_t>(std::stoul(json.substr(i + 8, 4), nullptr, 16));
                                if (low >= 0xDC00 && low <= 0xDFFF) {
                                    cp = 0x10000 + (((cp - 0xD800) << 10) | (low - 0xDC00));
                                    i += 6;
                                }
                            }
                            AppendUTF8Codepoint(res, cp);
                            i += 5;
                        } catch (...) {
                            res += esc;
                            ++i;
                        }
                    } else {
                        res += esc;
                        ++i;
                    }
                    break;
                default:
                    res += esc;
                    ++i;
                    break;
                }
            } else if (json[i] == '"') {
                break;
            } else {
                res += json[i];
            }
        }
        return res;
    }

    static bool ExtractBoolField(const std::string& json, const std::string& key, bool fallback) {
        size_t p = json.find("\"" + key + "\"");
        if (p == std::string::npos) return fallback;
        p = json.find(':', p);
        if (p == std::string::npos) return fallback;
        p = json.find_first_not_of(" \t\r\n", p + 1);
        if (p == std::string::npos) return fallback;
        if (json.compare(p, 4, "true") == 0) return true;
        if (json.compare(p, 5, "false") == 0) return false;
        return fallback;
    }

    static double ExtractDoubleField(const std::string& json, const std::string& key, double defaultVal = 0.0) {
        std::string pattern = "\"" + key + "\"";
        size_t pos = json.find(pattern);
        if (pos == std::string::npos) return defaultVal;

        size_t colon = json.find(':', pos + pattern.length());
        if (colon == std::string::npos) return defaultVal;

        size_t valStart = json.find_first_not_of(" \t\r\n", colon + 1);
        if (valStart == std::string::npos) return defaultVal;

        try {
            return std::stod(json.substr(valStart));
        } catch (...) {
            return defaultVal;
        }
    }

    static std::string EscapeJSON(const std::string& s) {
        std::string o;
        o.reserve(s.size() + 16);
        static const char* hexDigits = "0123456789abcdef";
        for (char raw : s) {
            unsigned char c = static_cast<unsigned char>(raw);
            switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\b': o += "\\b"; break;
            case '\f': o += "\\f"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default:
                if (c < 0x20) {
                    // Correct fixed-width \u00XX escape (the previous
                    // implementation emitted invalid sequences like "\u1").
                    o += "\\u00";
                    o += hexDigits[(c >> 4) & 0xF];
                    o += hexDigits[c & 0xF];
                } else {
                    o += raw;
                }
            }
        }
        return o;
    }

    void DisconnectLocked() {
#if defined(_WIN32)
        if (hPipe != INVALID_HANDLE_VALUE) {
            CloseHandle(hPipe);
            hPipe = INVALID_HANDLE_VALUE;
        }
#else
        if (sockFd >= 0) {
            close(sockFd);
            sockFd = -1;
        }
#endif
        isConnected = false;
    }

#if defined(_WIN32)
    static bool VerifyPipeOwner(HANDLE pipe) {
        PSID pipeOwnerSid = nullptr;
        PSECURITY_DESCRIPTOR sd = nullptr;
        if (GetSecurityInfo(pipe, SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION,
                            &pipeOwnerSid, nullptr, nullptr, nullptr, &sd) != ERROR_SUCCESS ||
            !pipeOwnerSid) {
            if (sd) LocalFree(sd);
            return false;
        }

        bool matched = false;
        HANDLE hToken = nullptr;
        if (OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &hToken)) {
            DWORD needed = 0;
            GetTokenInformation(hToken, TokenUser, nullptr, 0, &needed);
            if (needed > 0) {
                std::vector<BYTE> userBuf(needed);
                if (GetTokenInformation(hToken, TokenUser, userBuf.data(), needed, &needed)) {
                    auto* tu = reinterpret_cast<TOKEN_USER*>(userBuf.data());
                    if (tu->User.Sid && EqualSid(pipeOwnerSid, tu->User.Sid)) {
                        matched = true;
                    }
                }
            }
            if (!matched) {
                // When both client and server run elevated under UAC, newly created
                // kernel objects default to the token's TokenOwner (Administrators).
                DWORD ownerNeeded = 0;
                GetTokenInformation(hToken, TokenOwner, nullptr, 0, &ownerNeeded);
                if (ownerNeeded > 0) {
                    std::vector<BYTE> ownerBuf(ownerNeeded);
                    if (GetTokenInformation(hToken, TokenOwner, ownerBuf.data(), ownerNeeded, &ownerNeeded)) {
                        auto* to = reinterpret_cast<TOKEN_OWNER*>(ownerBuf.data());
                        if (to->Owner && EqualSid(pipeOwnerSid, to->Owner)) {
                            matched = true;
                        }
                    }
                }
            }
            CloseHandle(hToken);
        }
        if (sd) LocalFree(sd);
        return matched;
    }
#endif

    bool ConnectInternal(int timeoutMs = 1000) {
#if defined(_WIN32)
        if (WaitNamedPipeW(pipeName.c_str(), static_cast<DWORD>(std::max(1, timeoutMs)))) {
            // SECURITY_SQOS_PRESENT | SECURITY_ANONYMOUS prevents a spoofed pipe server from impersonating the client.
            hPipe = CreateFileW(
                pipeName.c_str(),
                GENERIC_READ | GENERIC_WRITE,
                0, NULL, OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_ANONYMOUS, NULL
            );
            if (hPipe != INVALID_HANDLE_VALUE) {
                if (!VerifyPipeOwner(hPipe)) {
                    DisconnectLocked();
                    return false;
                }
                DWORD mode = PIPE_READMODE_MESSAGE;
                if (!SetNamedPipeHandleState(hPipe, &mode, NULL, NULL)) {
                    DisconnectLocked();
                    return false;
                }
                isConnected = true;
                return true;
            }
        }
#else
        struct stat st{};
        if (lstat(socketPath.c_str(), &st) != 0 || !S_ISSOCK(st.st_mode) || st.st_uid != geteuid()) {
            isConnected = false;
            return false;
        }
        sockFd = socket(AF_UNIX, SOCK_STREAM, 0);
        if (sockFd >= 0) {
            struct sockaddr_un addr{};
            addr.sun_family = AF_UNIX;
            if (socketPath.size() >= sizeof(addr.sun_path)) { DisconnectLocked(); return false; }
            int flags = fcntl(sockFd, F_GETFL, 0);
            if (flags < 0 || fcntl(sockFd, F_SETFL, flags | O_NONBLOCK) != 0) { DisconnectLocked(); return false; }
#if defined(SO_NOSIGPIPE)
            int noSignal = 1;
            setsockopt(sockFd, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, sizeof(noSignal));
#endif
            strncpy(addr.sun_path, socketPath.c_str(), sizeof(addr.sun_path) - 1);
            int rc = connect(sockFd, (struct sockaddr*)&addr, sizeof(addr));
            if (rc != 0 && errno == EINPROGRESS && WaitSocket(POLLOUT,
                    std::chrono::steady_clock::now() + std::chrono::milliseconds(timeoutMs))) {
                int error = 0;
                socklen_t size = sizeof(error);
                if (getsockopt(sockFd, SOL_SOCKET, SO_ERROR, &error, &size) == 0 && error == 0) rc = 0;
            }
            if (rc == 0) {
                // Verify connected peer UID directly on the socket to eliminate
                // any lstat()-then-connect() TOCTOU race.
#if defined(__linux__)
                struct ucred cred{};
                socklen_t credLen = sizeof(cred);
                if (getsockopt(sockFd, SOL_SOCKET, SO_PEERCRED, &cred, &credLen) != 0 ||
                    credLen != sizeof(cred) || cred.uid != geteuid()) {
                    DisconnectLocked();
                    return false;
                }
#elif defined(__APPLE__) || defined(__FreeBSD__) || defined(__OpenBSD__) || defined(__NetBSD__)
                uid_t peerUid = static_cast<uid_t>(-1);
                gid_t peerGid = static_cast<gid_t>(-1);
                if (getpeereid(sockFd, &peerUid, &peerGid) != 0 || peerUid != geteuid()) {
                    DisconnectLocked();
                    return false;
                }
#endif
                isConnected = true;
                return true;
            }
            close(sockFd);
            sockFd = -1;
        }
#endif
        isConnected = false;
        return false;
    }

public:
#if defined(_WIN32)
    explicit NeuroIPCClient(std::wstring endpoint = L"") {
        const wchar_t* configured = _wgetenv(L"NEUROSHELL_IPC_ENDPOINT");
        pipeName = !endpoint.empty() ? std::move(endpoint) :
            (configured && *configured ? configured : L"\\\\.\\pipe\\neuroshell_ipc");
    }
#else
    explicit NeuroIPCClient(const std::string& endpoint = "") {
        const char* home = getenv("HOME");
        const char* configured = getenv("NEUROSHELL_IPC_ENDPOINT");
        socketPath = !endpoint.empty() ? endpoint : (configured && *configured ? std::string(configured) :
            (home ? std::string(home) : "") + "/.neuroshell/ipc.sock");
    }
#endif

    ~NeuroIPCClient() { Disconnect(); }

#if defined(_WIN32)
    std::wstring Endpoint() const { return pipeName; }
#else
    std::string Endpoint() const { return socketPath; }
#endif

    bool EnsureConnected() {
        std::lock_guard<std::mutex> lock(clientMutex);
        if (isConnected) return true;
        return ConnectInternal();
    }

    void Disconnect() {
        std::lock_guard<std::mutex> lock(clientMutex);
        DisconnectLocked();
    }

    std::string SendRawRPC(const std::string& payload, int timeoutMs = 5000) {
        std::lock_guard<std::mutex> lock(clientMutex);
        if (timeoutMs <= 0 || payload.size() > 10 * 1024 * 1024) return "";
        auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeoutMs);
        for (int attempt = 0; attempt < 2; ++attempt) {
            if (Remaining(deadline) <= 0 || (!isConnected && !ConnectInternal(Remaining(deadline)))) return "";
            std::string framed = payload + "\n";
            constexpr size_t MAX_RESPONSE = 16 * 1024 * 1024; // 16 MB safety cap

#if defined(_WIN32)
            DWORD written = 0;
            bool more = false;
            if (!PipeIO(true, framed.data(), (DWORD)framed.size(), written, more, deadline)) {
                DisconnectLocked();
                if (written == 0 && Remaining(deadline) > 0) continue;
                return "";
            }
            if (written != framed.size()) { DisconnectLocked(); return ""; }

            // Accumulate until the newline frame delimiter — a single ReadFile
            // truncated any response larger than one pipe buffer.
            std::string response;
            char buffer[16384];
            DWORD bytesRead = 0;
            while (Remaining(deadline) > 0) {
                if (!PipeIO(false, buffer, sizeof(buffer), bytesRead, more, deadline)) {
                    DisconnectLocked();
                    return ""; // Never replay a request after a successful write.
                }
                response.append(buffer, bytesRead);
                if (response.size() > MAX_RESPONSE) { DisconnectLocked(); return ""; }
                if (!more) return response;
            }
            DisconnectLocked();
            return "";
#else
            size_t sent = 0;
            bool writeFailed = false;
            while (sent < framed.size()) {
                if (!WaitSocket(POLLOUT, deadline)) { DisconnectLocked(); return ""; }
                int sendFlags = 0;
#if defined(MSG_NOSIGNAL)
                sendFlags = MSG_NOSIGNAL;
#endif
                ssize_t n = send(sockFd, framed.data() + sent, framed.size() - sent, sendFlags);
                if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
                if (n <= 0) {
                    DisconnectLocked();
                    if (sent > 0) return "";
                    writeFailed = true;
                    break;
                }
                sent += static_cast<size_t>(n);
            }
            if (writeFailed) continue;

            // Read until the newline frame delimiter or timeout; a single recv()
            // silently truncated any response > 16 KB (large agent plans, ai_pipe).
            std::string response;
            char buffer[16384];
            while (true) {
                auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(
                    deadline - std::chrono::steady_clock::now()).count();
                if (remaining <= 0) break;

                if (!WaitSocket(POLLIN, deadline)) break;

                ssize_t n = recv(sockFd, buffer, sizeof(buffer), 0);
                if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
                if (n <= 0) {
                    DisconnectLocked();
                    break;
                }
                response.append(buffer, static_cast<size_t>(n));
                if (response.size() > MAX_RESPONSE) { DisconnectLocked(); return ""; }
                auto newline = response.find('\n');
                if (newline != std::string::npos) return response.substr(0, newline);
            }
            DisconnectLocked();
            return ""; // Partial or late responses must not satisfy a later request.
#endif
        }
        return "";
    }

    bool Ping() {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"ping\",\"params\":{},\"id\":1}";
        std::string resp = SendRawRPC(req, 400);
        if (resp.empty()) return false;
        auto root = neuroshell::json::Parser::Parse(resp, 4096);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 1 || root->Get("error"))
            return false;
        return root->GetString("result") == "pong";
    }

    static StatusResult DecodeStatus(const std::string& response) {
        StatusResult result;
        if (response.empty()) return result;
        auto root = neuroshell::json::Parser::Parse(response, 65536);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" ||
            !root->GetInt64("id", id) || id != 17 || root->Get("error")) {
            result.error = "Invalid daemon status response"; return result;
        }
        auto body = root->Get("result");
        if (!body || !body->IsObject()) { result.error = "Invalid daemon status response"; return result; }
        const auto state = body->GetString("status");
        if (state != "ready" && state != "unavailable" && state != "loading" && state != "failed") {
            result.error = "Invalid daemon status state"; return result;
        }
        if (state == "ready") {
            auto provider = body->Get("provider"), model = body->Get("model");
            if (!provider || !provider->IsString() || provider->str_v.empty() ||
                !model || !model->IsString() || model->str_v.empty()) {
                result.error = "Invalid daemon status configuration"; return result;
            }
            result.provider = provider->str_v; result.model = model->str_v;
        }
        if (auto detail = body->Get("error"); detail && !detail->IsString()) {
            result.error = "Invalid daemon status detail"; return result;
        }
        result.status = state; result.success = true;
        result.error = state == "ready" ? "" : body->GetString("error", "Service initialization is not ready");
        return result;
    }

    StatusResult Status(int timeoutMs = 750) {
        return DecodeStatus(SendRawRPC("{\"jsonrpc\":\"2.0\",\"method\":\"status\",\"params\":{},\"id\":17}", timeoutMs));
    }

    static std::string DecodeReadiness(const std::string& response) {
        if (response.empty()) return "unavailable";
        auto root = neuroshell::json::Parser::Parse(response, 65536);
        int64_t id = 0, protocol = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 11)
            return "failed";
        if (root->Get("error")) return "unsupported";
        auto result = root->Get("result");
        if (!result || !result->GetInt64("protocol", protocol) || protocol != 1) return "unsupported";
        auto status = result->GetString("status");
        return (status == "ready" || status == "loading" || status == "failed") ? status : "failed";
    }

    std::string Readiness() {
        return DecodeReadiness(SendRawRPC(
            R"({"jsonrpc":"2.0","method":"readiness","params":{},"id":11})", 400));
    }

    static TranslationResult DecodeTranslation(const std::string& response) {
        TranslationResult res;
        auto root = neuroshell::json::Parser::Parse(response, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 2 || root->Get("error")) return res;
        auto body = root->Get("result");
        if (!body || !body->IsObject()) return res;
        res.explanation = body->GetString("explanation");
        auto confidence = body->Get("confidence");
        auto confirm = body->Get("needs_confirmation");
        auto destructive = body->Get("is_destructive");
        if (!confidence || !confidence->IsNumber() || !std::isfinite(confidence->num_v) ||
            confidence->num_v < 0 || confidence->num_v > 1 || !confirm || !confirm->IsBool() ||
            !destructive || !destructive->IsBool()) return res;
        res.command = body->GetString("command");
        res.risk_level = body->GetString("risk_level", "BLOCKED");
        res.confidence = confidence->num_v;
        res.needs_confirmation = confirm->bool_v;
        res.is_destructive = destructive->bool_v;
        res.shell = body->GetString("shell");
        res.cwd = body->GetString("cwd");
        res.source = body->GetString("source");
        if (auto lat = body->Get("latency_ms"); lat && lat->IsNumber() && std::isfinite(lat->num_v)) {
            res.latency_ms = lat->num_v;
        }
        res.is_multi_step = false;
        if (auto ms = body->Get("is_multi_step"); ms && ms->IsBool()) {
            res.is_multi_step = ms->bool_v;
        }
        if (auto stepsArr = body->Get("steps"); stepsArr && stepsArr->IsArray()) {
            for (const auto& entry : stepsArr->arr_v) {
                if (!entry || !entry->IsObject()) { res.steps.clear(); res.success = false; return res; }
                TranslationStep st;
                int64_t ord = 0;
                if (!entry->GetInt64("order", ord) || ord < 1 || ord > 20) { res.steps.clear(); res.success = false; return res; }
                st.order = static_cast<int>(ord);
                st.command = entry->GetString("command");
                st.explanation = entry->GetString("explanation");
                st.risk_level = entry->GetString("risk_level", "BLOCKED");
                auto stepDest = entry->Get("is_destructive");
                if (!stepDest || !stepDest->IsBool() || st.command.empty() ||
                    st.command.find('\0') != std::string::npos ||
                    (st.risk_level != "SAFE" && st.risk_level != "CAUTION" && st.risk_level != "DANGER")) {
                    res.steps.clear();
                    res.success = false;
                    return res;
                }
                st.is_destructive = stepDest->bool_v;
                res.steps.push_back(std::move(st));
            }
        }
        if (res.is_multi_step) {
            if (res.steps.size() < 2 || res.steps.size() > 4) {
                res.steps.clear();
                res.success = false;
                return res;
            }
            res.needs_confirmation = true;
        }
        res.success = !res.command.empty() && res.command.find('\0') == std::string::npos &&
            (res.risk_level == "SAFE" || res.risk_level == "CAUTION" || res.risk_level == "DANGER");
        return res;
    }

    TranslationResult Translate(const std::string& query, const std::string& cwd,
                                const std::string& edition = "", const std::string& shell = "") {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"translate\",\"params\":{\"query\":\"" +
                          EscapeJSON(query) + "\",\"cwd\":\"" + EscapeJSON(cwd) + "\"" +
                          (edition.empty() ? "" : (",\"edition\":\"" + EscapeJSON(edition) + "\"")) +
                          (shell.empty() ? "" : (",\"shell\":\"" + EscapeJSON(shell) + "\"")) +
                          "},\"id\":2}";
        std::string resp = SendRawRPC(req, 25000);
        auto res = DecodeTranslation(resp);
        if (!shell.empty() && res.shell != shell) res.success = false;
        return res;
    }

    static SlashResult DecodeSlash(const std::string& response) {
        SlashResult result;
        auto root = neuroshell::json::Parser::Parse(response, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 9) {
            result.error = "No valid slash response from Python service"; return result;
        }
        if (auto error = root->Get("error")) {
            result.error = error->GetString("message", "Python command failed"); return result;
        }
        auto body = root->Get("result");
        auto handled = body ? body->Get("handled") : nullptr;
        auto output = body ? body->Get("output") : nullptr;
        auto error = body ? body->Get("error") : nullptr;
        if (!handled || !handled->IsBool() || !output || !output->IsString() || (error && !error->IsString())) {
            result.error = "Invalid slash result contract"; return result;
        }
        result.handled = handled->bool_v;
        result.output = body->GetString("output");
        result.error = body->GetString("error");
        result.success = result.error.empty();
        return result;
    }

    static SettingsResult DecodeSettings(const std::string& response) {
        SettingsResult result;
        auto root = neuroshell::json::Parser::Parse(response, 1024 * 1024);
        int64_t id = 0, protocol = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 10) {
            result.error = "Invalid settings response; restart or update the Python service"; return result;
        }
        if (auto error = root->Get("error")) {
            result.error = error->GetString("message", "Settings update failed"); return result;
        }
        auto body = root->Get("result");
        auto providers = body ? body->Get("providers") : nullptr;
        if (!body || !body->GetInt64("protocol", protocol) || protocol != 1 ||
            !body->GetInt64("revision", result.revision) || result.revision < 0 ||
            body->GetString("provider").empty() || body->GetString("model").empty() ||
            !providers || !providers->IsArray() || providers->arr_v.empty()) {
            result.error = "Unsupported settings contract"; return result;
        }
        for (const auto& entry : providers->arr_v) {
            auto needsKey = entry ? entry->Get("needs_key") : nullptr;
            if (!entry || entry->GetString("id").empty() || entry->GetString("name").empty() ||
                entry->GetString("default_model").empty() || !needsKey || !needsKey->IsBool()) {
                result.error = "Invalid provider catalog"; return result;
            }
            for (const auto& previous : result.providers) {
                if (previous.id == entry->GetString("id")) {
                    result.error = "Duplicate provider in catalog"; return result;
                }
            }
            result.providers.push_back({entry->GetString("id"), entry->GetString("name"),
                entry->GetString("desc"), entry->GetString("default_model"), needsKey->bool_v});
        }
        result.provider = body->GetString("provider"); result.model = body->GetString("model");
        result.success = true;
        return result;
    }

    SettingsResult Settings(const std::string& provider = "", const std::string& model = "",
                            const std::string& apiKey = "", int64_t revision = -1) {
        std::string params;
        auto add = [&](const std::string& name, const std::string& value) {
            if (!params.empty()) params += ',';
            params += "\"" + name + "\":\"" + EscapeJSON(value) + "\"";
        };
        if (!provider.empty()) add("provider", provider);
        if (!model.empty()) add("model", model);
        if (!apiKey.empty()) add("api_key", apiKey);
        if (revision >= 0) {
            if (!params.empty()) params += ',';
            params += "\"revision\":" + std::to_string(revision);
        }
        return DecodeSettings(SendRawRPC("{\"jsonrpc\":\"2.0\",\"method\":\"settings\",\"params\":{" + params + "},\"id\":10}", 35000));
    }

    static SessionResult DecodeSession(const std::string& response, int expectedId = 12) {
        SessionResult result;
        auto root = neuroshell::json::Parser::Parse(response, 1024 * 1024);
        int64_t id = 0, protocol = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != expectedId) {
            result.error = "No valid session policy response"; return result;
        }
        if (auto error = root->Get("error")) {
            result.error = error->GetString("message", "Session state unavailable"); return result;
        }
        auto body = root->Get("result");
        auto scope = body ? body->Get("scope") : nullptr;
        auto targets = scope ? scope->Get("targets") : nullptr;
        auto enabled = scope ? scope->Get("enabled") : nullptr;
        auto strict = scope ? scope->Get("strict") : nullptr;
        auto planning = body ? body->Get("planning") : nullptr;
        if (!body || !body->GetInt64("protocol", protocol) || protocol != 1 ||
            !body->GetInt64("revision", result.revision) || result.revision < 0 ||
            (body->GetString("edition") != "standard" && body->GetString("edition") != "cyber") ||
            !targets || !targets->IsArray() || !enabled || !enabled->IsBool() || !strict || !strict->IsBool() ||
            !planning || !planning->IsBool()) {
            result.error = "Invalid session policy contract; restart the Python service"; return result;
        }
        for (const auto& entry : targets->arr_v) {
            if (!entry || !entry->IsString() || entry->str_v.empty()) {
                result.error = "Invalid scope target contract"; return result;
            }
            result.targets.push_back(entry->str_v);
        }
        result.edition = body->GetString("edition");
        result.scopeEnabled = enabled->bool_v; result.scopeStrict = strict->bool_v;
        result.planning = planning->bool_v;
        if (expectedId == 13) {
            auto allowed = body->Get("allowed");
            auto reason = body->Get("reason");
            if (!allowed || !allowed->IsBool() || !reason || !reason->IsString()) {
                result.error = "Invalid scope decision contract"; return result;
            }
            if (result.planning && allowed->bool_v) {
                result.error = "Inconsistent scope decision in plan mode"; return result;
            }
            result.allowed = allowed->bool_v; result.reason = reason->str_v;
        }
        result.success = true;
        return result;
    }

    SessionResult Session(const std::string& edition = "", int timeoutMs = 0) {
        std::string params = edition.empty() ? "{}" : "{\"edition\":\"" + EscapeJSON(edition) + "\"}";
        return DecodeSession(SendRawRPC("{\"jsonrpc\":\"2.0\",\"method\":\"session\",\"params\":" + params + ",\"id\":12}", timeoutMs > 0 ? timeoutMs : (edition.empty() ? 1000 : 35000)));
    }

    SessionResult CheckScope(const std::string& command, bool requireCyber = false) {
        return DecodeSession(SendRawRPC("{\"jsonrpc\":\"2.0\",\"method\":\"scope_check\",\"params\":{\"command\":\"" +
            EscapeJSON(command) + "\"" + (requireCyber ? ",\"cyber\":true" : "") + "},\"id\":13}", 35000), 13);
    }

    SessionResult CheckOperation(const std::string& kind, const std::string& value) {
        return DecodeSession(SendRawRPC("{\"jsonrpc\":\"2.0\",\"method\":\"scope_validate\",\"params\":{\"kind\":\"" +
            EscapeJSON(kind) + "\",\"value\":\"" + EscapeJSON(value) + "\"},\"id\":13}", 35000), 13);
    }

    SlashResult ExecuteSlash(const std::string& command, const std::string& cwd = "") {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"slash\",\"params\":{\"command\":\"" +
                          EscapeJSON(command) + "\",\"cwd\":\"" + EscapeJSON(cwd) + "\"},\"id\":9}";
        return DecodeSlash(SendRawRPC(req, 35000));
    }

    std::string ExecuteSlashCommand(const std::string& command, const std::string& cwd = "") {
        auto result = ExecuteSlash(command, cwd);
        return result.success ? result.output : result.error;
    }

    DiagnosticResult DiagnoseError(const std::string& command, const std::string& output, int exitCode, const std::string& cwd) {
        DiagnosticResult res;
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"diagnose_error\",\"params\":{\"command\":\"" +
                          EscapeJSON(command) + "\",\"output\":\"" + EscapeJSON(output) +
                          "\",\"exit_code\":" + std::to_string(exitCode) + ",\"cwd\":\"" + EscapeJSON(cwd) + "\"},\"id\":3}";
        std::string resp = SendRawRPC(req, 25000);
        if (resp.empty()) return res;

        auto root = neuroshell::json::Parser::Parse(resp, 4 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 3 || root->Get("error"))
            return res;
        auto body = root->Get("result");
        if (!body || !body->IsObject()) return res;
        res.category = body->GetString("category", "general_error");
        res.root_cause = body->GetString("root_cause");
        res.auto_fix = body->GetString("auto_fix");
        if (auto conf = body->Get("confidence"); conf && conf->IsNumber() && std::isfinite(conf->num_v)) {
            res.confidence = conf->num_v;
        } else {
            res.confidence = 0.8;
        }
        res.success = !res.root_cause.empty();
        return res;
    }

    static AgentPlanResult DecodeAgentPlan(const std::string& response) {
        AgentPlanResult res;
        auto root = neuroshell::json::Parser::Parse(response, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 4 || root->Get("error")) return res;
        auto body = root->Get("result");
        auto steps = body ? body->Get("steps") : nullptr;
        if (!body || !steps || !steps->IsArray() || steps->arr_v.empty() || steps->arr_v.size() > 10) return res;
        res.plan_id = body->GetString("plan_id");
        res.task = body->GetString("task");
        for (const auto& item : steps->arr_v) {
            AgentPlanStep step;
            int64_t order = 0;
            step.command = item->GetString("command");
            step.description = item->GetString("description");
            step.risk = item->GetString("risk", "BLOCKED");
            step.shell = item->GetString("shell");
            step.cwd = item->GetString("cwd");
            auto confirm = item->Get("needs_confirmation");
            if (step.command.empty() || step.command.find('\0') != std::string::npos ||
                !item->GetInt64("order", order) || order != static_cast<int64_t>(res.steps.size() + 1) ||
                (step.risk != "SAFE" && step.risk != "CAUTION" && step.risk != "DANGER") ||
                !confirm || !confirm->IsBool() || step.shell.empty() || step.cwd.empty()) return AgentPlanResult{};
            step.order = static_cast<int>(order);
            step.needs_confirmation = confirm->bool_v;
            res.steps.push_back(step);
        }
        res.success = !res.plan_id.empty();
        return res;
    }

    AgentPlanResult CreateAgentPlan(const std::string& task, const std::string& cwd, const std::string& shell = "") {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"agent_plan\",\"params\":{\"task\":\"" +
                          EscapeJSON(task) + "\",\"cwd\":\"" + EscapeJSON(cwd) + "\"" +
                          (shell.empty() ? "" : (",\"shell\":\"" + EscapeJSON(shell) + "\"")) + "},\"id\":4}";
        auto res = DecodeAgentPlan(SendRawRPC(req, 30000));
        for (const auto& step : res.steps) {
            if (!shell.empty() && step.shell != shell) res.success = false;
        }
        return res;
    }

    std::string AIPipe(const std::string& directive, const std::string& prompt, const std::string& inputText, const std::string& cwd) {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"ai_pipe\",\"params\":{\"directive\":\"" +
                          EscapeJSON(directive) + "\",\"prompt\":\"" + EscapeJSON(prompt) +
                          "\",\"input_text\":\"" + EscapeJSON(inputText) + "\",\"cwd\":\"" + EscapeJSON(cwd) + "\"},\"id\":5}";
        std::string resp = SendRawRPC(req, 15000);
        auto root = neuroshell::json::Parser::Parse(resp, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 5 || root->Get("error"))
            return "";
        auto body = root->Get("result");
        return (body && body->IsObject()) ? body->GetString("response") : "";
    }

    // Phase 2 (v5.10): fire the token-streamed ai_pipe variant. The daemon
    // publishes tokens on the SHM stream ring tagged with `streamId` while
    // this RPC blocks server-side until the stream terminates; the returned
    // JSON carries the full text as a fallback copy. Call this from a worker
    // thread and consume the ring with TokenStreamReader concurrently.
    struct AIPipeStreamResult {
        bool rpc_ok = false;     // transport-level success
        bool streamed = false;   // daemon actually used the ring
        std::string response;    // full text (fallback / verification copy)
    };

    AIPipeStreamResult AIPipeStream(const std::string& directive, const std::string& prompt,
                                    const std::string& inputText, const std::string& cwd,
                                    uint32_t streamId) {
        AIPipeStreamResult out;
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"ai_pipe_stream\",\"params\":{\"directive\":\"" +
                          EscapeJSON(directive) + "\",\"prompt\":\"" + EscapeJSON(prompt) +
                          "\",\"input_text\":\"" + EscapeJSON(inputText) + "\",\"cwd\":\"" + EscapeJSON(cwd) +
                          "\",\"stream_id\":" + std::to_string(streamId) + "},\"id\":6}";
        std::string resp = SendRawRPC(req, 90000); // stream may run long; ring carries liveness
        if (resp.empty()) return out;
        auto root = neuroshell::json::Parser::Parse(resp, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 6 || root->Get("error"))
            return out;
        auto body = root->Get("result");
        if (!body || !body->IsObject()) return out;
        out.rpc_ok = true;
        if (auto st = body->Get("streamed"); st && st->IsBool()) out.streamed = st->bool_v;
        out.response = body->GetString("response");
        return out;
    }

    std::string FormatCyberOutput(const std::string& command, const std::string& output) {
        if (!EnsureConnected()) return output;
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"format_cyber_output\",\"params\":{\"command\":\"" +
                          EscapeJSON(command) + "\",\"output\":\"" + EscapeJSON(output) + "\"},\"id\":8}";
        std::string resp = SendRawRPC(req, 10000);
        if (resp.empty()) return output;
        auto root = neuroshell::json::Parser::Parse(resp, 16 * 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 8 || root->Get("error"))
            return output;
        auto body = root->Get("result");
        std::string fmt = (body && body->IsObject()) ? body->GetString("formatted") : "";
        return fmt.empty() ? output : fmt;
    }

    static ExplainResult DecodeExplain(const std::string& response) {
        ExplainResult res;
        auto root = neuroshell::json::Parser::Parse(response, 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 18 || root->Get("error"))
            return res;
        auto body = root->Get("result");
        if (!body || !body->IsObject()) return res;
        res.explanation = body->GetString("explanation");
        res.source = body->GetString("source");
        if (auto lat = body->Get("latency_ms"); lat && lat->IsNumber() && std::isfinite(lat->num_v)) {
            res.latency_ms = lat->num_v;
        }
        res.success = !res.explanation.empty();
        return res;
    }

    ExplainResult ExplainCommand(const std::string& command, const std::string& shell, int timeoutMs = 20000) {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"explain_command\",\"params\":{\"command\":\"" +
                          EscapeJSON(command) + "\",\"shell\":\"" + EscapeJSON(shell) + "\"},\"id\":18}";
        return DecodeExplain(SendRawRPC(req, timeoutMs));
    }

    static AssessResult DecodeAssess(const std::string& response) {
        AssessResult res;
        auto root = neuroshell::json::Parser::Parse(response, 1024 * 1024);
        int64_t id = 0;
        if (!root || root->GetString("jsonrpc") != "2.0" || !root->GetInt64("id", id) || id != 20 || root->Get("error"))
            return res;
        auto body = root->Get("result");
        if (!body || !body->IsObject()) return res;
        auto allowed = body->Get("allowed");
        auto confirm = body->Get("needs_confirmation");
        auto dest = body->Get("is_destructive");
        if (!allowed || !allowed->IsBool() || !confirm || !confirm->IsBool() || !dest || !dest->IsBool()) return res;
        res.allowed = allowed->bool_v;
        res.needs_confirmation = confirm->bool_v;
        res.is_destructive = dest->bool_v;
        res.risk_level = body->GetString("risk_level", "BLOCKED");
        res.reason = body->GetString("reason");
        res.success = true;
        return res;
    }

    AssessResult AssessCommand(const std::string& command, const std::string& cwd, const std::string& shell) {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"assess_command\",\"params\":{\"command\":\"" +
                          EscapeJSON(command) + "\",\"cwd\":\"" + EscapeJSON(cwd) +
                          "\",\"shell\":\"" + EscapeJSON(shell) + "\"},\"id\":20}";
        return DecodeAssess(SendRawRPC(req, 5000));
    }

    bool RecordTranslation(const std::string& query, const std::string& command, const std::string& cwd,
                           const std::string& shell, int exitCode) {
        std::string req = "{\"jsonrpc\":\"2.0\",\"method\":\"record_translation\",\"params\":{\"query\":\"" +
                          EscapeJSON(query) + "\",\"command\":\"" + EscapeJSON(command) +
                          "\",\"cwd\":\"" + EscapeJSON(cwd) + "\",\"shell\":\"" + EscapeJSON(shell) +
                          "\",\"exit_code\":" + std::to_string(exitCode) + "},\"id\":19}";
        std::string resp = SendRawRPC(req, 750);
        return !resp.empty();
    }
};

} // namespace NeuroShell::IPC
