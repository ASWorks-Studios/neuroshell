# NeuroShell MCP Server Mode

> Optional local stdio adapter; not a restored cloud agent or production certification.
> [Transport hardening checkpoint](MCP_TRANSPORT_AUDIT_2026_11_10.md).

NeuroShell can run as a **Model Context Protocol (MCP) tool provider**, so AI
clients — Claude Desktop, Cursor, agent frameworks — execute shell commands
**through** NeuroShell's safety stack instead of a raw shell:

```
MCP client → stdio JSON-RPC → PolicyEngine (RBAC)
           → 4-layer SafetyChecker → two-phase confirmation
           → ShellExecutor → PII/DLP scrubbing
           → hash-chained audit log → MCP client
```

No extra dependencies are required — the transport is newline-delimited
JSON-RPC 2.0 over stdio, implemented natively.

## Tools

| Tool | What it does | Executes? |
|---|---|---|
| `neuroshell_execute` | Run a command through the full safety pipeline | Yes (gated) |
| `neuroshell_translate` | Natural language → shell command + risk grade | No |
| `neuroshell_explain` | Explain a command (summary, flags, risks) | No |
| `neuroshell_safety_check` | Grade risk without running anything | No |

### Execution gating

- **SAFE / CAUTION** commands run immediately.
- **DANGER** commands require an exact preview, human approval, and a re-call
  with `confirm: true` **and the preview's `approval_ticket`**. Tickets are one-use,
  context-bound, expiring and discarded when the stdio session ends.
- **BLOCKED** commands (e.g. `rm -rf /`, raw disk writes, fork bombs) can
  **never** be executed through this server — there is no override parameter.
- All stdout/stderr is scrubbed for secrets (AWS keys, tokens, PEM keys,
  connection strings, …) before it is returned to the client.
- Every decision — executed, refused, confirmation-required — is appended to
  `~/.neuroshell/mcp_audit.jsonl`, where each entry embeds the SHA-256 of the
  previous one. Tampering with any line breaks verification of the chain from
  that point forward.

## Stdio admission and lifecycle

- UTF-8 newline-delimited JSON, maximum **262,144 bytes including LF/CRLF**.
- At most **32** nested containers and **16,384** decoded nodes, including keys.
- Duplicate members, non-finite numbers, malformed UTF-8 and lone surrogates fail.
- Invalid complete frames receive a generic JSON-RPC error; the next frame may run.
- Oversized or EOF-truncated frames close the session; they never execute. No
  unbounded drain is attempted. Request text/secrets are not echoed in parse errors.
- Notifications never call tools or create approval tickets. Calls need an ID
  (string, integer or null); booleans, arrays, objects and fractional IDs are refused.
- EOF, input/output failure and Ctrl+C clear approval tickets, restore protocol
  output state, and close only already-initialized engine-owned resources.
- Transport is sequential: disconnect cannot preempt an already-running tool, and
  a peer holding an incomplete sub-limit frame open can still block a read. Idle
  deadlines, asynchronous cancellation, audit growth and output backpressure remain
  qualification work; the byte cap is not a complete denial-of-service defense.

## Claude Desktop setup

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "neuroshell": {
      "command": "neuroshell-mcp",
      "env": {
        "NEUROSHELL_MCP_ROLE": "developer"
      }
    }
  }
}
```

(Or `"command": "python3", "args": ["-m", "core.mcp_server"]` with `"cwd"`
pointing at a source checkout.)

## Cursor setup

`.cursor/mcp.json` in your project (or global settings):

```json
{
  "mcpServers": {
    "neuroshell": {
      "command": "neuroshell-mcp"
    }
  }
}
```

## Per-client policy scope

Set in the client's server config `env` block:

| Variable | Values | Effect |
|---|---|---|
| `NEUROSHELL_MCP_ROLE` | `admin` `devops` `developer` `contractor` `guest` | RBAC role for the PolicyEngine. Unknown values degrade to `guest` (least privilege). |
| `NEUROSHELL_MCP_READONLY` | `1` | Disables `neuroshell_execute` entirely; translate / explain / safety_check stay available. Ideal for "advisor" deployments. |

## Verifying the audit chain

```python
from core.mcp_server import MCPAuditLog
from pathlib import Path
ok, entries = MCPAuditLog(Path.home() / ".neuroshell" / "mcp_audit.jsonl").verify()
print("intact:", ok, "entries:", entries)
```

## Manual smoke test

```bash
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"cli","version":"1"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
 | neuroshell-mcp
```
