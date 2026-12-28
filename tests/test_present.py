import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from omc.board import plan_dir
from omc.board_data import load_board
from omc.data import Context
from omc.present import (
    COLUMNS,
    attention_text,
    board_columns,
    board_summary,
    build_nav,
    discover_projects,
    tree_groups,
    visible_items,
)
from tests.demo import seed

TODAY = date(2026, 12, 26)


class PresentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # The demo config scans ~/projects.
        home = mock.patch.dict(os.environ, {"HOME": str(self.root)})
        home.start()
        self.addCleanup(home.stop)
        self.ctx = seed(self.root)

    def nav(self, ctx: Context | None = None):
        ctx = ctx or self.ctx
        projects = discover_projects(ctx, use_herdr=False)
        return build_nav(ctx, projects, load_board(projects))

    def data(self):
        return load_board(discover_projects(self.ctx, use_herdr=False))

    def items(self, data):
        return visible_items(data, None, None, TODAY)

    def test_nav_order(self):
        nodes = self.nav().nodes
        self.assertEqual([n.label for n in nodes], ["Global", "trail-app", "garden-log", "recipe-box"])
        self.assertEqual([n.expanded for n in nodes], [True, True, False, False])

    def test_nav_counts(self):
        everything, trail = self.nav().nodes[:2]
        self.assertEqual((trail.need, trail.busy), (2, 2))
        board_all = everything.children[-1]
        self.assertEqual(board_all.label, "Board (all repos)")
        self.assertEqual((board_all.need, board_all.busy), (3, 3))

    def test_nav_plan_labels(self):
        trail = self.nav().nodes[1]
        plans = next(n for n in trail.children if n.label == "Plans")
        self.assertEqual(
            [n.label for n in plans.children],
            ["v3  ! 0 · ● 1 · ○ 1 · ✓ 0", "v2  ! 2 · ● 1 · ○ 3 · ✓ 1", "v1  ✓ 3/3"],
        )

    def test_nav_without_captain_data(self):
        folder = self.root / "empty"
        folder.mkdir()
        startup = self.nav(Context(home=self.ctx.home, folder=folder)).nodes[1]
        self.assertEqual([n.label for n in startup.children], ["no captain data", "Memory (0)"])

    def test_columns(self):
        columns = board_columns(self.items(self.data()))
        self.assertEqual([(c.status, c.label) for c in columns], list(COLUMNS))
        done = columns[-1]
        self.assertTrue(any(i.ignored for g in done.groups for i in g.items))
        keys = [(g.repo, g.plan) for g in done.groups]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(done.count, sum(len(g.items) for g in done.groups))
        self.assertEqual(done.items, ())

    def test_tree_groups(self):
        data = self.data()
        labels = [g.label for g in tree_groups(data, self.items(data), "all")]
        self.assertIn("trail-app · v2 — 2 need you", labels)
        repo = tree_groups(data, self.items(data), "repo")
        self.assertEqual([g.label for g in repo], [None])

        (plan_dir(self.ctx.folder, "v3") / "checklist.json").write_text("{bad", encoding="utf-8")
        data = self.data()
        labels = [g.label for g in tree_groups(data, self.items(data), "all")]
        self.assertIn("trail-app · v3 (unreadable)", labels)

    def test_board_summary(self):
        data = self.data()
        self.assertEqual(
            board_summary(data, self.items(data), "All repos"), "All repos · 15 items · 3 need you"
        )

    def test_attention_text(self):
        self.assertEqual(attention_text("Board", 2, 1), "Board  ! 2 · ● 1")
        self.assertEqual(attention_text("Board", 0, 0), "Board")
