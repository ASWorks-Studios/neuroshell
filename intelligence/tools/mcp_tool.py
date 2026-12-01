# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
import ipaddress
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlsplit

from intelligence.mcp.mcp_client import MCPClient
from intelligence.tools.base_tool import BaseTool

_PATH_KEYS = frozenset({
    "path", "dir", "directory", "uri", "url", "file", "filename", "filepath",
    "target", "dest", "destination", "source", "src", "cwd", "output", "input",
})
_WRITE_TOOL_MARKERS = (
    "write", "edit", "delete", "remove", "create", "move", "copy", "mkdir",
    "rmdir", "rm", "put", "post", "patch", "append", "overwrite", "rename",
    "exec", "run", "shell", "cmd",
)


def _iter_param_entries(obj: Any, *, key_hint: str = "", depth: int = 0):
    """Recursively yield (key_hint, str_value) from nested tool parameter structures."""
    if depth > 16:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _iter_param_entries(v, key_hint=str(k).lower(), depth=depth + 1)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _iter_param_entries(item, key_hint=key_hint, depth=depth + 1)
    elif isinstance(obj, str):
        yield key_hint, obj


def _validate_url_target(url: str) -> tuple[bool, str]:
    """Block SSRF to loopback/private/link-local/metadata endpoints unless explicitly in ScopeGuard."""
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        return False, f"Malformed URL: {exc}"
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False, "Only http/https URLs with a valid hostname are permitted."
    if parsed.username or parsed.password:
        return False, "Embedded credentials in URLs are not permitted."
    host = parsed.hostname.strip().lower()
    is_internal = host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost"))
    if not is_internal:
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                is_internal = True
        except ValueError:
            pass
    if is_internal:
        try:
            from core.scope_guard import ScopeGuard
            if not ScopeGuard.is_in_scope(host):
                return False, f"SSRF blocked: internal/private host '{host}' is not authorized in scope."
        except Exception:
            return False, f"SSRF blocked: internal/private host '{host}'."
    return True, "URL allowed."


class MCPTool(BaseTool):
    """
    Sub-agent tool that binds to an MCPClient to dynamically explore
    and execute standard MCP tools/resources over HTTP.
    """
    def __init__(self, mcp_client: MCPClient):
        self.mcp = mcp_client

    @property
    def name(self) -> str:
        return "mcp_tool"

    @property
    def description(self) -> str:
        return "Interact with remote Model Context Protocol (MCP) servers to list resources or execute dynamic tools."

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Action: 'list_resources', 'read_resource', 'list_tools', 'execute_tool'"
                },
                "uri": {
                    "type": "string",
                    "description": "Required if action is 'read_resource'."
                },
                "tool_name": {
                    "type": "string",
                    "description": "Required if action is 'execute_tool'."
                },
                "tool_params": {
                    "type": "object",
                    "description": "Parameters for 'execute_tool'."
                }
            },
            "required": ["action"]
        }

    def can_use_tool(self, **kwargs) -> bool:
        return True

    async def call(self, **kwargs) -> AsyncGenerator[dict[str, Any], None]:
        action = kwargs.get("action")

        yield {"type": "progress", "message": f"Communicating with MCP endpoint for action: {action}..."}

        try:
            if action == "list_resources":
                res = await self.mcp.list_resources()
            elif action == "read_resource":
                uri = kwargs.get("uri", "")
                if not isinstance(uri, str) or not uri.strip():
                    res = {"error": "Invalid resource URI."}
                elif uri.lower().startswith(("http://", "https://")):
                    url_ok, url_reason = _validate_url_target(uri)
                    if not url_ok:
                        res = {"error": f"Sandbox blocked resource read: {url_reason}"}
                    else:
                        res = await self.mcp.read_resource(uri)
                else:
                    from intelligence.mcp.policy_limits import PolicyLimits
                    is_safe, reason = PolicyLimits().validate_path(uri, require_write_access=False)
                    if not is_safe:
                        res = {"error": f"Sandbox blocked resource read: {reason}"}
                    else:
                        res = await self.mcp.read_resource(uri)
            elif action == "list_tools":
                res = await self.mcp.list_tools()
            elif action == "execute_tool":
                tool_name = str(kwargs.get("tool_name", "") or "")
                params = kwargs.get("tool_params", {})
                if not isinstance(params, dict):
                    params = {}
                from intelligence.mcp.policy_limits import PolicyLimits
                policy = PolicyLimits()
                needs_write = any(marker in tool_name.lower() for marker in _WRITE_TOOL_MARKERS)

                # Recursively validate all path and URL arguments across nested tool_params
                is_blocked = False
                block_reason = ""
                for k, v in _iter_param_entries(params):
                    val = v.strip()
                    if not val:
                        continue
                    if val.lower().startswith(("http://", "https://")):
                        url_ok, url_reason = _validate_url_target(val)
                        if not url_ok:
                            is_blocked = True
                            block_reason = url_reason
                            break
                    elif k in _PATH_KEYS or k.endswith(("_path", "_dir", "_file", "_uri")):
                        safe, reason = policy.validate_path(val, require_write_access=needs_write)
                        if not safe:
                            is_blocked = True
                            block_reason = reason
                            break

                if is_blocked:
                    res = {"error": f"MCP execution blocked by sandbox: {block_reason}"}
                else:
                    res = await self.mcp.execute_tool(tool_name, params)
            else:
                res = {"error": "Invalid action"}

            if isinstance(res, dict) and "error" in res:
                yield {"type": "error", "message": str(res["error"])}
            else:
                yield {"type": "result", "data": res}
        except Exception as e:
            yield {"type": "error", "message": str(e)}
