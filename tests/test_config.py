import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import date
from pathlib import Path

from omc.config import (
    ConfigError,
    deep_merge,
    load_layers,
    resolve,
    set_unavailable,
)

REPO = Path(__file__).resolve().parents[1]
DEFAULTS = REPO / "skills" / "oh-my-captain" / "defaults.toml"
OMC = [sys.executable, "-m", "omc", "config"]


class DeepMergeTest(unittest.TestCase):
    def test_deep_merge_tables_and_lists(self):
        base = {"a": {"x": 1, "y": [1, 2]}, "b": 1}
        override = {"a": {"y": [3]}}
        self.assertEqual(deep_merge(base, override), {"a": {"x": 1, "y": [3]}, "b": 1})


class LoadLayersTest(unittest.TestCase):
    def test_wrong_shapes_are_config_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp) / "user.toml"
            for text in (
                'roles = "x"', 'harness = "x"', "consolidate = 1", '[harness]\nclaude = "x"',
                '[harness.claude]\nmodels = "x"', "[roles]\nreview = 1", '[roles]\nreview = "claude:small"',
                "[consolidate]\nroots = [1]", "x = " + "[" * 200000,
            ):
                user.write_text(text, encoding="utf-8")
                with self.assertRaises(ConfigError, msg=text[:40]):
                    load_layers(DEFAULTS, user, None)

    def test_layers_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            user = tmp / "user.toml"
            repo = tmp / "repo.toml"
            user.write_text('[harness.codex.models]\nmedium = "user-model"\n', encoding="utf-8")
            repo.write_text('[harness.codex.models]\nmedium = "repo-model"\n', encoding="utf-8")

            cfg = load_layers(DEFAULTS, user, repo)
            self.assertEqual(cfg["harness"]["codex"]["models"]["medium"], "repo-model")

            cfg = load_layers(DEFAULTS, user, None)
            self.assertEqual(cfg["harness"]["codex"]["models"]["medium"], "user-model")

            cfg = load_layers(DEFAULTS, tmp / "missing.toml", None)
            self.assertEqual(cfg["harness"]["codex"]["models"]["medium"], "gpt-6-luna")

    def test_missing_layers_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = load_layers(DEFAULTS, tmp / "nope.toml", tmp / "also-nope.toml")
            self.assertEqual(cfg, load_layers(DEFAULTS, tmp / "x.toml", None))
            self.assertIn("roles", cfg)

    def test_bad_toml_raises_with_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "config.toml"
            bad.write_text("[[[", encoding="utf-8")
            with self.assertRaises(ConfigError) as ctx:
                load_layers(DEFAULTS, bad, None)
            self.assertIn(str(bad), str(ctx.exception))


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_layers(DEFAULTS, Path("/nonexistent/user.toml"), None)

    def test_resolve_filters_unavailable(self):
        self.cfg["harness"]["codex"]["unavailable_until"] = "2027-01-08"

        resolved = resolve(self.cfg, date(2026, 12, 23))
        self.assertFalse(any(r["harness"] == "codex" for r in resolved["roles"]["review"]))
        self.assertEqual(resolved["unavailable"], {"codex": "2027-01-08"})

        resolved = resolve(self.cfg, date(2027, 1, 8))
        self.assertTrue(any(r["harness"] == "codex" for r in resolved["roles"]["review"]))
        self.assertEqual(resolved["unavailable"], {})

    def test_resolve_keeps_order_and_entry_shape(self):
        resolved = resolve(self.cfg, date(2026, 12, 23))
        self.assertEqual(
            resolved["roles"]["review"],
            [
                {"ref": "codex:medium", "harness": "codex", "model": "gpt-6-luna"},
                {"ref": "claude:medium", "harness": "claude", "model": "sonnet"},
                {"ref": "opencode:small", "harness": "opencode",
                 "model": "opencode/deepseek-v4.1-flash-free"},
            ],
        )

    def test_resolve_unknown_ref(self):
        self.cfg["roles"]["review"] = ["claude:huge", "claude:huge", "nope:medium"]
        resolved = resolve(self.cfg, date(2026, 12, 23))
        self.assertEqual(resolved["roles"]["review"], [])
        self.assertEqual(resolved["unknown_refs"], ["claude:huge", "nope:medium"])


class UnavailableValueTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_layers(DEFAULTS, Path("/nonexistent/user.toml"), None)

    def test_unquoted_toml_date_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("[harness.codex]\nunavailable_until = 2027-01-08\n", encoding="utf-8")
            cfg = load_layers(DEFAULTS, path, None)
            resolved = resolve(cfg, date(2026, 12, 23))
            self.assertEqual(resolved["unavailable"], {"codex": "2027-01-08"})
            self.assertFalse(any(r["harness"] == "codex" for r in resolved["roles"]["review"]))

    def test_toml_datetime_treated_as_its_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                "[harness.codex]\nunavailable_until = 2027-01-08T00:00:00\n", encoding="utf-8"
            )
            cfg = load_layers(DEFAULTS, path, None)
            before = resolve(cfg, date(2026, 12, 23))
            self.assertEqual(before["unavailable"], {"codex": "2027-01-08"})
            self.assertFalse(any(r["harness"] == "codex" for r in before["roles"]["review"]))
            on_day = resolve(cfg, date(2027, 1, 8))
            self.assertEqual(on_day["unavailable"], {})
            self.assertTrue(any(r["harness"] == "codex" for r in on_day["roles"]["review"]))

    def test_cli_show_toml_datetime_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            (home / "config.toml").write_text(
                "[harness.codex]\nunavailable_until = 2027-01-08T00:00:00\n", encoding="utf-8"
            )
            result = subprocess.run(
                [*OMC, "show", "--home", str(home),
                 "--today", "2026-12-23"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data["resolved"]["unavailable"], {"codex": "2027-01-08"})

    def test_invalid_until_raises_config_error(self):
        self.cfg["harness"]["codex"]["unavailable_until"] = "soon"
        with self.assertRaises(ConfigError) as ctx:
            resolve(self.cfg, date(2026, 12, 23))
        self.assertIn("codex", str(ctx.exception))
        self.assertIn("soon", str(ctx.exception))

    def test_non_string_non_date_until_raises_config_error(self):
        self.cfg["harness"]["codex"]["unavailable_until"] = 5
        with self.assertRaises(ConfigError) as ctx:
            resolve(self.cfg, date(2026, 12, 23))
        self.assertIn("codex", str(ctx.exception))

    def test_cli_show_invalid_until_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            (home / "config.toml").write_text(
                '[harness.codex]\nunavailable_until = "soon"\n', encoding="utf-8"
            )
            result = subprocess.run(
                [*OMC, "show", "--home", str(home),
                 "--today", "2026-12-23"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith("config error:"), result.stderr)
            self.assertIn("codex", result.stderr)
            self.assertNotIn("Traceback", result.stderr)


class SetUnavailableTest(unittest.TestCase):
    def test_set_unavailable_existing_and_new_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                '[harness.codex]\n'
                'models = { medium = "gpt-6-luna" }\n'
                'unavailable_until = "2026-01-01"\n'
                '\n'
                '[harness.claude]\n'
                'models = { small = "haiku" }\n',
                encoding="utf-8",
            )
            set_unavailable(path, "codex", "2027-01-08")
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["harness"]["codex"]["unavailable_until"], "2027-01-08")
            self.assertEqual(data["harness"]["codex"]["models"], {"medium": "gpt-6-luna"})
            self.assertEqual(data["harness"]["claude"]["models"], {"small": "haiku"})

            set_unavailable(path, "claude", "2027-02-01")
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["harness"]["claude"]["unavailable_until"], "2027-02-01")
            self.assertEqual(data["harness"]["claude"]["models"], {"small": "haiku"})
            self.assertEqual(data["harness"]["codex"]["unavailable_until"], "2027-01-08")

    def test_set_unavailable_appends_missing_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "config.toml"
            set_unavailable(path, "codex", "2027-01-08")
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data, {"harness": {"codex": {"unavailable_until": "2027-01-08"}}})

            path.write_text('[consolidate]\nroots = ["~/x"]\n', encoding="utf-8")
            set_unavailable(path, "codex", "2027-01-09")
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["consolidate"], {"roots": ["~/x"]})
            self.assertEqual(data["harness"]["codex"]["unavailable_until"], "2027-01-09")


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [*OMC, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_cli_show_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            home = tmp / "home"
            repo = tmp / "repo"
            (repo / ".oh-my-captain").mkdir(parents=True)
            result = self.run_cli(
                "show", "--home", str(home), "--repo", str(repo), "--today", "2026-12-23"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertIn("merged", data)
            self.assertIn("resolved", data)

    def test_cli_show_without_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_cli("show", "--home", tmp, "--today", "2026-12-23")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("roles", json.loads(result.stdout)["merged"])

    def test_cli_set_unavailable_user_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            result = self.run_cli(
                "set-unavailable", "codex", "2027-01-08", "--home", str(home)
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
            self.assertEqual(data["harness"]["codex"]["unavailable_until"], "2027-01-08")

    def test_cli_home_expands_tilde(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Point HOME at the temp dir so "~" never resolves to the real home.
            env = {**os.environ, "HOME": tmp}
            result = subprocess.run(
                [*OMC, "set-unavailable", "codex",
                 "2027-01-08", "--home", "~/omc-home"],
                capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((Path(tmp) / "omc-home" / "config.toml").exists())

    def test_cli_set_unavailable_repo_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            result = self.run_cli(
                "set-unavailable", "codex", "2027-01-08",
                "--scope", "repo", "--repo", str(repo), "--home", str(Path(tmp) / "home"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(
                (repo / ".oh-my-captain" / "config.toml").read_text(encoding="utf-8")
            )
            self.assertEqual(data["harness"]["codex"]["unavailable_until"], "2027-01-08")
            self.assertFalse((Path(tmp) / "home" / "config.toml").exists())

    def test_cli_bad_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            bad = home / "config.toml"
            bad.write_text("[[[", encoding="utf-8")
            result = self.run_cli("show", "--home", str(home), "--today", "2026-12-23")
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith("config error:"), result.stderr)
            self.assertIn(str(bad), result.stderr)
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
