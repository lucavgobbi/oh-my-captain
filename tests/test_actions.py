import tempfile
import unittest
from datetime import date
from pathlib import Path

from omc import board
from omc.actions import (
    InvalidEntry,
    ProjectGone,
    add_entry,
    edit_entry,
    ignore_item,
    make_entry,
    remove_entry,
)
from omc.board import StaleRevision
from omc.data import Context
from omc.edit import StaleEdit

TODAY = date(2026, 12, 28)
NOW = "2026-12-28T10:00:00"


class ActionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctx = self.project("a")

    def project(self, name: str) -> Context:
        (self.root / name).mkdir()
        return Context(home=self.root / "home", folder=self.root / name)

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_make_entry_collapses_whitespace(self):
        self.assertEqual(make_entry("  a \n b ", "user").text, "a b")

    def test_make_entry_rejects(self):
        for args, message in [
            (("  ", "user"), "Text is required."),
            (("x", "tool:", "a b"), "Enter a tool name (letters, digits, - _ .)."),
            (("x", "user", "", "2026-02-30"), "Expiry must be empty or a valid YYYY-MM-DD date."),
        ]:
            with self.assertRaises(InvalidEntry) as caught:
                make_entry(*args)
            self.assertEqual(str(caught.exception), message)

    def test_make_entry_tool(self):
        entry = make_entry("x", "tool:", "herdr", "")
        self.assertEqual(entry.group, "tool:herdr")
        self.assertIsNone(entry.expires)

    def test_add_memory(self):
        other = self.project("b")
        self.write(self.ctx.memory_path, "- [2026-12-01][user] old\n")
        self.write(other.memory_path, "- [2026-12-01][user] other\n")
        add_entry(self.ctx, "memory", make_entry("x", "user"), TODAY)
        lines = self.ctx.memory_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[-1], "- [2026-12-28][user] x")
        self.assertEqual(other.memory_path.read_text(encoding="utf-8"), "- [2026-12-01][user] other\n")

    def test_add_lesson_goes_to_section(self):
        self.write(self.ctx.lessons_path, "## user\n- a\n\n## tool:herdr\n- b\n\n## tool:zed\n- c\n")
        add_entry(self.ctx, "lesson", make_entry("new", "tool:herdr"), TODAY)
        self.assertIn("## tool:herdr\n- b\n- [2026-12-28] new\n\n## tool:zed", self.ctx.lessons_path.read_text(encoding="utf-8"))

    def test_edit_keeps_date(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] old\n")
        edit_entry(self.ctx, "memory", "- [2026-12-01][user] old", make_entry("new", "project"), None)
        self.assertEqual(self.ctx.memory_path.read_text(encoding="utf-8"), "- [2026-12-01][project] new\n")

    def test_edit_lesson_section_moves_it(self):
        self.write(self.ctx.lessons_path, "## user\n- [2026-12-01] a\n\n## tool:herdr\n- b\n")
        edit_entry(self.ctx, "lesson", "- [2026-12-01] a", make_entry("a2", "tool:herdr"), "user")
        self.assertEqual(
            self.ctx.lessons_path.read_text(encoding="utf-8"),
            "## user\n\n## tool:herdr\n- b\n- [2026-12-01] a2\n",
        )

    def test_edit_lesson_moved_elsewhere_stays_there(self):
        # The user saw it under `user`; another writer moved it before they saved.
        self.write(self.ctx.lessons_path, "## user\n\n## tool:herdr\n- [2026-12-01] a\n")
        edit_entry(self.ctx, "lesson", "- [2026-12-01] a", make_entry("a2", "user"), "user")
        self.assertEqual(
            self.ctx.lessons_path.read_text(encoding="utf-8"),
            "## user\n\n## tool:herdr\n- [2026-12-01] a2\n",
        )

    def test_edit_and_remove_stale(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] kept\n")
        before = self.ctx.memory_path.read_bytes()
        with self.assertRaises(StaleEdit):
            edit_entry(self.ctx, "memory", "- [2026-12-01][user] gone", make_entry("x", "user"), None)
        with self.assertRaises(StaleEdit):
            remove_entry(self.ctx, "memory", "- [2026-12-01][user] gone")
        self.assertEqual(self.ctx.memory_path.read_bytes(), before)

    def test_memory_write_to_deleted_project(self):
        self.ctx.folder.rmdir()
        with self.assertRaises(ProjectGone):
            add_entry(self.ctx, "memory", make_entry("x", "user"), TODAY)
        self.assertFalse(self.ctx.folder.exists())

    def test_ignore_item(self):
        d = board.plan_dir(self.ctx.folder, "v1")
        board.init(d, "v1", "Plan", NOW)
        board.add_item(d, "Task", NOW)

        def state():
            checklist = board.read_checklist(d)
            return checklist["rev"], checklist["items"][0]["ignored"]

        rev = state()[0]
        ignore_item(self.ctx.folder, "v1", 1, True, rev, NOW)
        self.assertTrue(state()[1])
        ignore_item(self.ctx.folder, "v1", 1, False, rev + 1, NOW)
        self.assertFalse(state()[1])
        before = (d / "checklist.json").read_bytes()
        with self.assertRaises(StaleRevision):
            ignore_item(self.ctx.folder, "v1", 1, True, rev, NOW)
        self.assertEqual((d / "checklist.json").read_bytes(), before)

    def test_ignore_item_of_deleted_project(self):
        self.ctx.folder.rmdir()
        with self.assertRaises(ProjectGone):
            ignore_item(self.ctx.folder, "v1", 1, True, 1, NOW)
        self.assertFalse(self.ctx.folder.exists())
