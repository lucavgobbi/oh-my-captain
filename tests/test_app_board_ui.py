import json
import unittest

from unittest import mock

from omc import board, registry
from tests.test_app_ui import HAS_TEXTUAL, TODAY, UiCase

if HAS_TEXTUAL:
    from textual.widgets import Select, Tree

    from omc_app.app import OmcApp
    from omc_app.board_view import BoardView, Card, DoneGroup
    from omc_app.forms import ConfirmScreen

NOW = "2026-12-26T10:00:00"
OLD = "2026-12-01T10:00:00"


class BoardCase(UiCase):
    seed = False

    def setUp(self):
        super().setUp()
        self.d = board.plan_dir(self.folder, "v3")
        board.init(self.d, "v3", "Third", NOW)
        board.add_item(self.d, "Pick a name", NOW, status="needs-you", tags=["blocked"], note="Which one?")
        board.add_item(self.d, "Write parser", NOW, status="in-progress")
        board.add_item(self.d, "Write docs", NOW, status="new", waits_on=[2])
        board.add_item(self.d, "Ship it", NOW, status="done")
        board.add_item(self.d, "Old thing", OLD, status="done")
        board.add_worker(self.d, "w1", NOW, role="impl", harness="claude", model="haiku", items=[2])
        self.other = self.home.parent / "other"
        o = board.plan_dir(self.other, "v1")
        board.init(o, "v1", "Other", NOW)
        board.add_item(o, "Other task", NOW, status="new")
        registry.register(self.home, self.other, "2026-12-26")

    def view(self, app, scope="repo") -> "BoardView":
        return app.query_one(f"#view-board-{scope}", BoardView)

    async def open(self, app, pilot, scope="repo"):
        await self.select(app, pilot, "Board (all repos)" if scope == "all" else "Board")
        await pilot.pause()
        await pilot.pause()
        return self.view(app, scope)

    def heads(self, view):
        return [str(h.content) for h in view.query(".col-head")]

    def card_texts(self, view):
        return [c.text.plain for c in view.query(Card)]


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class BoardViewTest(BoardCase):
    async def test_board_columns_order_and_counts(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            self.assertEqual(
                self.heads(view), ["Needs you (1)", "New (1)", "In progress (1)", "Done (1)"]
            )

    async def test_needs_you_card_shows_tag_and_note(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            card = next(t for t in self.card_texts(view) if "Pick a name" in t)
            self.assertIn("blocked", card)
            self.assertIn("Which one?", card)

    async def test_card_shows_active_worker(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            card = next(t for t in self.card_texts(view) if t.startswith("Write parser"))
            self.assertIn("claude", card)
            self.assertIn("haiku", card)
            waiting = next(t for t in self.card_texts(view) if t.startswith("Write docs"))
            self.assertIn("waits:", waiting)

    async def test_badge_when_unfiltered_hidden_when_plan_filtered(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            self.assertTrue(all("folder · v3" in t for t in self.card_texts(view)))
            view.query_one("#bb-plan", Select).value = "v3"
            await pilot.pause()
            await pilot.pause()
            self.assertTrue(self.card_texts(view))
            self.assertFalse(any("folder · v3" in t for t in self.card_texts(view)))

    async def test_all_repos_includes_second_repo(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot, "all")
            self.assertTrue(any("Other task" in t for t in self.card_texts(view)))
            self.assertTrue(any("Pick a name" in t for t in self.card_texts(view)))
            repo_view = self.view(app, "repo")
            self.assertFalse(any("Other task" in t for t in self.card_texts(repo_view)))

    async def test_done_older_than_7_days_hidden(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            groups = list(view.query(DoneGroup))
            self.assertEqual(len(groups), 1)
            self.assertIn("1 item", groups[0].text.plain)
            groups[0].toggle()
            await pilot.pause()
            await pilot.pause()
            texts = self.card_texts(view)
            self.assertTrue(any("Ship it" in t for t in texts))
            self.assertFalse(any("Old thing" in t for t in texts))

    def tree_labels(self, view):
        tree = view.query_one(Tree)
        out = []

        def walk(node, depth):
            for c in node.children:
                out.append((depth, str(c.label)))
                walk(c, depth + 1)

        walk(tree.root, 0)
        return out

    async def test_tree_mode_groups(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            view.action_cycle_mode()
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(view.mode, "tree")
            labels = self.tree_labels(view)
            self.assertEqual(
                [l for d, l in labels if d == 0],
                ["Needs you (1)", "New (1)", "In progress (1)", "Done (1)"],
            )
            self.assertTrue(any(d == 2 and "w1" in l for d, l in labels))
            view = await self.open(app, pilot, "all")
            view.action_cycle_mode()
            await pilot.pause()
            await pilot.pause()
            labels = self.tree_labels(view)
            top = [l for d, l in labels if d == 0]
            self.assertEqual(len(top), 2)
            self.assertTrue(any("1 need you" in l for l in top))
            self.assertTrue(any(d == 1 and l.startswith("Needs you") for d, l in labels))

    async def test_cycle_reaches_deps_mode(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            view.action_cycle_mode()
            view.action_cycle_mode()
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(view.mode, "deps")
            view.action_cycle_mode()
            await pilot.pause()
            self.assertEqual(view.mode, "board")

    async def focus_card(self, view, pilot, title):
        card = next(c for c in view.query(Card) if c.text.plain.startswith(title))
        card.focus()
        await pilot.pause()
        return card

    def ignored_on_disk(self, item_id=1):
        data = json.loads((self.d / "checklist.json").read_text())
        return next(i for i in data["items"] if i["id"] == item_id)["ignored"]

    async def test_ignore_moves_card_to_done_with_label(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.focus_card(view, pilot, "Pick a name")
            await pilot.press("i")
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await pilot.pause()
            await pilot.pause()
            await pilot.pause()
            self.assertTrue(self.ignored_on_disk())
            self.assertEqual(self.heads(view)[0], "Needs you (0)")
            card = next(t for t in self.card_texts(view) if "Pick a name" in t)
            self.assertIn("ignored", card)

    async def test_ignore_without_selection_does_nothing(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await self.open(app, pilot)
            await pilot.press("i")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, ConfirmScreen)

    async def test_ignore_stale_rev_reloads_and_notifies(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.focus_card(view, pilot, "Pick a name")
            await pilot.press("i")
            await pilot.pause()
            board.add_item(self.d, "Sneaky", NOW)
            await pilot.press("y")
            await pilot.pause()
            await pilot.pause()
            self.assertFalse(self.ignored_on_disk())
            self.assertTrue(any("try again" in n.message for n in app._notifications))

    async def test_ignore_oserror_notifies_instead_of_crashing(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.focus_card(view, pilot, "Pick a name")
            await pilot.press("i")
            await pilot.pause()
            with mock.patch("omc_app.board_view.set_ignored", side_effect=OSError("disk full")):
                await pilot.press("y")
                await pilot.pause()
                await pilot.pause()
            self.assertTrue(any("disk full" in n.message for n in app._notifications))

    async def test_unreadable_plan_label(self):
        (self.d / "checklist.json").write_text("{bad", encoding="utf-8")
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            self.assertIn("v3  (unreadable)", self.labels(app))

    async def test_plan_node_label_uses_counts(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            self.assertIn("v3  ! 1 · ● 1 · ○ 1 · ✓ 2", self.labels(app))
            self.assertIn("Board (all repos)  ! 1 · ● 1", self.labels(app))

    async def to_deps(self, view, pilot):
        view.action_cycle_mode()
        view.action_cycle_mode()
        await pilot.pause()
        await pilot.pause()
        self.assertEqual(view.mode, "deps")

    def lane_texts(self, view):
        return [w.content.plain for w in view.query(".lane-head")]

    async def test_deps_mode_shows_one_lane_per_plan(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot, "all")
            await self.to_deps(view, pilot)
            self.assertEqual(sorted(self.lane_texts(view)), ["folder · v3", "other · v1"])
            cells = " ".join(str(w.content) for w in view.query(".lane-cell"))
            self.assertIn("Write parser", cells)
            self.assertIn("Write docs", cells)
            self.assertIn("Other task", cells)
            self.assertEqual(len(list(view.query(".lane"))), 2)

    async def test_deps_collapses_leading_done_items(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.to_deps(view, pilot)
            cells = [str(w.content) for w in view.query(".lane-cell")]
            self.assertTrue(any("[✓ … 1]" in c for c in cells))

    async def test_deps_marks_ignored_items_in_place(self):
        board.set_ignored(self.d, 2, True, board.read_checklist(self.d)["rev"], NOW)
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.to_deps(view, pilot)
            cells = [str(w.content) for w in view.query(".lane-cell")]
            self.assertTrue(any("Write parser  ignored" in c for c in cells))

    async def test_ignore_in_deps_mode_does_nothing_and_selection_cleared(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            view = await self.open(app, pilot)
            await self.focus_card(view, pilot, "Pick a name")
            self.assertIsNotNone(view.selected_item())
            await self.to_deps(view, pilot)
            self.assertIsNone(view.selected_item())
            await pilot.press("i")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, ConfirmScreen)

    def column_of_card(self, view, title):
        for col in view.query(".column"):
            if any(title in c.text.plain for c in col.query(Card)):
                return str(col.query_one(".col-head").content)
        return None

    async def test_live_refresh_picks_up_external_write(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                view = await self.open(app, pilot)
                self.assertTrue(self.column_of_card(view, "Write docs").startswith("New"))
                board.set_item(self.d, 3, NOW, status="in-progress")
                await pilot.pause(0.8)
                await pilot.pause()
                self.assertTrue(self.column_of_card(view, "Write docs").startswith("In progress"))

    async def test_live_refresh_picks_up_new_plan(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                view = await self.open(app, pilot)
                d2 = board.plan_dir(self.folder, "v4")
                board.init(d2, "v4", "Fourth", NOW)
                board.add_item(d2, "Brand new", NOW)
                await pilot.pause(0.8)
                await pilot.pause()
                self.assertTrue(any("Brand new" in t for t in self.card_texts(view)))

    async def test_refresh_held_while_confirm_open(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                view = await self.open(app, pilot)
                await self.focus_card(view, pilot, "Pick a name")
                await pilot.press("i")
                await pilot.pause()
                stack = list(app.screen_stack)
                board.set_item(self.d, 3, NOW, status="in-progress")
                await pilot.pause(0.8)
                self.assertEqual(list(app.screen_stack), stack)
                self.assertTrue(self.column_of_card(view, "Write docs").startswith("New"))
                await pilot.press("escape")
                await pilot.pause(0.8)
                await pilot.pause()
                self.assertTrue(self.column_of_card(view, "Write docs").startswith("In progress"))

    async def test_refresh_keeps_selection(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                view = await self.open(app, pilot)
                await self.focus_card(view, pilot, "Write parser")
                board.set_item(self.d, 3, NOW, status="in-progress")
                await pilot.pause(0.8)
                await pilot.pause()
                self.assertEqual(view.selected_item().title, "Write parser")
                self.assertIn("Write parser", app.focused.text.plain)

    def nav_labels(self, app):
        tree = app.query_one("#nav", Tree)
        out, stack = [], [tree.root]
        while stack:
            node = stack.pop()
            out.append(str(node.label))
            stack.extend(node.children)
        return out

    async def test_refresh_keeps_nav_cursor(self):
        app = self.make_app()
        with mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                for label, data in [("Board", ("view-board-repo", self.folder)),
                                    ("Pending by repo", "view-pending"),
                                    ("v3", ("plan", self.folder, "v3"))]:
                    await self.select(app, pilot, label)
                    await pilot.pause()
                    tree = app.query_one("#nav", Tree)
                    self.assertEqual(tree.cursor_node.data, data)
                    board.add_item(self.d, f"Touch {label}", NOW)
                    await pilot.pause(0.8)
                    await pilot.pause()
                    self.assertEqual(tree.cursor_node.data, data)
                    kind = data[0] if isinstance(data, tuple) else data
                    want = "view-plan" if kind == "plan" else kind
                    self.assertEqual(app.query_one("#views").current, want)

    async def test_board_nav_labels_show_needs_you_and_in_progress(self):
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            labels = self.nav_labels(app)
            self.assertIn("Board (all repos)  ! 1 · ● 1", labels)
            self.assertIn("Board  ! 1 · ● 1", labels)

    async def test_board_nav_labels_plain_when_nothing_open(self):
        board.set_item(self.d, 1, NOW, status="done")
        board.set_worker(self.d, "w1", NOW, state="done")
        board.set_item(self.d, 2, NOW, status="done")
        app = self.make_app()
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            labels = self.nav_labels(app)
            self.assertIn("Board (all repos)", labels)
            self.assertIn("Board", labels)

    async def test_poll_does_not_call_herdr(self):
        calls = []

        def fake_cwds():
            calls.append(1)
            return [self.other]

        app = OmcApp(self.ctx, today=TODAY, use_herdr=True)
        with mock.patch("omc.discover.herdr_pane_cwds", fake_cwds), \
                mock.patch.object(OmcApp, "REFRESH_SECONDS", 0.2):
            async with app.run_test(size=(140, 40)) as pilot:
                view = await self.open(app, pilot)
                await pilot.pause(1.0)
                settled = len(calls)
                self.assertGreater(settled, 0)
                await pilot.pause(1.0)
                self.assertEqual(len(calls), settled)
                board.set_item(self.d, 3, NOW, status="in-progress")
                await pilot.pause(0.8)
                await pilot.pause()
                self.assertTrue(self.column_of_card(view, "Write docs").startswith("In progress"))
                self.assertEqual(len(calls), settled)
