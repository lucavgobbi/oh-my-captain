"""What both interfaces show: navigation, entries, the archive, the board and their labels."""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from omc.board_data import (
    BoardData,
    BoardItem,
    PlanState,
    WorkerRef,
    column_of,
    filter_items,
    in_done_window,
)
from omc.config import ConfigError
from omc.data import (
    Context,
    Plan,
    _repos,
    archive_rows,
    is_file,
    list_plans,
    list_working_folder,
    project_labels,
    project_order,
)
from omc.edit import Span

COLUMNS = (
    ("needs-you", "Needs you"),
    ("new", "New"),
    ("in-progress", "In progress"),
    ("done", "Done"),
)
STATUS_GLYPH = {"needs-you": "!", "new": "○", "in-progress": "●", "done": "✓"}
EMPTY = {"lesson": "no lessons", "memory": "no memory", "plan": "(missing)", "override": "none"}
STALE_ENTRY = "File changed on disk; reloaded. Try again."
STALE_PLAN = "The plan changed on disk; try again."


@dataclass(frozen=True)
class NavNode:
    label: str
    data: str | tuple
    need: int = 0
    busy: int = 0
    group: bool = False
    expanded: bool = False
    children: tuple["NavNode", ...] = ()


@dataclass(frozen=True)
class Nav:
    nodes: tuple[NavNode, ...]
    plans: dict[tuple[Path, str], Plan]


@dataclass(frozen=True)
class DoneGroup:
    repo: Path
    plan: str
    items: tuple[BoardItem, ...]


@dataclass(frozen=True)
class ColumnData:
    status: str
    label: str
    count: int
    items: tuple[BoardItem, ...]
    groups: tuple[DoneGroup, ...]


@dataclass(frozen=True)
class TreeGroup:
    label: str | None
    statuses: tuple[tuple[str, str, tuple[BoardItem, ...]], ...]
    repo: Path | None = None             # None for a single repo
    plan: str | None = None              # None when the repo's plans can't be listed


@dataclass(frozen=True)
class CardData:
    item: BoardItem
    note: str                            # empty unless the note is shown
    workers: tuple[WorkerRef, ...]       # active only
    waits: tuple[str, ...]               # titles
    badge: str                           # empty unless the badge is shown


@dataclass(frozen=True)
class LaneCell:
    done: int                            # collapsed into one count
    items: tuple[BoardItem, ...]


def plural(n: int, word: str = "item") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def badge(item: BoardItem) -> str:
    return f"{item.repo.name} · {item.plan}"


def app_title(ctx: Context) -> str:
    return f"oh-my-captain — {ctx.folder.name}"


def shown_text(text: str, kind: str) -> str:
    """What a file view shows: the text, or what stands in for a blank or missing one."""
    return text if text.strip() else EMPTY[kind]


def folder_rows(path: Path) -> tuple[list[tuple[str, str, str, bool]], int]:
    """(name, size, modified, is_dir) per working folder entry, and how many were left out."""
    entries, more = list_working_folder(path)
    return [
        (
            e.name + "/" if e.is_dir else e.name,
            "" if e.is_dir else str(e.size),
            datetime.fromtimestamp(e.mtime).strftime("%Y-%m-%d %H:%M"),
            e.is_dir,
        )
        for e in entries
    ], more


def count_entries(path: Path) -> int:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    return sum(1 for line in text.splitlines() if line.startswith("- "))


def entry_group(kind: Literal["lesson", "memory"], span: Span) -> str | None:
    return span.section if kind == "lesson" else span.scope


def entry_matches(span: Span, needle: str) -> bool:
    return needle.strip().lower() in span.raw.lower()


def group_entries(
    kind: Literal["lesson", "memory"], spans: list[Span], needle: str = ""
) -> list[tuple[str, tuple[Span, ...]]]:
    """(group, entries) for the entries matching the filter, in file order."""
    groups: dict[str, list[Span]] = {}
    for span in spans:
        if entry_matches(span, needle):
            groups.setdefault(entry_group(kind, span) or "(none)", []).append(span)
    return [(name, tuple(members)) for name, members in groups.items()]


