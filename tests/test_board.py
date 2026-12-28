import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path

from omc import board
from omc.board import BoardError, StaleRevision
from omc.captain import captain_of, current_captain

NOW = "2026-12-27T10:00:00"


def _adder(d: str, n: int) -> None:
    for i in range(n):
        board.add_item(Path(d), f"t{i}", NOW)


class BoardBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.d = board.plan_dir(self.repo, "v1")
        board.init(self.d, "v1", "Plan one", NOW)

    def cl(self):
        return board.read_checklist(self.d)

    def item(self, i):
        return next(x for x in self.cl()["items"] if x["id"] == i)


class BoardTest(BoardBase):
    def test_plan_dir(self):
        self.assertEqual(self.d, self.repo / ".oh-my-captain" / "plans" / "v1")

    def test_init_creates_both_files(self):
        c = self.cl()
        w = board.read_workers(self.d)
        self.assertEqual((c["schema"], c["rev"], c["items"], c["finished"]), (1, 1, [], False))
        self.assertEqual(c["created"], "2026-12-27")
        self.assertEqual((w["schema"], w["rev"], w["workers"], w["plan"]), (1, 1, [], "v1"))

    def test_init_idempotent(self):
        board.add_item(self.d, "a", NOW)
        rev = self.cl()["rev"]
        board.init(self.d, "v1", "Other", NOW)
        self.assertEqual(self.cl()["rev"], rev)
        self.assertEqual(self.cl()["title"], "Plan one")

    def test_add_item_ids_increment_never_reused(self):
        ids = [board.add_item(self.d, t, NOW)["id"] for t in "abc"]
        self.assertEqual(ids, [1, 2, 3])
        self.assertEqual(self.cl()["next_id"], 4)
        data = self.cl()
        data["items"] = [i for i in data["items"] if i["id"] != 3]
        (self.d / "checklist.json").write_text(json.dumps(data))
        self.assertEqual(board.add_item(self.d, "d", NOW)["id"], 4)

    def test_item_keys(self):
        it = board.add_item(self.d, "a", NOW)
        self.assertEqual(
            set(it),
            {"id", "title", "status", "tags", "waits_on", "note", "ignored",
             "ignored_at", "done_at", "updated"},
        )

    def test_needs_you_requires_attention_tag_and_note(self):
        with self.assertRaises(BoardError):
            board.add_item(self.d, "a", NOW, status="needs-you", note="n")
        with self.assertRaises(BoardError):
            board.add_item(self.d, "a", NOW, status="needs-you", tags=["blocked"])
        it = board.add_item(self.d, "a", NOW, status="needs-you", tags=["blocked"], note="n")
        self.assertEqual(it["status"], "needs-you")
        with self.assertRaises(BoardError):
            board.set_item(self.d, it["id"], NOW, remove_tags=["blocked"])

    def test_invalid_status_refused(self):
        with self.assertRaises(BoardError):
            board.add_item(self.d, "a", NOW, status="weird")

    def test_leaving_needs_you_drops_attention_tags_keeps_note(self):
        it = board.add_item(self.d, "a", NOW, status="needs-you", tags=["blocked", "ui"], note="n")
        out = board.set_item(self.d, it["id"], NOW, status="in-progress")
        self.assertEqual(out["tags"], ["ui"])
        self.assertEqual(out["note"], "n")

    def test_waits_on_unknown_and_cycle_refused(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW)
        with self.assertRaises(BoardError):
            board.add_item(self.d, "c", NOW, waits_on=[99])
        board.set_item(self.d, 1, NOW, waits_on=[2])
        with self.assertRaises(BoardError):
            board.set_item(self.d, 2, NOW, waits_on=[1])
        with self.assertRaises(BoardError):
            board.set_item(self.d, 2, NOW, waits_on=[2])

    def test_done_refused_while_waiting(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW, waits_on=[1])
        with self.assertRaises(BoardError):
            board.set_item(self.d, 2, NOW, status="done")
        board.set_item(self.d, 1, NOW, status="done")
        self.assertEqual(board.set_item(self.d, 2, NOW, status="done")["status"], "done")

    def test_in_progress_allowed_while_waiting(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW, waits_on=[1])
        self.assertEqual(board.set_item(self.d, 2, NOW, status="in-progress")["status"], "in-progress")

    def test_done_sets_done_at_and_leaving_done_clears_it(self):
        board.add_item(self.d, "a", NOW)
        it = board.set_item(self.d, 1, "2026-12-28T00:00:00", status="done")
        self.assertEqual(it["done_at"], "2026-12-28T00:00:00")
        it = board.set_item(self.d, 1, NOW, status="in-progress")
        self.assertIsNone(it["done_at"])

    def test_ignored_dependency_does_not_block(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW, waits_on=[1])
        board.set_ignored(self.d, 1, True, self.cl()["rev"], NOW)
        c = self.cl()
        self.assertEqual(board.waiting_on(c, self.item(2)), [])
        self.assertEqual(board.set_item(self.d, 2, NOW, status="done")["status"], "done")

    def test_waiting_on_lists_open_ids(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW)
        board.add_item(self.d, "c", NOW, waits_on=[1, 2])
        board.set_item(self.d, 1, NOW, status="done")
        c = self.cl()
        self.assertEqual(board.waiting_on(c, self.item(3)), [2])

    def test_set_item_on_ignored_refused(self):
        board.add_item(self.d, "a", NOW)
        board.set_ignored(self.d, 1, True, self.cl()["rev"], NOW)
        with self.assertRaises(BoardError) as cm:
            board.set_item(self.d, 1, NOW, note="x")
        self.assertEqual(str(cm.exception), "item 1 was ignored by the user: skip it")

    def test_set_item_never_changes_ignored(self):
        board.add_item(self.d, "a", NOW)
        board.add_item(self.d, "b", NOW)
        board.set_ignored(self.d, 1, True, self.cl()["rev"], "2026-12-28T00:00:00")
        board.set_item(self.d, 2, NOW, status="in-progress", note="x")
        it = self.item(1)
        self.assertTrue(it["ignored"])
        self.assertEqual(it["ignored_at"], "2026-12-28T00:00:00")

    def test_set_ignored_stale_rev_raises(self):
        board.add_item(self.d, "a", NOW)
        rev = self.cl()["rev"]
        board.add_item(self.d, "b", NOW)
        before = (self.d / "checklist.json").read_text()
        with self.assertRaises(StaleRevision):
            board.set_ignored(self.d, 1, True, rev, NOW)
        self.assertEqual((self.d / "checklist.json").read_text(), before)

    def test_set_ignored_unknown_item(self):
        with self.assertRaises(BoardError):
            board.set_ignored(self.d, 9, True, self.cl()["rev"], NOW)

    def test_unignore_restores_status(self):
        board.add_item(self.d, "a", NOW, status="in-progress")
        board.set_ignored(self.d, 1, True, self.cl()["rev"], NOW)
        self.assertEqual(self.item(1)["status"], "in-progress")
        self.assertEqual(self.item(1)["ignored_at"], NOW)
        board.set_ignored(self.d, 1, False, self.cl()["rev"], NOW)
        self.assertEqual(self.item(1)["status"], "in-progress")
        self.assertIsNone(self.item(1)["ignored_at"])
        self.assertFalse(self.item(1)["ignored"])

    def test_tags_additive_and_untag(self):
        board.add_item(self.d, "a", NOW, tags=["x"])
        it = board.set_item(self.d, 1, NOW, add_tags=["y", "x"])
        self.assertEqual(it["tags"], ["x", "y"])
        it = board.set_item(self.d, 1, NOW, remove_tags=["x"])
        self.assertEqual(it["tags"], ["y"])

    def test_waits_on_replace_and_clear(self):
        for t in "abc":
            board.add_item(self.d, t, NOW)
        self.assertEqual(board.set_item(self.d, 3, NOW, waits_on=[1, 2])["waits_on"], [1, 2])
        self.assertEqual(board.set_item(self.d, 3, NOW, waits_on=[2])["waits_on"], [2])
        self.assertEqual(board.set_item(self.d, 3, NOW, waits_on=[])["waits_on"], [])

    def test_title_and_note(self):
        board.add_item(self.d, "a", NOW)
        it = board.set_item(self.d, 1, NOW, title="z", note="m")
        self.assertEqual((it["title"], it["note"]), ("z", "m"))

    def test_unknown_item(self):
        with self.assertRaises(BoardError):
            board.set_item(self.d, 5, NOW, note="x")

    def test_rev_increments_each_write(self):
        r0 = self.cl()["rev"]
        board.add_item(self.d, "a", "2026-12-28T01:00:00")
        self.assertEqual(self.cl()["rev"], r0 + 1)
        self.assertEqual(self.cl()["updated"], "2026-12-28T01:00:00")
        board.set_item(self.d, 1, NOW, note="x")
        self.assertEqual(self.cl()["rev"], r0 + 2)

    def test_refused_change_does_not_write(self):
        board.add_item(self.d, "a", NOW)
        rev = self.cl()["rev"]
        with self.assertRaises(BoardError):
            board.set_item(self.d, 1, NOW, status="needs-you")
        self.assertEqual(self.cl()["rev"], rev)

    def test_corrupt_file_raises(self):
        path = self.d / "checklist.json"
        good = json.loads(path.read_text())
        bad = {k: v for k, v in good.items() if k != "items"}
        for text in ("{not json", json.dumps(bad), json.dumps({**good, "items": 3})):
            path.write_text(text)
            with self.assertRaises(BoardError) as cm:
                board.read_checklist(self.d)
            self.assertIn(str(path), str(cm.exception))

    def test_corrupt_workers_raises(self):
        path = self.d / "workers.json"
        path.write_text(json.dumps({"schema": 1, "plan": "v1", "rev": 1, "workers": "x"}))
        with self.assertRaises(BoardError) as cm:
            board.read_workers(self.d)
        self.assertIn(str(path), str(cm.exception))

    def test_missing_file_names_fix(self):
        with self.assertRaises(BoardError) as cm:
            board.read_checklist(self.repo / "nowhere")
        self.assertIn("omc board init", str(cm.exception))

    def test_mutate_without_init_creates_no_file(self):
        d = board.plan_dir(self.repo, "v9")
        d.mkdir(parents=True)
        (d / "plan.md").write_text("x")
        with self.assertRaises(BoardError) as cm:
            board.add_item(d, "a", NOW)
        self.assertIn("omc board init", str(cm.exception))
        self.assertEqual([p.name for p in d.iterdir()], ["plan.md"])

    def test_bad_item_shapes_raise_board_error(self):
        path = self.d / "checklist.json"
        board.add_item(self.d, "a", NOW)
        good = json.loads(path.read_text())
        for key, val in [("note", None), ("title", 3), ("waits_on", ["x"]),
                         ("waits_on", [True]), ("tags", [1]), ("ignored", "no"),
                         ("done_at", 5), ("updated", None)]:
            data = json.loads(json.dumps(good))
            data["items"][0][key] = val
            path.write_text(json.dumps(data))
            with self.assertRaises(BoardError, msg=key) as cm:
                board.read_checklist(self.d)
            self.assertIn(str(path), str(cm.exception))
        for key in ("note", "ignored"):
            data = json.loads(json.dumps(good))
            del data["items"][0][key]
            path.write_text(json.dumps(data))
            with self.assertRaises(BoardError):
                board.add_item(self.d, "b", NOW)
        data = json.loads(json.dumps(good))
        data["next_id"] = True
        path.write_text(json.dumps(data))
        with self.assertRaises(BoardError):
            board.read_checklist(self.d)

    def test_concurrent_adds_keep_all_items(self):
        ps = [multiprocessing.Process(target=_adder, args=(str(self.d), 10)) for _ in range(4)]
        for p in ps:
            p.start()
        for p in ps:
            p.join()
            self.assertEqual(p.exitcode, 0)
        ids = [i["id"] for i in self.cl()["items"]]
        self.assertEqual(len(ids), 40)
        self.assertEqual(len(set(ids)), 40)

    def test_atomic_write_leaves_no_tmp(self):
        board.add_item(self.d, "a", NOW)
        names = sorted(p.name for p in self.d.iterdir())
        self.assertFalse([n for n in names if n.endswith(".tmp")])


