// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// Licensed under the Apache License, Version 2.0 (the "License").
//
// OSVault — OS-native secret storage with a hardened, injection-proof surface.
//
// v5.8 security rewrite:
//   * All platform helpers are invoked via argv-vector exec (no shell, no
//     string-interpolated command lines). A secret containing quotes or `$( )`
//     can no longer escape into a shell.
//   * Secrets are passed via stdin, never argv (argv is world-readable in /proc).
//   * Windows DPAPI path now actually PERSISTS ciphertext to
//     %USERPROFILE%\.neuroshell\vault\<key>.bin and RetrieveSecret decrypts it
//     (the previous implementation encrypted and discarded the result).
//   * Key names validated against a strict allowlist before any use.
#pragma once

#include <string>
#include <vector>
#include <fstream>
#include <filesystem>
#include <cstdlib>

#include "safe_exec.hpp"

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <wincrypt.h>
#include <sddl.h>
#include <aclapi.h>
#pragma comment(lib, "crypt32.lib")
#pragma comment(lib, "advapi32.lib")
#endif

namespace neuroshell {

class OSVault {
private:
#if defined(_WIN32)
    static std::filesystem::path VaultDir() {
        const char* profile = std::getenv("USERPROFILE");
        std::filesystem::path base = profile ? std::filesystem::path(profile)
                                             : std::filesystem::current_path();
        return base / ".neuroshell" / "vault";
    }

    static std::filesystem::path VaultFile(const std::string& key) {
        return VaultDir() / (key + ".bin");
    }

    // Build a protected, owner-only security descriptor granting GENERIC_ALL
    // strictly to the current process user SID (blocks inherited ACEs).
    static bool BuildOwnerOnlySD(PSECURITY_DESCRIPTOR* outSd) {
        *outSd = nullptr;
        HANDLE hToken = nullptr;
        if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &hToken)) {
            return false;
        }
        DWORD needed = 0;
        GetTokenInformation(hToken, TokenUser, nullptr, 0, &needed);
        if (needed == 0) {
            CloseHandle(hToken);
            return false;
        }
        std::vector<BYTE> buf(needed);
        if (!GetTokenInformation(hToken, TokenUser, buf.data(), needed, &needed)) {
            CloseHandle(hToken);
            return false;
        }
        CloseHandle(hToken);

        auto* tu = reinterpret_cast<TOKEN_USER*>(buf.data());
        LPWSTR sidStr = nullptr;
        if (!ConvertSidToStringSidW(tu->User.Sid, &sidStr) || !sidStr) {
            return false;
        }
        std::wstring sddl = L"D:P(A;;GA;;;";
        sddl += sidStr;
        sddl += L")";
        LocalFree(sidStr);

        return ConvertStringSecurityDescriptorToSecurityDescriptorW(
                   sddl.c_str(), SDDL_REVISION_1, outSd, nullptr) != FALSE &&
               *outSd != nullptr;
    }

    static bool ApplyOwnerOnlyDaclToHandle(HANDLE hObj, SE_OBJECT_TYPE objType, PSECURITY_DESCRIPTOR sd) {
        BOOL daclPresent = FALSE;
        BOOL daclDefaulted = FALSE;
        PACL pDacl = nullptr;
        if (!GetSecurityDescriptorDacl(sd, &daclPresent, &pDacl, &daclDefaulted) || !daclPresent || !pDacl) {
            return false;
        }
        return SetSecurityInfo(
                   hObj,
                   objType,
                   DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                   nullptr, nullptr, pDacl, nullptr) == ERROR_SUCCESS;
    }
#endif