def is_expired(span: Span, today: date) -> bool:
    return bool(span.expires and span.expires < today.isoformat())


def archive_table(ctx: Context) -> list[tuple[str, str, str, str, str]]:
    """(date, repo, scope, action, text) per archived lesson, newest first."""
    return [
        (
            str(r.get("date") or str(r.get("ingested_at") or "")[:10]),
            str(r.get("repo", "")),
            str(r.get("scope", "")),
            str(r.get("action", "")),
            str(r.get("text", "")),
        )
        for r in archive_rows(ctx)
    ]


def row_matches(row: tuple[str, ...], needle: str) -> bool:
    needle = needle.strip().lower()
    return any(needle in cell.lower() for cell in row)


def discover_projects(ctx: Context, use_herdr: bool) -> list[Path]:
    """Every project either interface lists, the startup one first."""
    try:
        repos = _repos(ctx, use_herdr)
    except ConfigError:
        repos = [ctx.folder] if ctx.has_captain_data else []
    return project_order(ctx.folder, repos)


def attention_text(label: str, need: int, busy: int) -> str:
    """`label  ! N · ● M`: items that need you and items in progress, when there are any."""
    parts = []
    if need:
        parts.append(f"! {need}")
    if busy:
        parts.append(f"● {busy}")
    return f"{label}  {' · '.join(parts)}" if parts else label


def _attention(plans: list[PlanState]) -> dict[str, int]:
    return {
        "need": sum(p.needs_you for p in plans),
        "busy": sum(p.counts.get("in-progress", 0) for p in plans),
    }


def _plan_label(plan: Plan) -> str:
    c = plan.counts
    if plan.unreadable:
        return f"{plan.name}  (unreadable)"
    if c is None:
        return f"{plan.name}  ✓ {plan.done}/{plan.total}"
    return f"{plan.name}  ! {c['needs-you']} · ● {c['in-progress']} · ○ {c['new']} · ✓ {c['done']}"


def build_nav(ctx: Context, projects: list[Path], board: BoardData) -> Nav:
    everything = (
        NavNode(f"Lessons ({count_entries(ctx.lessons_path)})", "view-lessons"),
        NavNode("Config (roles, models)", "view-config"),
        NavNode(f"Archive ({len(archive_rows(ctx))})", "view-archive"),
        NavNode("Pending by repo", "view-pending"),
        NavNode("Board (all repos)", "view-board-all", **_attention(board.plans)),
    )
    nodes = [NavNode("Global", ("section", "global"), group=True, expanded=True, children=everything)]
    plans: dict[tuple[Path, str], Plan] = {}
    labels = project_labels(projects)
    for folder in projects:
        pctx = Context(home=ctx.home, folder=folder)
        here = _attention([p for p in board.plans if p.repo.resolve() == folder.resolve()])
        name = labels[folder]
        if folder in board.unreadable_repos:
            name += "  (unreadable)"
        if not pctx.has_captain_data:
            children = [
                NavNode("no captain data", ("view-nodata", folder)),
                NavNode("Memory (0)", ("view-memory", folder)),
            ]
        else:
            found = list_plans(pctx)
            plans.update({(folder, plan.name): plan for plan in found})
            override = "present" if is_file(pctx.repo_config) else "none"
            children = [
                NavNode(f"Memory ({count_entries(pctx.memory_path)})", ("view-memory", folder)),
                NavNode("Board", ("view-board-repo", folder), **here),
                NavNode(
                    "Plans", ("plans", folder), group=True, expanded=True,
                    children=tuple(NavNode(_plan_label(p), ("plan", folder, p.name)) for p in found),
                ),
                NavNode(f"Config override ({override})", ("view-override", folder)),
            ]
        nodes.append(NavNode(
            name, ("project", folder), **here,
            group=True, expanded=folder == ctx.folder, children=tuple(children),
        ))
    return Nav(tuple(nodes), plans)


def visible_items(data: BoardData, repo: Path | None, plan: str | None, today: date) -> list[BoardItem]:
    return [
        i for i in filter_items(data, repo, plan)
        if column_of(i) != "done" or in_done_window(i, today)
    ]


