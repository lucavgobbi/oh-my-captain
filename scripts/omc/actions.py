"""Every write either interface can make, with its validation."""
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from omc.board import plan_dir, set_ignored
from omc.data import Context
from omc.edit import (
    Span,
    add_lesson,
    append_memory,
    apply_edit,
    delete_entry,
    find_entry,
    format_lesson_line,
    format_memory_line,
    move_lesson,
    rebuild,
    replace_entry,
)

MEMORY_SCOPES = ("user", "project")
TOOL = "tool:"
NAME = re.compile(r"^[\w.\-]+$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class InvalidEntry(ValueError):
    """The text, tool name or expiry date can't be saved."""


class ProjectGone(Exception):
    """The project folder was removed; writing would recreate it."""


@dataclass(frozen=True)
class Entry:
    text: str
    group: str | None
    expires: str | None


def _valid_date(value: str) -> bool:
    if not DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def make_entry(text: str, group: str | None, tool: str = "", expires: str = "") -> Entry:
    text = " ".join(text.split())
    if not text:
        raise InvalidEntry("Text is required.")
    if group == TOOL:
        name = tool.strip()
        if not NAME.match(name):
            raise InvalidEntry("Enter a tool name (letters, digits, - _ .).")
        group = TOOL + name
    expires = expires.strip()
    if expires and not _valid_date(expires):
        raise InvalidEntry("Expiry must be empty or a valid YYYY-MM-DD date.")
    return Entry(text, group, expires or None)


def require_project(folder: Path) -> None:
    if not folder.is_dir():
        raise ProjectGone(f"Project folder is gone: {folder}")


def entry_path(ctx: Context, kind: Literal["lesson", "memory"]) -> Path:
    return ctx.lessons_path if kind == "lesson" else ctx.memory_path


def entry_groups(kind: Literal["lesson", "memory"], spans: list[Span]) -> list[str]:
    if kind == "memory":
        return list(MEMORY_SCOPES)
    sections = ["user"]
    for span in spans:
        if span.section and span.section not in sections:
            sections.append(span.section)
    return sections


def _write(ctx: Context, kind: Literal["lesson", "memory"], change) -> None:
    if kind == "memory":
        require_project(ctx.folder)
    apply_edit(entry_path(ctx, kind), change)


def add_entry(ctx: Context, kind: Literal["lesson", "memory"], entry: Entry, today: date) -> None:
    if kind == "lesson":
        line = format_lesson_line(entry.text, today.isoformat(), entry.expires)
        _write(ctx, kind, lambda text: add_lesson(text, entry.group, line))
    else:
        line = format_memory_line(entry.text, entry.group, today.isoformat(), entry.expires)
        _write(ctx, kind, lambda text: append_memory(text, line))


def edit_entry(
    ctx: Context, kind: Literal["lesson", "memory"], raw: str, entry: Entry, section: str | None
) -> None:
    """`section` is the one the user saw: a lesson moves only when they picked another."""
    def change(text: str) -> str:
        span = find_entry(text, raw)
        line = rebuild(span, entry.text, entry.group, entry.expires, kind)
        if kind == "lesson" and entry.group != section:
            return move_lesson(text, raw, entry.group, line)
        return replace_entry(text, raw, line)

    _write(ctx, kind, change)


def remove_entry(ctx: Context, kind: Literal["lesson", "memory"], raw: str) -> None:
    _write(ctx, kind, lambda text: delete_entry(text, raw))


def ignore_item(repo: Path, plan: str, item_id: int, ignored: bool, rev: int, now: str) -> None:
    require_project(repo)
    set_ignored(plan_dir(repo, plan), item_id, ignored, rev, now)
