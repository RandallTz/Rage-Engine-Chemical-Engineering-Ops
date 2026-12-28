"""Which web pages may call the API.

The API listens on this computer, and any page open in the browser can send it requests. Only the pages of the
application are served: the ones of this computer (development server, desktop window) and those listed in the
environment variable RAGE_ALLOWED_ORIGINS, separated by commas. A request without an Origin header does not come
from another page (local scripts, the desktop launcher, a direct visit) and is served.

A page can also point its own internet name at this computer (DNS rebinding); its reading requests then carry no
Origin. The Host header still shows that name, so a dotted name is refused unless RAGE_ALLOWED_HOSTS lists it.
Addresses and names without a dot (localhost, a container) cannot belong to an internet page.
"""
import ipaddress
import os
import re

from starlette.responses import JSONResponse

LOCAL = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?"


def allowed_pattern(extra=None):
    listed = (os.environ.get("RAGE_ALLOWED_ORIGINS", "") if extra is None else extra).split(",")
    return "|".join([LOCAL, *(re.escape(o.strip().rstrip("/")) for o in listed if o.strip())])


def allowed_hosts(extra=None):
    listed = (os.environ.get("RAGE_ALLOWED_HOSTS", "") if extra is None else extra).split(",")
    return frozenset(h.strip().lower() for h in listed if h.strip())


def host_admitted(host, listed=frozenset()):
    match = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9_.-]+)(:[0-9]{1,5})?", host)
    if not match:
        return False
    name = match[1].strip("[]").lower()
    if "." in name[1:-1] and name.endswith("."):
        name = name[:-1]
    if name in listed or name == "localhost." or not set("[.:") & {*name, match[1][0]} and not name.isdigit():
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


class OriginGuard:
    """Refuse a request sent by any other page before it is read. CORS alone only hides the answer from the page."""

    def __init__(self, app, pattern, hosts=frozenset()):
        self.app, self.pattern, self.hosts = app, re.compile(pattern), hosts

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            origins = [v.decode("latin-1") for k, v in scope["headers"] if k == b"origin"]
            hosts = [v.decode("latin-1") for k, v in scope["headers"] if k == b"host"]
            if any(not self.pattern.fullmatch(o) for o in origins) or any(not host_admitted(h, self.hosts) for h in hosts):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                answer = JSONResponse({"detail": {"message": "This page is not allowed to use the local engine."}}, 403)
                await answer(scope, receive, send)
                return
        await self.app(scope, receive, send)
