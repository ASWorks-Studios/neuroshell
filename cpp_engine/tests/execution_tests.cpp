// Exercise the actual launcher paths without constructing the interactive host.
#define main neuroshell_embedded_entry
#include "../launcher/main.cpp"
#undef main

static int failures = 0;
static void check(bool ok, const std::string& message) {
    if (!ok) { ++failures; std::cerr << "FAIL: " << message << '\n'; }
}

static int cli(std::vector<std::string> args) {
    std::vector<char*> argv;
    for (auto& arg : args) argv.push_back(arg.data());
    return NeuroShellMain(static_cast<int>(argv.size()), argv.data());
}

int main() {
    const auto oldEndpoint = std::string(std::getenv("NEUROSHELL_IPC_ENDPOINT") ? std::getenv("NEUROSHELL_IPC_ENDPOINT") : "");
#if defined(_WIN32)
    _putenv_s("NEUROSHELL_IPC_ENDPOINT", "invalid-offline-test-endpoint");
#else
    setenv("NEUROSHELL_IPC_ENDPOINT", "/nonexistent/neuroshell-offline.sock", 1);
#endif
    {
        EnterpriseTerminalHost offline(false);
        std::ostringstream info, errors;
        auto oldOut = std::cout.rdbuf(info.rdbuf());
        auto oldErr = std::cerr.rdbuf(errors.rdbuf());
        for (const auto command : {"/", "/?", "/help", " HELP ", "run", "/run"}) offline.ExecuteCommand(command, false);
        check(info.str().find("Command Reference") != std::string::npos, "offline help renders");
        check(info.str().find("Polyglot Code Runner") != std::string::npos, "offline runner usage renders");
        for (const auto command : {"/api", "/api start", "api start", "start api", "api stop", "stop api",
                                   "api status", "api restart", "restart api", " API\tSTART --port 9999 "}) {
            check(EnterpriseTerminalHost::IsRetiredAuxiliaryAPI(command), "auxiliary API aliases agree");
            const auto oldSize = errors.str().size();
            offline.ExecuteCommand(command, false);
            check(errors.str().size() == oldSize, "retired API does not ask offline session authority");
        }
        for (const auto command : {"/api-key", "api-key", "api.py", "api start.sh", "start api.py", "start api-client",
                                   "curl http://127.0.0.1:9876", "python api.py", "npm run api", "echo \"api start\"", "/api/v1"}) {
            check(!EnterpriseTerminalHost::IsRetiredAuxiliaryAPI(command), "ordinary developer tools not retired");
        }
        check(info.str().find("auxiliary HTTP API is retired") != std::string::npos, "offline API retirement renders");

        for (const auto command : {"schedule", "/schedule", "/workflow", "schedule every day at 9 run tests",
                                   "every day at 2pm echo X", "every monday at 25:99 echo X", "every 0 minutes echo X",
                                   "EVERY\t15\tMINUTES echo X", "/workflow status"}) {
            check(EnterpriseTerminalHost::IsRetiredSchedule(command), "scheduler aliases agree");
            const auto oldSize = errors.str().size();
            offline.ExecuteCommand(command, false);
            check(errors.str().size() == oldSize, "retired scheduler never consults unavailable authority");
        }
        for (const auto command : {"crontab -l", "schtasks /query", "systemctl --user list-timers", "at 09:00",
                                   "python schedule.py", "npm run schedule", "schedule.py", "/schedule.sh", "every --help",
                                   "echo \"every day at 9\"", "run schedule.py", "every 5m echo X"}) {
            check(!EnterpriseTerminalHost::IsRetiredSchedule(command), "explicit scheduler tools stay available");
        }
        check(info.str().find("Natural-language scheduling is retired") != std::string::npos, "offline scheduler retirement renders");
        for (const auto command : {"/plugins", "/plugin load demo", " /PLUGINS\ttrust demo "}) {
            check(EnterpriseTerminalHost::IsRetiredPythonPlugin(command), "legacy Python plugin command retires");
            const auto oldSize = errors.str().size();
            offline.ExecuteCommand(command, false);
            check(errors.str().size() == oldSize, "retired Python plugins do not consult unavailable authority");
        }
        for (const auto command : {"plugins", "plugin --help", "python plugin.py", "npm run plugins",
                                   "neuroshell-plugin list", "/plugins.py", "echo \"/plugins load demo\""}) {
            check(!EnterpriseTerminalHost::IsRetiredPythonPlugin(command), "literal/plugin WASM tools remain available");
        }
        check(info.str().find("Legacy Python plugins are retired") != std::string::npos, "offline plugin retirement renders");
        check(!offline.ShowLocalInformation("status"), "offline status is not healthy");
        check(info.str().find("execution remains blocked") != std::string::npos, "offline status explains safety boundary");
        offline.ExecuteCommand("echo offline-must-not-run", false);
        check(errors.str().find("command not executed") != std::string::npos, "execution fails closed without authority");
        std::cout.rdbuf(oldOut); std::cerr.rdbuf(oldErr);
    }
#if defined(_WIN32)
    _putenv_s("NEUROSHELL_IPC_ENDPOINT", oldEndpoint.c_str());
#else
    setenv("NEUROSHELL_IPC_ENDPOINT", oldEndpoint.c_str(), 1);
#endif

    for (const auto& shortcut : {"z desk", "Z desk", "z\tdesk", "goto Documents", "mark work", "bm work", "f source",
            "mk notes.txt", "run missing.py", "run \"two words.py\" --flag", "/", "/run sample.py", "/help",
            "GO\tTO desk", "jump to \"two words\"", "find dir source"}) {
        check(!EnterpriseTerminalHost::IsNaturalLanguageQuery(shortcut), std::string("shortcut avoids translation: ") + shortcut);
    }
    {
        const auto previous = fs::current_path();
        const auto root = PlatformFS::GetHomeDir() / "routing-fixture";
        fs::create_directories(root / "Desktop" / "nested");
        fs::create_directories(root / "two words");
        fs::create_directories(root / "Desktop" / "tests");
        fs::current_path(root / "Desktop" / "nested");
        EnterpriseTerminalHost terminal(false);
        std::ostringstream output;
        auto original = std::cout.rdbuf(output.rdbuf());
        const auto jumpStart = std::chrono::steady_clock::now();
        terminal.ExecuteCommand("  Z\tdesk  ", false);
        const auto jumpMs = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - jumpStart).count();
        check(fs::equivalent(fs::current_path(), root / "Desktop"), "z desk reaches actual directory without a translator");
        terminal.ExecuteCommand("mark work", false);
        terminal.ExecuteCommand("z back", false);
        check(fs::equivalent(fs::current_path(), root / "Desktop" / "nested"), "z back restores previous cwd");
        terminal.ExecuteCommand("bm work", false);
        check(fs::equivalent(fs::current_path(), root / "Desktop"), "bookmark dispatch does not require a model");
        terminal.ExecuteCommand("cd nested", false);
        check(fs::equivalent(fs::current_path(), root / "Desktop" / "nested"), "cd enters an existing directory");
        terminal.ExecuteCommand("cd no-such-fixture-directory", false);
        terminal.ExecuteCommand("cd -", false);
        check(fs::equivalent(fs::current_path(), root / "Desktop"), "failed cd preserves previous directory for cd -");
        terminal.ExecuteCommand("cd -", false);
        check(fs::equivalent(fs::current_path(), root / "Desktop" / "nested"), "cd - toggles between successful directories");
        terminal.ExecuteCommand("cd ..", false);
        terminal.ExecuteCommand("run", false);
        std::ofstream script(root / "Desktop" / "two words.py");
        script << "import pathlib,sys\npathlib.Path('argv-result.txt').write_text('|'.join(sys.argv[1:]), encoding='utf-8')\n";
        script.close();
        terminal.ExecuteCommand(R"nsh(run "two words.py" "two words" "literal&value" "$(literal)" "")nsh", false);
        std::ifstream received(root / "Desktop" / "argv-result.txt");
        std::string receivedArgs((std::istreambuf_iterator<char>(received)), std::istreambuf_iterator<char>());
        check(receivedArgs == "two words|literal&value|$(literal)|", "native runner preserves quoted and empty literal argv");
        check(EnterpriseTerminalHost::IsNaturalLanguageQuery("run tests with coverage in XML"),
              "existing tests directory cannot truncate English constraints");
        terminal.ExecuteCommand("GO\tTO \"../two words\"", false);
        check(fs::equivalent(fs::current_path(), root / "two words"), "quoted navigation alias reaches local handler");
        terminal.ExecuteCommand("jump to ../Desktop", false);
        terminal.ExecuteCommand("/", false);
        for (const auto& command : {"scrape https://example.invalid", "/harvest https://example.invalid", "RAG find", "kb query", "cve query"}) {
            terminal.ExecuteCommand(command, false);
        }
        check(output.str().find("knowledge base") == std::string::npos, "help never advertises retired RAG service");
        for (const auto& feature : {"scrape", "harvest", "rag"}) {
            auto retired = RunPythonFeature(feature, {"https://example.invalid"}, true);
            check(retired.exitCode == 2 && retired.output.find("retired") != std::string::npos,
                  "retired native feature fails without starting Python or network");
        }

        for (const auto& directive : {"@ai summarize", "@fix", "@explain", "@agent act"}) {
            terminal.ExecuteCommand(std::string("echo should-not-run > retired-pipe-marker.txt | ") + directive, false);
            check(!fs::exists("retired-pipe-marker.txt"), "retired AI pipe never executes upstream");
        }
        for (const auto& retired : {"/payload python", "/listener start 4444", "/stager start", "/target add 192.0.2.1", "scan 192.0.2.1", "/report"}) {
            terminal.ExecuteCommand(retired, false);
        }
        check(output.str().find("Cyber automation is retired") != std::string::npos, "cyber automation rejects without execution");
        for (const auto& query : {"scan ports on 192.0.2.1", "detect service versions on 192.0.2.1", "fuzz directories on example.test"}) {
            check(terminal.ResolveNativeCyberOrNetworkIntent(query) == "/cyber", "retired native intent cannot generate a scan command");
        }
        terminal.ExecuteCommand("scope show", false);
        check(output.str().find("Scope guard") != std::string::npos, "shared scope display survives retirement");
        check(output.str().find("Switch between Cyber & Developer editions") == std::string::npos, "help does not advertise retired editions");
        terminal.ExecuteCommand("@agent create something", false);
        terminal.ExecuteCommand("@swarm create something", false);
        check(output.str().find("Generative AI pipes are retired") != std::string::npos, "retired AI pipes explain unavailability");
        check(output.str().find("Agent and swarm features are retired") != std::string::npos, "agent retirement is explicit");
        check(output.str().find("Autonomous multi-step agent planner") == std::string::npos, "help does not advertise retired agents");

        terminal.ExecuteCommand("z no-such-fixture-directory", false);
        std::cout.rdbuf(original);
        std::cout << "Model-free z desk dispatch: " << jumpMs << " ms\n";
        check(output.str().find("Resolving:") == std::string::npos, "shortcuts never reach English resolution");
        check(output.str().find("Translating:") == std::string::npos, "shortcuts never reach model translation");
        check(output.str().find("Polyglot Code Runner") != std::string::npos, "bare run shows runner usage");
        check(output.str().find("Command Reference") != std::string::npos, "bare slash shows native command reference");
        check(output.str().find("not found") != std::string::npos, "missing jump reports a directory error");
        SmartDirectoryJumper jumper;
        check(jumper.Jump("../two words", (root / "Desktop").string()) == (root / "two words").string(), "relative paths preserve spaces");
        fs::current_path(previous);
    }
    {
        NeuroShell::IPC::NeuroIPCClient authority;
        check(EnterpriseTerminalHost::UpdateCheckAllowed(), "standard session permits release lookup");
        check(authority.Session("cyber").success, "switch private test authority to cyber");
        check(!EnterpriseTerminalHost::UpdateCheckAllowed(), "cyber scope refuses automatic release lookup");
        check(authority.Session("standard").success, "restore standard session");
        auto planning = authority.SendRawRPC(R"({"jsonrpc":"2.0","id":12,"method":"session","params":{"planning":true}})", 5000);
        check(NeuroShell::IPC::NeuroIPCClient::DecodeSession(planning).success, "start planning in private test authority");
        check(!EnterpriseTerminalHost::UpdateCheckAllowed(), "planning refuses automatic release lookup");
        auto finished = authority.SendRawRPC(R"({"jsonrpc":"2.0","id":12,"method":"session","params":{"planning":false}})", 5000);
        check(NeuroShell::IPC::NeuroIPCClient::DecodeSession(finished).success, "finish planning in private test authority");
        check(EnterpriseTerminalHost::UpdateCheckAllowed(), "release lookup resumes after planning");
    }
    for (const auto& text : {"explain Get-Process -Name python", "create file \"a;b.txt\"",
            "find files in /tmp", "please echo hello | cat", "run tests with coverage in XML",
            "tell me what git reset --hard does", "start the server on port 9876",
            "find pdf files larger than 25 mb", "find what process is using port 8080 and kill it",
            "find recently modified files", "kill port 8080", "kill process using port 8080",
            "test connection to localhost port 5432", "test internet connection",
            "start docker service", "start service nginx", "erase everything except blocked.txt",
            "sort lines in notes.txt",
            "read file \"Quarter  Two.txt\"", "copy \"café.txt\" to \"Copy Notes.txt\"",
            "move source.txt to destination.txt after I confirm", "rename a.txt to b.txt in dry-run mode",
            "run script.py after I confirm", "go to Desktop if it exists", "jump to Desktop and then delete logs"}) {
        check(EnterpriseTerminalHost::IsNaturalLanguageQuery(text), std::string("English routing: ") + text);
    }
    for (const auto& text : {"Get-Process -Name python", "echo 'a;b'", "git status --short",
            "printf '%s' 'hello'", "$x = 1; Write-Output $x", "./tool --flag", "if true; then echo ok; fi",
            "find . -name '*.txt'", "find src -name '*.cpp'", "find /i \"err\" app.log",
            "kill -9 1234", "kill 4242", "test -f app.py", "start notepad", "del file.txt", "sort -u notes.txt",
            "Sort-Object -Property Name", "Import-Module Example", "FOO=bar env", "unset FOO",
            "read -r variable", "copy /Y source.txt destination.txt", "copy \"path to file\" target.txt"}) {
        check(EnterpriseTerminalHost::IsExplicitShellCommand(text), std::string("Shell routing: ") + text);
    }
    std::vector<std::string> shells;
