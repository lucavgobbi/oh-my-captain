import shutil
import unittest
from unittest import mock

from omc import board, registry
from tests.test_app_board_ui import NOW
from tests.test_app_ui import HAS_TEXTUAL, UiCase

if HAS_TEXTUAL:
    from textual.widgets import Select, TextArea, Tree

    from omc_app.app import OmcApp
    from omc_app.board_view import BoardView
    from omc_app.forms import EntryForm


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class ProjectsTest(UiCase):
    seed = False

    def setUp(self):
        super().setUp()
        self.write(self.ctx.memory_path, "- [2026-12-01][user] folder fact\n")
        self.other = (self.home.parent / "other").resolve()
        self.write(self.other / ".oh-my-captain" / "memory.md", "- [2026-12-01][user] other fact\n")
        self.od = board.plan_dir(self.other, "v1")
        board.init(self.od, "v1", "Other", NOW)
        board.add_item(self.od, "Other task", NOW, status="needs-you", tags=["blocked"], note="?")
        registry.register(self.home, self.other, "2026-12-26")

    def sections(self, app):
        return list(app.query_one("#nav", Tree).root.children)

    def memory_texts(self, app):
        return [str(i.span.text) for i in app.query("#view-memory EntryItem")]

    async def test_sections_named_by_folder_startup_first(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            top = self.sections(app)
            labels = [str(n.label) for n in top]
            self.assertEqual(labels[0], "Global")
            self.assertTrue(labels[1].startswith("folder"))
            self.assertEqual(labels[2:], ["other  ! 1"])
            self.assertTrue(top[1].is_expanded)
            self.assertFalse(top[2].is_expanded)
            self.assertFalse(any("This folder" in label for label in self.labels(app)))

    async def test_other_project_memory_and_board(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="other")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-memory")
            texts = self.memory_texts(app)
            self.assertIn("other fact", texts)
            self.assertNotIn("folder fact", texts)
            await self.select(app, pilot, "Board", under="other")
            await pilot.pause()
            await pilot.pause()
            view = app.query_one("#view-board-repo", BoardView)
            self.assertTrue(any("Other task" in c.text.plain for c in view.query("Card")))
            self.assertTrue(str(view.query_one("#bb-bar").render()).startswith("other"))

    async def test_add_memory_goes_to_selected_project(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="other")
            await pilot.press("a")
            await pilot.pause()
            self.assertIsInstance(app.screen, EntryForm)
            await pilot.press(*"new fact")
            await pilot.click("#f-save")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, EntryForm)
        self.assertIn("new fact", (self.other / ".oh-my-captain" / "memory.md").read_text(encoding="utf-8"))
        self.assertNotIn("new fact", self.ctx.memory_path.read_text(encoding="utf-8"))

    async def test_other_project_plan_and_override(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "v1", under="other")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-plan")
            await self.select(app, pilot, "Config override", under="other")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-override")
            self.assertEqual(app.project_ctx.folder, self.other)
            self.assertEqual(app.query_one("#override-text").text, "none")

    async def test_startup_without_data_first(self):
        shutil.rmtree(self.ctx.captain_dir)
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            first = self.sections(app)[1]
            self.assertEqual(str(first.label), "folder")
            self.assertEqual([str(c.label) for c in first.children], ["no captain data", "Memory (0)"])

    async def test_refresh_keeps_expansion_when_counts_change(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                top = self.sections(app)
                top[2].expand()
                top[1].collapse()
                await pilot.pause()
                board.add_item(self.od, "Busy", NOW, status="in-progress")
                await pilot.pause(0.8)
                await pilot.pause()
                top = self.sections(app)
                self.assertEqual(str(top[2].label), "other  ! 1 · ● 1")
                self.assertTrue(top[2].is_expanded)
                self.assertFalse(top[1].is_expanded)
                board.add_item(self.od, "Busy 2", NOW, status="in-progress")
                await pilot.pause(0.8)
                await pilot.pause()
                top = self.sections(app)
                self.assertEqual(str(top[2].label), "other  ! 1 · ● 2")
                self.assertTrue(top[2].is_expanded)
                self.assertFalse(top[1].is_expanded)

    async def test_refresh_keeps_other_project_memory(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(120, 40)) as pilot:
                await self.select(app, pilot, "Memory", under="other")
                await pilot.pause()
                board.add_item(self.od, "Another", NOW, status="new")
                await pilot.pause(0.8)
                await pilot.pause()
                node = app.query_one("#nav", Tree).cursor_node
                self.assertEqual(node.data, ("view-memory", self.other))
                self.assertIn("other fact", self.memory_texts(app))
                self.assertEqual(app.project_ctx.folder, self.other)

    async def test_deleted_project_does_not_crash_refresh(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="other")
            await pilot.pause()
            shutil.rmtree(self.other)
            app.reload_all(discover=False)
            await pilot.pause()
            await pilot.pause()
            self.assertTrue(app.is_running)
            app.reload_all()
            await pilot.pause()
            self.assertTrue(app.is_running)

    async def test_selecting_section_header_keeps_view(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="folder")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-memory")
            await self.select(app, pilot, "other")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-memory")
            await self.select(app, pilot, "Plans", under="folder")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-memory")

    async def test_f_focuses_startup_section(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="other")
            await pilot.pause()
            await pilot.press("f")
            await pilot.pause()
            self.assertEqual(app.query_one("#nav", Tree).cursor_node.data, ("project", self.folder))

    async def test_board_filter_resets_when_project_changes(self):
        fd = board.plan_dir(self.folder, "v1")
        board.init(fd, "v1", "Folder", NOW)
        board.add_item(fd, "Folder task", NOW, status="new")
        board.init(board.plan_dir(self.folder, "v2"), "v2", "Two", NOW)
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await self.select(app, pilot, "Board", under="folder")
            await pilot.pause()
            view = app.query_one("#view-board-repo", BoardView)
            view.query_one("#bb-plan", Select).value = "v1"
            await pilot.pause()
            self.assertEqual(view.plan_filter, "v1")
            await self.select(app, pilot, "Board", under="other")
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(view.plan_filter, "")
            self.assertTrue(any("Other task" in c.text.plain for c in view.query("Card")))

    async def test_memory_add_does_not_recreate_deleted_project(self):
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "Memory", under="other")
            await pilot.pause()
            shutil.rmtree(self.other)
            await pilot.press("a")
            await pilot.pause()
            self.assertIsInstance(app.screen, EntryForm)
            await pilot.press(*"ghost")
            await pilot.click("#f-save")
            await pilot.pause()
            await pilot.pause()
            self.assertFalse(self.other.exists())

    async def test_reload_refreshes_plan_shown_from_header(self):
        self.write(self.ctx.captain_dir / "plans" / "v1" / "plan.md", "# Old\n")
        app = self.make_app()
        async with app.run_test(size=(120, 40)) as pilot:
            await self.select(app, pilot, "v1", under="folder")
            await pilot.pause()
            await self.select(app, pilot, "other")
            await pilot.pause()
            self.assertEqual(app.query_one("#views").current, "view-plan")
            self.write(self.ctx.captain_dir / "plans" / "v1" / "plan.md", "# Changed text\n")
            await pilot.press("r")
            await pilot.pause()
            await pilot.pause()
            pane = app.query_one("#plan-tabs MarkdownPane")
            self.assertIn("Changed text", pane.query_one("#raw", TextArea).text)
