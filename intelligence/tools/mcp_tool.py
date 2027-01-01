# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
import ipaddress
import re
import socket
from collections.abc import AsyncGenerator
from pathlib import Path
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
_SENSITIVE_PATH_SEGMENTS = frozenset({
    ".neuroshell", ".kube", ".ssh", ".aws", ".gnupg", ".docker",
    ".git", ".git-credentials", ".netrc", ".env",
})
_MAX_PARAM_DEPTH = 16
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def _iter_param_entries(obj: Any, *, key_hint: str = "", depth: int = 0):
    """Recursively yield (key_hint, str_value) from nested tool parameter structures.

    Fails closed by raising ValueError if nesting exceeds _MAX_PARAM_DEPTH.
    """
    if depth > _MAX_PARAM_DEPTH:
        raise ValueError(f"MCP tool parameters exceed maximum nesting depth ({_MAX_PARAM_DEPTH}).")
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _iter_param_entries(v, key_hint=str(k).lower(), depth=depth + 1)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _iter_param_entries(item, key_hint=key_hint, depth=depth + 1)
    elif isinstance(obj, str):
        yield key_hint, obj


def _parse_ipv4_nonstandard(host: str) -> ipaddress.IPv4Address | None:
    """Parse decimal, hex, octal, and shorthand IPv4 host encodings (inet_aton rules)."""
    parts = host.split(".")
    if not (1 <= len(parts) <= 4):
        return None
    nums: list[int] = []
    for part in parts:
        if not part:
            return None
        low = part.lower()
        try:
            if low.startswith("0x"):
                val = int(low, 16)
            elif len(low) > 1 and low.startswith("0"):
                if not all(c in "01234567" for c in low):
                    return None
                val = int(low, 8)
            elif low.isdigit():
                val = int(low, 10)
            else:
                return None
        except ValueError:
            return None
        if val < 0:
            return None
        nums.append(val)

    try:
        if len(nums) == 1:
            if nums[0] > 0xFFFFFFFF:
                return None
            return ipaddress.IPv4Address(nums[0])
        if len(nums) == 2:
            if nums[0] > 0xFF or nums[1] > 0xFFFFFF:
                return None
            return ipaddress.IPv4Address((nums[0] << 24) | nums[1])
        if len(nums) == 3:
            if nums[0] > 0xFF or nums[1] > 0xFF or nums[2] > 0xFFFF:
                return None
            return ipaddress.IPv4Address((nums[0] << 24) | (nums[1] << 16) | nums[2])
        if any(n > 0xFF for n in nums):
            return None
        return ipaddress.IPv4Address((nums[0] << 24) | (nums[1] << 16) | (nums[2] << 8) | nums[3])
    except ValueError:
        return None


def _parse_ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = host.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return _parse_ipv4_nonstandard(cleaned)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        if _is_disallowed_ip(ip.ipv4_mapped):
            return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )


def _has_sensitive_path_segment(raw_path: str) -> str | None:
    """Detect protected dotfiles/directories (.neuroshell, .kube, .ssh, .aws, etc.)."""
    candidates = [Path(raw_path)]
    try:
        candidates.append(Path(raw_path).expanduser().resolve())
    except Exception:
        pass
    for candidate in candidates:
        for part in candidate.parts:
            low = part.lower()
            if low in _SENSITIVE_PATH_SEGMENTS or low.startswith(".env."):
                return part
    return None


def _validate_url_target(url: str) -> tuple[bool, str]:
    """Block SSRF to loopback/private/link-local/metadata endpoints unless explicitly in ScopeGuard."""
    try:
        parsed = urlsplit(url.strip())
    except ValueError as exc:
        return False, f"Malformed URL: {exc}"
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return False, "Only http/https URLs with a valid hostname are permitted."
    if parsed.username or parsed.password:
        return False, "Embedded credentials in URLs are not permitted."
    host = parsed.hostname.strip().lower().rstrip(".")
    if not host:
        return False, "URL hostname is empty."

    is_internal = (
        host in {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata"}
        or host.endswith((".local", ".internal", ".localhost"))
    )

    resolved_ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    literal_ip = _parse_ip_literal(host)
    if literal_ip is not None:
        resolved_ips.append(literal_ip)
        if _is_disallowed_ip(literal_ip):
            is_internal = True
    elif not is_internal:
        port = parsed.port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            try:
                from core.scope_guard import ScopeGuard
                if ScopeGuard.is_in_scope(host):
                    return True, "URL allowed by scope."
            except Exception:
                pass
            return False, f"SSRF check failed: unable to resolve hostname '{host}'."
        if not infos:
            return False, f"SSRF check failed: hostname '{host}' returned no addresses."
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            ip_obj = _parse_ip_literal(str(sockaddr[0]))
            if ip_obj is None:
                return False, f"SSRF check failed: unparseable resolved address for '{host}'."
            resolved_ips.append(ip_obj)
            if _is_disallowed_ip(ip_obj):
                is_internal = True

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
                else:
                    uri_stripped = uri.strip()
                    uri_lower = uri_stripped.lower()
                    if uri_lower.startswith("file:"):
                        res = {"error": "Sandbox blocked resource read: file:// URIs are not permitted."}
                    elif uri_lower.startswith(("http://", "https://")):
                        url_ok, url_reason = _validate_url_target(uri_stripped)
                        if not url_ok:
                            res = {"error": f"Sandbox blocked resource read: {url_reason}"}
                        else:
                            res = await self.mcp.read_resource(uri_stripped)
                    elif _SCHEME_RE.match(uri_stripped):
                        res = {"error": "Sandbox blocked resource read: unsupported URI scheme."}
                    else:
                        sensitive = _has_sensitive_path_segment(uri_stripped)
                        if sensitive:
                            res = {"error": f"Sandbox blocked resource read: access to sensitive path '{sensitive}' is prohibited."}
                        else:
                            from intelligence.mcp.policy_limits import PolicyLimits
                            is_safe, reason = PolicyLimits().validate_path(uri_stripped, require_write_access=False)
                            if not is_safe:
                                res = {"error": f"Sandbox blocked resource read: {reason}"}
                            else:
                                res = await self.mcp.read_resource(uri_stripped)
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
                try:
                    entries = list(_iter_param_entries(params))
                except ValueError as depth_err:
                    entries = []
                    is_blocked = True
                    block_reason = str(depth_err)

                for k, v in entries:
                    val = v.strip()
                    if not val:
                        continue
                    val_lower = val.lower()
                    if val_lower.startswith("file:"):
                        is_blocked = True
                        block_reason = "file:// URIs are not permitted."
                        break
                    if val_lower.startswith(("http://", "https://")):
                        url_ok, url_reason = _validate_url_target(val)
                        if not url_ok:
                            is_blocked = True
                            block_reason = url_reason
                            break
                    elif _SCHEME_RE.match(val):
                        is_blocked = True
                        block_reason = f"Unsupported URI scheme in parameter '{k}'."
                        break
                    elif k in _PATH_KEYS or k.endswith(("_path", "_dir", "_file", "_uri")):
                        sensitive = _has_sensitive_path_segment(val)
                        if sensitive:
                            is_blocked = True
                            block_reason = f"Access to sensitive path '{sensitive}' is prohibited."
                            break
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
