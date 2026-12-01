#pragma once
// One runtime selection contract for installed bundles and source checkouts.
#include <filesystem>
#include <string>
#include <vector>
#include <cstdlib>
#include <stdexcept>
#include <fstream>
#include <random>
#include <cerrno>
#include <algorithm>
#if defined(_WIN32)
#include <windows.h>
#elif defined(__APPLE__)
#include <mach-o/dyld.h>
#include <unistd.h>
#else
#include <unistd.h>
#endif

namespace NeuroShell::Python {
namespace fs = std::filesystem;

inline std::string Utf8(const fs::path& path) {
    auto value = path.u8string();
    return std::string(value.begin(), value.end());
}

inline fs::path EnvironmentPath(const char* name) {
#if defined(_WIN32)
    std::wstring wide(name, name + std::char_traits<char>::length(name));
    const wchar_t* value = _wgetenv(wide.c_str());
    return value ? fs::path(value) : fs::path();
#else
    const char* value = std::getenv(name);
    return value ? fs::path(value) : fs::path();
#endif
}

inline fs::path VirtualEnvPython(const fs::path& directory) {
#if defined(_WIN32)
    return directory / ".venv" / "Scripts" / "python.exe";
#else
    return directory / ".venv" / "bin" / "python";
#endif
}

inline fs::path ExecutablePath() {
#if defined(_WIN32)
    std::vector<wchar_t> buffer(32768);
    DWORD count = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    if (!count || count >= buffer.size()) throw std::runtime_error("Cannot locate native executable");
    return fs::path(std::wstring(buffer.data(), count));
#elif defined(__APPLE__)
    uint32_t count = 0;
    _NSGetExecutablePath(nullptr, &count);
    std::vector<char> buffer(count);
    if (_NSGetExecutablePath(buffer.data(), &count)) throw std::runtime_error("Cannot locate native executable");
    return fs::weakly_canonical(buffer.data());
#else
    std::vector<char> buffer(32768);
    auto count = readlink("/proc/self/exe", buffer.data(), buffer.size());
    if (count <= 0 || static_cast<size_t>(count) >= buffer.size()) throw std::runtime_error("Cannot locate native executable");
    return fs::path(std::string(buffer.data(), static_cast<size_t>(count)));
#endif
}

struct Runtime {
    std::string executable;
    fs::path source_root;

