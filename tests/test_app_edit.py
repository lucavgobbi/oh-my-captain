import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from omc.edit import (
    StaleEdit,
    add_lesson,
    append_memory,
    apply_edit,
    delete_entry,
    format_lesson_line,
    format_memory_line,
    move_lesson,
    parse_spans,
    rebuild,
    replace_entry,
)

MEMORY = """# oh-my-captain memory — demo

- Herdr available (v0.9.5). Captain pane w8:p3.
- Owner preference: NO TDD — implement, then write passing tests.

Some prose between bullets.

- Stack installed: Vite 8.4.2, Vitest 4.1.12.
  erasableSyntaxOnly ON → no TS parameter properties.
  npm needs legacy-peer-deps.
- [2026-12-12][project] M1 done at 7091bbb.
- [2026-12-01][user][expires:2027-01-01] Tagged old note.
"""

LESSONS = """# oh-my-captain lessons

## user
- [2026-12-01] one
- [2026-12-02] two

## tool:codex
- [2026-12-03] three

## tool:zsh
- [2026-12-04] four
"""


class SpansTest(unittest.TestCase):
    def test_spans_include_continuations(self):
        spans = parse_spans(MEMORY)
        self.assertEqual(len(spans), 5)
        stack = spans[2]
        self.assertEqual(len(stack.raw.split("\n")), 3)
        self.assertEqual(stack.end - stack.start, 3)
        self.assertEqual(spans[1].raw, "- Owner preference: NO TDD — implement, then write passing tests.")
        tagged = spans[4]
        self.assertEqual(
            (tagged.date, tagged.scope, tagged.expires, tagged.text),
            ("2026-12-01", "user", "2027-01-01", "Tagged old note."),
        )

    def test_section(self):
        spans = parse_spans(LESSONS)
        self.assertEqual([s.section for s in spans], ["user", "user", "tool:codex", "tool:zsh"])
        self.assertIsNone(parse_spans(MEMORY)[0].section)


class EditTest(unittest.TestCase):
    def test_preserves_unrelated_bytes(self):
        for text in (MEMORY, MEMORY.rstrip("\n")):
            span = parse_spans(text)[2]
            lines = text.split("\n")
            expected = "\n".join(lines[: span.start] + lines[span.end :])
            self.assertEqual(delete_entry(text, span.raw), expected)

    def test_delete_last_span_without_trailing_newline(self):
        self.assertEqual(delete_entry("- a\n- b", "- b"), "- a")

    def test_replace_entry(self):
        span = parse_spans(MEMORY)[2]
        out = replace_entry(MEMORY, span.raw, "- new")
        self.assertEqual(out, MEMORY.replace(span.raw, "- new"))

    def test_replace_untagged_stays_untagged(self):
        span = parse_spans(MEMORY)[0]
        self.assertEqual(rebuild(span, "new", None, None, "memory"), "- new")

    def test_rebuild_keeps_date(self):
        span = parse_spans("- [2026-12-01][project] old\n")[0]
        self.assertEqual(
            rebuild(span, "new", "project", "2027-01-01", "memory"),
            "- [2026-12-01][project][expires:2027-01-01] new",
        )

    def test_rebuild_adds_date_when_tagging_untagged(self):
        span = parse_spans("- old\n")[0]
        out = rebuild(span, "new", "user", None, "memory")
        self.assertRegex(out, r"^- \[\d{4}-\d{2}-\d{2}\]\[user\] new$")

    def test_rebuild_lesson(self):
        span = parse_spans(LESSONS)[0]
        self.assertEqual(
            rebuild(span, "uno", None, "2027-02-02", "lesson"),
            "- [2026-12-01][expires:2027-02-02] uno",
        )

    def test_format_lines(self):
        self.assertEqual(
            format_memory_line("t", "tool:x", "2026-12-26", "2027-01-01"),
            "- [2026-12-26][tool:x][expires:2027-01-01] t",
        )
        self.assertEqual(format_memory_line("t", "user", "2026-12-26"), "- [2026-12-26][user] t")
        self.assertEqual(format_lesson_line("t", "2026-12-26"), "- [2026-12-26] t")
        self.assertEqual(
            format_lesson_line("t", "2026-12-26", "2027-01-01"),
            "- [2026-12-26][expires:2027-01-01] t",
        )

    def test_stale_raw_raises(self):
        with self.assertRaises(StaleEdit):
            delete_entry(MEMORY, "- not there")
        with self.assertRaises(StaleEdit):
            delete_entry("- a\n- a\n", "- a")
        with self.assertRaises(StaleEdit):
            replace_entry(MEMORY, "- not there", "- x")

    def test_raw_must_be_whole_span(self):
        with self.assertRaises(StaleEdit):
            delete_entry(MEMORY, "- Herdr available")

    def test_append_memory_no_trailing_newline(self):
        self.assertEqual(append_memory("- a", "- b"), "- a\n- b\n")
        self.assertEqual(append_memory("- a\n", "- b"), "- a\n- b\n")
        self.assertEqual(append_memory("", "- b"), "- b\n")


