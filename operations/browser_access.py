# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Production browser access helpers with optional Playwright automation."""

from __future__ import annotations

import importlib.util
import ipaddress
import re
import socket
import webbrowser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_SENSITIVE_OUTPUT_SEGMENTS = frozenset({
    ".ssh", ".aws", ".kube", ".neuroshell", ".gnupg", ".git", ".docker",
})


def _parse_ipv4_nonstandard(host: str) -> ipaddress.IPv4Address | None:
    """Parse decimal, hex, octal, and shorthand IPv4 addresses."""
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
            return ipaddress.IPv4Address(nums[0]) if nums[0] <= 0xFFFFFFFF else None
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


class _SafeRedirectHandler(HTTPRedirectHandler):
    """Re-validate every HTTP redirect destination against SSRF controls."""

    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urljoin(req.full_url, newurl)
        BrowserAccessManager._validate_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


class BrowserAccessManager:
    """Provide safe browser operations for open/fetch/extract/screenshot."""

    def __init__(self, workspace_root: Path):
        self.workspace_root = Path(workspace_root).resolve()

    @staticmethod
    def _validate_url(url: str) -> None:
        raw = (url or "").strip()
        try:
            parsed = urlsplit(raw)
        except ValueError as exc:
            raise ValueError(f"Malformed URL: {exc}") from exc

        scheme = (parsed.scheme or "").lower()
        if scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("URL must include http/https scheme and host")
        if parsed.username or parsed.password:
            raise ValueError("Embedded credentials in URLs are not permitted")

        host = parsed.hostname.strip().lower().rstrip(".")
        if (
            not host
            or host in {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata"}
            or host.endswith((".local", ".internal", ".localhost"))
        ):
            raise ValueError(f"SSRF blocked: internal host '{host}' is not permitted")

        literal = _parse_ip_literal(host)
        if literal is not None:
            if _is_disallowed_ip(literal):
                raise ValueError(f"SSRF blocked: non-public IP address '{host}' is not permitted")
            return

        port = parsed.port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError(f"SSRF check failed: unable to resolve host '{host}'") from exc
        if not infos:
            raise ValueError(f"SSRF check failed: host '{host}' resolved to no addresses")
        for info in infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            ip_obj = _parse_ip_literal(str(sockaddr[0]))
            if ip_obj is None or _is_disallowed_ip(ip_obj):
                raise ValueError(f"SSRF blocked: host '{host}' resolved to non-public IP '{sockaddr[0]}'")

    def _safe_output_path(self, output_path: Path | str) -> Path:
        raw = str(output_path)
        if "\x00" in raw:
            raise ValueError("Invalid null byte in output_path")
        ws = self.workspace_root.resolve()
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = ws / candidate
        resolved = candidate.resolve()
        if not resolved.is_relative_to(ws):
            raise ValueError(f"Screenshot output_path must reside inside workspace root {ws}")
        if resolved.is_symlink():
            raise ValueError("Screenshot output_path must not be a symbolic link")
        for part in resolved.relative_to(ws).parts:
            if part.lower() in _SENSITIVE_OUTPUT_SEGMENTS:
                raise ValueError(f"Screenshot output_path cannot target sensitive directory '{part}'")
        return resolved

    @staticmethod
    def _playwright_available() -> bool:
        return importlib.util.find_spec("playwright") is not None

    def status(self) -> dict:
        return {
            "playwright_installed": self._playwright_available(),
            "screenshot_ready": self._playwright_available(),
            "fetch_ready": True,
        }

    def open_url(self, url: str) -> str:
        self._validate_url(url)
        from core.scope_client import require_scope
        require_scope("url", url)
        opened = webbrowser.open(url)
        if opened:
            return f"Opened browser tab: {url}"
        return f"Browser launch requested (handler may be blocked): {url}"

    def fetch_html(self, url: str, timeout_s: int = 20, max_bytes: int = 1024 * 1024) -> str:
        self._validate_url(url)
        from core.scope_client import require_scope
        require_scope("url", url)
        req = Request(url, headers={"User-Agent": "NeuroShell/4.0 (+browser-access)"})
        opener = build_opener(_SafeRedirectHandler())
        with opener.open(req, timeout=timeout_s) as resp:
            final_url = resp.geturl()
            if final_url:
                self._validate_url(final_url)
            data = resp.read(max_bytes)
        return data.decode("utf-8", errors="replace")

    def extract_text(self, url: str, timeout_s: int = 20, max_chars: int = 3000) -> str:
        html = self.fetch_html(url, timeout_s=timeout_s)
        cleaned = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", html)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars] + "..."
        return cleaned

    def screenshot(self, url: str, output_path: Path, timeout_ms: int = 20000) -> Path:
        self._validate_url(url)
        from core.scope_client import require_scope
        require_scope("url", url)
        if not self._playwright_available():
            raise RuntimeError(
                "Playwright is not installed. Install with: pip install playwright && playwright install chromium"
            )

        from playwright.sync_api import sync_playwright  # type: ignore

        safe_target = self._safe_output_path(output_path)
        safe_target.parent.mkdir(parents=True, exist_ok=True)

        def _guard_route(route):
            req_url = route.request.url
            try:
                self._validate_url(req_url)
            except ValueError:
                route.abort("blockedbyclient")
                return
            route.continue_()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.route("**/*", _guard_route)
                page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                page.screenshot(path=str(safe_target), full_page=True)
            finally:
                browser.close()

        return safe_target