class WorkersTest(BoardBase):
    def worker(self, name="w1", **kw):
        kw.setdefault("role", "coding")
        kw.setdefault("harness", "claude")
        kw.setdefault("model", "haiku")
        return board.add_worker(self.d, name, NOW, **kw)

    def workers(self):
        return board.read_workers(self.d)["workers"]

    def test_add_worker_defaults_active_and_started(self):
        w = self.worker()
        self.assertEqual((w["state"], w["started"], w["updated"]), ("active", NOW, NOW))
        self.assertEqual((w["effort"], w["kind"], w["where"], w["session"], w["items"], w["outcome"]),
                         ("default", "subagent", "", "", [], ""))
        self.assertEqual(board.read_workers(self.d)["rev"], 2)

    def test_duplicate_worker_name_refused(self):
        self.worker()
        with self.assertRaisesRegex(BoardError, "w1"):
            self.worker()

    def test_worker_items_accumulate_and_must_exist(self):
        a = board.add_item(self.d, "a", NOW)["id"]
        b = board.add_item(self.d, "b", NOW)["id"]
        self.worker(items=[a])
        w = board.set_worker(self.d, "w1", NOW, items=[b, a])
        self.assertEqual(w["items"], [a, b])
        with self.assertRaisesRegex(BoardError, "99"):
            board.set_worker(self.d, "w1", NOW, items=[99])
        with self.assertRaisesRegex(BoardError, "99"):
            self.worker("w2", items=[99])
        self.assertEqual(len(self.workers()), 1)

    def test_done_refused_while_active_worker_lists_item(self):
        a = board.add_item(self.d, "a", NOW)["id"]
        self.worker(items=[a])
        with self.assertRaisesRegex(BoardError, "w1"):
            board.set_item(self.d, a, NOW, status="done")
        board.set_worker(self.d, "w1", NOW, state="done")
        self.assertEqual(board.set_item(self.d, a, NOW, status="done")["status"], "done")

    def test_worker_done_while_item_in_progress_allowed(self):
        a = board.add_item(self.d, "a", NOW, status="in-progress")["id"]
        self.worker(items=[a])
        board.set_worker(self.d, "w1", NOW, state="done", outcome="ok")
        w = self.workers()[0]
        self.assertEqual((w["state"], w["outcome"]), ("done", "ok"))
        self.assertEqual(self.item(a)["status"], "in-progress")

    def test_finish_refused_with_open_items_lists_them(self):
        a = board.add_item(self.d, "alpha", NOW)["id"]
        b = board.add_item(self.d, "beta", NOW, status="in-progress")["id"]
        c = board.add_item(self.d, "gamma", NOW, status="done")["id"]
        e = board.add_item(self.d, "ignored one", NOW)["id"]
        board.set_ignored(self.d, e, True, self.cl()["rev"], NOW)
        with self.assertRaises(BoardError) as ctx:
            board.finish(self.d, NOW)
        msg = str(ctx.exception)
        for needle in (f"{a}", "alpha", f"{b}", "beta"):
            self.assertIn(needle, msg)
        self.assertNotIn("gamma", msg)
        self.assertNotIn("ignored one", msg)
        self.assertFalse(self.cl()["finished"])

    def test_finish_sets_finished(self):
        board.add_item(self.d, "a", NOW, status="done")
        self.assertTrue(board.finish(self.d, NOW)["finished"])
        self.assertTrue(self.cl()["finished"])

    def test_unknown_worker_name_raises(self):
        with self.assertRaisesRegex(BoardError, "nope"):
            board.set_worker(self.d, "nope", NOW, state="done")

    def test_bad_state_or_kind_refused(self):
        with self.assertRaisesRegex(BoardError, "kind"):
            self.worker(kind="pigeon")
        self.worker()
        with self.assertRaisesRegex(BoardError, "state"):
            board.set_worker(self.d, "w1", NOW, state="sleeping")
        self.assertEqual(len(self.workers()), 1)

    def test_active_workers(self):
        a = board.add_item(self.d, "a", NOW)["id"]
        self.worker(items=[a])
        self.worker("w2", items=[a])
        board.set_worker(self.d, "w2", NOW, state="cancelled")
        names = [w["name"] for w in board.active_workers(board.read_workers(self.d), a)]
        self.assertEqual(names, ["w1"])

    def test_bad_worker_shape_raises_board_error(self):
        self.worker()
        path = self.d / "workers.json"
        data = json.loads(path.read_text())
        data["workers"][0]["items"] = "x"
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(BoardError, "workers.json"):
            board.read_workers(self.d)


