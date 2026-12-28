"""One locked folder or bad file must not break what covers every project."""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from omc.board_data import fingerprint, load_board, watch_paths
from omc.data import archive_rows, list_plans, load_config, pending_by_repo, Context
from omc.present import board_summary, build_nav, discover_projects, folder_rows, tree_groups
from omc.registry import load
from tests.demo import seed
from tests.test_app_ui import HAS_TEXTUAL

if HAS_TEXTUAL:
    from textual.widgets import Tree

    from omc_app.app import OmcApp

TODAY = date(2026, 12, 26)
DEEP = "[" * 200000


class LockedCase:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # The demo config scans ~/projects.
        home = mock.patch.dict(os.environ, {"HOME": str(self.root)})
        home.start()
        self.addCleanup(home.stop)
        self.ctx = seed(self.root)
        self.recipe = self.root / "projects" / "recipe-box"
        captain = self.recipe / ".oh-my-captain"
        self.lockable = (self.recipe, captain, captain / "plans")

    def lock(self, path: Path) -> None:
        if os.geteuid() == 0:
            self.skipTest("root ignores permissions")
        mode = path.stat().st_mode
        path.chmod(0)
        self.addCleanup(self.unlock, path, mode)

    def unlock(self, path: Path, mode: int = 0o755) -> None:
        if path.exists():
            path.chmod(mode)


class LockedTest(LockedCase, unittest.TestCase):
    def check_marked(self):
        projects = discover_projects(self.ctx, use_herdr=False)
        self.assertIn(self.recipe, projects)
        data = load_board(projects)
        self.assertEqual(list(data.unreadable_repos), [self.recipe])
        labels = [n.label for n in build_nav(self.ctx, projects, data).nodes]
        self.assertEqual(labels, ["Global", "trail-app", "garden-log", "recipe-box  (unreadable)"])
        group = tree_groups(data, data.items, "all")[-1]
        self.assertEqual((group.label, group.repo, group.plan), ("recipe-box (unreadable)", self.recipe, None))
        self.assertTrue(board_summary(data, data.items, "All repos").endswith(" · 1 (unreadable)"))
        fingerprint(watch_paths(projects, self.ctx.home))
        statuses, error = pending_by_repo(self.ctx, use_herdr=False)
        self.assertEqual([s.repo.name for s in statuses], ["garden-log", "trail-app"])
        self.assertIn("recipe-box", error)

    def test_locked_folders_mark_the_project(self):
        for path in self.lockable:
            with self.subTest(path.name):
                mode = path.stat().st_mode
                self.lock(path)
                self.check_marked()
                self.unlock(path, mode)

    def test_locked_plan_is_an_unreadable_plan(self):
        self.lock(self.recipe / ".oh-my-captain" / "plans" / "v1")
        data = load_board([self.recipe])
        self.assertEqual([(p.plan, bool(p.unreadable)) for p in data.plans], [("v1", True)])
        found = list_plans(Context(home=self.ctx.home, folder=self.recipe))
        self.assertEqual([(p.name, p.unreadable) for p in found], [("v1", True)])
        fingerprint(watch_paths([self.recipe], self.ctx.home))

    def test_locked_working_folder_lists_as_empty(self):
        working = self.ctx.folder / ".oh-my-captain" / "plans" / "v2" / "working_folder"
        self.lock(working)
        self.assertEqual(folder_rows(working), ([], 0))

    def test_locked_startup_project_keeps_the_others(self):
        self.lock(self.ctx.captain_dir)
        projects = discover_projects(self.ctx, use_herdr=False)
        self.assertEqual([p.name for p in projects], ["trail-app", "garden-log", "recipe-box"])
        self.assertIsNotNone(load_config(self.ctx, TODAY).error)

    def test_unregistered_locked_folders_are_skipped(self):
        stray = self.root / "projects" / "stray"
        stray.mkdir()
        self.lock(stray)
        self.assertNotIn(stray, discover_projects(self.ctx, use_herdr=False))

    def test_registered_behind_a_locked_parent_is_listed(self):
        repo = self.root / "vault" / "app"
        repo.mkdir(parents=True)
        (self.ctx.home / "repos.json").write_text(
            json.dumps({"repos": [{"path": str(repo), "last_seen": "2026-12-26"}]})
        )
        self.lock(repo.parent)
        self.assertEqual([r.exists for r in load(self.ctx.home)], [True])
        self.assertIn(repo, discover_projects(self.ctx, use_herdr=False))


class DeepJsonTest(LockedCase, unittest.TestCase):
    def test_checklist(self):
        (self.recipe / ".oh-my-captain" / "plans" / "v1" / "checklist.json").write_text(DEEP)
        self.assertEqual([p.plan for p in load_board([self.recipe]).plans if p.unreadable], ["v1"])

    def test_archive(self):
        self.ctx.archive_path.write_text(DEEP + '\n{"text": "kept"}\n')
        self.assertEqual(archive_rows(self.ctx), [{"text": "kept"}])

    def test_registry(self):
        (self.ctx.home / "repos.json").write_text(DEEP)
        with mock.patch("sys.stderr"):
            self.assertEqual(load(self.ctx.home), [])

    def test_bad_harvest_state_is_reported_and_kept(self):
        path = self.ctx.home / "state" / "harvest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        for text in ("[]", '{"a": 1}', DEEP):
            path.write_text(text)
            statuses, error = pending_by_repo(self.ctx, use_herdr=False)
            self.assertEqual(statuses, [], text[:9])
            self.assertIn("harvest.json", error)
            self.assertEqual(path.read_text(), text)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class TerminalTest(LockedCase, unittest.IsolatedAsyncioTestCase):
    async def opened(self) -> list[str]:
        app = OmcApp(self.ctx, today=TODAY, use_herdr=False)
        async with app.run_test(size=(160, 50)) as pilot:
            await pilot.pause()
            app._poll()
            await pilot.pause()
            self.assertTrue(app.is_running)
            return [str(n.label) for n in app.query_one("#nav", Tree).root.children]

    async def test_opens_with_a_locked_project(self):
        self.lock(self.recipe)
        self.assertEqual((await self.opened())[-1], "recipe-box  (unreadable)")

    async def test_opens_with_wrong_shaped_config(self):
        for text in ('app = "x"\n', 'harness = "x"\n', "[roles]\nreview = 1\n"):
            self.ctx.user_config.write_text(text)
            self.assertEqual((await self.opened())[1], "trail-app  ! 2 · ● 2", text)


if __name__ == "__main__":
    unittest.main()