    std::vector<std::string> Module(const std::string& module, const std::vector<std::string>& args = {}) const {
        std::vector<std::string> result{executable, "-I", "-B", "-X", "utf8"};
        if (source_root.empty()) {
            result.insert(result.end(), {"-m", module});
        } else {
            // -I excludes the caller's cwd/PYTHONPATH. Only a verified checkout
            // beside the host is added; paths and module names are argv data.
            result.insert(result.end(), {"-c",
                "import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module(sys.argv.pop(1),run_name='__main__',alter_sys=True)",
                Utf8(source_root), module});
        }
        result.insert(result.end(), args.begin(), args.end());
        return result;
    }
};

inline Runtime Resolve(const fs::path& host = ExecutablePath()) {
    Runtime runtime;
    fs::path directory = fs::absolute(host).parent_path();
#if defined(_WIN32)
    // A self-contained distribution must never fall back to an unrelated
    // Python installation, inherited source override, or ancestor checkout.
    const auto private_directory = directory / "runtime";
    if (fs::exists(private_directory)) {
        const auto private_python = private_directory / "python.exe";
        if (!fs::is_regular_file(private_python))
            throw std::runtime_error("Bundled Python runtime is missing; repair the application");
        runtime.executable = Utf8(private_python);
        return runtime;
    }
#endif
    for (int depth = 0; depth < 5; ++depth) {
        if (runtime.source_root.empty() && fs::is_regular_file(directory / "core" / "ipc_server.py") &&
            fs::is_regular_file(directory / "main.py") && fs::is_regular_file(directory / "pyproject.toml"))
            runtime.source_root = directory;
        if (directory == directory.parent_path()) break;
        directory = directory.parent_path();
    }
    if (auto path = EnvironmentPath("NEUROSHELL_PYTHON"); !path.empty()) {
        if (!path.is_absolute() || !fs::is_regular_file(path))
            throw std::runtime_error("NEUROSHELL_PYTHON must name an existing absolute Python executable");
        runtime.executable = Utf8(path);
    }
    if (auto path = EnvironmentPath("NEUROSHELL_ROOT"); !path.empty()) {
        if (!path.is_absolute() || !fs::is_regular_file(path / "core" / "ipc_server.py") ||
            !fs::is_regular_file(path / "main.py") || !fs::is_regular_file(path / "pyproject.toml"))
            throw std::runtime_error("NEUROSHELL_ROOT must name an absolute NeuroShell source checkout");
        runtime.source_root = path;
    }
    if (runtime.executable.empty()) {
        for (const auto& root : {fs::absolute(host).parent_path(), runtime.source_root}) {
            if (root.empty()) continue;
            auto candidate = VirtualEnvPython(root);
            if (fs::is_regular_file(candidate)) { runtime.executable = Utf8(candidate); break; }
        }
    }
    if (runtime.executable.empty()) {
        // Search absolute PATH entries only. CreateProcess/exec must never
        // choose a Python executable from the user's current project.
        const auto search = Utf8(EnvironmentPath("PATH"));
#if defined(_WIN32)
        constexpr char delimiter = ';';
        const char* binary = "python.exe";
#else
        constexpr char delimiter = ':';
        const char* binary = "python3";
#endif
        size_t start = 0;
        while (start <= search.size()) {
            const auto end = search.find(delimiter, start);
            auto entry = search.substr(start, end == std::string::npos ? end : end - start);
            if (entry.size() > 1 && entry.front() == '"' && entry.back() == '"') entry = entry.substr(1, entry.size() - 2);
            auto path = fs::u8path(entry);
            auto candidate = path / binary;
            if (path.is_absolute() && fs::is_regular_file(candidate)) {
                runtime.executable = Utf8(candidate); break;
            }
            if (end == std::string::npos) break;
            start = end + 1;
        }
    }
    if (runtime.executable.empty()) throw std::runtime_error("Python runtime not found; set NEUROSHELL_PYTHON to its absolute path");
    return runtime;
}

// Internal command syntax groups quotes but never expands shell expressions or
// consumes Windows path separators. This matches Python split_control_arguments.
inline std::vector<std::string> SplitArguments(const std::string& text) {
    std::vector<std::string> result;
    std::string current;
    char quote = 0;
    bool started = false;
    for (char character : text) {
        if (character == '\0' || character == '\r' || character == '\n')
            throw std::invalid_argument("Feature arguments must not contain NUL or newlines");
        if (quote) {
            if (character == quote) quote = 0;
            else current += character;
        } else if (character == '\'' || character == '"') {
            quote = character;
            started = true;
        } else if (character == ' ' || character == '\t') {
            if (started) { result.push_back(current); current.clear(); started = false; }
        } else { current += character; started = true; }
    }
    if (quote) throw std::invalid_argument("Unclosed quote in feature arguments");
    if (started) result.push_back(current);
    return result;
}

class InputFile {
    fs::path path_;
public:
    explicit InputFile(const std::string& content) {
        // The OS creates the file exclusively; concurrent terminal windows
        // never share a fixed filename or overwrite each other's input.
#if defined(_WIN32)
        std::random_device random;
        HANDLE file = INVALID_HANDLE_VALUE;
        for (int attempt = 0; attempt < 32; ++attempt) {
            path_ = fs::temp_directory_path() / (L"neuroshell-input-" + std::to_wstring(random()) +
                                               L"-" + std::to_wstring(random()) + L".tmp");
            file = CreateFileW(path_.c_str(), GENERIC_WRITE, FILE_SHARE_READ, nullptr,
                               CREATE_NEW, FILE_ATTRIBUTE_TEMPORARY, nullptr);
            if (file != INVALID_HANDLE_VALUE) break;
            if (GetLastError() != ERROR_FILE_EXISTS) throw std::runtime_error("Cannot create feature input file");
        }
        if (file == INVALID_HANDLE_VALUE) throw std::runtime_error("Cannot create feature input file");
        size_t written = 0;
        while (written < content.size()) {
            DWORD count = 0;
            DWORD chunk = static_cast<DWORD>(std::min<size_t>(content.size() - written, 1024 * 1024));
            if (!WriteFile(file, content.data() + written, chunk, &count, nullptr) || !count) break;
            written += count;
        }
        bool success = CloseHandle(file) && written == content.size();
#else
        auto pattern = (fs::temp_directory_path() / "neuroshell-input-XXXXXX").string();
        std::vector<char> name(pattern.begin(), pattern.end());
        name.push_back(0);
        int fd = mkstemp(name.data());
        if (fd < 0) throw std::runtime_error("Cannot create feature input file");
        path_ = name.data();
        size_t written = 0;
        while (written < content.size()) {
            auto count = write(fd, content.data() + written, content.size() - written);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) break;
            written += static_cast<size_t>(count);
        }
        bool success = close(fd) == 0 && written == content.size();
#endif
        if (!success) {
            std::error_code error; fs::remove(path_, error);
            throw std::runtime_error("Cannot write feature input file");
        }
    }
    InputFile(const InputFile&) = delete;
    InputFile& operator=(const InputFile&) = delete;
    ~InputFile() { std::error_code error; fs::remove(path_, error); }
    std::string Path() const { return Utf8(path_); }
};
} // namespace NeuroShell::Python