PANE = {"kind": "herdr", "pane": "wE:p1", "socket": "/s", "seen": NOW}


class CaptainTest(BoardBase):
    def captain(self):
        return self.cl().get("captain", "missing")

    def test_current_captain(self):
        env = {"HERDR_ENV": "1", "HERDR_PANE_ID": "wE:p1", "HERDR_SOCKET_PATH": "/s"}
        self.assertEqual(current_captain(env, NOW), PANE)
        self.assertEqual(current_captain({**env, "HERDR_SOCKET_PATH": ""}, NOW)["socket"], "")
        self.assertEqual(current_captain({"HERDR_PANE_ID": "wE:p1"}, NOW), None)
        self.assertEqual(current_captain({"HERDR_ENV": "0", "HERDR_PANE_ID": "wE:p1"}, NOW), None)
        self.assertIsNone(current_captain({"HERDR_ENV": "1"}, NOW))

    def test_captain_of_malformed(self):
        for value in ({}, {"captain": 5}, {"captain": {"kind": "herdr"}}):
            self.assertIsNone(captain_of(value))
            path = self.d / "checklist.json"
            path.write_text(json.dumps({**self.cl(), **value}))
            self.assertIn("items", board.read_checklist(self.d))
        self.assertEqual(captain_of({"captain": PANE}), PANE)

    def test_add_item_sets_captain_in_same_write(self):
        board.add_item(self.d, "a", NOW, captain=PANE)
        self.assertEqual(self.captain(), PANE)
        self.assertEqual(self.cl()["rev"], 2)

    def test_keep_leaves_captain_alone(self):
        board.add_item(self.d, "a", NOW, captain=PANE)
        board.add_item(self.d, "b", NOW)
        board.set_item(self.d, 1, NOW, status="done")
        board.set_item(self.d, 2, NOW, status="done")
        board.finish(self.d, NOW)
        self.assertEqual(self.captain(), PANE)

    def test_none_stores_null_and_set_item_replaces(self):
        board.add_item(self.d, "a", NOW, captain=PANE)
        board.set_item(self.d, 1, NOW, captain=None)
        self.assertIsNone(self.captain())
        board.set_item(self.d, 1, NOW, captain=PANE)
        self.assertEqual(self.captain(), PANE)

    def test_finish_sets_captain(self):
        board.finish(self.d, NOW, captain=PANE)
        self.assertEqual(self.captain(), PANE)

    def test_init_new_plan_stores_captain(self):
        d = board.plan_dir(self.repo, "v2")
        board.init(d, "v2", "Two", NOW, captain=PANE)
        self.assertEqual(board.read_checklist(d)["captain"], PANE)

    def test_init_existing_plan_writes_nothing(self):
        path = self.d / "checklist.json"
        before = path.read_bytes()
        board.init(self.d, "v1", "Other", NOW, captain=PANE)
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn("captain", self.cl())

    def test_set_ignored_keeps_captain(self):
        a = board.add_item(self.d, "a", NOW, captain=PANE)["id"]
        board.set_ignored(self.d, a, True, self.cl()["rev"], NOW)
        self.assertEqual(self.captain(), PANE)

    def test_malformed_captain_does_not_break_reads(self):
        path = self.d / "checklist.json"
        data = self.cl()
        for value in (5, {"kind": "herdr"}, None):
            path.write_text(json.dumps({**data, "captain": value}))
            self.assertEqual(self.cl()["items"], [])
            self.assertIsNone(captain_of(self.cl()))


if __name__ == "__main__":
    unittest.main()
