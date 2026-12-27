import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(REPO / "scripts")}


class CliBoardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.home = self.root / "home"

    def board(self, *args, plan="v3"):
        return subprocess.run(
            [sys.executable, "-m", "omc", "board", *args, "--plan", plan,
             "--repo", str(self.repo), "--home", str(self.home)],
            capture_output=True, text=True, env=ENV,
        )

    def ok(self, *args):
        r = self.board(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def init(self):
        return self.ok("init", "--title", "T")

    def test_registration_failure_warns_but_exits_zero(self):
        self.home.parent.mkdir(exist_ok=True)
        self.home.write_text("a file, so the home dir cannot be created")
        r = self.board("init", "--title", "T")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning", r.stderr)
        self.assertTrue((self.repo / ".oh-my-captain/plans/v3/checklist.json").exists())

    def test_cli_init_registers_repo(self):
        self.init()
        self.assertTrue((self.repo / ".oh-my-captain/plans/v3/checklist.json").exists())
        data = json.loads((self.home / "repos.json").read_text())
        self.assertEqual([r["path"] for r in data["repos"]], [str(self.repo)])

    def test_cli_item_add_prints_id(self):
        self.init()
        item = self.ok("item", "add", "--title", "A", "--tag", "x", "--tag", "y")
        self.assertEqual((item["id"], item["tags"]), (1, ["x", "y"]))
        second = self.ok("item", "add", "--title", "B", "--waits-on", "1")
        self.assertEqual(second["waits_on"], [1])

    def test_cli_item_set_needs_you_requires_note(self):
        self.init()
        self.ok("item", "add", "--title", "A")
        r = self.board("item", "set", "1", "--status", "needs-you", "--tag", "blocked")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("board error:"), r.stderr)

    def test_cli_item_set_clears_waits_on(self):
        self.init()
        self.ok("item", "add", "--title", "A")
        self.ok("item", "add", "--title", "B", "--waits-on", "1")
        self.assertEqual(self.ok("item", "set", "2", "--waits-on", "")["waits_on"], [])

    def test_cli_without_init_exits_2(self):
        plan = self.repo / ".oh-my-captain/plans/v3"
        for existing in (False, True):
            if existing:
                plan.mkdir(parents=True)
                (plan / "plan.md").write_text("# plan")
            before = sorted(self.repo.rglob("*"))
            for args in (("item", "add", "--title", "A"), ("item", "list"), ("show",),
                         ("finish",), ("worker", "set", "w", "--state", "done")):
                r = self.board(*args)
                self.assertEqual(r.returncode, 2, args)
                self.assertIn("run: omc board init --plan v3 --title", r.stderr)
            self.assertEqual(sorted(self.repo.rglob("*")), before)
            self.assertFalse(self.home.exists())

    def test_cli_has_no_ignore_flag(self):
        self.init()
        self.ok("item", "add", "--title", "A")
        r = self.board("item", "set", "1", "--ignored")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unrecognized arguments", r.stderr)

    def test_cli_item_list_shows_waiting_and_ignored(self):
        self.init()
        self.ok("item", "add", "--title", "A")
        self.ok("item", "add", "--title", "B", "--waits-on", "1")
        items = self.ok("item", "list")
        self.assertEqual([i["waiting"] for i in items], [[], [1]])
        self.assertEqual([i["ignored"] for i in items], [False, False])
        self.assertEqual([i["id"] for i in self.ok("item", "list", "--status", "done")], [])

    def test_cli_show_summary(self):
        self.init()
        self.ok("item", "add", "--title", "A")
        self.ok("worker", "add", "w1", "--role", "impl", "--harness", "claude",
                "--model", "haiku", "--item", "1")
        s = self.ok("show")
        self.assertEqual({"plan", "title", "finished", "items", "workers"}, set(s))
        self.assertEqual(s["items"][0]["waiting"], [])
        self.assertEqual(s["workers"][0]["items"], [1])
        w = self.ok("worker", "set", "w1", "--state", "done", "--outcome", "ok")
        self.assertEqual(w["state"], "done")
        self.ok("item", "set", "1", "--status", "done")
        self.assertTrue(self.ok("finish")["finished"])

    def test_cli_every_write_registers(self):
        self.init()
        reg = self.home / "repos.json"
        for args in (("item", "add", "--title", "A"),
                     ("item", "set", "1", "--note", "n"),
                     ("worker", "add", "w", "--role", "r", "--harness", "h", "--model", "m"),
                     ("worker", "set", "w", "--state", "done"),
                     ("item", "set", "1", "--status", "done"),
                     ("finish",)):
            reg.unlink()
            self.ok(*args)
            self.assertTrue(reg.exists(), args)

    def test_failed_write_does_not_register(self):
        self.init()
        (self.home / "repos.json").unlink()
        self.board("item", "set", "9", "--note", "x")
        self.assertFalse((self.home / "repos.json").exists())


if __name__ == "__main__":
    unittest.main()
