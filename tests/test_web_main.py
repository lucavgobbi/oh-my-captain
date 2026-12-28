import contextlib
import io
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omc.data import Context
from omc_app.main import run

try:
    from omc_web import main as web
except ImportError:
    web = None

try:
    import textual
except ImportError:
    textual = None

needs_web = unittest.skipIf(web is None, "web libraries not installed")


class FlagTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"OMC_HOME": str(self.root / "home")})
        env.start()
        self.addCleanup(env.stop)

    def test_flags_need_web(self):
        for argv in (["--port", "1"], ["--no-open"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                run(argv)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("need --web", err.getvalue())

    @needs_web
    def test_web_calls_serve(self):
        with mock.patch("omc_web.main.serve", return_value=0) as serve:
            code = run(["--web", "--repo", str(self.root), "--port", "9000", "--no-open"])
        self.assertEqual(code, 0)
        ctx, port, open_browser = serve.call_args.args
        self.assertEqual((ctx.folder, port, open_browser), (self.root, 9000, False))

    def test_missing_web_libraries(self):
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"omc_web.main": None}):
            with contextlib.redirect_stderr(err):
                self.assertEqual(run(["--web"]), 2)
            if textual is None:
                return
            with mock.patch("omc_app.app.OmcApp") as app:
                self.assertEqual(run([]), 0)
        app.return_value.run.assert_called_once_with()
        self.assertEqual(
            err.getvalue(),
            "omc --web needs its web libraries; re-run setup (python3 scripts/install.py)\n",
        )


@needs_web
class BindTest(unittest.TestCase):
    def occupy(self, host):
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, 0))
        sock.listen()
        return sock.getsockname()[1]

    def test_bind_default_taken(self):
        self.assertEqual(web.DEFAULT_PORT, 8642)
        for host in ("127.0.0.1", "0.0.0.0"):
            taken = self.occupy(host)
            with mock.patch.object(web, "DEFAULT_PORT", taken), web.bind(None) as sock:
                self.assertNotEqual(sock.getsockname()[1], taken)
            with self.assertRaises(OSError):
                web.bind(taken)

    def test_browser_gets_a_single_use_token_not_the_key(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("webbrowser.open") as browser, \
                mock.patch("uvicorn.Server.run"), mock.patch.object(web, "create_app") as app:
            self.assertEqual(web.serve(Context(home=root, folder=root), 0, True), 0)
        key = app.call_args.args[1]
        opened, = browser.call_args.args
        self.assertIn(f"?key={key}", out.getvalue())
        self.assertNotIn(key, opened)
        self.assertTrue(opened.endswith(f"/?once={app.call_args.kwargs['once']}"), opened)

    def test_serve_exits_2_on_taken_port(self):
        taken = self.occupy("127.0.0.1")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch("webbrowser.open") as browser:
            self.assertEqual(web.serve(None, taken, True), 2)
        self.assertIn(str(taken), err.getvalue())
        browser.assert_not_called()

    def test_bind_is_loopback(self):
        with web.bind(0) as sock:
            self.assertEqual(sock.getsockname()[0], "127.0.0.1")

    def test_restart_gets_the_port_back(self):
        with web.bind(0) as server:
            port = server.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port)):
                server.accept()[0].close()  # closing first leaves the port in TIME_WAIT
        with web.bind(port) as again:
            self.assertEqual(again.getsockname()[1], port)


if __name__ == "__main__":
    unittest.main()
