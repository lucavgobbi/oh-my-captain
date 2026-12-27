import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from omc import registry


class RegistryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.repo = self.root / "repo"
        self.repo.mkdir()

    def test_register_creates_and_updates_last_seen(self):
        registry.register(self.home, self.repo, "2026-12-26")
        registry.register(self.home, self.repo, "2026-12-27")
        repos = registry.load(self.home)
        self.assertEqual(repos, [registry.RegisteredRepo(self.repo, "2026-12-27", True)])

    def test_register_dedupes_resolved_paths(self):
        registry.register(self.home, self.repo, "2026-12-27")
        registry.register(self.home, self.repo / ".." / "repo", "2026-12-27")
        self.assertEqual(len(registry.load(self.home)), 1)

    def test_corrupt_registry_is_moved_aside_before_overwrite(self):
        self.home.mkdir()
        (self.home / "repos.json").write_bytes(b"{not json")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            registry.register(self.home, self.repo, "2026-12-27")
        self.assertEqual((self.home / "repos.json.corrupt").read_bytes(), b"{not json")
        self.assertIn("repos.json.corrupt", err.getvalue())
        self.assertEqual(registry.load(self.home), [registry.RegisteredRepo(self.repo, "2026-12-27", True)])

    def test_missing_folder_kept_and_flagged(self):
        gone = self.root / "gone"
        gone.mkdir()
        registry.register(self.home, gone, "2026-12-26")
        gone.rmdir()
        registry.register(self.home, self.repo, "2026-12-27")
        by_path = {r.path: r for r in registry.load(self.home)}
        self.assertFalse(by_path[gone].exists)
        self.assertTrue(by_path[self.repo].exists)
        self.assertIn(str(gone), (self.home / "repos.json").read_text())

    def test_corrupt_registry_loads_empty(self):
        self.home.mkdir()
        (self.home / "repos.json").write_text("{nope")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(registry.load(self.home), [])
        self.assertIn("repos.json", err.getvalue())

    def test_missing_registry_loads_empty_silently(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(registry.load(self.home), [])
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
