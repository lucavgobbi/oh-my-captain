import json
import stat
import tempfile
import unittest
from pathlib import Path

try:
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from omc_web.security import Guard, load_key
    from omc_web.server import create_app
except ImportError:
    raise unittest.SkipTest("starlette not installed")

from omc.data import Context

PORT = 8642
ORIGIN = f"http://127.0.0.1:{PORT}"
WS = f"ws://127.0.0.1:{PORT}/ws"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.tmp = tmp.name
        self.key = load_key(root / "home")
        app = create_app(Context(home=root / "home", folder=root), self.key, PORT, use_herdr=False)
        self.client = TestClient(app, base_url=ORIGIN, follow_redirects=False)

    def log_in(self):
        self.client.get("/", params={"key": self.key})

    def ws_refused(self, headers):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(WS, headers=headers):
                pass

    def test_no_key(self):
        for path in ("/", "/static/index.html", "/static/nope", "/api/nav"):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        body = self.client.get("/").text
        self.assertIn("full link", body)
        self.assertNotIn(self.key, body)

    def test_key_sets_cookie(self):
        response = self.client.get("/", params={"key": self.key})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/")
        cookie = response.headers["set-cookie"]
        self.assertTrue(cookie.startswith(f"omc-key-{PORT}="), cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=lax", cookie)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/static/index.html").status_code, 200)

    def test_wrong_key(self):
        for wrong in ("nope", "", "é"):
            response = self.client.get("/", params={"key": wrong})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("set-cookie", response.headers)
            self.assertNotIn(self.key, response.text)

    def once_client(self):
        root = Path(self.tmp)
        app = create_app(Context(home=root / "home", folder=root), self.key, PORT, use_herdr=False, once="t")
        return TestClient(app, base_url=ORIGIN, follow_redirects=False)

    def refused(self, client, **params):
        response = client.get("/", params=params)
        self.assertEqual(response.status_code, 403, params)
        self.assertNotIn("set-cookie", response.headers)
        self.assertNotIn(self.key, response.text)

    def test_single_use_token(self):
        client = self.once_client()
        response = client.get("/", params={"once": "t"})
        self.assertEqual((response.status_code, response.headers["location"]), (303, "/"))
        self.assertIn(self.key, response.headers["set-cookie"])
        self.assertEqual(client.get("/").status_code, 200)
        client.cookies.clear()
        self.refused(client, once="t")
        self.assertEqual(client.get("/", params={"key": self.key}).status_code, 303)

    def test_wrong_token_uses_it_up(self):
        client = self.once_client()
        self.refused(client, once="nope")
        self.refused(client, once="t")
        self.assertEqual(client.get("/", params={"key": self.key}).status_code, 303)

    def test_no_token_without_a_browser(self):
        for given in ("", "None", "t"):
            self.refused(self.client, once=given)

    def test_key_only_opens_the_front_page(self):
        for path in ("/static/index.html", "/api/nav"):
            response = self.client.get(path, params={"key": self.key})
            self.assertEqual(response.status_code, 403, path)
            self.assertNotIn("set-cookie", response.headers)

    def test_host(self):
        self.log_in()
        cookie = {"cookie": f"omc-key-{PORT}={self.key}"}
        for host in ("evil.test", "127.0.0.1:9999", "127.0.0.1"):
            self.assertEqual(self.client.get("/", headers={**cookie, "host": host}).status_code, 403, host)
            response = self.client.get("/", params={"key": self.key}, headers={"host": host})
            self.assertEqual(response.status_code, 403, host)
            self.assertNotIn("set-cookie", response.headers)
        response = self.client.get("/", headers={**cookie, "host": f"localhost:{PORT}"})
        self.assertEqual(response.status_code, 200)

    def test_origin(self):
        self.log_in()
        for headers in ({}, {"origin": "http://evil.test"}, {"origin": "null"},
                        {"origin": f"http://localhost:{PORT}"}):
            self.assertEqual(self.client.post("/api/reload", headers=headers).status_code, 403, headers)
        self.assertEqual(self.client.post("/api/reload", headers={"origin": ORIGIN}).status_code, 200)

    def test_websocket(self):
        self.ws_refused({"origin": ORIGIN})
        self.log_in()
        self.ws_refused({})
        self.ws_refused({"origin": "http://evil.test"})
        self.ws_refused({"origin": ORIGIN, "host": "evil.test"})
        with self.client.websocket_connect(WS, headers={"origin": ORIGIN}) as ws:
            self.assertIn((b"cache-control", b"no-store"), ws.extra_headers)

    def test_headers(self):
        responses = [
            self.client.get("/"),
            self.client.get("/", params={"key": self.key}),
            self.client.get("/"),
            self.client.get("/static/index.html"),
            self.client.get("/nope"),
            self.client.post("/api/reload"),
        ]
        self.assertEqual([r.status_code for r in responses], [403, 303, 200, 200, 404, 403])
        for response in responses:
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
            self.assertEqual(response.headers["referrer-policy"], "no-referrer")
            self.assertEqual(response.headers["content-security-policy"], CSP)

    def test_unknown_scope_is_refused(self):
        calls = []

        async def inner(scope, receive, send):
            calls.append(scope["type"])

        guard = Guard(inner, self.key, PORT)
        for kind in ("webtransport", "lifespan"):
            with self.assertRaises(StopIteration):
                guard({"type": kind}, None, None).send(None)
        self.assertEqual(calls, ["lifespan"])


class KeyFileTest(unittest.TestCase):
    def test_key_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            path = home / "state" / "web.json"
            key = load_key(home)
            self.assertEqual(json.loads(path.read_text()), {"key": key})
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(load_key(home), key)
            path.chmod(0o644)
            self.assertEqual(load_key(home), key)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            for corrupt in (b"{", b"[]", b'{"key": ""}', b'{"key": 5}', b"\xff"):
                path.write_bytes(corrupt)
                new = load_key(home)
                self.assertNotEqual(new, key)
                self.assertEqual(load_key(home), new)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["web.json"])


if __name__ == "__main__":
    unittest.main()
