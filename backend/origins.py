"""Which web pages may call the API.

The API listens on this computer, and any page open in the browser can send it requests. Only the pages of the
application are served: the ones of this computer (development server, desktop window) and those listed in the
environment variable RAGE_ALLOWED_ORIGINS, separated by commas. A request without an Origin header does not come
from another page (local scripts, the desktop launcher, a direct visit) and is served.
"""
import os
import re

from starlette.responses import JSONResponse

LOCAL = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?"


def allowed_pattern(extra=None):
    listed = (os.environ.get("RAGE_ALLOWED_ORIGINS", "") if extra is None else extra).split(",")
    return "|".join([LOCAL, *(re.escape(o.strip().rstrip("/")) for o in listed if o.strip())])


class OriginGuard:
    """Refuse a request sent by any other page before it is read. CORS alone only hides the answer from the page."""

    def __init__(self, app, pattern):
        self.app, self.pattern = app, re.compile(pattern)

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            origins = [v.decode("latin-1") for k, v in scope["headers"] if k == b"origin"]
            if any(not self.pattern.fullmatch(o) for o in origins):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                answer = JSONResponse({"detail": {"message": "This page is not allowed to use the local engine."}}, 403)
                await answer(scope, receive, send)
                return
        await self.app(scope, receive, send)