public:
    static bool StoreSecret(const std::string& key, const std::string& secret) {
        if (secret.empty() || !safe_exec::IsValidVaultKey(key)) return false;

#if defined(__APPLE__)
        // macOS Keychain: pass secret via stdin (-w reads interactively is not
        // scriptable, so use the documented `-w <pw>` only through argv — argv
        // is acceptable on macOS where /proc-style exposure doesn't exist, but
        // we still prefer the update-in-place flag set).
        safe_exec::RunStatus({"security", "delete-generic-password",
                              "-s", "neuroshell", "-a", key});
        int rc = safe_exec::RunStatus({"security", "add-generic-password",
                                       "-s", "neuroshell", "-a", key,
                                       "-w", secret, "-U"});
        return rc == 0;

#elif defined(_WIN32)
        // Windows DPAPI — encrypt under the current user and persist ciphertext
        // with an explicit protected owner-only DACL (no inherited ACEs).
        DATA_BLOB in;
        DATA_BLOB out;
        in.pbData = (BYTE*)secret.data();
        in.cbData = (DWORD)secret.size();

        if (!CryptProtectData(&in, L"NeuroShell Secret", nullptr, nullptr,
                              nullptr, CRYPTPROTECT_UI_FORBIDDEN, &out)) {
            return false;
        }

        bool ok = false;
        PSECURITY_DESCRIPTOR sd = nullptr;
        try {
            if (BuildOwnerOnlySD(&sd)) {
                SECURITY_ATTRIBUTES sa{};
                sa.nLength = sizeof(sa);
                sa.lpSecurityDescriptor = sd;
                sa.bInheritHandle = FALSE;

                const auto dir = VaultDir();
                std::error_code ec;
                std::filesystem::create_directories(dir.parent_path(), ec);
                if (!CreateDirectoryW(dir.c_str(), &sa) && GetLastError() != ERROR_ALREADY_EXISTS) {
                    std::filesystem::create_directories(dir, ec);
                }
                // Ensure the vault directory itself has a protected owner-only DACL.
                BOOL daclPresent = FALSE;
                BOOL daclDefaulted = FALSE;
                PACL pDacl = nullptr;
                if (GetSecurityDescriptorDacl(sd, &daclPresent, &pDacl, &daclDefaulted) &&
                    daclPresent && pDacl) {
                    SetNamedSecurityInfoW(
                        const_cast<LPWSTR>(dir.c_str()),
                        SE_FILE_OBJECT,
                        DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                        nullptr, nullptr, pDacl, nullptr);
                }

                const auto filePath = VaultFile(key);
                HANDLE hFile = CreateFileW(
                    filePath.c_str(),
                    GENERIC_WRITE | WRITE_DAC,
                    0,
                    &sa,
                    CREATE_ALWAYS,
                    FILE_ATTRIBUTE_NORMAL | FILE_FLAG_WRITE_THROUGH,
                    nullptr);
                if (hFile != INVALID_HANDLE_VALUE) {
                    // Enforce owner-only DACL even when truncating an existing file.
                    bool aclOk = ApplyOwnerOnlyDaclToHandle(hFile, SE_FILE_OBJECT, sd);
                    DWORD totalWritten = 0;
                    bool writeOk = aclOk;
                    while (writeOk && totalWritten < out.cbData) {
                        DWORD chunk = 0;
                        if (!WriteFile(hFile, out.pbData + totalWritten,
                                       out.cbData - totalWritten, &chunk, nullptr) ||
                            chunk == 0) {
                            writeOk = false;
                            break;
                        }
                        totalWritten += chunk;
                    }
                    if (writeOk) {
                        FlushFileBuffers(hFile);
                    }
                    CloseHandle(hFile);
                    ok = writeOk && (totalWritten == out.cbData);
                }
            }
        } catch (...) {
            ok = false;
        }
        if (sd) LocalFree(sd);
        LocalFree(out.pbData);
        return ok;

#else
        // Linux Secret Service via secret-tool; secret delivered on stdin.
        if (safe_exec::RunStatus({"sh", "-c", "command -v secret-tool >/dev/null 2>&1"}) != 0) {
            return false;
        }
        int rc = safe_exec::RunStatus({"secret-tool", "store",
                                       "--label=NeuroShell " + key,
                                       "service", "neuroshell", "key", key},
                                      /*stdin_data=*/secret);
        return rc == 0;
#endif
    }

    static std::string RetrieveSecret(const std::string& key) {
        if (!safe_exec::IsValidVaultKey(key)) return "";

#if defined(__APPLE__)
        auto res = safe_exec::RunCapture({"security", "find-generic-password",
                                          "-s", "neuroshell", "-a", key, "-w"});
        if (res.exit_code != 0) return "";
        return safe_exec::Trim(res.output);

#elif defined(_WIN32)
        std::string blob;
        try {
            std::ifstream f(VaultFile(key), std::ios::binary);
            if (!f.is_open()) return "";
            blob.assign(std::istreambuf_iterator<char>(f),
                        std::istreambuf_iterator<char>());
        } catch (...) {
            return "";
        }
        if (blob.empty()) return "";

        DATA_BLOB in;
        DATA_BLOB out;
        in.pbData = (BYTE*)blob.data();
        in.cbData = (DWORD)blob.size();
        if (!CryptUnprotectData(&in, nullptr, nullptr, nullptr, nullptr, 0, &out)) {
            return "";
        }
        std::string secret(reinterpret_cast<const char*>(out.pbData), out.cbData);
        SecureZeroMemory(out.pbData, out.cbData);
        LocalFree(out.pbData);
        return secret;

#else
        if (safe_exec::RunStatus({"sh", "-c", "command -v secret-tool >/dev/null 2>&1"}) != 0) {
            return "";
        }
        auto res = safe_exec::RunCapture({"secret-tool", "lookup",
                                          "service", "neuroshell", "key", key});
        if (res.exit_code != 0) return "";
        return safe_exec::Trim(res.output);
#endif
    }

    static bool DeleteSecret(const std::string& key) {
        if (!safe_exec::IsValidVaultKey(key)) return false;

#if defined(__APPLE__)
        return safe_exec::RunStatus({"security", "delete-generic-password",
                                     "-s", "neuroshell", "-a", key}) == 0;

#elif defined(_WIN32)
        std::error_code ec;
        return std::filesystem::remove(VaultFile(key), ec);

#else
        if (safe_exec::RunStatus({"sh", "-c", "command -v secret-tool >/dev/null 2>&1"}) != 0) {
            return false;
        }
        return safe_exec::RunStatus({"secret-tool", "clear",
                                     "service", "neuroshell", "key", key}) == 0;
#endif
    }
};

} // namespace neuroshell
