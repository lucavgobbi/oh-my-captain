import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class LayoutTest(unittest.TestCase):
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
        for needle in ["config.py show", "lessons.md", "workers.md", "Outcome", "checklist.md", "[tool:"]:
            self.assertIn(needle, text)
        for banned in ["Jira", "herder", "lua", "agents.md"]:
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
        self.assertIn("harvest.py scan", text)
        self.assertIn("harvest.py commit", text)
        self.assertIn("lessons.proposed.md", text)


if __name__ == "__main__":
    unittest.main()