#if defined(NEUROSHELL_PLATFORM_WINDOWS)
    shells = {"powershell", "cmd"};
    if (EnterpriseTerminalHost::IsBinaryOnPathOrCwd("pwsh")) shells.push_back("pwsh");
    if (fs::exists("C:/Program Files/Git/bin/bash.exe")) shells.push_back("C:/Program Files/Git/bin/bash.exe");
#else
    shells = {"/bin/sh", "/bin/bash"};
    if (fs::exists("/usr/bin/zsh")) shells.push_back("/usr/bin/zsh");
#endif
    for (const auto& shell : shells) {
        const auto dialect = PlatformProcessRunner::ShellName(shell);
        const bool ps = dialect == "powershell" || dialect == "pwsh";
        const bool cmd = dialect == "cmd";
        const std::string script = ps ? "Write-Output 'a;b'; Write-Output 'नमस्ते café'" :
            cmd ? "echo a;b & echo literal" : "printf '%s\\n' 'a;b' 'नमस्ते café'";
        auto result = PlatformProcessRunner::Execute(script, nullptr, nullptr, true, shell);
        check(result.exitCode == 0, shell + " successful script");
        check(result.output.find("a;b") != std::string::npos, shell + " literal semicolon");
        if (ps) {
            check(result.output.find("#< CLIXML") == std::string::npos, shell + " plain progress stream");
            auto failure = PlatformProcessRunner::Execute(
                "Write-Progress -Activity fixture -PercentComplete 50; Write-Error 'fixture failure'",
                nullptr, nullptr, true, shell);
            check(failure.exitCode == 1 && failure.output.find("fixture failure") != std::string::npos,
                  shell + " preserves error status and text");
            check(failure.output.find("#< CLIXML") == std::string::npos, shell + " plain error stream");
            auto quotes = PlatformProcessRunner::Execute(
                "Write-Output 'single\"double'; Write-Output \"double`\"quote\"", nullptr, nullptr, true, shell);
            check(quotes.exitCode == 0 && quotes.output.find("single\"double") != std::string::npos &&
                  quotes.output.find("double\"quote") != std::string::npos, shell + " preserves embedded quotes");
            auto literalXml = PlatformProcessRunner::Execute(
                "Write-Output '#< CLIXML'; Write-Output '<Objs><S>literal</S></Objs>'", nullptr, nullptr, true, shell);
            check(literalXml.exitCode == 0 && literalXml.output.find("<Objs><S>literal</S></Objs>") != std::string::npos,
                  shell + " preserves literal XML output");
        }
        const std::string multiline = ps ? "Write-Output alpha\nWrite-Output beta" :
            cmd ? "@echo off\necho alpha\necho beta" : "printf 'alpha\\n'\nprintf 'beta\\n'";
        auto lines = PlatformProcessRunner::Execute(multiline, nullptr, nullptr, true, shell);
        check(lines.exitCode == 0 && lines.output.find("alpha") != std::string::npos &&
              lines.output.find("beta") != std::string::npos, shell + " executes every script line");
        if (!cmd) check(result.output.find("नमस्ते café") != std::string::npos, shell + " Unicode output");
        const std::string exit = cmd ? "exit /b 7" : "exit 7";
        check(PlatformProcessRunner::Execute(exit, nullptr, nullptr, true, shell).exitCode == 7, shell + " exit code");
        check(cli({"neuroshell", "--shell", shell, "-c", script}) == 0, shell + " CLI whole script");
        check(cli({"neuroshell", "--shell", shell, "-c", exit}) == 7, shell + " CLI exit code");
    }
    check(cli({"neuroshell", "-c"}) == 2, "missing script must fail");
    check(cli({"neuroshell", "-c", "z desk"}) == 2, "batch shortcuts give usage without model or shell fallback");
    check(cli({"neuroshell", "--shell"}) == 2, "missing shell must fail");
    const auto rejectedOptionsStart = std::chrono::steady_clock::now();
    for (const auto option : {"--features", "--unknown-option", "-unknown"}) {
        check(cli({"neuroshell", option}) == 2, std::string(option) + " must fail before interactive startup");
        check(cli({"neuroshell", option, "-c", "echo must-not-run"}) == 2,
              std::string(option) + " before -c must not execute the script");
    }
    check(cli({"neuroshell", "--help", "--unknown-option"}) == 2, "unknown option after help must fail");
    check(cli({"neuroshell", "--shell", shells.front()}) == 2, "shell without command must fail");
    check(std::chrono::steady_clock::now() - rejectedOptionsStart < std::chrono::seconds(2),
          "invalid CLI arguments must be bounded without daemon startup");
    check(cli({"neuroshell", "--shell", shells.front(), "-c", "echo --features"}) == 0,
          "option-like text after -c remains script text");
    check(cli({"neuroshell", "--version"}) == 0, "supported version option remains available");
    check(PlatformProcessRunner::Execute("echo x", nullptr, nullptr, true, "/missing/neuroshell-shell").exitCode == 127,
          "missing shell cannot fall back to another interpreter");
    check(PlatformProcessRunner::Execute(std::string("echo a\0echo b", 13), nullptr, nullptr, true, shells.front()).exitCode == 2,
          "NUL cannot silently truncate a script");
    std::cout << "Native execution checks: " << (failures ? "FAILED" : "passed") << '\n';
    return failures ? 1 : 0;
}
