import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

from install import apply, plan_actions

REPO = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = REPO / "scripts" / "install.py"
TODAY = date.today().strftime("%Y%m%d")


def _kinds(actions):
    return [a.kind for a in actions]


def _no_uv(_name):
    return None


class InstallTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name) / "home"
        self.home.mkdir()
        self.skills = self.home / ".agents" / "skills"
        self.claude_skills = self.home / ".claude" / "skills"

    def apply_all(self, actions):
        with redirect_stdout(io.StringIO()):
            apply(actions, lambda _: True)


class PlanTests(InstallTestCase):
    def test_fresh_home(self):
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["symlink", "symlink", "note", "note"])
        self.assertEqual(actions[0].path, self.skills / "oh-my-captain")
        self.assertEqual(actions[0].target, REPO / "skills" / "oh-my-captain")
        self.assertEqual(actions[1].path, self.skills / "oh-my-captain-consolidate")
        self.assertEqual(actions[1].target, REPO / "skills" / "consolidate")
        self.assertIn("/plugin marketplace add", actions[2].description)
        self.assertIn(str(REPO), actions[2].description)
        self.assertIn("/plugin install oh-my-captain@oh-my-captain", actions[2].description)

    def test_claude_symlink_removed(self):
        self.claude_skills.mkdir(parents=True)
        link = self.claude_skills / "oh-my-captain"
        link.symlink_to(REPO / "skills" / "oh-my-captain")
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["symlink", "symlink", "note", "remove", "note"])
        self.assertEqual(actions[-2].path, link)
        self.assertIn("only after the oh-my-captain plugin is installed", actions[-2].description)
        self.assertIn(os.readlink(link), actions[-2].description)

    def test_codex_duplicate_symlinks_removed(self):
        codex_skills = self.home / ".codex" / "skills"
        codex_skills.mkdir(parents=True)
        captain = codex_skills / "oh-my-captain"
        consolidate = codex_skills / "oh-my-captain-consolidate"
        captain.symlink_to("../../.agents/skills/oh-my-captain")
        consolidate.symlink_to("../../.agents/skills/oh-my-captain-consolidate")
        (codex_skills / "herdr").symlink_to("../../.agents/skills/herdr")
        actions = plan_actions(self.home, REPO, which=_no_uv)
        removes = [a for a in actions if a.kind == "remove"]
        self.assertEqual([a.path for a in removes], [captain, consolidate])
        for action in removes:
            self.assertIn(os.readlink(action.path), action.description)
            self.assertIn("~/.agents/skills", action.description)
        self.apply_all(actions)
        self.assertFalse(captain.is_symlink())
        self.assertFalse(consolidate.is_symlink())
        self.assertTrue((codex_skills / "herdr").is_symlink())

    def test_codex_real_dir_no_action(self):
        (self.home / ".codex" / "skills" / "oh-my-captain").mkdir(parents=True)
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertNotIn("remove", _kinds(actions))

    def test_claude_real_dir_no_action(self):
        (self.claude_skills / "oh-my-captain").mkdir(parents=True)
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertNotIn("remove", _kinds(actions))
        self.assertTrue((self.claude_skills / "oh-my-captain").is_dir())

    def test_existing_symlink_elsewhere_replaced(self):
        self.skills.mkdir(parents=True)
        other = Path(self._tmp.name) / "elsewhere"
        other.mkdir()
        (self.skills / "oh-my-captain").symlink_to(other)
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["symlink", "symlink", "note", "note"])
        self.apply_all(actions)
        link = self.skills / "oh-my-captain"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), (REPO / "skills" / "oh-my-captain").resolve())
        self.assertTrue(other.is_dir())

    def test_regular_file_left_alone(self):
        self.skills.mkdir(parents=True)
        path = self.skills / "oh-my-captain"
        path.write_text("not a dir\n", encoding="utf-8")
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["note", "symlink", "note", "note"])
        self.assertIn("left alone", actions[0].description)
        self.apply_all(actions)
        self.assertTrue(path.is_file() and not path.is_symlink())
        self.assertEqual(path.read_text(encoding="utf-8"), "not a dir\n")

    def test_backup_name_avoids_collisions(self):
        self.skills.mkdir(parents=True)
        (self.skills / "oh-my-captain").mkdir()
        (self.skills / f"oh-my-captain.bak-{TODAY}").mkdir()
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(actions[0].kind, "backup")
        self.assertEqual(actions[0].target, self.skills / f"oh-my-captain.bak-{TODAY}-2")


