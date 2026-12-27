import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from omc.state import collect
from omc_app.data import (
    Context,
    RepoStatus,
    archive_rows,
    checklist_progress,
    display_path,
    list_plans,
    list_working_folder,
    load_config,
    pending_by_repo,
    project_labels,
    project_order,
)

TODAY = date(2026, 12, 26)


class DataTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.home = root / "home"
        self.folder = root / "folder"
        self.home.mkdir()
        self.folder.mkdir()
        self.ctx = Context(home=self.home, folder=self.folder)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class ContextTest(DataTest):
    def test_paths(self):
        self.assertEqual(self.ctx.captain_dir, self.folder / ".oh-my-captain")
        self.assertEqual(self.ctx.memory_path, self.folder / ".oh-my-captain" / "memory.md")
        self.assertEqual(self.ctx.repo_config, self.folder / ".oh-my-captain" / "config.toml")
        self.assertEqual(self.ctx.lessons_path, self.home / "memory" / "lessons.md")
        self.assertEqual(self.ctx.user_config, self.home / "config.toml")
        self.assertEqual(self.ctx.archive_path, self.home / "memory" / "archive.jsonl")

    def test_empty_context(self):
        self.assertFalse(self.ctx.has_captain_data)
        self.assertEqual(list_plans(self.ctx), [])
        self.assertEqual(archive_rows(self.ctx), [])
        self.assertIsNone(load_config(self.ctx, TODAY).error)
        self.assertEqual(pending_by_repo(self.ctx, use_herdr=False), ([], None))

    def test_has_captain_data(self):
        (self.folder / ".oh-my-captain").mkdir()
        self.assertTrue(self.ctx.has_captain_data)


class ConfigTest(DataTest):
    def test_config_error_is_reported(self):
        self.write(self.ctx.user_config, "harness = [\n")
        view = load_config(self.ctx, TODAY)
        self.assertTrue(view.error)
        self.assertIsNone(view.merged)

    def test_config_merges_repo_override(self):
        self.write(self.ctx.repo_config, '[roles]\ncoding = ["claude:small"]\n')
        view = load_config(self.ctx, TODAY)
        self.assertIsNone(view.error)
        self.assertEqual(view.resolved["roles"]["coding"][0]["model"], "haiku")


class ArchiveTest(DataTest):
    def test_archive_skips_bad_lines(self):
        rows = [
            {"id": "a", "ingested_at": "2026-12-01T00:00:00+00:00", "text": "older"},
            {"id": "b", "ingested_at": "2026-12-20T00:00:00+00:00", "text": "newer"},
        ]
        text = json.dumps(rows[0]) + "\n" + "not json\n" + json.dumps(rows[1]) + "\n"
        self.write(self.ctx.archive_path, text)
        result = archive_rows(self.ctx)
        self.assertEqual([r["id"] for r in result], ["b", "a"])

    def test_missing_ingested_at_sorts_last(self):
        rows = [{"id": "x"}, {"id": "y", "ingested_at": "2026-12-01T00:00:00+00:00"}]
        self.write(self.ctx.archive_path, "".join(json.dumps(r) + "\n" for r in rows))
        self.assertEqual([r["id"] for r in archive_rows(self.ctx)], ["y", "x"])


class PendingTest(DataTest):
    def test_pending_counts(self):
        self.write(
            self.ctx.memory_path,
            "- [2026-12-01][user] first lesson\n- [2026-12-02][project] second lesson\n",
        )
        entries = collect([self.folder])
        self.assertEqual(len(entries), 2)
        self.write(
            self.home / "state" / "harvest.json",
            json.dumps({entries[0].id: {"ingested_at": "2026-12-03T00:00:00+00:00"}}),
        )
        statuses, error = pending_by_repo(self.ctx, use_herdr=False)
        self.assertIsNone(error)
        self.assertEqual(statuses, [RepoStatus(self.folder, 2, 1)])


