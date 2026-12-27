import tempfile
import unittest
from datetime import date
from pathlib import Path

from omc import board
from omc_app.board_data import (
    column_of,
    deps_lanes,
    filter_items,
    fingerprint,
    in_done_window,
    load_board,
    watch_paths,
)
from omc_app.data import Context, list_plans

NOW = "2026-12-27T10:00:00"


class BoardDataTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.d = self.plan("v1", "One")

    def plan(self, name, title, repo=None):
        d = board.plan_dir(repo or self.repo, name)
        board.init(d, name, title, NOW)
        return d

    def ignore(self, d, item_id):
        rev = board.read_checklist(d)["rev"]
        board.set_ignored(d, item_id, True, rev, NOW)

    def board(self, **kw):
        return load_board([self.repo], **kw)

    def test_load_board_items_with_workers_and_waiting(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW, waits_on=[1])
        board.add_worker(self.d, "w1", NOW, role="coding", harness="claude", model="haiku", items=[1])
        board.set_worker(self.d, "w1", NOW, state="done")
        board.add_worker(self.d, "w2", NOW, role="review", harness="codex", model="o", items=[1])
        data = self.board()
        a, b = data.items
        self.assertEqual((a.repo, a.plan, a.id), (self.repo, "v1", 1))
        self.assertEqual(a.waited_by, (2,))
        self.assertEqual(b.waiting, (1,))
        self.assertEqual([(w.name, w.state) for w in a.workers], [("w1", "done"), ("w2", "active")])
        self.assertEqual(a.workers[1].harness, "codex")
        self.assertEqual(b.workers, ())
        self.assertEqual(data.plans[0].title, "One")

    def test_finished_plans_excluded_by_default(self):
        board.finish(self.d, NOW)
        self.assertEqual(self.board().plans, [])
        self.assertEqual(len(self.board(include_finished=True).plans), 1)

    def test_md_only_plans_not_on_board(self):
        md = self.repo / ".oh-my-captain" / "plans" / "v2"
        md.mkdir(parents=True)
        (md / "checklist.md").write_text("- [ ] x\n")
        self.assertEqual([p.plan for p in self.board().plans], ["v1"])

    def test_unreadable_plan_skipped_with_flag(self):
        board.add_item(self.d, "a", NOW)
        (self.d / "checklist.json").write_text("{nope")
        for flag in (False, True):
            data = self.board(include_finished=flag)
            self.assertEqual(data.items, [])
            p = data.plans[0]
            self.assertIn("invalid JSON", p.unreadable)
            self.assertEqual((p.title, p.finished, p.rev, p.counts, p.needs_you), ("", False, 0, {}, 0))

    def test_column_of_ignored_is_done(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW)
        self.ignore(self.d, 1)
        a, b = self.board().items
        self.assertEqual((column_of(a), column_of(b)), ("done", "new"))

    def test_ignored_needs_you_not_counted(self):
        board.add_item(self.d, "a", NOW, status="needs-you", tags=["task"], note="do")
        self.assertEqual(self.board().plans[0].needs_you, 1)
        self.ignore(self.d, 1)
        p = self.board().plans[0]
        self.assertEqual(p.needs_you, 0)
        self.assertEqual(p.counts["done"], 1)
        self.assertEqual(p.counts["needs-you"], 0)

    def test_in_done_window_7_days(self):
        board.add_item(self.d, "a", "2026-12-20T09:00:00", status="done")
        board.add_item(self.d, "b", "2026-12-19T09:00:00", status="done")
        board.add_item(self.d, "c", NOW)
        a, b, c = self.board().items
        today = date(2026, 12, 27)
        self.assertTrue(in_done_window(a, today))
        self.assertFalse(in_done_window(b, today))
        self.assertFalse(in_done_window(c, today))

    def test_in_done_window_uses_ignored_at(self):
        board.add_item(self.d, "a", NOW)
        board.set_ignored(self.d, 1, True, board.read_checklist(self.d)["rev"], "2026-12-26T08:00:00")
        self.assertTrue(in_done_window(self.board().items[0], date(2026, 12, 27)))

    def test_filter_by_repo_and_plan(self):
        other = self.root / "other"
        d2 = self.plan("v1", "Other", other)
        d3 = self.plan("v2", "Two")
        for d in (self.d, d2, d3):
            board.add_item(d, "x", NOW)
        data = load_board([self.repo, other])
        self.assertEqual(len(filter_items(data, None, None)), 3)
        self.assertEqual(len(filter_items(data, self.repo, None)), 2)
        self.assertEqual(len(filter_items(data, self.repo, "v2")), 1)
        self.assertEqual(len(filter_items(data, None, "v1")), 2)

    def test_watch_paths_and_fingerprint_changes_on_write(self):
        home = self.root / "home"
        paths = watch_paths([self.repo], home)
        self.assertEqual(
            paths,
            [self.d.parent, self.d, self.d / "checklist.json", self.d / "workers.json",
             home / "repos.json"],
        )
        before = fingerprint(paths)
        self.assertEqual(before[-1], (home / "repos.json", None, None))
        board.add_item(self.d, "a", NOW)
        self.assertNotEqual(fingerprint(paths), before)

    def test_new_plan_changes_fingerprint_even_with_stale_paths(self):
        home = self.root / "home"
        paths = watch_paths([self.repo], home)
        before = fingerprint(paths)
        self.plan("v4", "Four")
        self.assertNotEqual(fingerprint(paths), before)
        self.assertNotEqual(fingerprint(watch_paths([self.repo], home)), before)

    def test_new_repo_plans_dir_changes_fingerprint_with_stale_paths(self):
        fresh = self.root / "fresh"
        paths = watch_paths([fresh], self.root / "home")
        before = fingerprint(paths)
        self.plan("v1", "New", fresh)
        self.assertNotEqual(fingerprint(paths), before)

    def test_deps_lanes_layers(self):
        for title in ("a", "b", "c", "d"):
            board.add_item(self.d, title, NOW)
        board.set_item(self.d, 2, NOW, waits_on=[1])
        board.set_item(self.d, 3, NOW, waits_on=[2, 4])
        self.ignore(self.d, 4)
        lanes = deps_lanes(self.board().items)
        self.assertEqual(len(lanes), 1)
        label, columns = lanes[0]
        self.assertEqual(label, "repo · v1")
        self.assertEqual([[i.id for i in col] for col in columns], [[1, 4], [2], [3]])
        self.assertTrue(columns[0][1].ignored)

    def test_deps_lanes_one_lane_per_plan(self):
        self.plan("v2", "Two")
        board.add_item(self.d, "a", NOW)
        board.add_item(board.plan_dir(self.repo, "v2"), "b", NOW)
        lanes = deps_lanes(self.board().items)
        self.assertEqual([l for l, _ in lanes], ["repo · v1", "repo · v2"])

    def test_list_plans_counts_from_json(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW, status="needs-you", tags=["task"], note="n")
        board.add_item(self.d, "c", NOW, status="done")
        board.add_item(self.d, "d", NOW)
        self.ignore(self.d, 4)
        md = self.repo / ".oh-my-captain" / "plans" / "v0"
        md.mkdir(parents=True)
        (md / "checklist.md").write_text("- [x] x\n")
        plans = {p.name: p for p in list_plans(Context(home=self.root, folder=self.repo))}
        self.assertEqual(
            plans["v1"].counts, {"new": 1, "in-progress": 0, "needs-you": 1, "done": 2}
        )
        self.assertIsNone(plans["v0"].counts)
        self.assertEqual((plans["v0"].done, plans["v0"].total), (1, 1))

    def test_list_plans_counts_none_when_unreadable(self):
        (self.d / "checklist.json").write_text("{nope")
        plans = list_plans(Context(home=self.root, folder=self.repo))
        self.assertIsNone(plans[0].counts)


if __name__ == "__main__":
    unittest.main()