class ApplyTests(InstallTestCase):
    def test_existing_copy_backed_up(self):
        copy = self.skills / "oh-my-captain"
        copy.mkdir(parents=True)
        (copy / "SKILL.md").write_text("original\n", encoding="utf-8")
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["backup", "symlink", "symlink", "note", "note"])
        self.apply_all(actions)
        backup = self.skills / f"oh-my-captain.bak-{TODAY}"
        self.assertEqual(
            (backup / "SKILL.md").read_text(encoding="utf-8"), "original\n"
        )
        self.assertTrue(copy.is_symlink())
        self.assertEqual(copy.resolve(), (REPO / "skills" / "oh-my-captain").resolve())

    def test_idempotent(self):
        self.apply_all(plan_actions(self.home, REPO, which=_no_uv))
        self.assertEqual(_kinds(plan_actions(self.home, REPO, which=_no_uv)), ["note", "note"])

    def test_idempotent_with_claude_symlink(self):
        self.claude_skills.mkdir(parents=True)
        (self.claude_skills / "oh-my-captain").symlink_to(REPO / "skills" / "oh-my-captain")
        with redirect_stdout(io.StringIO()):
            apply(plan_actions(self.home, REPO, which=_no_uv), lambda d: not d.startswith("Remove"))
        actions = plan_actions(self.home, REPO, which=_no_uv)
        self.assertEqual(_kinds(actions), ["note", "remove", "note"])

    def test_declined_step_skipped(self):
        actions = plan_actions(self.home, REPO, which=_no_uv)
        with redirect_stdout(io.StringIO()):
            apply(actions, lambda _: False)
        self.assertFalse(self.skills.exists())

    def test_declined_backup_keeps_real_dir(self):
        copy = self.skills / "oh-my-captain"
        copy.mkdir(parents=True)
        (copy / "SKILL.md").write_text("original\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            apply(plan_actions(self.home, REPO, which=_no_uv), lambda _: False)
        self.assertTrue(copy.is_dir() and not copy.is_symlink())
        self.assertFalse(list(self.skills.glob("*.bak-*")))

    def test_declined_backup_accepted_link(self):
        copy = self.skills / "oh-my-captain"
        copy.mkdir(parents=True)
        (copy / "SKILL.md").write_text("original\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as out:
            apply(plan_actions(self.home, REPO, which=_no_uv), lambda d: not d.startswith("Rename"))
        self.assertIn("skipped", out.getvalue())
        self.assertTrue(copy.is_dir() and not copy.is_symlink())
        self.assertEqual((copy / "SKILL.md").read_text(encoding="utf-8"), "original\n")
        consolidate = self.skills / "oh-my-captain-consolidate"
        self.assertTrue(consolidate.is_symlink())
        self.assertEqual(consolidate.resolve(), (REPO / "skills" / "consolidate").resolve())

    def test_confirm_not_called_for_notes(self):
        prompts = []

        def confirm(desc):
            prompts.append(desc)
            return True

        with redirect_stdout(io.StringIO()) as out:
            apply(plan_actions(self.home, REPO, which=_no_uv), confirm)
        self.assertEqual(len(prompts), 2)
        self.assertIn("/plugin marketplace add", out.getvalue())

    def test_claude_symlink_removed(self):
        self.claude_skills.mkdir(parents=True)
        link = self.claude_skills / "oh-my-captain"
        link.symlink_to(REPO / "skills" / "oh-my-captain")
        self.apply_all(plan_actions(self.home, REPO, which=_no_uv))
        self.assertFalse(link.is_symlink())
        self.assertFalse(link.exists())
        self.assertTrue((REPO / "skills" / "oh-my-captain" / "SKILL.md").is_file())


class AppStepTests(InstallTestCase):
    def test_app_step_with_uv(self):
        actions = plan_actions(self.home, REPO, which=lambda _: "/x/uv")
        last = actions[-1]
        self.assertEqual(last.kind, "command")
        self.assertEqual(
            last.command,
            ["uv", "tool", "install", "--reinstall", "--editable", str(REPO)],
        )
        self.assertIn("Install omc (required", last.description)
        self.assertNotIn("optional", last.description.lower())

    def test_app_step_without_uv(self):
        actions = plan_actions(self.home, REPO, which=lambda _: None)
        last = actions[-1]
        self.assertEqual(last.kind, "note")
        self.assertIn("uv is required", last.description)
        self.assertIn("setup is incomplete", last.description)
        self.assertIn("brew install uv", last.description)
        self.assertIn("curl -LsSf https://astral.sh/uv/install.sh | sh", last.description)
        self.assertIn("then re-run this installer", last.description)

    def test_plugin_cache_repo_gets_note_not_editable_install(self):
        cache_repo = self.home / ".claude" / "plugins" / "cache" / "oh-my-captain" / "oh-my-captain" / "1.0.0"
        actions = plan_actions(self.home, cache_repo, which=lambda _: "/x/uv")
        self.assertNotIn("command", _kinds(actions))
        last = actions[-1]
        self.assertEqual(last.kind, "note")
        self.assertIn("uv tool install git+https://github.com/lucavgobbi/oh-my-captain", last.description)
        self.assertIn("required", last.description)

    def test_command_declined_not_run(self):
        calls = []
        actions = plan_actions(self.home, REPO, which=lambda _: "/x/uv")
        with redirect_stdout(io.StringIO()):
            apply(
                actions,
                lambda d: not d.startswith("Install omc"),
                run=lambda *a, **k: calls.append(a),
            )
        self.assertEqual(calls, [])

    def test_command_failure_continues(self):
        actions = plan_actions(self.home, REPO, which=lambda _: "/x/uv")
        calls = []

        def run(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1)

        with redirect_stdout(io.StringIO()) as out:
            apply(actions, lambda _: True, run=run)
        self.assertEqual(calls, [actions[-1].command])
        self.assertIn("failed: uv tool install --reinstall --editable", out.getvalue())
        self.assertIn("(exit 1)", out.getvalue())


class CliTests(InstallTestCase):
    def test_cli_yes_in_temp_home(self):
        result = subprocess.run(
            [sys.executable, str(INSTALL_SCRIPT), "--home-dir", str(self.home), "--yes"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PATH": str(self.home)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("/plugin marketplace add", result.stdout)
        self.assertTrue((self.skills / "oh-my-captain").is_symlink())
        self.assertTrue((self.skills / "oh-my-captain-consolidate").is_symlink())

    def test_cli_default_answer_is_no(self):
        result = subprocess.run(
            [sys.executable, str(INSTALL_SCRIPT), "--home-dir", str(self.home)],
            input="\n\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.skills.exists())

    def test_cli_closed_stdin_declines_everything(self):
        legacy = self.skills / "oh-my-captain"
        legacy.mkdir(parents=True)
        result = subprocess.run(
            [sys.executable, str(INSTALL_SCRIPT), "--home-dir", str(self.home)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(legacy.is_dir())
        self.assertFalse(legacy.is_symlink())
        self.assertFalse((self.skills / "oh-my-captain-consolidate").exists())


if __name__ == "__main__":
    unittest.main()
