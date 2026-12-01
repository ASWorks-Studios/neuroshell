// Transport regressions use private local endpoints and never execute commands.
#include "ipc_client.hpp"
#include <cstdio>
#include <thread>
#include <functional>

static int failures = 0;
#define CHECK(x) do { if (!(x)) { ++failures; std::printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

using NeuroShell::IPC::NeuroIPCClient;

static void TestResponseContracts() {
    const auto ready = NeuroIPCClient::DecodeStatus(R"({"jsonrpc":"2.0","id":17,"result":{"status":"ready","provider":"native","model":"local"}})");
    CHECK(ready.success && ready.status == "ready" && ready.model == "local");
    CHECK(!NeuroIPCClient::DecodeStatus("").success);
    for (const auto invalid : {
        R"({"jsonrpc":"2.0","id":16,"result":{"status":"ready","provider":"native","model":"m"}})",
        R"({"jsonrpc":"2.0","id":17,"result":{"status":"ready"}})",
        R"({"jsonrpc":"2.0","id":17,"result":{"status":"unknown"}})",
        R"({"jsonrpc":"2.0","id":17,"error":{},"result":{"status":"ready"}})",
        R"({"jsonrpc":"2.0","id":17,"result":{"status":true}})"}) CHECK(!NeuroIPCClient::DecodeStatus(invalid).success);
    const auto loading = NeuroIPCClient::DecodeStatus(R"({"jsonrpc":"2.0","id":17,"result":{"status":"unavailable","error":"Modules are still loading"}})");
    CHECK(loading.success && loading.status == "unavailable" && loading.error == "Modules are still loading");

    const std::string session = R"({"jsonrpc":"2.0","id":12,"result":{"protocol":1,"revision":3,"planning":false,"edition":"cyber","scope":{"targets":["127.0.0.0/8","::1"],"enabled":true,"strict":true}}})";
    auto sessionResult = NeuroIPCClient::DecodeSession(session);
    CHECK(sessionResult.success && sessionResult.edition == "cyber" && sessionResult.targets.size() == 2);
    for (const auto& invalid : {
        R"({"jsonrpc":"2.0","id":12,"result":{"protocol":1,"revision":0,"planning":false,"edition":"invalid","scope":{"targets":[],"enabled":true,"strict":true}}})",
        R"({"jsonrpc":"2.0","id":12,"result":{"protocol":1,"revision":0,"planning":false,"edition":"standard","scope":{"targets":[null],"enabled":true,"strict":true}}})",
        R"({"jsonrpc":"2.0","id":12,"result":{"protocol":1,"revision":0,"planning":false,"edition":"standard","scope":{"targets":[],"enabled":"true","strict":true}}})",
        R"({"jsonrpc":"2.0","id":12,"error":{"message":"failed"}})"}) {
        CHECK(!NeuroIPCClient::DecodeSession(invalid).success);
    }
    auto blockedScope = NeuroIPCClient::DecodeSession(R"({"jsonrpc":"2.0","id":13,"result":{"protocol":1,"revision":0,"planning":false,"edition":"cyber","scope":{"targets":[],"enabled":true,"strict":true},"allowed":false,"reason":"outside scope"}})", 13);
    CHECK(blockedScope.success && !blockedScope.allowed && blockedScope.reason == "outside scope");
    CHECK(!NeuroIPCClient::DecodeSession(session, 13).success);
    CHECK(NeuroIPCClient::DecodeReadiness(R"({"jsonrpc":"2.0","id":11,"result":{"protocol":1,"status":"loading"}})") == "loading");
    CHECK(NeuroIPCClient::DecodeReadiness(R"({"jsonrpc":"2.0","id":11,"result":{"protocol":1,"status":"ready"}})") == "ready");
    CHECK(NeuroIPCClient::DecodeReadiness(R"({"jsonrpc":"2.0","id":11,"error":{"code":-32601}})") == "unsupported");
    CHECK(NeuroIPCClient::DecodeReadiness(R"({"jsonrpc":"2.0","id":11,"result":{"protocol":1,"status":true}})") == "failed");
    CHECK(NeuroIPCClient::DecodeReadiness(R"({"jsonrpc":"2.0","id":10,"result":{"protocol":1,"status":"ready"}})") == "failed");
    CHECK(NeuroIPCClient::DecodeReadiness("") == "unavailable");
    const std::string settings = R"({"jsonrpc":"2.0","id":10,"result":{"protocol":1,"revision":2,"provider":"native","model":"neuroshell-coder-0.5b","providers":[{"id":"native","name":"Local","default_model":"neuroshell-coder-0.5b","needs_key":false}]}})";
    auto decodedSettings = NeuroIPCClient::DecodeSettings(settings);
    CHECK(decodedSettings.success && decodedSettings.revision == 2);
    CHECK(decodedSettings.providers.size() == 1 && !decodedSettings.providers[0].needsKey);
    for (auto invalid : {
            R"({"jsonrpc":"2.0","id":9,"result":{}})",
            R"({"jsonrpc":"2.0","id":10,"error":{"message":"stale revision"}})",
            R"({"jsonrpc":"2.0","id":10,"result":{"protocol":2,"revision":0,"provider":"native","model":"m","providers":[]}})",
            R"({"jsonrpc":"2.0","id":10,"result":{"protocol":1,"revision":-1,"provider":"native","model":"m","providers":[]}})",
            R"({"jsonrpc":"2.0","id":10,"result":{"protocol":1,"revision":0,"provider":"native","model":"m","providers":[null]}})",
            R"({"jsonrpc":"2.0","id":10,"result":{"protocol":1,"revision":0,"provider":"native","model":"m","providers":[{"id":"native","name":"Local","default_model":"m","needs_key":"false"}]}})",
            "{broken"}) {
        CHECK(!NeuroIPCClient::DecodeSettings(invalid).success);
    }
    auto slash = NeuroIPCClient::DecodeSlash(R"({"jsonrpc":"2.0","id":9,"result":{"handled":true,"output":""}})");
    CHECK(slash.success && slash.handled && slash.output.empty());
    slash = NeuroIPCClient::DecodeSlash(R"({"jsonrpc":"2.0","id":9,"result":{"handled":true,"output":"literal error text"}})");
    CHECK(slash.success && slash.output == "literal error text");
    slash = NeuroIPCClient::DecodeSlash(R"({"jsonrpc":"2.0","id":9,"result":{"handled":false,"output":""}})");
    CHECK(slash.success && !slash.handled);
    for (auto invalid : {
            R"({"jsonrpc":"2.0","id":8,"result":{"handled":true,"output":""}})",
            R"({"jsonrpc":"1.0","id":9,"result":{"handled":true,"output":""}})",
            R"({"jsonrpc":"2.0","id":9,"result":{"handled":"true","output":""}})",
            R"({"jsonrpc":"2.0","id":9,"result":{"handled":true,"output":0}})",
            R"({"jsonrpc":"2.0","id":9,"result":{"handled":true,"output":"","error":false}})",
            R"({"jsonrpc":"2.0","id":9,"error":{"message":"fixture failure"}})",
            R"({"jsonrpc":"2.0","id":9,"result":{"handled":true,"output":"","error":"fixture failure"}})",
            "{broken"}) {
        CHECK(!NeuroIPCClient::DecodeSlash(invalid).success);
    }
    const std::string response = R"({"jsonrpc":"2.0","id":2,"result":{"command":"echo 'error'","explanation":"contains \"error\" in text","risk_level":"SAFE","confidence":0.95,"needs_confirmation":false,"is_destructive":false,"shell":"bash","cwd":"/tmp"}})";
    CHECK(NeuroIPCClient::DecodeTranslation(response).success);
    CHECK(NeuroIPCClient::DecodeTranslation(response).command == "echo 'error'");
    const std::string responseWithMeta = R"({"jsonrpc":"2.0","id":2,"result":{"command":"gh pr list","explanation":"Lists PRs","risk_level":"SAFE","confidence":0.99,"needs_confirmation":false,"is_destructive":false,"shell":"powershell","cwd":"/tmp","source":"native_ai","latency_ms":8.4}})";
    const auto decodedMeta = NeuroIPCClient::DecodeTranslation(responseWithMeta);
    CHECK(decodedMeta.success && decodedMeta.source == "native_ai" && decodedMeta.latency_ms > 8.0 && !decodedMeta.is_multi_step);
    const std::string multiResp = R"({"jsonrpc":"2.0","id":2,"result":{"command":"mkdir work; touch work/notes.txt","explanation":"2 steps","risk_level":"CAUTION","confidence":0.84,"needs_confirmation":false,"is_destructive":false,"shell":"powershell","cwd":"/tmp","source":"local_slm_multi","latency_ms":120.5,"is_multi_step":true,"steps":[{"order":1,"command":"mkdir work","explanation":"Make folder","risk_level":"SAFE","is_destructive":false},{"order":2,"command":"touch work/notes.txt","explanation":"Make file","risk_level":"CAUTION","is_destructive":false}]}})";
    const auto decodedMulti = NeuroIPCClient::DecodeTranslation(multiResp);
    CHECK(decodedMulti.success && decodedMulti.is_multi_step && decodedMulti.needs_confirmation && decodedMulti.steps.size() == 2);
    auto multiBlocked = multiResp;
    multiBlocked.replace(multiBlocked.find("CAUTION"), 7, "BLOCKED");
    auto posStep = multiBlocked.rfind("CAUTION");
    multiBlocked.replace(posStep, 7, "BLOCKED");
    CHECK(!NeuroIPCClient::DecodeTranslation(multiBlocked).success);
    const auto decodedExplain = NeuroIPCClient::DecodeExplain(R"({"jsonrpc":"2.0","id":18,"result":{"explanation":"Lists top processes cleanly.","source":"explainer_lora","latency_ms":42.5}})");
    CHECK(decodedExplain.success && decodedExplain.source == "explainer_lora");
    const auto decodedAssess = NeuroIPCClient::DecodeAssess(R"({"jsonrpc":"2.0","id":20,"result":{"allowed":false,"risk_level":"BLOCKED","needs_confirmation":true,"is_destructive":true,"reason":"Blocked format"}})");
    CHECK(decodedAssess.success && !decodedAssess.allowed && decodedAssess.risk_level == "BLOCKED");
    CHECK(!NeuroIPCClient::DecodeTranslation(response.substr(0, response.size()-1)).success);
    auto wrongId = response;
    wrongId.replace(wrongId.find("\"id\":2"), 6, "\"id\":3");
    CHECK(!NeuroIPCClient::DecodeTranslation(wrongId).success);
    auto invalid = response;
    invalid.replace(invalid.find("0.95"), 4, "1e999");
    CHECK(!NeuroIPCClient::DecodeTranslation(invalid).success);
    invalid = response;
    invalid.replace(invalid.find("false"), 5, "\"false\"");
    CHECK(!NeuroIPCClient::DecodeTranslation(invalid).success);

    const std::string contradictoryScope = R"({"jsonrpc":"2.0","id":13,"result":{"protocol":1,"revision":0,"edition":"standard","planning":true,"scope":{"enabled":false,"strict":true,"targets":[]},"allowed":true,"reason":"invalid"}})";
    CHECK(!NeuroIPCClient::DecodeSession(contradictoryScope, 13).success);
    auto ordinaryScope = contradictoryScope;
    ordinaryScope.replace(ordinaryScope.find("\"planning\":true"), 15, "\"planning\":false");
    CHECK(NeuroIPCClient::DecodeSession(ordinaryScope, 13).success);

    const std::string plan = R"({"jsonrpc":"2.0","id":4,"result":{"plan_id":"p","task":"test","steps":[{"order":1,"command":"echo '[{hello}]'","description":"literal brackets","risk":"SAFE","needs_confirmation":true,"shell":"bash","cwd":"/tmp"}]}})";
    auto parsed = NeuroIPCClient::DecodeAgentPlan(plan);
    CHECK(parsed.success && parsed.steps.size() == 1);
    CHECK(parsed.steps[0].command == "echo '[{hello}]'");
    auto blocked = plan;
    blocked.replace(blocked.find("SAFE"), 4, "BLOCKED");
    CHECK(!NeuroIPCClient::DecodeAgentPlan(blocked).success);
}

