import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from omc.board import plan_dir
from omc.board_data import BoardData, BoardItem, WorkerRef, load_board
from omc.data import Context
from omc.edit import parse_spans
from omc.present import (
    COLUMNS,
    archive_table,
    attention_text,
    board_columns,
    board_summary,
    build_nav,
    card_data,
    discover_projects,
    entry_group,
    group_entries,
    is_expired,
    lane_cell,
    row_matches,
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
        self.assertEqual((repo[0].repo, repo[0].plan), (None, None))
        v2 = next(g for g in tree_groups(data, self.items(data), "all") if g.label.startswith("trail-app · v2"))
        self.assertEqual((v2.repo, v2.plan), (self.ctx.folder, "v2"))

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

    def test_group_entries(self):
        memory = parse_spans("- [user] Alpha\n- bare\n- [project] beta\n- [user] gamma\n")
        self.assertEqual(
            [(name, [s.text for s in spans]) for name, spans in group_entries("memory", memory)],
            [("user", ["Alpha", "gamma"]), ("(none)", ["bare"]), ("project", ["beta"])],
        )
        self.assertEqual([name for name, _ in group_entries("memory", memory, " ALPHA ")], ["user"])
        self.assertEqual(group_entries("memory", memory, "nothing"), [])
        self.assertIsNone(entry_group("memory", memory[1]))
        lessons = parse_spans("- loose\n## tool:herdr\n- [user] a\n")
        self.assertEqual([name for name, _ in group_entries("lesson", lessons)], ["(none)", "tool:herdr"])

    def test_is_expired(self):
        spans = parse_spans("- [expires:2026-12-25] a\n- [expires:2026-12-26] b\n- c\n")
        self.assertEqual([is_expired(s, TODAY) for s in spans], [True, False, False])

    def test_archive_table(self):
        self.ctx.archive_path.write_text(
            '{"date": "2026-01-02", "ingested_at": "2026-12-01T00:00:00", "text": "a"}\n'
            '{"ingested_at": "2026-12-03T10:00:00", "repo": "r", "scope": "user", "action": "add"}\n'
            '{"text": "c"}\n',
            encoding="utf-8",
        )
        rows = archive_table(self.ctx)
        self.assertEqual(rows, [
            ("2026-12-03", "r", "user", "add", ""),
            ("2026-01-02", "", "", "", "a"),
            ("", "", "", "", "c"),
        ])
        self.assertEqual([row_matches(r, " USER ") for r in rows], [True, False, False])
        self.assertTrue(row_matches(rows[2], ""))


def item(item_id: int, status: str, **over) -> BoardItem:
    fields = dict(
        repo=Path("/x/app"), plan="v1", id=item_id, title=f"t{item_id}", status=status, tags=(),
        note="why", ignored=False, waiting=(), waited_by=(), workers=(), done_at=None, ignored_at=None,
    )
    return BoardItem(**{**fields, **over})


class CardTest(unittest.TestCase):
    def test_card_data(self):
        active = WorkerRef("w1", "claude", "haiku", "impl", "active")
        ended = WorkerRef("w2", "claude", "haiku", "impl", "done")
        first = item(1, "new")
        asking = item(2, "needs-you", waiting=(1, 9), workers=(active, ended))
        data = BoardData(items=[first, asking])
        card = card_data(data, asking, True)
        self.assertEqual(
            (card.note, card.workers, card.waits, card.badge),
            ("why", (active,), ("t1", "#9"), "app · v1"),
        )
        self.assertEqual(card_data(data, asking, False).badge, "")
        self.assertEqual(card_data(data, first, False).note, "")
        self.assertEqual(card_data(data, item(3, "needs-you", ignored=True), False).note, "")

    def test_lane_cell(self):
        done, ignored, new = item(1, "done"), item(2, "done", ignored=True), item(3, "new")
        cell = lane_cell([done, ignored, new])
        self.assertEqual((cell.done, cell.items), (1, (ignored, new)))
