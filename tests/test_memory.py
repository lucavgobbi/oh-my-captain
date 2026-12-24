import unittest
from pathlib import Path

from omc.memory import entry_id, normalize, parse_memory, parse_workers

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class MemoryParsingTest(unittest.TestCase):
    def test_tagged_entries(self):
        entries = parse_memory(read_fixture("memory_tagged.md"), "demo")
        self.assertEqual(len(entries), 4)
        self.assertEqual(
            [e.scope for e in entries],
            ["tool:herdr", "user", "project", "tool:codex"],
        )
        self.assertEqual(entries[-1].expires, "2027-01-08")
        for e in entries:
            self.assertEqual(e.date, "2026-12-23")
            self.assertFalse(e.text.startswith("["))

    def test_legacy_entries(self):
        entries = parse_memory(read_fixture("memory_legacy.md"), "demo")
        self.assertEqual(len(entries), 3)
        self.assertTrue(all(e.scope == "unknown" for e in entries))
        codex = entries[0]
        self.assertEqual(codex.date, "2026-12-12")
        self.assertEqual(
            codex.text, "2026-12-12 12:01 Codex OUT OF QUOTA until 2027-01-08."
        )
        user = entries[1]
        self.assertIsNone(user.date)

    def test_continuations_and_noise(self):
        entries = parse_memory("# H\nintro prose\n- a\n  more a\n  - sub a\n\n- b\n", "demo")
        self.assertEqual([e.text for e in entries], ["a more a - sub a", "b"])
        self.assertEqual(normalize("a more a\n  - sub a"), "a more a - sub a")

    def test_id_stable_and_tag_insensitive(self):
        a = entry_id("r", "[2026-12-23][user] x  y")
        self.assertEqual(a, entry_id("r", "x y"))
        self.assertNotEqual(a, entry_id("other", "x y"))
        self.assertEqual(len(a), 12)

    def test_unknown_tag_kept_in_text(self):
        entries = parse_memory("- [WIP] thing\n", "demo")
        self.assertEqual(entries[0].scope, "unknown")
        self.assertEqual(entries[0].text, "[WIP] thing")

    def test_parse_workers(self):
        entries = parse_workers(
            read_fixture("workers_v6.md"), "bike-trainer", "plans/v6/workers.md"
        )
        self.assertEqual(len(entries), 5)
        self.assertTrue(all(e.scope == "workers" for e in entries))
        self.assertTrue(all(e.date is None for e in entries))
        self.assertTrue(all(e.source == "plans/v6/workers.md" for e in entries))
        self.assertFalse(any(e.text.startswith("# ") for e in entries))
        self.assertTrue(entries[0].text.startswith("coder | coding"))


if __name__ == "__main__":
    unittest.main()
