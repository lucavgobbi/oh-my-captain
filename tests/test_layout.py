import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class LayoutTest(unittest.TestCase):
    def test_plugin_manifest(self):
        manifest = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(manifest["name"], "oh-my-captain")

    def test_marketplace_lists_plugin(self):
        marketplace = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
        names = [p for p in marketplace["plugins"] if p["name"] == "oh-my-captain"]
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0]["source"], "./")

    def test_captain_skill_frontmatter(self):
        text = (REPO / "skills" / "oh-my-captain" / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\nname: oh-my-captain\n"))


if __name__ == "__main__":
    unittest.main()
