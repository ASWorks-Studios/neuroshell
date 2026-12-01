// Exercise real PTYs and native Python runtime contracts independently of UI construction.
#include "pty_host.hpp"
#include "python_runtime.hpp"
#include <fstream>
namespace fs = std::filesystem;
static int failures = 0;
static void check(bool ok, const std::string& message) {
    if (!ok) { ++failures; std::cerr << "FAIL: " << message << '\n'; }
}

int main() {
    {
        NeuroShell::PTY::PseudoTerminalHost invalid;
        check(!invalid.Spawn(std::string("echo safe\0ignored", 17), 80, 24), "NUL command rejected before process creation");
        check(!invalid.SpawnArgv({"unused"}, 0, 24), "invalid dimensions rejected before process creation");
        const std::vector<std::string> empty;
        check(!invalid.Spawn("", 80, 24, &empty), "empty argv rejected");
    }
#if defined(_WIN32)
    {
        wchar_t pending = 0;
        KEY_EVENT_RECORD key{}; key.bKeyDown = TRUE; key.wRepeatCount = 2;
        key.uChar.UnicodeChar = L'é';
        check(NeuroShell::PTY::PseudoTerminalHost::EncodeKey(key, pending) == "éé", "Unicode key repeat reaches PTY as UTF-8");
        key.wRepeatCount = 1; key.uChar.UnicodeChar = 0; key.wVirtualKeyCode = VK_UP;
        check(NeuroShell::PTY::PseudoTerminalHost::EncodeKey(key, pending) == "\x1b[A", "arrow keys reach Python pager");
        key.uChar.UnicodeChar = 0xD83D;
        check(NeuroShell::PTY::PseudoTerminalHost::EncodeKey(key, pending).empty(), "surrogate waits for complete codepoint");
        key.uChar.UnicodeChar = 0xDE80;
        check(NeuroShell::PTY::PseudoTerminalHost::EncodeKey(key, pending) == "🚀", "surrogate pairs reach PTY as one codepoint");
        key.uChar.UnicodeChar = L'€'; key.dwControlKeyState = RIGHT_ALT_PRESSED | LEFT_CTRL_PRESSED;
        check(NeuroShell::PTY::PseudoTerminalHost::EncodeKey(key, pending) == "€", "AltGr text is not converted to an escape shortcut");
    }
#endif
    using namespace NeuroShell::Python;
    check(SplitArguments(R"(  "C:\Project Notes\a.txt" '' 'two words' literal;$(value)  )") ==
          std::vector<std::string>{R"(C:\Project Notes\a.txt)", "", "two words", "literal;$(value)"},
          "feature arguments preserve literal paths and empty values");
    for (const auto& invalid : {std::string("'unclosed"), std::string("one\ntwo"), std::string("a\0b", 3)}) {
        bool rejected = false;
        try { SplitArguments(invalid); } catch (const std::invalid_argument&) { rejected = true; }
        check(rejected, "invalid feature syntax cannot be truncated or executed");
    }
    std::string inputPath;
    {
        InputFile first("first\nनमस्ते"), second("second");
        inputPath = first.Path();
        check(first.Path() != second.Path(), "simultaneous transforms own separate files");
        std::ifstream file(fs::u8path(first.Path()), std::ios::binary);
        std::string data((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
        check(data == "first\nनमस्ते", "transform input bytes are exact");
    }
    check(!fs::exists(fs::u8path(inputPath)), "transform files are cleaned after use");
    {
        NeuroShell::PTY::PseudoTerminalHost pty;
        InputFile argumentsFile("");
        const std::vector<std::string> args{Resolve().executable, "-I", "-X", "utf8", "-c",
            "import json,sys; from pathlib import Path; Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:],ensure_ascii=False),encoding='utf-8'); print('PTY_READY',flush=True); value=input(); print('PTY_INPUT='+value); sys.exit(7)",
            argumentsFile.Path(), "two  spaces", "it's literal", "$(literal);%PATH%", "नमस्ते café", ""};
        bool spawned = pty.SpawnArgv(args, 160, 30);
        check(spawned, "PTY spawns literal Python argv");
        if (spawned) {
            std::string output;
            bool sent = false;
            std::thread reader([&] {
                pty.StreamOutput([&](const char* bytes, size_t count) {
                    output.append(bytes, count);
                    if (!sent && output.find("PTY_READY") != std::string::npos) {
                        sent = true;
                        pty.WriteInput("interactive café\r");
                    }
                });
            });
            const int status = pty.WaitForExit();
            reader.join();
            if (status != 7) std::cerr << "Captured PTY output: " << output << "\n";
            check(status == 7, "PTY preserves child exit status");
            check(output.find("PTY_INPUT=interactive café") != std::string::npos, "PTY accepts interactive Unicode input");
            // ConPTY can encode repeated spaces as cursor motion. Validate
            // the child's received argv separately from its screen rendering.
            std::ifstream file(fs::u8path(argumentsFile.Path()), std::ios::binary);
            std::string received((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
            check(received == R"(["two  spaces", "it's literal", "$(literal);%PATH%", "नमस्ते café", ""])",
                  "PTY argv cannot expand expressions or corrupt Unicode");
        }
    }
    return failures ? 1 : 0;
}
