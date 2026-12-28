import importlib.util
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None

if HAS_TEXTUAL:
    from textual.widgets import DataTable, Input, ListView, Markdown, Select, Static, TextArea, Tree

    from omc_app.app import OmcApp
    from omc.data import Context
    from omc_app.forms import ConfirmScreen, EntryForm
    from omc_app.views import EntriesView, EntryItem, MarkdownPane

TODAY = date(2026, 12, 26)
PLAN = "# Plan\n\nDo the thing.\n"
ARCHIVE_ROWS = [
    {"id": "a", "repo": "bike", "scope": "user", "action": "keep", "text": "first lesson",
     "ingested_at": "2026-12-01T00:00:00+00:00"},
    {"id": "b", "repo": "bike", "scope": "project", "action": "drop", "text": "second",
     "ingested_at": "2026-12-02T00:00:00+00:00"},
]


class UiCase(unittest.IsolatedAsyncioTestCase):
    seed = True

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.home = root / "home"
        self.folder = root / "folder"
        self.home.mkdir()
        self.folder.mkdir()
        self.ctx = Context(home=self.home, folder=self.folder)
        if self.seed:
            self.write(self.ctx.lessons_path, "# oh-my-captain lessons\n\n## user\n- [2026-12-01] be kind\n")
            self.write(
                self.ctx.archive_path, "".join(json.dumps(r) + "\n" for r in ARCHIVE_ROWS)
            )
            self.write(self.ctx.memory_path, "- [2026-12-01][user] remember\n")
            plan = self.ctx.captain_dir / "plans" / "v1"
            self.write(plan / "plan.md", PLAN)
            self.write(plan / "checklist.md", "- [x] a\n- [ ] b\n")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def make_app(self) -> "OmcApp":
        return OmcApp(self.ctx, today=TODAY, use_herdr=False)

    def labels(self, app) -> list[str]:
        tree = app.query_one("#nav", Tree)
        out: list[str] = []

        def walk(node):
            for child in node.children:
                out.append(str(child.label))
                walk(child)

        walk(tree.root)
        return out

    async def select(self, app, pilot, label: str, under: str | None = None) -> None:
        """Select the first node whose label starts with `label`.

        Searches the startup section first, then Global, then the other sections.
        With `under`, only inside the section whose header starts with `under`.
        """
        tree = app.query_one("#nav", Tree)
        sections = list(tree.root.children)
        if under is not None:
            sections = [n for n in sections if str(n.label).startswith(under)]
        else:
            sections = [sections[1], sections[0], *sections[2:]] if len(sections) > 1 else sections
        for section in sections:
            stack = [section]
            while stack:
                node = stack.pop(0)
                if str(node.label).startswith(label):
                    parent = node.parent
                    while parent is not None:
                        parent.expand()
                        parent = parent.parent
                    await pilot.pause()
                    tree.select_node(node)
                    await pilot.pause()
                    return
                stack = [*node.children, *stack]
        raise AssertionError(f"no node {label}")


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class ShellTest(UiCase):
    async def test_tree_shows_sections(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            labels = self.labels(app)
            self.assertIn("Global", labels)
            self.assertIn(self.folder.name, labels)
            self.assertIn("Lessons (1)", labels)
            self.assertIn("Memory (1)", labels)
            self.assertIn("Archive (2)", labels)
            self.assertIn("v1  ✓ 1/2", labels)
            self.assertEqual(app.title, "oh-my-captain — folder")

    async def test_toggle_raw_rendered(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "v1")
            await pilot.pause()
            pane = app.query_one("#plan-tabs MarkdownPane")
            self.assertTrue(pane.query_one(Markdown).display)
            await pilot.press("m")
            await pilot.pause()
            area = pane.query_one(TextArea)
            self.assertTrue(area.display)
            self.assertEqual(area.text, PLAN)
            self.assertEqual(str(pane.query_one(".mode-label").render()), "Raw")
            await pilot.press("m")
            await pilot.pause()
            self.assertTrue(pane.query_one(Markdown).display)
            self.assertFalse(area.display)

    async def test_click_label_toggles(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.click(".mode-label")
            await pilot.pause()
            self.assertTrue(app.raw)
            self.assertTrue(app.query_one("#view-lessons", EntriesView).query_one(TextArea).display)

    async def test_mouse_selects_node(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            tree = app.query_one("#nav", Tree)
            node = next(
                c for c in tree.root.children[0].children if str(c.label).startswith("Archive")
            )
            await pilot.click("#nav", offset=(6, node.line + 1 - tree.scroll_y))
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-archive")
            self.assertEqual(app.query_one("#archive-table", DataTable).row_count, 2)

    async def test_archive_filter(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Archive")
            app.query_one("#archive-filter", Input).focus()
            await pilot.press("s", "e", "c", "o", "n", "d")
            await pilot.pause()
            self.assertEqual(app.query_one("#archive-table", DataTable).row_count, 1)

    async def test_pending_loads(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Pending")
            await app.workers.wait_for_complete()
            await pilot.pause()
            table = app.query_one("#pending-table", DataTable)
            self.assertEqual(table.row_count, 1)

    async def test_theme_saved(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            app.theme = "nord"
            await pilot.pause()
        self.assertIn('theme = "nord"', self.ctx.user_config.read_text(encoding="utf-8"))
        again = self.make_app()
        async with again.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertEqual(again.theme, "nord")

    async def test_reload_and_help(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.write(self.ctx.memory_path, "- [2026-12-01][user] a\n- [2026-12-01][user] b\n")
            await pilot.press("r")
            await pilot.pause()
            self.assertIn("Memory (2)", self.labels(app))
            await pilot.press("question_mark")
            await pilot.pause()
            self.assertEqual(len(app.screen_stack), 2)
            await pilot.press("escape")
            await pilot.pause()
            self.assertEqual(len(app.screen_stack), 1)

    async def test_focus_folder_keeps_view(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("f")
            await pilot.pause()
            self.assertNotEqual(app.query_one("#views").current, "view-nodata")

    async def test_reload_refreshes_open_plan(self):
        app = self.make_app()
        plan_file = self.ctx.captain_dir / "plans" / "v1" / "plan.md"
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "v1")
            await pilot.pause()
            self.write(plan_file, "# Changed\n")
            await pilot.press("r")
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-plan")
            pane = app.query_one("#plan-tabs MarkdownPane")
            self.assertEqual(pane.query_one(TextArea).text, "# Changed\n")

    async def test_reload_keeps_selected_view(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Archive")
            await pilot.press("r")
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-archive")

    async def test_reload_after_plan_deleted(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "v1")
            await pilot.pause()
            shutil.rmtree(self.ctx.captain_dir / "plans" / "v1")
            await pilot.press("r")
            await pilot.pause()
            await pilot.pause()
            self.assertNotIn("v1  ✓ 1/2", self.labels(app))
            self.assertNotEqual(app.query_one("#views").current, "view-plan")

    async def test_quit(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("q")
        self.assertFalse(app.is_running)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class EmptyStateTest(UiCase):
    seed = False

    async def test_no_captain_data(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertIn("no captain data", self.labels(app))
            await self.select(app, pilot, "no captain data")
            self.assertEqual(app.query_one("#views").current, "view-nodata")
            self.assertEqual(str(app.query_one("#view-nodata", Static).render()), "no captain data")
            for label, view in (
                ("Lessons", "view-lessons"),
                ("Archive", "view-archive"),
                ("Config (", "view-config"),
            ):
                await self.select(app, pilot, label)
                self.assertEqual(app.query_one("#views").current, view)

    async def test_config_error_view(self):
        self.write(self.ctx.user_config, "harness = [\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Config (")
            tree = app.query_one("#config-tree", Tree)
            texts = [str(c.label) for c in tree.root.children]
            self.assertTrue(any("error" in t for t in texts))
            await pilot.press("r")
            await pilot.pause()


def snapshot(*roots: Path) -> dict[str, int]:
    return {
        str(p): p.stat().st_mtime_ns for root in roots for p in root.rglob("*") if p.is_file()
    }


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class EditTest(UiCase):
    seed = False

    def memory_items(self, app):
        return list(app.query("#view-memory EntryItem"))

    async def open_form(self, app, pilot, label, key="a"):
        await self.select(app, pilot, label)
        await pilot.press(key)
        await pilot.pause()
        self.assertIsInstance(app.screen, EntryForm)
        return app.screen

    async def test_add_memory_creates_file(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            form = await self.open_form(app, pilot, "Memory")
            await pilot.press(*"use tabs")
            form.query_one("#f-group", Select).value = "project"
            await pilot.pause()
            await pilot.click("#f-save")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, EntryForm)
        self.assertEqual(
            self.ctx.memory_path.read_text(encoding="utf-8"),
            "- [2026-12-26][project] use tabs\n",
        )

    async def test_add_lesson_new_tool_section(self):
        self.write(self.ctx.lessons_path, "# oh-my-captain lessons\n\n## user\n- [2026-12-01] be kind\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            form = await self.open_form(app, pilot, "Lessons")
            await pilot.press(*"pin")
            form.query_one("#f-group", Select).value = "tool:"
            await pilot.pause()
            form.query_one("#f-name", Input).value = "git"
            form.query_one("#f-expires", Input).value = "2027-01-01"
            form.submit()
            await pilot.pause()
        self.assertEqual(
            self.ctx.lessons_path.read_text(encoding="utf-8"),
            "# oh-my-captain lessons\n\n## user\n- [2026-12-01] be kind\n\n"
            "## tool:git\n- [2026-12-26][expires:2027-01-01] pin\n",
        )

    async def test_delete_memory_confirm(self):
        lines = ["- [2026-12-01][user] one\n", "- [2026-12-01][user] two\n", "- [2026-12-01][user] three\n"]
        original = "".join(lines)
        self.write(self.ctx.memory_path, original)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            items = self.memory_items(app)
            app.query_one("#view-memory ListView", ListView).index = items.index(items[1]) + 1
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await pilot.press("n")
            await pilot.pause()
            self.assertEqual(self.ctx.memory_path.read_text(encoding="utf-8"), original)
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
        self.assertEqual(
            self.ctx.memory_path.read_text(encoding="utf-8"), lines[0] + lines[2]
        )

    async def test_delete_with_button(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] one\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("d")
            await pilot.pause()
            await pilot.click("#c-yes")
            await pilot.pause()
        self.assertEqual(self.ctx.memory_path.read_text(encoding="utf-8"), "")

    async def test_edit_lesson_moves_section(self):
        self.write(
            self.ctx.lessons_path,
            "# oh-my-captain lessons\n\n## user\n- [2026-12-01] be kind\n- [2026-12-02] other\n\n"
            "## tool:git\n- [2026-12-03] rebase\n",
        )
        self.write(self.ctx.memory_path, "- [2026-12-01][user] remember\n")
        before = snapshot(self.home, self.folder)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            form = await self.open_form(app, pilot, "Lessons", "e")
            self.assertEqual(form.query_one("#f-text", Input).value, "be kind")
            form.query_one("#f-group", Select).value = "tool:git"
            await pilot.pause()
            form.submit()
            await pilot.pause()
        self.assertEqual(
            self.ctx.lessons_path.read_text(encoding="utf-8"),
            "# oh-my-captain lessons\n\n## user\n- [2026-12-02] other\n\n"
            "## tool:git\n- [2026-12-03] rebase\n- [2026-12-01] be kind\n",
        )
        after = snapshot(self.home, self.folder)
        lock = f"{self.ctx.lessons_path.resolve()}.lock"
        changed = [p for p in after if before.get(p) != after[p] and not p.endswith(".lock")]
        self.assertEqual(changed, [str(self.ctx.lessons_path)])
        self.assertEqual({Path(p).resolve() for p in set(after) - set(before)}, {Path(lock)})

    async def test_edit_memory_keeps_date_and_hint(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] old\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            form = await self.open_form(app, pilot, "Memory", "e")
            self.assertIn("new entry", str(form.query_one("#f-hint").render()))
            form.query_one("#f-text", Input).value = "new"
            form.submit()
            await pilot.pause()
        self.assertEqual(
            self.ctx.memory_path.read_text(encoding="utf-8"), "- [2026-12-01][user] new\n"
        )

    async def test_stale_edit_notifies(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] target\n- [2026-12-01][user] keep\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            outside = "- [2026-12-01][user] target rewritten\n- [2026-12-01][user] keep\n"
            self.write(self.ctx.memory_path, outside)
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            self.assertEqual(self.ctx.memory_path.read_text(encoding="utf-8"), outside)
            self.assertTrue(
                any(n.severity == "warning" and "changed on disk" in n.message for n in app._notifications)
            )
            texts = [str(i.span.text) for i in self.memory_items(app)]
            self.assertEqual(texts, ["target rewritten", "keep"])

    async def test_expired_dimmed(self):
        self.write(
            self.ctx.memory_path,
            "- [2025-01-01][user][expires:2026-01-01] old\n- [2026-12-01][user] fresh\n",
        )
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            old, fresh = self.memory_items(app)
            self.assertTrue(old.has_class("expired"))
            self.assertFalse(fresh.has_class("expired"))

    async def test_bad_expiry_rejected(self):
        original = "- [2026-12-01][user] keep\n"
        self.write(self.ctx.memory_path, original)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            form = await self.open_form(app, pilot, "Memory")
            form.query_one("#f-text", Input).value = "x"
            form.query_one("#f-expires", Input).value = "2026-13-40"
            form.submit()
            await pilot.pause()
            self.assertIs(app.screen, form)
            self.assertIn("Expiry", str(form.query_one("#f-error").render()))
        self.assertEqual(self.ctx.memory_path.read_text(encoding="utf-8"), original)

    async def test_filter_and_raw(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] apple\n- [2026-12-01][project] pear\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("slash")
            await pilot.press(*"pear")
            await pilot.pause()
            self.assertEqual([i.span.text for i in self.memory_items(app)], ["pear"])
            await pilot.press("enter")
            await pilot.press("m")
            await pilot.pause()
            area = app.query_one("#view-memory TextArea", TextArea)
            self.assertTrue(area.display)
            self.assertIn("apple", area.text)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class FinalReviewTest(UiCase):
    seed = False

    def notes(self, app, severity):
        return [n for n in app._notifications if n.severity == severity]

    def lock(self, path):
        directory = path.parent
        path.chmod(0o444)
        directory.chmod(0o555)

        def restore():
            directory.chmod(0o755)
            path.chmod(0o644)

        self._restores.append(restore)

    def setUp(self):
        super().setUp()
        self._restores = []

    def tearDown(self):
        for restore in self._restores:
            restore()
        super().tearDown()

    async def test_markup_in_archive_row_does_not_crash(self):
        row = {"id": "a", "repo": "r", "scope": "user", "action": "keep", "text": "see [/tmp] path",
               "ingested_at": "2026-12-01T00:00:00+00:00"}
        self.write(self.ctx.archive_path, json.dumps(row) + "\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Archive")
            table = app.query_one("#archive-table", DataTable)
            self.assertEqual(table.row_count, 1)
            self.assertEqual(str(table.get_row_at(0)[4]), "see [/tmp] path")

    async def test_delete_memory_with_markup_text(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] keep [/x] tag\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("d")
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await pilot.pause()
        self.assertNotIn("[/x]", self.ctx.memory_path.read_text(encoding="utf-8"))

    async def test_write_error_notifies(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] target\n")
        self.lock(self.ctx.memory_path)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            self.assertTrue(self.notes(app, "error"))
        self.assertEqual(
            self.ctx.memory_path.read_text(encoding="utf-8"), "- [2026-12-01][user] target\n"
        )

    async def test_invalid_utf8_write_notifies(self):
        self.ctx.memory_path.parent.mkdir(parents=True, exist_ok=True)
        self.ctx.memory_path.write_bytes(b"- [2026-12-01][user] caf\xe9\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            self.assertTrue(self.notes(app, "error"))

    async def test_theme_save_failure_notifies(self):
        self.ctx.user_config.parent.mkdir(parents=True, exist_ok=True)
        self.write(self.ctx.user_config, "[app]\ntheme = \"nord\"\n")
        self.lock(self.ctx.user_config)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            app.theme = "dracula"
            await pilot.pause()
            self.assertTrue(self.notes(app, "error"))

    async def test_palette_commands(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] x\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Archive")
            titles = {c.title for c in app.get_system_commands(app.screen)}
            self.assertIn("Reload", titles)
            self.assertIn("Help", titles)
            self.assertNotIn("Add", titles)
            await self.select(app, pilot, "Memory")
            titles = {c.title for c in app.get_system_commands(app.screen)}
            self.assertTrue({"Add", "Edit", "Delete", "Filter"} <= titles)

    async def test_edit_in_raw_mode_hints(self):
        self.write(self.ctx.memory_path, "- [2026-12-01][user] x\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory")
            await pilot.press("m")
            await pilot.press("a")
            await pilot.pause()
            self.assertTrue(any("list view" in n.message for n in self.notes(app, "information")))
