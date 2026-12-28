import contextlib
import io
import tempfile
import tomllib
import unittest
from pathlib import Path

from omc import cli
from omc.config import ConfigError
from omc.settings import load_theme, save_theme

ORIGINAL = """# user config
[consolidate]
# keep lessons short
max_lessons = 50

[harness.codex]
models = { medium = "gpt-x" }
"""


class SaveThemeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_save_refuses_what_it_would_damage(self):
        path = self.tmp / "config.toml"
        for text in (
            'app = "x"\n', 'app = { theme = "a" }\n', 'x = """\n[app]\n"""\n', "not toml\n",
        ):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ConfigError, msg=text):
                save_theme(path, "nord")
            self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_save_finds_a_spaced_header(self):
        path = self.tmp / "config.toml"
        path.write_text('[ app ]\ntheme = "a"\n', encoding="utf-8")
        save_theme(path, "nord")
        self.assertEqual(path.read_text(encoding="utf-8"), '[ app ]\ntheme = "nord"\n')

    def test_save_writes_through_a_symlink(self):
        target = self.tmp / "dotfiles" / "config.toml"
        target.parent.mkdir()
        target.write_text("", encoding="utf-8")
        path = self.tmp / "config.toml"
        path.symlink_to(target)
        save_theme(path, "nord")
        self.assertTrue(path.is_symlink())
        self.assertEqual(load_theme(target), "nord")
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["config.toml", "config.toml.lock"])

    def test_wrong_shaped_app_has_no_theme(self):
        path = self.tmp / "config.toml"
        path.write_text('app = "x"\n', encoding="utf-8")
        self.assertIsNone(load_theme(path))

    def test_save_preserves_comments(self):
        path = self.tmp / "config.toml"
        path.write_text(ORIGINAL, encoding="utf-8")
        save_theme(path, "nord")
        text = path.read_text(encoding="utf-8")
        for line in ORIGINAL.splitlines():
            self.assertIn(line, text.splitlines())
        self.assertEqual(load_theme(path), "nord")

    def test_save_replaces_existing(self):
        path = self.tmp / "config.toml"
        path.write_text('[app]\ntheme = "dark"\n', encoding="utf-8")
        save_theme(path, "nord")
        save_theme(path, "light")
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual([l for l in lines if l.lstrip().startswith("theme")], ['theme = "light"'])
        self.assertEqual(load_theme(path), "light")

    def test_theme_in_other_table_is_untouched(self):
        path = self.tmp / "config.toml"
        original = '[ui]\ntheme = "dark"\n\n[app]\nname = "omc"\n'
        path.write_text(original, encoding="utf-8")
        save_theme(path, "nord")
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            '[ui]\ntheme = "dark"\n\n[app]\ntheme = "nord"\nname = "omc"\n',
        )

    def test_save_creates_file(self):
        path = self.tmp / "missing" / "config.toml"
        save_theme(path, "nord")
        self.assertEqual(path.read_text(encoding="utf-8"), '[app]\ntheme = "nord"\n')
        self.assertEqual(load_theme(path), "nord")

    def test_save_appends_table_when_missing(self):
        path = self.tmp / "config.toml"
        path.write_text(ORIGINAL, encoding="utf-8")
        save_theme(path, "nord")
        self.assertTrue(path.read_text(encoding="utf-8").endswith('\n[app]\ntheme = "nord"\n'))

    def test_load_theme_missing_or_malformed(self):
        self.assertIsNone(load_theme(self.tmp / "nope.toml"))
        path = self.tmp / "config.toml"
        path.write_text("[app\ntheme =", encoding="utf-8")
        self.assertIsNone(load_theme(path))
        path.write_text("[app]\nfoo = 1\n", encoding="utf-8")
        self.assertIsNone(load_theme(path))

    def test_config_cli_still_reads(self):
        save_theme(self.tmp / "config.toml", "nord")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(["config", "show", "--home", str(self.tmp)])
        self.assertEqual(rc, 0)
        self.assertEqual(tomllib.loads(self.tmp.joinpath("config.toml").read_text())["app"]["theme"], "nord")



if __name__ == "__main__":
    unittest.main()
