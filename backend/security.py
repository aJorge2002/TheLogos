"""Cross-origin protection for state-changing requests.

The API has no login: it trusts that requests come from The Logos interface on this
computer. Browsers attach an ``Origin`` header (and ``Sec-Fetch-Site``) to cross-site
requests, so any POST/PATCH/PUT/DELETE that a different website tries to make — for example
approving a tool action — is refused here. Reads are left alone: without CORS headers another
site cannot read the responses anyway.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
DEV_SERVER_PORT = 5173  # Vite dev server, which proxies /api to the backend


class OriginGuard:
    def __init__(self, app: ASGIApp, *, hosts: tuple[str, ...], ports: tuple[int, ...]) -> None:
        self.app = app
        self.allowed = {(host.lower(), port) for host in hosts for port in ports}

    def _is_allowed(self, origin: str) -> bool:
        try:
            parts = urlsplit(origin)
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError:
            return False
        return parts.scheme == "http" and ((parts.hostname or "").lower(), port) in self.allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
            origin = headers.get("origin")
            fetch_site = headers.get("sec-fetch-site", "")
            blocked = (origin is not None and origin != "null" and not self._is_allowed(origin)) or (
                origin in (None, "null") and fetch_site == "cross-site"
            )
            if origin == "null":
                blocked = True  # sandboxed frames and file:// pages
            if blocked:
                body = json.dumps({"detail": "Cross-origin request blocked", "status": 403}).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 403,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
