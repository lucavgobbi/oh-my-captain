import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class LayoutTest(unittest.TestCase):
    def test_core_is_stdlib_only(self):
        core = REPO / "scripts" / "omc"
        for name in ("data", "board_data", "edit", "settings"):
            self.assertTrue((core / f"{name}.py").is_file(), name)
        for path in core.glob("*.py"):
            allowed = {*sys.stdlib_module_names, "omc"}
            if path.name == "cli.py":
                allowed |= {"textual", "omc_app"}
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or "omc"]
                else:
                    continue
                for name in names:
                    self.assertIn(name.split(".")[0], allowed, f"{path.name} imports {name}")

    def test_board_command_without_web_libraries(self):
        from omc import board

        blocked = ("starlette", "uvicorn", "websockets", "markdown_it", "textual")
        code = (f"import sys; sys.modules.update(dict.fromkeys({blocked!r})); "
                "from omc.cli import main; sys.exit(main(sys.argv[1:]))")
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = Path(tmp) / "repo", Path(tmp) / "home"
            repo.mkdir()
            board.init(repo / ".oh-my-captain" / "plans" / "v1", "v1", "T", "2026-12-28T10:00:00")
            result = subprocess.run(
                [sys.executable, "-c", code, "board", "show", "--plan", "v1",
                 "--repo", str(repo), "--home", str(home)],
                capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "scripts")},
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_plugin_manifest(self):
        manifest = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "oh-my-captain")

    def test_marketplace_lists_plugin(self):
        marketplace = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        names = [p for p in marketplace["plugins"] if p["name"] == "oh-my-captain"]
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0]["source"], "./")

    def test_captain_skill_frontmatter(self):
        text = (REPO / "skills" / "oh-my-captain" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: oh-my-captain\n"))

    def test_captain_skill_content(self):
        text = (REPO / "skills" / "oh-my-captain" / "SKILL.md").read_text(encoding="utf-8")
        for needle in [
            "omc config show",
            "omc board init",
            "omc board item add",
            "omc board worker add",
            "omc board finish",
            "needs-you",
            "ignored",
            "command -v omc",
            "cli 1",
            "convert.md",
            "herdr agent start",
            "OPENCODE_CONFIG_CONTENT",
            "lessons.md",
            "[tool:",
        ]:
            self.assertIn(needle, text)
        for banned in [
            "Jira",
            "herder",
            "lua",
            "agents.md",
            "config.py",
            "harvest.py",
            "### plans/v{number}/workers.md",
            "### plans/v{number}/checklist.md",
        ]:
            self.assertNotIn(banned, text)

    def test_no_jira_or_ticket_in_shipped_files(self):
        shipped = [
            REPO / "README.md",
            REPO / ".claude-plugin" / "plugin.json",
            REPO / ".claude-plugin" / "marketplace.json",
            *sorted((REPO / "skills").rglob("*.md")),
            *sorted((REPO / "skills").rglob("*.yaml")),
        ]
        for path in shipped:
            text = path.read_text(encoding="utf-8").lower()
            for banned in ["jira", "ticket"]:
                self.assertNotIn(banned, text, f"{banned!r} found in {path.relative_to(REPO)}")

    def test_consolidate_skill(self):
        text = (REPO / "skills" / "consolidate" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: consolidate\n"))
        self.assertIn("omc harvest scan", text)
        self.assertIn("omc harvest commit", text)
        self.assertIn("command -v omc", text)
        self.assertNotIn("harvest.py", text)
        self.assertNotIn("config.py", text)
        self.assertIn("lessons.proposed.md", text)

    def test_convert_guide(self):
        text = (REPO / "skills" / "oh-my-captain" / "convert.md").read_text(encoding="utf-8")
        for needle in ["checklist.md", "workers.md", "omc board", "never delete"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
