import datetime
import fcntl
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from omc.memory import _peel

LESSONS_HEADING = "# oh-my-captain lessons"


class StaleEdit(Exception):
    """The file no longer contains the entry the edit was based on."""


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    raw: str
    date: str | None
    scope: str | None
    expires: str | None
    text: str
    section: str | None


def _is_continuation(line: str) -> bool:
    return line.strip() != "" and line[0].isspace()


def parse_spans(text: str) -> list[Span]:
    lines = text.split("\n")
    spans: list[Span] = []
    section: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            section = line[3:].strip()
        if not line.startswith("- "):
            i += 1
            continue
        end = i + 1
        while end < len(lines) and _is_continuation(lines[end]):
            end += 1
        tags, rest = _peel(line[2:])
        body = " ".join([rest] + [l.strip() for l in lines[i + 1 : end]]).split()
        spans.append(
            Span(
                start=i,
                end=end,
                raw="\n".join(lines[i:end]),
                date=tags.get("date"),
                scope=tags.get("scope"),
                expires=tags.get("expires"),
                text=" ".join(body),
                section=section,
            )
        )
        i = end
    return spans


def _tags(date: str | None, scope: str | None, expires: str | None) -> str:
    out = ""
    if date:
        out += f"[{date}]"
    if scope:
        out += f"[{scope}]"
    if expires:
        out += f"[expires:{expires}]"
    return out


def format_memory_line(text: str, scope: str, date: str, expires: str | None = None) -> str:
    return f"- {_tags(date, scope, expires)} {text}"


def format_lesson_line(text: str, date: str, expires: str | None = None) -> str:
    return f"- {_tags(date, None, expires)} {text}"


def rebuild(
    span: Span,
    text: str,
    scope: str | None,
    expires: str | None,
    kind: Literal["memory", "lesson"],
) -> str:
    if kind == "memory" and span.date is None and scope is None and expires is None:
        return f"- {text}"
    date = span.date or datetime.date.today().isoformat()
    if kind == "lesson":
        scope = None
    return f"- {_tags(date, scope, expires)} {text}"


def find_entry(text: str, raw: str) -> Span:
    matches = [s for s in parse_spans(text) if s.raw == raw]
    if len(matches) != 1:
        raise StaleEdit(raw)
    return matches[0]


def delete_entry(text: str, raw: str) -> str:
    span = find_entry(text, raw)
    lines = text.split("\n")
    return "\n".join(lines[: span.start] + lines[span.end :])


def replace_entry(text: str, raw: str, new_raw: str) -> str:
    span = find_entry(text, raw)
    lines = text.split("\n")
    return "\n".join(lines[: span.start] + new_raw.split("\n") + lines[span.end :])


def append_memory(text: str, line: str) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return text + line + "\n"


def _section_key(name: str) -> tuple[int, str]:
    if name == "user":
        return (0, "")
    if name.startswith("tool:"):
        return (1, name)
    return (2, name)


def add_lesson(text: str, section: str, line: str) -> str:
    if not text.strip():
        return f"{LESSONS_HEADING}\n\n## {section}\n{line}\n"
    lines = text.split("\n")
    heading = f"## {section}"
    start = next((i for i, l in enumerate(lines) if l.rstrip() == heading), None)
    if start is not None:
        last = start
        for span in parse_spans(text):
            if span.section == section:
                last = span.end - 1
        lines.insert(last + 1, line)
        return "\n".join(lines)
    key = _section_key(section)
    for i, l in enumerate(lines):
        if l.startswith("## ") and _section_key(l[3:].strip()) > key:
            lines[i:i] = [heading, line, ""]
            return "\n".join(lines)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines + ["", heading, line]) + "\n"


def move_lesson(text: str, raw: str, section: str, new_line: str) -> str:
    return add_lesson(delete_entry(text, raw), section, new_line)


def _changed(path: Path, change: Callable[[str], str]) -> str:
    """The file's new text: `change` applied to what is there now, keeping its line endings."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            current = f.read()
    except FileNotFoundError:
        current = ""
    crlf = "\r\n" in current
    new = change(current.replace("\r\n", "\n") if crlf else current)
    return new.replace("\n", "\r\n") if crlf else new


def apply_edit(path: Path, change: Callable[[str], str]) -> None:
    """Replace the file's text with `change(text)`, one process at a time."""
    path = Path(os.path.realpath(path))  # a symlink stays one; its target is replaced
    _changed(path, change)  # a refused edit raises here, before any folder or lock file is made
    path.parent.mkdir(parents=True, exist_ok=True)
    # Beside the file, not on it: replacing the file would leave the lock on the old one.
    with open(path.with_name(path.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        new = _changed(path, change)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(new)
            os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