#if defined(_WIN32)
static void WithServer(const std::function<void(HANDLE)>& handler,
                       const std::function<void(NeuroIPCClient&)>& test) {
    static int sequence = 0;
    std::wstring endpoint = L"\\\\.\\pipe\\neuroshell_native_test_" + std::to_wstring(GetCurrentProcessId()) + L"_" + std::to_wstring(++sequence);
    HANDLE pipe = CreateNamedPipeW(endpoint.c_str(), PIPE_ACCESS_DUPLEX,
        PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT, 1, 65536, 65536, 0, nullptr);
    CHECK(pipe != INVALID_HANDLE_VALUE);
    if (pipe == INVALID_HANDLE_VALUE) return;
    std::thread server([&] {
        if (ConnectNamedPipe(pipe, nullptr) || GetLastError() == ERROR_PIPE_CONNECTED) {
            char request[4096]; DWORD count = 0;
            if (ReadFile(pipe, request, sizeof(request), &count, nullptr)) handler(pipe);
        }
        DisconnectNamedPipe(pipe);
    });
    {
        NeuroIPCClient client(endpoint);
        test(client);
    }
    server.join();
    CloseHandle(pipe);
}

static void TestTransport() {
    WithServer([](HANDLE) { std::this_thread::sleep_for(std::chrono::milliseconds(300)); },
        [](NeuroIPCClient& client) {
            auto start = std::chrono::steady_clock::now();
            CHECK(client.SendRawRPC(R"({"jsonrpc":"2.0","method":"ping","id":1})", 100).empty());
            CHECK(std::chrono::steady_clock::now() - start < std::chrono::milliseconds(250));
        });
    std::string large = "{\"data\":\"" + std::string(200000, 'x') + "\"}";
    WithServer([&](HANDLE pipe) {
        DWORD count = 0;
        WriteFile(pipe, large.data(), static_cast<DWORD>(large.size()), &count, nullptr);
        // A fake server may flush while its healthy test client is reading.
        FlushFileBuffers(pipe);
    }, [&](NeuroIPCClient& client) {
        CHECK(client.SendRawRPC(R"({"jsonrpc":"2.0","method":"ping","id":1})", 1000) == large);
    });
}
#else
static void TestTransport() {
    std::string endpoint = "/tmp/neuroshell_ipc_test_" + std::to_string(getpid());
    int listener = socket(AF_UNIX, SOCK_STREAM, 0);
    sockaddr_un address{}; address.sun_family = AF_UNIX;
    std::strncpy(address.sun_path, endpoint.c_str(), sizeof(address.sun_path)-1);
    CHECK(bind(listener, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0);
    CHECK(listen(listener, 1) == 0);
    std::thread server([&] {
        int peer = accept(listener, nullptr, nullptr);
        char buffer[4096]; recv(peer, buffer, sizeof(buffer), 0);
        const char* partial = "{\"result\":\"partial";
        send(peer, partial, std::strlen(partial), 0);
        std::this_thread::sleep_for(std::chrono::milliseconds(300));
        close(peer);
    });
    NeuroIPCClient client(endpoint);
    auto start = std::chrono::steady_clock::now();
    CHECK(client.SendRawRPC(R"({"jsonrpc":"2.0","method":"ping","id":1})", 100).empty());
    CHECK(std::chrono::steady_clock::now() - start < std::chrono::milliseconds(250));
    server.join(); close(listener); unlink(endpoint.c_str());
}
#endif

int main(int argc, char** argv) {
    TestResponseContracts();
    if (!(argc == 2 && std::string(argv[1]) == "--contracts-only")) TestTransport();
    std::printf("IPC checks: %d failures\n", failures);
    return failures ? 1 : 0;
}
