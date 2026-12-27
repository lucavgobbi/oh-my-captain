import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omc import cli

REPO = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(REPO / "scripts")}


def omc(*args: str, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "omc", *args],
        capture_output=True, text=True, encoding="utf-8", env=ENV, cwd=cwd,
    )


class CliTest(unittest.TestCase):
    def test_version(self):
        result = omc("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout.strip(), r"^omc \S+ \(cli 1\)$")

    def test_config_show_matches_old_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, repo = Path(tmp) / "h", Path(tmp) / "r"
            home.mkdir()
            repo.mkdir()
            result = omc("config", "show", "--home", str(home), "--repo", str(repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(json.loads(result.stdout)), {"merged", "resolved"})

    def test_harvest_status_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, roots = Path(tmp) / "h", Path(tmp) / "r"
            home.mkdir()
            roots.mkdir()
            result = omc("harvest", "status", "--home", str(home),
                         "--roots", str(roots), "--no-herdr")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_cli_shim_dispatches_to_omc_cli(self):
        from omc_app import main as app_main

        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["omc", "--version"]), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            app_main.run_cli()
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("(cli 1)", out.getvalue())

    def test_help_lists_subcommands(self):
        for flag in ("-h", "--help"):
            result = omc(flag)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("tui", "config", "harvest", "board", "--version"):
                self.assertIn(name, result.stdout)

    def test_bare_path_routes_to_tui(self):
        self.assertEqual(cli.route(["/nonexistent/x"]), ("tui", ["/nonexistent/x"]))

    def test_subcommand_beats_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "board").mkdir()
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                self.assertEqual(cli.route(["board", "x"]), ("board", ["x"]))
            finally:
                os.chdir(cwd)

    def test_no_args_routes_to_tui(self):
        self.assertEqual(cli.route([]), ("tui", []))

    def test_home_flag_routes_to_tui(self):
        self.assertEqual(cli.route(["--home", "X"]), ("tui", ["--home", "X"]))

    def test_tui_without_textual_message(self):
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"textual": None}):
            with contextlib.redirect_stderr(err):
                code = cli.main(["tui", "."])
        self.assertEqual(code, 2)
        self.assertIn("omc tui needs Textual; run setup", err.getvalue())

    def test_tui_passes_argv_to_app(self):
        with mock.patch.dict(sys.modules, {"textual": mock.Mock()}), \
                mock.patch("omc_app.main.run", return_value=0) as run:
            self.assertEqual(cli.main(["tui", "--home", "H", "p"]), 0)
        run.assert_called_once_with(["--home", "H", "p"])


if __name__ == "__main__":
    unittest.main()