def _done_groups(items: list[BoardItem]) -> tuple[DoneGroup, ...]:
    groups: dict[tuple[Path, str], list[BoardItem]] = {}
    for i in items:
        groups.setdefault((i.repo, i.plan), []).append(i)
    return tuple(DoneGroup(repo, plan, tuple(members)) for (repo, plan), members in groups.items())


def board_columns(items: list[BoardItem]) -> list[ColumnData]:
    columns = []
    for status, label in COLUMNS:
        mine = [i for i in items if column_of(i) == status]
        done = status == "done"
        columns.append(ColumnData(
            status, label, len(mine),
            items=() if done else tuple(mine),
            groups=_done_groups(mine) if done else (),
        ))
    return columns


def _unreadable(data: BoardData) -> set[tuple[Path, str]]:
    return {(p.repo, p.plan) for p in data.plans if p.unreadable}


def _need_you(items: list[BoardItem]) -> int:
    return sum(1 for i in items if i.status == "needs-you" and not i.ignored)


def _statuses(items: list[BoardItem]) -> tuple[tuple[str, str, tuple[BoardItem, ...]], ...]:
    out = []
    for status, label in COLUMNS:
        mine = tuple(i for i in items if column_of(i) == status)
        out.append((status, f"{label} ({len(mine)})", mine))
    return tuple(out)


def tree_groups(data: BoardData, items: list[BoardItem], scope: Literal["all", "repo"]) -> list[TreeGroup]:
    if scope == "repo":
        return [TreeGroup(None, _statuses(items))]
    bad = _unreadable(data)
    groups = []
    for repo, plan in sorted({(i.repo, i.plan) for i in items} | bad):
        mine = [i for i in items if (i.repo, i.plan) == (repo, plan)]
        label = f"{repo.name} · {plan}"
        need = _need_you(mine)
        if (repo, plan) in bad:
            label += " (unreadable)"
        elif need:
            label += f" — {need} need you"
        groups.append(TreeGroup(label, _statuses(mine), repo, plan))
    groups.extend(
        TreeGroup(f"{repo.name} (unreadable)", _statuses([]), repo) for repo in data.unreadable_repos
    )
    return groups


def item_titles(data: BoardData, item: BoardItem, ids: Iterable[int]) -> list[str]:
    titles = {i.id: i.title for i in data.items if (i.repo, i.plan) == (item.repo, item.plan)}
    return [titles.get(n, f"#{n}") for n in ids]


def card_data(data: BoardData, item: BoardItem, show_badge: bool) -> CardData:
    return CardData(
        item=item,
        note=item.note if item.status == "needs-you" and not item.ignored else "",
        workers=tuple(w for w in item.workers if w.state == "active"),
        waits=tuple(item_titles(data, item, item.waiting)),
        badge=badge(item) if show_badge else "",
    )


def lane_cell(column: list[BoardItem]) -> LaneCell:
    rest = tuple(i for i in column if column_of(i) != "done" or i.ignored)
    return LaneCell(done=len(column) - len(rest), items=rest)


def column_title(column: ColumnData) -> str:
    return f"{column.label} ({column.count})"


def done_group_label(group: DoneGroup) -> str:
    return f"{group.repo.name} · {group.plan}: {plural(len(group.items))}"


def scope_name(folder: Path | None) -> str:
    """The board's title: a project's name, or all of them."""
    return folder.name if folder else "All repos"


def kept_filter(value: str, options: Iterable[str]) -> str:
    """A board filter whose value is gone falls back to "any"."""
    return value if value in options else ""


def board_summary(data: BoardData, items: list[BoardItem], scope_name: str) -> str:
    text = f"{scope_name} · {plural(len(items))} · {_need_you(items)} need you"
    bad = sum(1 for p in data.plans if p.unreadable) + len(data.unreadable_repos)
    if bad:
        text += f" · {bad} (unreadable)"
    return text


def filter_options(data: BoardData) -> tuple[list[str], list[Path]]:
    return sorted({p.plan for p in data.plans}), sorted({p.repo for p in data.plans})
