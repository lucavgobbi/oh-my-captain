import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL_DEFAULTS = REPO / "skills" / "oh-my-captain" / "defaults.toml"


class PackagingTest(unittest.TestCase):
    def test_defaults_symlink_matches_skill(self):
        from omc import DEFAULTS
        from omc_app import DEFAULTS as APP_DEFAULTS

        self.assertEqual(DEFAULTS.resolve(), SKILL_DEFAULTS.resolve())
        self.assertEqual(APP_DEFAULTS, DEFAULTS)

    def test_not_a_directory_exits_2(self):
        from omc_app.main import run

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = run(["--repo", "/nonexistent/x"])
        self.assertEqual(code, 2)
        self.assertIn("not a directory: /nonexistent/x", err.getvalue())

    def test_positional_folder_rejected(self):
        from omc_app.main import run

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            run(["/tmp"])
        self.assertEqual(caught.exception.code, 2)

    def test_repo_flag_opens_that_folder(self):
        from unittest import mock

        try:
            import textual  # noqa: F401
        except ImportError:
            self.skipTest("textual not installed")

        from omc_app.main import run

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "repo"
            home = Path(tmp) / "home"
            folder.mkdir()
            with mock.patch("omc_app.app.OmcApp") as app_cls:
                code = run(["--repo", str(folder), "--home", str(home)])
            self.assertEqual(code, 0)
            ctx = app_cls.call_args.args[0]
            self.assertEqual(ctx.folder, folder.resolve())
            self.assertEqual(ctx.home, home)

    @unittest.skipUnless(shutil.which("uv"), "uv not installed")
    def test_wheel_contains_packages_and_defaults(self):
        def scratch_paths():
            return {REPO / "build", *REPO.glob("*.egg-info"), *(REPO / "scripts").glob("*.egg-info")}

        preexisting = {p for p in scratch_paths() if p.exists()}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(
                    ["uv", "build", "--wheel", "--out-dir", tmp],
                    cwd=REPO,
                    check=True,
                    capture_output=True,
                )
                wheels = list(Path(tmp).glob("*.whl"))
                self.assertEqual(len(wheels), 1)
                with zipfile.ZipFile(wheels[0]) as zf:
                    names = set(zf.namelist())
                    self.assertIn("omc/config.py", names)
                    self.assertIn("omc_app/main.py", names)
                    self.assertIn("omc/defaults.toml", names)
                    self.assertIn("omc/cli.py", names)
                    self.assertIn("omc_app/omc.tcss", names)
                    self.assertIn("omc_app/app.py", names)
                    self.assertIn("omc_web/server.py", names)
                    self.assertIn("omc_web/static/index.html", names)
                    self.assertEqual(
                        zf.read("omc/defaults.toml"), SKILL_DEFAULTS.read_bytes()
                    )
        finally:
            for p in scratch_paths():
                if p.exists() and p not in preexisting:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()


if __name__ == "__main__":
    unittest.main()
