import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from omc import board, cli, registry, state
from omc.state import collect, commit, scan

NOW = "2026-12-23T10:00:00+00:00"
LATER = "2026-12-24T10:00:00+00:00"

MEMORY = """# Lessons
- [2026-01-02][tool:git] Use rebase for linear history
- [2026-01-03][project][expires:2027-01-01] Ship on Fridays
"""

WORKERS = """| id | task | status |
|---|---|---|
| w1 | build | done |
"""


def make_repo(root: Path, name: str, memory: str | None = None, workers: str | None = None) -> Path:
    repo = root / name
    (repo / ".oh-my-captain").mkdir(parents=True)
    if memory is not None:
        (repo / ".oh-my-captain" / "memory.md").write_text(memory, encoding="utf-8")
    if workers is not None:
        plan = repo / ".oh-my-captain" / "plans" / "v1"
        plan.mkdir(parents=True)
        (plan / "workers.md").write_text(workers, encoding="utf-8")
    return repo


def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_decisions(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


class HarvestTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.roots = self.tmp / "repos"
        self.roots.mkdir()
        self.home = self.tmp / "home"
        # alpha: 2 memory bullets + 1 worker row = 3 entries
        make_repo(self.roots, "alpha", memory=MEMORY, workers=WORKERS)
        # beta: 1 memory bullet = 1 entry
        make_repo(self.roots, "beta", memory="- [2026-02-01][user] Prefer short answers\n")
        # gamma: no memory.md, only workers = 1 entry
        make_repo(self.roots, "gamma", workers=WORKERS)

    def all_entries(self):
        return collect(sorted(p for p in self.roots.iterdir() if p.is_dir()))

    def run_cli(self, *argv: str) -> tuple[int, str]:
        code, out, _ = self.run_cli_full(*argv)
        return code, out

    def run_cli_full(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["harvest", *argv])
        return code, out.getvalue(), err.getvalue()

    def harvest_state(self) -> dict:
        return json.loads((self.home / "state" / "harvest.json").read_text(encoding="utf-8"))

    def pending_rows(self) -> list[dict]:
        return read_jsonl(self.home / "state" / "pending.jsonl")

    def archive_rows(self) -> list[dict]:
        return read_jsonl(self.home / "memory" / "archive.jsonl")


class ScanTest(HarvestTestBase):
    def test_scan_then_rescan(self):
        summary = scan(self.home, self.all_entries(), NOW)
        self.assertEqual(summary["pending"], 5)
        self.assertEqual(len(self.harvest_state()), 5)

        again = scan(self.home, self.all_entries(), LATER)
        self.assertEqual(again["pending"], 5)
        state = self.harvest_state()
        self.assertEqual(len(state), 5)
        for record in state.values():
            self.assertEqual(record["first_seen"], NOW)
            self.assertIsNone(record["ingested_at"])

    def test_scan_repo_without_memory(self):
        gamma = self.roots / "gamma"
        summary = scan(self.home, collect([gamma]), NOW)
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["by_repo"], {"gamma": {"workers": 1}})

    def test_scan_dedupes_and_keeps_vanished_ids_out_of_pending(self):
        entries = self.all_entries()
        summary = scan(self.home, entries + entries, NOW)
        self.assertEqual(summary["pending"], 5)

        only_beta = collect([self.roots / "beta"])
        summary = scan(self.home, only_beta, LATER)
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["by_repo"], {"beta": {"user": 1}})
        self.assertEqual(len(self.harvest_state()), 5)

    def test_commit_moves_to_archive(self):
        scan(self.home, self.all_entries(), NOW)
        ids = [row["id"] for row in self.pending_rows()]
        chosen = ids[:2]
        decisions = write_decisions(
            self.tmp / "decisions.json",
            [
                {"id": chosen[0], "scope": "project", "action": "add", "note": "kept"},
                {"id": chosen[1], "scope": "user", "action": "drop", "note": ""},
            ],
        )

        result = commit(self.home, decisions, LATER)
        self.assertEqual(result, {"committed": 2, "skipped": [], "rejected": []})

        archive = self.archive_rows()
        self.assertEqual(len(archive), 2)
        by_id = {row["id"]: row for row in archive}
        self.assertEqual(by_id[chosen[0]]["action"], "add")
        self.assertEqual(by_id[chosen[0]]["scope"], "project")
        self.assertEqual(by_id[chosen[0]]["note"], "kept")
        self.assertEqual(by_id[chosen[0]]["ingested_at"], LATER)
        self.assertEqual(by_id[chosen[1]]["action"], "drop")

        self.assertEqual(len(self.pending_rows()), 3)
        self.assertNotIn(chosen[0], [row["id"] for row in self.pending_rows()])

        rescan = scan(self.home, self.all_entries(), LATER)
        self.assertEqual(rescan["pending"], 3)
        self.assertNotIn(chosen[0], [row["id"] for row in self.pending_rows()])

    def test_commit_idempotent(self):
        scan(self.home, self.all_entries(), NOW)
        ids = [row["id"] for row in self.pending_rows()][:2]
        decisions = write_decisions(
            self.tmp / "decisions.json",
            [{"id": i, "scope": "project", "action": "add", "note": ""} for i in ids],
        )
        commit(self.home, decisions, LATER)
        archive_lines = (self.home / "memory" / "archive.jsonl").read_text(encoding="utf-8").splitlines()

        result = commit(self.home, decisions, LATER)
        self.assertEqual(result["committed"], 0)
        self.assertEqual(sorted(result["skipped"]), sorted(ids))
        self.assertEqual(result["rejected"], [])
        again = (self.home / "memory" / "archive.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(again, archive_lines)

    def test_commit_rejects_conflict(self):
        scan(self.home, self.all_entries(), NOW)
        ids = [row["id"] for row in self.pending_rows()][:2]
        decisions = write_decisions(
            self.tmp / "decisions.json",
            [
                {"id": ids[0], "scope": "project", "action": "add", "note": ""},
                {"id": ids[1], "scope": "project", "action": "conflict", "note": "clashes"},
            ],
        )

        result = commit(self.home, decisions, LATER)
        self.assertEqual(result, {"committed": 0, "skipped": [], "rejected": [ids[1]]})
        self.assertEqual(self.archive_rows(), [])
        self.assertEqual(len(self.pending_rows()), 5)

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["harvest", "commit", "--decisions", str(decisions), "--home", str(self.home)])
        self.assertEqual(code, 1)
        self.assertEqual(self.archive_rows(), [])

    def test_commit_duplicate_ids_first_wins(self):
        scan(self.home, self.all_entries(), NOW)
        target = self.pending_rows()[0]["id"]
        decisions = write_decisions(
            self.tmp / "decisions.json",
            [
                {"id": target, "scope": "project", "action": "add", "note": "first"},
                {"id": target, "scope": "user", "action": "drop", "note": "second"},
            ],
        )
        result = commit(self.home, decisions, LATER)
        self.assertEqual(result, {"committed": 1, "skipped": [], "rejected": []})
        archive = self.archive_rows()
        self.assertEqual(len(archive), 1)
        self.assertEqual(archive[0]["action"], "add")
        self.assertEqual(archive[0]["note"], "first")

    def test_commit_recovers_partial_commit(self):
        scan(self.home, self.all_entries(), NOW)
        target = self.pending_rows()[0]["id"]
        # Simulate a crash after the archive append but before pending/state were rewritten.
        archive = self.home / "memory" / "archive.jsonl"
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_text(
            json.dumps({"id": target, "action": "add", "scope": "project", "note": "", "ingested_at": NOW}) + "\n",
            encoding="utf-8",
        )
        decisions = write_decisions(
            self.tmp / "decisions.json",
            [{"id": target, "scope": "project", "action": "add", "note": ""}],
        )
        result = commit(self.home, decisions, LATER)
        self.assertEqual(result, {"committed": 1, "skipped": [], "rejected": []})
        self.assertEqual([row["id"] for row in self.archive_rows()].count(target), 1)
        self.assertNotIn(target, [row["id"] for row in self.pending_rows()])
        self.assertEqual(self.harvest_state()[target]["ingested_at"], LATER)

    def test_decisions_non_object_row_raises(self):
        scan(self.home, self.all_entries(), NOW)
        decisions = self.tmp / "decisions.jsonl"
        decisions.write_text("[1, 2]\n", encoding="utf-8")
        with self.assertRaises(state.DecisionsError) as ctx:
            commit(self.home, decisions, LATER)
        self.assertIn(f"{decisions}:1:", str(ctx.exception))
        self.assertEqual(self.archive_rows(), [])

    def test_decisions_invalid_json_cli(self):
        scan(self.home, self.all_entries(), NOW)
        decisions = self.tmp / "decisions.jsonl"
        decisions.write_text('{"id": "x", \n', encoding="utf-8")
        before = self.pending_rows()
        code, _, err = self.run_cli_full("commit", "--decisions", str(decisions), "--home", str(self.home))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("decisions error:"), err)
        self.assertEqual(self.archive_rows(), [])
        self.assertEqual(self.pending_rows(), before)

    def test_decisions_missing_action_cli(self):
        scan(self.home, self.all_entries(), NOW)
        target = self.pending_rows()[0]["id"]
        decisions = self.tmp / "decisions.jsonl"
        decisions.write_text(json.dumps({"id": target, "scope": "project"}) + "\n", encoding="utf-8")
        before = self.pending_rows()
        code, _, err = self.run_cli_full("commit", "--decisions", str(decisions), "--home", str(self.home))
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("decisions error:"), err)
        self.assertEqual(self.archive_rows(), [])
        self.assertEqual(self.pending_rows(), before)

    def test_decisions_missing_file_cli(self):
        code, _, err = self.run_cli_full(
            "commit", "--decisions", str(self.tmp / "nope.jsonl"), "--home", str(self.home)
        )
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("decisions error:"), err)


