import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omc import registry
from omc.discover import all_repos, find_repos, herdr_pane_cwds


def make_repo(path: Path, *, memory: bool = True) -> Path:
    (path / ".oh-my-captain").mkdir(parents=True)
    if memory:
        (path / ".oh-my-captain" / "memory.md").write_text("- note\n", encoding="utf-8")
    return path


class AllReposTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.roots = self.tmp / "roots"
        self.roots.mkdir()

    def test_all_repos_includes_registry_outside_roots(self):
        a = make_repo(self.roots / "a", memory=False)
        b = make_repo(self.tmp / "elsewhere" / "b", memory=False)
        registry.register(self.home, b, "2026-12-27")
        registry.register(self.home, a, "2026-12-27")
        self.assertEqual(all_repos(self.home, [self.roots], False), sorted([a, b]))

    def test_all_repos_skips_missing_registry_paths(self):
        gone = make_repo(self.tmp / "gone", memory=False)
        registry.register(self.home, gone, "2026-12-27")
        (gone / ".oh-my-captain").rmdir()
        gone.rmdir()
        self.assertEqual(all_repos(self.home, [self.roots], False), [])

    def test_extra_added_and_home_excluded(self):
        x = make_repo(self.tmp / "x", memory=False)
        registry.register(self.home, self.home, "2026-12-27")
        self.assertEqual(all_repos(self.home, [], False, extra=[x, x]), [x])

    def test_repo_whose_marker_is_home_excluded(self):
        repo = self.tmp / "central"
        home = repo / ".oh-my-captain"
        home.mkdir(parents=True)
        registry.register(home, repo, "2026-12-27")
        self.assertEqual(all_repos(home, [], False, extra=[repo]), [])

    def test_herdr_not_called_when_disabled(self):
        with mock.patch("omc.discover.herdr_pane_cwds") as herdr:
            all_repos(self.home, [], False)
        herdr.assert_not_called()


FAKE_HERDR = """#!/bin/sh
case "$*" in
  "workspace list")
    printf '%s\n' '{"id":"req-1","result":{"type":"workspace_list","workspaces":[{"workspace_id":"w8","label":"one"},{"workspace_id":"w9","label":"two"}]}}'
    ;;
  "pane list --workspace w8")
    printf '%s\n' '{"id":"req-2","result":{"type":"pane_list","panes":[{"pane_id":"w8:p3","cwd":"/abs/herdr/alpha"},{"pane_id":"w8:p4"}]}}'
    ;;
  "pane list --workspace w9")
    printf '%s\n' '{"id":"req-3","result":{"type":"pane_list","panes":[{"pane_id":"w9:p1","cwd":"/abs/herdr/beta"}]}}'
    ;;
  *)
    printf 'unexpected args: %s\n' "$*" >&2
    exit 1
    ;;
esac
"""


class FindReposTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.root = self.base / "root"
        self.root.mkdir()

    def test_roots_one_level(self):
        a = make_repo(self.root / "a")
        b = make_repo(self.root / "b", memory=False)  # plans-only repo, no memory.md
        (self.root / "c").mkdir()
        make_repo(self.root / "x" / "y")  # two levels deep

        found = find_repos([self.root])

        self.assertEqual(found, sorted([a.resolve(), b.resolve()]))

    def test_repo_without_memory_md(self):
        b = make_repo(self.root / "b", memory=False)
        (b / ".oh-my-captain" / "plans").mkdir()

        self.assertIn(b.resolve(), find_repos([self.root]))

    def test_nonexistent_roots_and_cwds_ignored(self):
        a = make_repo(self.root / "a")

        found = find_repos(
            [self.base / "missing-root", self.root],
            herdr_cwds=[self.base / "missing-cwd"],
        )

        self.assertEqual(found, [a.resolve()])

    def test_dedupe_roots_and_herdr(self):
        a = make_repo(self.root / "a")
        deep = a / "src" / "deep"
        deep.mkdir(parents=True)
        link = self.base / "symlink_to_a"
        link.symlink_to(a, target_is_directory=True)

        found = find_repos([self.root], herdr_cwds=[deep, link])

        self.assertEqual(found, [a.resolve()])

    def test_herdr_cwd_outside_any_repo_ignored(self):
        plain = self.base / "plain" / "dir"
        plain.mkdir(parents=True)

        self.assertEqual(find_repos([], herdr_cwds=[plain]), [])

    def test_herdr_cwd_walks_up_to_nearest_repo(self):
        outer = make_repo(self.root / "outer")
        inner = make_repo(outer / "vendor" / "inner")
        deep = inner / "src" / "deep"
        deep.mkdir(parents=True)

        self.assertEqual(find_repos([], herdr_cwds=[deep]), [inner.resolve()])


class ExcludeHomeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name).resolve() / "home"
        self.home.mkdir()
        make_repo(self.home)  # central home: ~/.oh-my-captain
        self.central = self.home / ".oh-my-captain"

    def test_cwd_under_home_excluded_is_not_a_repo(self):
        plain = self.home / "docs" / "notes"
        plain.mkdir(parents=True)

        self.assertEqual(find_repos([], herdr_cwds=[plain], exclude=[self.central]), [])

    def test_real_repo_inside_home_found_with_exclude(self):
        proj = make_repo(self.home / "proj")
        src = proj / "src"
        src.mkdir()

        found = find_repos([], herdr_cwds=[src], exclude=[self.central])

        self.assertEqual(found, [proj.resolve()])

    def test_without_exclude_home_is_returned(self):
        plain = self.home / "docs" / "notes"
        plain.mkdir(parents=True)

        self.assertEqual(find_repos([], herdr_cwds=[plain]), [self.home.resolve()])


class HerdrPaneCwdsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_herdr_absent(self):
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("HERDR_ENV", None)
            self.assertEqual(herdr_pane_cwds(), [])

    def test_herdr_empty_path(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1", "PATH": str(empty)}):
            self.assertEqual(herdr_pane_cwds(), [])

    def test_herdr_fake_binary(self):
        bindir = self.tmp / "bin"
        bindir.mkdir()
        fake = bindir / "herdr"
        fake.write_text(FAKE_HERDR, encoding="utf-8")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        with mock.patch.dict(os.environ, {"HERDR_ENV": "1", "PATH": str(bindir)}):
            cwds = herdr_pane_cwds()

        self.assertEqual(cwds, [Path("/abs/herdr/alpha"), Path("/abs/herdr/beta")])


if __name__ == "__main__":
    unittest.main()
