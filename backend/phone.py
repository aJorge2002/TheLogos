"""Phone access: use The Logos from other devices on the home network, behind a passcode.

Off by default (``LOGOS_PHONE_ACCESS=1`` and ``LOGOS_PHONE_PASSCODE`` in ``.env``; set up with
``phone-access.ps1``). When on, the server listens on the home network and:

- only this computer's own private addresses are accepted as host names (``backend/app.py``);
- every request that does not come from this computer itself needs the passcode, asked once on
  a small login page and then remembered for 30 days by an HttpOnly, SameSite=Strict cookie
  (an HMAC of the passcode: changing the passcode signs every device out);
- repeated wrong passcodes lock logins out (per device, and for everyone after many failures).

Plain HTTP: Wi-Fi encryption keeps outsiders out, but devices on the same network could read the
traffic. For a trusted home network only.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import ipaddress
import json
import socket
import time
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

LOGIN_PATH = "/phone-login"
COOKIE = "logos_phone"
COOKIE_MAX_AGE = 30 * 24 * 3600
DEVICE_ATTEMPTS, DEVICE_LOCKOUT_S = 5, 15 * 60
TOTAL_ATTEMPTS, TOTAL_LOCKOUT_S = 20, 3600
LOOPBACK = {"127.0.0.1", "::1"}


def is_private_lan(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and ip.is_private and not ip.is_loopback and not ip.is_link_local


def lan_addresses() -> list[str]:
    """This computer's addresses on private (home) networks."""
    found: set[str] = set()
    try:
        found.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    try:
        # The address used to reach the local network. A UDP "connect" sends nothing.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            found.add(probe.getsockname()[0])
    except OSError:
        pass
    return sorted(a for a in found if is_private_lan(a))


def _token(passcode: str) -> str:
    return hmac.new(passcode.encode("utf-8"), b"logos-phone-v1", hashlib.sha256).hexdigest()


class PhoneGate:
    # Failed attempts by device address (and "*" for all devices): wrong guesses lock out.
    failures: dict[str, list[float]] = {}

    def __init__(self, app: ASGIApp, *, passcode: str) -> None:
        self.app = app
        self.passcode = passcode
        self.token = _token(passcode)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        client = (scope.get("client") or ("", 0))[0]
        if scope["type"] != "http" or client in LOOPBACK:
            await self.app(scope, receive, send)  # this computer itself: no passcode
            return
        if scope["path"] == LOGIN_PATH:
            await self._login(scope, receive, send, client)
        elif self._signed_in(scope):
            await self.app(scope, receive, send)
        elif scope["path"].startswith("/api/"):
            await _respond(send, 401, json.dumps({"detail": "Enter the passcode on this device first", "status": 401}), "application/json")
        else:
            await _respond(send, 303, "", "text/plain", [(b"location", LOGIN_PATH.encode())])

    def _signed_in(self, scope: Scope) -> bool:
        for key, value in scope["headers"]:
            if key == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    name, _, content = part.strip().partition("=")
                    if name == COOKIE and hmac.compare_digest(content, self.token):
                        return True
        return False

    def _locked(self, client: str) -> bool:
        now = time.time()
        for key, window, limit in ((client, DEVICE_LOCKOUT_S, DEVICE_ATTEMPTS), ("*", TOTAL_LOCKOUT_S, TOTAL_ATTEMPTS)):
            recent = [t for t in self.failures.get(key, []) if now - t < window]
            self.failures[key] = recent
            if len(recent) >= limit:
                return True
        return False

    async def _login(self, scope: Scope, receive: Receive, send: Send, client: str) -> None:
        if scope["method"] != "POST":
            await _respond(send, 200, _page(), "text/html; charset=utf-8", PAGE_HEADERS)
            return
        if self._locked(client):
            await _respond(send, 429, _page("Too many wrong passcodes. Try again in 15 minutes."), "text/html; charset=utf-8", PAGE_HEADERS)
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if len(body) > 4096:
                break
            if not message.get("more_body"):
                break
        entered = (parse_qs(body.decode("utf-8", "replace")).get("passcode") or [""])[0].strip()
        if hmac.compare_digest(_token(entered), self.token):
            self.failures.pop(client, None)
            cookie = f"{COOKIE}={self.token}; Max-Age={COOKIE_MAX_AGE}; Path=/; HttpOnly; SameSite=Strict"
            await _respond(send, 303, "", "text/plain", [(b"location", b"/"), (b"set-cookie", cookie.encode())])
            return
        now = time.time()
        self.failures.setdefault(client, []).append(now)
        self.failures.setdefault("*", []).append(now)
        await _respond(send, 401, _page("That passcode is not right."), "text/html; charset=utf-8", PAGE_HEADERS)


PAGE_HEADERS = [
    (b"cache-control", b"no-store"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"),
]


async def _respond(send: Send, status: int, body: str, content_type: str, headers: list[tuple[bytes, bytes]] | None = None) -> None:
    data = body.encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", content_type.encode()), (b"content-length", str(len(data)).encode()), *(headers or [])],
        }
    )
    await send({"type": "http.response.body", "body": data})


def _page(error: str | None = None) -> str:
    message = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#111111"><title>The Logos</title>
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#111;color:#e8e2d4;font-family:Georgia,serif}}
form{{width:min(20rem,calc(100% - 2rem));text-align:center}}
h1{{letter-spacing:.3em;font-weight:400;font-size:1.6rem;margin:0 0 .25rem}}
.motto{{font:.7rem system-ui,sans-serif;letter-spacing:.25em;color:#8a8478;text-transform:uppercase;margin:0 0 2rem}}
label{{display:block;font:.85rem system-ui,sans-serif;color:#b8b0a0;margin-bottom:.5rem}}
input{{box-sizing:border-box;width:100%;padding:.8rem;font-size:1.3rem;letter-spacing:.2em;text-align:center;background:#1b1b1b;color:#f4efe4;border:1px solid #3a3630;border-radius:.5rem}}
button{{margin-top:1rem;width:100%;padding:.8rem;font:1rem system-ui,sans-serif;background:#b49b6a;color:#111;border:0;border-radius:.5rem}}
.error{{font:.85rem system-ui,sans-serif;color:#d08770}}
</style></head><body>
<form method="post" action="{LOGIN_PATH}">
<h1>THE LOGOS</h1><p class="motto">Reason · Wisdom · Action</p>
<label for="passcode">Passcode</label>
<input id="passcode" name="passcode" type="password" inputmode="numeric" autocomplete="current-password" autofocus required>
{message}<button type="submit">Enter</button>
</form></body></html>"""