class CliTest(HarvestTestBase):
    def test_cli_roots_from_config(self):
        self.home.mkdir(parents=True)
        (self.home / "config.toml").write_text(
            f'[consolidate]\nroots = ["{self.roots}"]\n', encoding="utf-8"
        )
        code, out = self.run_cli("scan", "--home", str(self.home), "--no-herdr")
        self.assertEqual(code, 0)
        self.assertIn("alpha", out)
        self.assertIn("gamma", out)
        self.assertEqual(len(self.harvest_state()), 5)

    def test_cli_scan_nothing_new(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        code, out = self.run_cli(
            "scan", "--home", str(self.home), "--roots", str(empty), "--no-herdr"
        )
        self.assertEqual(code, 0)
        self.assertIn("nothing new", out)

    def test_cli_status_reports_counts(self):
        self.run_cli("scan", "--home", str(self.home), "--roots", str(self.roots), "--no-herdr")
        code, out = self.run_cli(
            "status", "--home", str(self.home), "--roots", str(self.roots), "--no-herdr"
        )
        self.assertEqual(code, 0)
        self.assertIn(str(self.roots / "alpha"), out)
        self.assertIn(str(self.roots / "gamma"), out)

    def test_home_inside_root_is_not_harvested(self):
        root = self.tmp / "root"
        make_repo(root, "h", memory="- [2026-03-01][user] Central note\n")
        home = root / "h" / ".oh-my-captain"
        code, _ = self.run_cli("scan", "--home", str(home), "--roots", str(root), "--no-herdr")
        self.assertEqual(code, 0)
        pending = read_jsonl(home / "state" / "pending.jsonl")
        self.assertEqual(pending, [])
        state = json.loads((home / "state" / "harvest.json").read_text(encoding="utf-8"))
        self.assertEqual(state, {})


class BoardWorkersTest(HarvestTestBase):
    def make_plan(self, repo: Path, plan: str = "v2", md: str | None = None) -> Path:
        d = repo / ".oh-my-captain" / "plans" / plan
        board.init(d, plan, "Plan", NOW)
        board.add_item(d, "Review round 2", NOW)
        board.add_item(d, "Push", NOW)
        board.add_worker(d, "rv", NOW, role="review", harness="claude", model="haiku", items=[1, 2])
        board.set_worker(d, "rv", NOW, state="done", outcome="LGTM, 2 accepted")
        if md is not None:
            (d / "workers.md").write_text(md, encoding="utf-8")
        return d

    def test_worker_entry_text_format(self):
        d = self.make_plan(self.roots / "beta")
        self.finish_plan(d)
        entries = state.collect([self.roots / "beta"])
        worker = [e for e in entries if e.scope == "workers"]
        self.assertEqual(
            [e.text for e in worker],
            ["rv | review | claude haiku default | Review round 2; Push | LGTM, 2 accepted"],
        )
        self.assertEqual(worker[0].source, "plans/v2/workers.json")

    def test_collect_json_workers_only_when_finished(self):
        d = self.make_plan(self.roots / "beta")
        self.assertEqual(self.count_workers("beta"), 0)
        self.finish_plan(d)
        self.assertEqual(self.count_workers("beta"), 1)

    def test_collect_skips_corrupt_json_plan(self):
        d = self.make_plan(self.roots / "beta")
        (d / "workers.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.count_workers("beta"), 0)

    def test_collect_prefers_workers_md_when_both_exist(self):
        md_only = collect([self.roots / "gamma"])
        d = self.make_plan(self.roots / "gamma", plan="v1", md=WORKERS)
        self.finish_plan(d)
        self.assertEqual(
            [e.id for e in collect([self.roots / "gamma"])], [e.id for e in md_only]
        )

    def finish_plan(self, d: Path) -> None:
        board.set_item(d, 1, NOW, status="done")
        board.set_item(d, 2, NOW, status="done")
        board.finish(d, NOW)

    def count_workers(self, name: str) -> int:
        return sum(1 for e in collect([self.roots / name]) if e.scope == "workers")

    def test_harvest_cli_uses_registry(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        outside = make_repo(self.tmp / "outside", "solo", memory="- [2026-02-01][user] Hi\n")
        registry.register(self.home, outside, "2026-12-27")
        code, out = self.run_cli(
            "status", "--home", str(self.home), "--roots", str(empty), "--no-herdr"
        )
        self.assertEqual(code, 0)
        self.assertIn(str(outside.resolve()), out)


if __name__ == "__main__":
    unittest.main()
