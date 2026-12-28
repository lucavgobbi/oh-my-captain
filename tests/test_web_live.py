import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from importlib import metadata
from pathlib import Path
from unittest import mock

try:
    import uvicorn
    from websockets.sync.client import connect

    from omc_web.main import bind
    from omc_web.server import create_app
except ImportError:
    raise unittest.SkipTest("web libraries not installed")

from omc.board import plan_dir
from tests.demo import seed

CHANGED = {"type": "changed"}


class LiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # The demo config scans ~/projects.
        home = mock.patch.dict(os.environ, {"HOME": str(self.root)})
        home.start()
        self.addCleanup(home.stop)
        self.ctx = seed(self.root)
        self.trail = self.ctx.folder
        self.recipe = self.root / "projects" / "recipe-box"

    def serve(self, interval=0.05):
        sock = bind(0)
        self.addCleanup(sock.close)
        self.port = sock.getsockname()[1]
        app = create_app(self.ctx, "k", self.port, use_herdr=False, interval=interval)
        self.server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=2)
        )
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]})
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.assertFalse(self.thread.is_alive())

    def headers(self):
        return {"Cookie": f"omc-key-{self.port}=k"}

    def open(self):
        return self.enterContext(connect(
            f"ws://127.0.0.1:{self.port}/ws", origin=f"http://127.0.0.1:{self.port}",
            additional_headers=self.headers(), proxy=None, open_timeout=5,
        ))

    def tab(self):
        ws = self.open()
        self.assertEqual(self.receive(ws)["type"], "hello")
        return ws

    def receive(self, ws, timeout=5):
        return json.loads(ws.recv(timeout=timeout))

    def drain(self, ws):
        """One change can be seen over two rounds; drop the extra messages."""
        try:
            while True:
                self.receive(ws, timeout=0.3)
        except TimeoutError:
            pass

    def test_hello(self):
        self.serve()
        ws = self.open()
        self.assertEqual(self.receive(ws), {"type": "hello", "version": metadata_version()})
        ws.send("ignored")
        ws.send(b"ignored")
        self.ctx.lessons_path.write_text("- after\n")
        self.assertEqual(self.receive(ws), CHANGED)

    def test_changes_are_pushed(self):
        self.serve()
        ws = self.tab()
        captain = self.trail / ".oh-my-captain"
        v2 = plan_dir(self.trail, "v2")
        for path in (
            v2 / "checklist.json", captain / "memory.md", self.ctx.lessons_path, self.ctx.user_config,
            v2 / "plan.md", captain / "config.toml", self.ctx.archive_path,
            self.ctx.home / "state" / "harvest.json", v2 / "working_folder" / "tile-cache-notes.md",
        ):
            with self.subTest(path=path.name):
                path.parent.mkdir(exist_ok=True)
                with path.open("a") as out:
                    out.write("\n")
                self.assertEqual(self.receive(ws), CHANGED)
                self.drain(ws)
        (captain / "plans" / "v9").mkdir()
        self.assertEqual(self.receive(ws), CHANGED)

    def test_quiet_when_nothing_changes(self):
        self.serve()
        ws = self.tab()
        with self.assertRaises(TimeoutError):
            ws.recv(timeout=0.5)

    def test_two_tabs(self):
        self.serve()
        first, second = self.tab(), self.tab()
        self.ctx.lessons_path.write_text("- one\n")
        self.assertEqual(self.receive(first), CHANGED)
        self.assertEqual(self.receive(second), CHANGED)
        first.close()
        self.drain(second)
        self.ctx.lessons_path.write_text("- one\n- two\n")
        self.assertEqual(self.receive(second), CHANGED)

    def test_survives_deleted_project(self):
        self.serve()
        ws = self.tab()
        shutil.rmtree(self.recipe)
        self.assertEqual(self.receive(ws), CHANGED)
        self.drain(ws)
        (self.trail / ".oh-my-captain" / "memory.md").write_text("- still watched\n")
        self.assertEqual(self.receive(ws), CHANGED)

    def test_unreadable_working_folder_keeps_the_project_watched(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores permissions")
        working = plan_dir(self.trail, "v2") / "working_folder"
        working.chmod(0)
        self.addCleanup(working.chmod, 0o755)
        self.serve()
        ws = self.tab()
        (self.trail / ".oh-my-captain" / "memory.md").write_text("- still watched\n")
        self.assertEqual(self.receive(ws), CHANGED)

    def test_reload_broadcasts(self):
        self.serve(interval=60)
        ws = self.tab()
        request = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(request.close)
        request.request("POST", "/api/reload", body="{}",
                        headers={**self.headers(), "Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(request.getresponse().status, 200)
        self.assertEqual(self.receive(ws), CHANGED)

    def test_stops_with_a_page_connected(self):
        self.serve()
        self.tab()
        self.server.should_exit = True
        self.thread.join(timeout=1.5)
        self.assertFalse(self.thread.is_alive())


def metadata_version():
    try:
        return metadata.version("oh-my-captain")
    except metadata.PackageNotFoundError:
        return "dev"


if __name__ == "__main__":
    unittest.main()
