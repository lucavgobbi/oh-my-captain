import hmac
import json
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import parse_qs

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import cookie_parser
from starlette.responses import PlainTextResponse, RedirectResponse

HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}
REFUSAL = "Access refused. Open the full link printed by omc --web."


def load_key(home: Path) -> str:
    path = home / "state" / "web.json"
    try:
        key = json.loads(path.read_text(encoding="utf-8"))["key"]
        if isinstance(key, str) and key:
            path.chmod(0o600)
            return key
    except (FileNotFoundError, ValueError, KeyError, TypeError, RecursionError):
        pass
    key = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="web.json.")  # created 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"key": key}, out)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return key


class Guard:
    """Lets a request through only with a localhost Host, the key cookie and, for writes, our Origin."""

    def __init__(self, app, key: str, port: int, once: str | None = None) -> None:
        self.app = app
        self.key = key.encode()
        self.once = once.encode() if once else None
        self.cookie = f"omc-key-{port}"
        self.hosts = (f"127.0.0.1:{port}", f"localhost:{port}")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] not in ("http", "websocket"):
            return

        async def send_with_headers(message):
            if message["type"] in ("http.response.start", "websocket.http.response.start", "websocket.accept"):
                message["headers"] = list(message.get("headers", []))
                MutableHeaders(raw=message["headers"]).update(HEADERS)
            await send(message)

        response = self._answer(scope)
        if response is None:
            return await self.app(scope, receive, send_with_headers)
        if scope["type"] == "websocket" and "websocket.http.response" not in scope.get("extensions", {}):
            return await send({"type": "websocket.close", "code": 1008})
        await response(scope, receive, send_with_headers)

    def _answer(self, scope):
        """The response to give instead of the app's, or None to let the request through."""
        headers = Headers(scope=scope)
        refusal = PlainTextResponse(REFUSAL, status_code=403)
        hosts = headers.getlist("host")
        if len(hosts) != 1 or hosts[0] not in self.hosts:
            return refusal
        method = scope.get("method")  # None for a websocket
        if method == "GET" and scope["path"] == "/":
            query = parse_qs(scope["query_string"].decode("latin-1"), keep_blank_values=True)
            if "key" in query or "once" in query:
                if not (self._matches(query["key"][0]) if "key" in query else self._spend(query["once"][0])):
                    return refusal
                response = RedirectResponse("/", status_code=303)
                response.set_cookie(self.cookie, self.key.decode(), httponly=True, samesite="lax")
                return response
        if method not in ("GET", "HEAD") and headers.getlist("origin") != [f"http://{hosts[0]}"]:
            return refusal
        cookie = cookie_parser(headers.get("cookie", "")).get(self.cookie, "")
        return None if self._matches(cookie) else refusal

    def _spend(self, given: str) -> bool:
        """Whether this is the single-use token. One try, right or wrong, uses it up."""
        once, self.once = self.once, None
        return once is not None and hmac.compare_digest(given.encode(), once)

    def _matches(self, given: str) -> bool:
        return hmac.compare_digest(given.encode(), self.key)