class LessonTest(unittest.TestCase):
    def test_add_lesson_existing_section(self):
        out = add_lesson(LESSONS, "user", "- [2026-12-26] new")
        self.assertEqual(
            out,
            LESSONS.replace("- [2026-12-02] two\n", "- [2026-12-02] two\n- [2026-12-26] new\n"),
        )

    def test_add_lesson_new_section_ordered(self):
        out = add_lesson(LESSONS, "tool:herdr", "- [2026-12-26] h")
        self.assertEqual(
            out,
            LESSONS.replace("## tool:zsh", "## tool:herdr\n- [2026-12-26] h\n\n## tool:zsh"),
        )

    def test_add_lesson_new_section_at_end(self):
        out = add_lesson(LESSONS, "tool:zzz", "- [2026-12-26] z")
        self.assertEqual(out, LESSONS + "\n## tool:zzz\n- [2026-12-26] z\n")

    def test_add_lesson_user_section_first(self):
        text = "# oh-my-captain lessons\n\n## tool:a\n- [2026-12-01] a\n"
        out = add_lesson(text, "user", "- [2026-12-26] u")
        self.assertEqual(
            out,
            "# oh-my-captain lessons\n\n## user\n- [2026-12-26] u\n\n## tool:a\n- [2026-12-01] a\n",
        )

    def test_add_lesson_to_empty_file(self):
        out = add_lesson("", "user", "- [2026-12-26] x")
        self.assertTrue(out.startswith("# oh-my-captain lessons\n\n## user\n- ["))
        self.assertTrue(out.endswith("\n"))

    def test_existing_unsorted_sections_untouched(self):
        text = "# oh-my-captain lessons\n\n## tool:b\n- [2026-12-01] b\n\n## user\n- [2026-12-02] u\n"
        out = add_lesson(text, "tool:b", "- [2026-12-26] n")
        self.assertEqual(
            out,
            "# oh-my-captain lessons\n\n## tool:b\n- [2026-12-01] b\n- [2026-12-26] n\n\n## user\n- [2026-12-02] u\n",
        )

    def test_move_lesson(self):
        raw = parse_spans(LESSONS)[0].raw
        out = move_lesson(LESSONS, raw, "tool:codex", "- [2026-12-01] one")
        spans = parse_spans(out)
        self.assertEqual([s.text for s in spans if s.section == "user"], ["two"])
        codex = [s.text for s in spans if s.section == "tool:codex"]
        self.assertEqual(codex, ["three", "one"])


class ApplyEditTest(unittest.TestCase):
    def test_apply_edit_creates_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x" / ".oh-my-captain" / "memory.md"
            apply_edit(path, lambda t: append_memory(t, "- hi"))
            self.assertEqual(path.read_text(encoding="utf-8"), "- hi\n")
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ["memory.md", "memory.md.lock"])

    def test_apply_edit_reads_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.md"
            path.write_text("- a\n", encoding="utf-8")
            apply_edit(path, lambda t: append_memory(t, "- b"))
            self.assertEqual(path.read_text(encoding="utf-8"), "- a\n- b\n")

    def test_apply_edit_preserves_crlf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.md"
            original = MEMORY.replace("\n", "\r\n")
            path.write_bytes(original.encode("utf-8"))
            span = parse_spans(MEMORY)[2]
            lines = original.split("\r\n")
            expected = "\r\n".join(lines[: span.start] + lines[span.end :])
            apply_edit(path, lambda t: delete_entry(t, span.raw))
            self.assertEqual(path.read_bytes(), expected.encode("utf-8"))

    def test_apply_edit_failure_leaves_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.md"
            path.write_text("- a\n", encoding="utf-8")
            with self.assertRaises(StaleEdit):
                apply_edit(path, lambda t: delete_entry(t, "- zzz"))
            self.assertEqual(path.read_text(encoding="utf-8"), "- a\n")
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["m.md"])

    def test_refused_edit_makes_no_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gone" / ".oh-my-captain" / "memory.md"
            with self.assertRaises(StaleEdit):
                apply_edit(path, lambda t: delete_entry(t, "- zzz"))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_two_processes_lose_nothing(self):
        script = """
import sys
from pathlib import Path
from omc.edit import append_memory, apply_edit

sys.stdin.read()  # start together
for i in range(100):
    apply_edit(Path(sys.argv[1]), lambda t: append_memory(t, f"- {sys.argv[2]} {i}"))
"""
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "scripts")}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.md"
            writers = [
                subprocess.Popen([sys.executable, "-c", script, str(path), name], stdin=subprocess.PIPE, env=env)
                for name in ("a", "b")
            ]
            for writer in writers:
                writer.stdin.close()
            self.assertEqual([w.wait(timeout=60) for w in writers], [0, 0])
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
