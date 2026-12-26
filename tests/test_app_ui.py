import importlib.util
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

HAS_TEXTUAL = importlib.util.find_spec("textual") is not None

if HAS_TEXTUAL:
    from textual.widgets import DataTable, Input, Markdown, Static, TextArea, Tree

    from omc_app.app import OmcApp
    from omc_app.data import Context
    from omc_app.views import MarkdownPane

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

    async def select(self, app, pilot, label: str) -> None:
        tree = app.query_one("#nav", Tree)
        stack = [tree.root]
        while stack:
            node = stack.pop()
            if str(node.label).startswith(label):
                tree.select_node(node)
                await pilot.pause()
                return
            stack.extend(node.children)
        raise AssertionError(f"no node {label}")


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class ShellTest(UiCase):
    async def test_tree_shows_sections(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            labels = self.labels(app)
            self.assertIn("Global", labels)
            self.assertIn("This folder", labels)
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
            self.assertTrue(app.query_one("#view-lessons", MarkdownPane).query_one(TextArea).display)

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


if __name__ == "__main__":
    unittest.main()