class ChecklistTest(DataTest):
    def test_checklist_progress(self):
        self.assertEqual(checklist_progress("- [x] a\n  - [ ] b\n- [X] c\ntext"), (2, 3))


class PlansTest(DataTest):
    def test_plans_sorted_numerically(self):
        plans = self.ctx.captain_dir / "plans"
        for name in ("v2", "v10", "v9"):
            self.write(plans / name / "plan.md", "# plan\n")
        self.write(plans / "v10" / "checklist.md", "- [x] one\n- [ ] two\n")
        self.write(plans / "v2" / "workers.md", "# workers\n")
        result = list_plans(self.ctx)
        self.assertEqual([p.name for p in result], ["v10", "v9", "v2"])
        self.assertEqual((result[0].done, result[0].total), (1, 2))
        self.assertEqual(set(result[0].files), {"plan.md", "checklist.md"})
        self.assertEqual(set(result[2].files), {"plan.md", "workers.md"})

    def test_unreadable_checklist_json_is_flagged_not_counted_from_markdown(self):
        plans = self.ctx.captain_dir / "plans"
        self.write(plans / "v1" / "checklist.md", "- [x] one\n")
        self.write(plans / "v1" / "checklist.json", "{not json")
        (plan,) = list_plans(self.ctx)
        self.assertTrue(plan.unreadable)
        self.assertIsNone(plan.counts)


class WorkingFolderTest(DataTest):
    def test_working_folder_cap(self):
        for i in range(205):
            (self.folder / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
        entries, left_out = list_working_folder(self.folder, cap=200)
        self.assertEqual(len(entries), 200)
        self.assertEqual(left_out, 5)
        self.assertEqual(entries[0].name, "f000.txt")

    def test_entries_have_dir_flag(self):
        (self.folder / "sub").mkdir()
        (self.folder / "a.txt").write_text("hello", encoding="utf-8")
        entries, left_out = list_working_folder(self.folder)
        self.assertEqual(left_out, 0)
        by_name = {e.name: e for e in entries}
        self.assertTrue(by_name["sub"].is_dir)
        self.assertFalse(by_name["a.txt"].is_dir)
        self.assertEqual(by_name["a.txt"].size, 5)


class DisplayPathTest(unittest.TestCase):
    def test_under_home_uses_tilde(self):
        self.assertEqual(display_path(Path("/u/me/code/app"), home=Path("/u/me")), "~/code/app")

    def test_outside_home_is_unchanged(self):
        self.assertEqual(display_path(Path("/srv/app"), home=Path("/u/me")), "/srv/app")

    def test_home_itself(self):
        self.assertEqual(display_path(Path("/u/me"), home=Path("/u/me")), "~")


if __name__ == "__main__":
    unittest.main()


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def dirs(self, *names):
        paths = [self.root / n for n in names]
        for p in paths:
            p.mkdir(parents=True)
        return paths

    def test_project_order_startup_first_rest_by_name(self):
        a, b, c = self.dirs("zeta", "Alpha", "beta")
        self.assertEqual(project_order(a, [c, a, b]), [a, b, c])

    def test_project_order_dedupes_by_resolved_path(self):
        (real,) = self.dirs("real")
        link = self.root / "link"
        link.symlink_to(real)
        self.assertEqual(project_order(real, [link, real]), [real])

    def test_project_labels_disambiguates_same_name(self):
        p1, p2, p3 = self.dirs("work/api", "home/api", "web")
        self.assertEqual(
            project_labels([p1, p2, p3]),
            {p1: "api (work)", p2: "api (home)", p3: "web"},
        )

    def test_project_labels_falls_back_to_parent_path(self):
        home_api = Path.home() / "x" / "work" / "api"
        other_api = Path("/b/work/api")
        third = Path("/d/home/api")
        single = Path("/c/web")
        self.assertEqual(
            project_labels([home_api, other_api, third, single]),
            {home_api: "api (~/x/work)", other_api: "api (/b/work)", third: "api (home)", single: "web"},
        )
