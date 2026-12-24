import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import harvest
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
    path.write_text(json.dumps(rows), encoding="utf-8")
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
            code = harvest.main(["commit", "--decisions", str(decisions), "--home", str(self.home)])
        self.assertEqual(code, 1)
        self.assertEqual(self.archive_rows(), [])


class CliTest(HarvestTestBase):
    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = harvest.main(list(argv))
        return code, out.getvalue()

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


if __name__ == "__main__":
    unittest.main()
