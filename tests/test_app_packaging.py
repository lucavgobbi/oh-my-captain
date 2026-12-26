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
        from omc_app import DEFAULTS

        self.assertEqual(DEFAULTS.resolve(), SKILL_DEFAULTS.resolve())

    def test_not_a_directory_exits_2(self):
        from omc_app.main import run

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = run(["/nonexistent/x"])
        self.assertEqual(code, 2)
        self.assertIn("not a directory", err.getvalue())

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
                    self.assertIn("omc_app/defaults.toml", names)
                    self.assertIn("omc_app/omc.tcss", names)
                    self.assertIn("omc_app/app.py", names)
                    self.assertEqual(
                        zf.read("omc_app/defaults.toml"), SKILL_DEFAULTS.read_bytes()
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
