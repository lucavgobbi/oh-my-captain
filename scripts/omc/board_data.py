"""Board data for the app: reads plan state through omc.board. No Textual import."""
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from omc.board import (
    CHECKLIST,
    STATUSES,
    WORKERS,
    BoardError,
    active_workers,
    plan_dir,
    read_checklist,
    read_workers,
    waiting_on,
)


@dataclass(frozen=True)
class WorkerRef:
    name: str
    harness: str
    model: str
    role: str
    state: str


@dataclass(frozen=True)
class BoardItem:
    repo: Path
    plan: str
    id: int
    title: str
    status: str
    tags: tuple[str, ...]
    note: str
    ignored: bool
    waiting: tuple[int, ...]
    waited_by: tuple[int, ...]
    workers: tuple[WorkerRef, ...]
    done_at: str | None
    ignored_at: str | None


@dataclass(frozen=True)
class PlanState:
    repo: Path
    plan: str
    title: str
    finished: bool
    rev: int
    counts: dict[str, int]
    needs_you: int
    unreadable: str | None


@dataclass
class BoardData:
    plans: list[PlanState] = field(default_factory=list)
    items: list[BoardItem] = field(default_factory=list)
    unreadable_repos: dict[Path, str] = field(default_factory=dict)  # plans can't be listed


def column_of(item: BoardItem) -> str:
    return "done" if item.ignored else item.status


def count_columns(checklist: dict) -> dict[str, int]:
    counts = dict.fromkeys(STATUSES, 0)
    for it in checklist["items"]:
        counts["done" if it["ignored"] else it["status"]] += 1
    return counts


def in_done_window(item: BoardItem, today: date, days: int = 7) -> bool:
    stamp = item.ignored_at if item.ignored else item.done_at
    if not stamp:
        return False
    try:
        when = date.fromisoformat(stamp[:10])
    except ValueError:
        return False
    return today - when <= timedelta(days=days)


def plan_dirs(repo: Path) -> list[Path]:
    """The project's v*/ folders; OSError when they can't be listed."""
    plans = repo / ".oh-my-captain" / "plans"
    try:
        names = os.listdir(plans)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(d for d in (plans / n for n in names if n.startswith("v")) if d.is_dir())


def _has_checklist(d: Path) -> bool:
    try:
        return (d / CHECKLIST).is_file()
    except OSError:  # a locked plan: reading it says why
        return True


def _plan_names(repo: Path) -> list[str]:
    return [d.name for d in plan_dirs(repo) if _has_checklist(d)]


def _load_plan(repo: Path, name: str) -> tuple[PlanState, list[BoardItem]]:
    d = plan_dir(repo, name)
    try:
        checklist = read_checklist(d)
        workers = read_workers(d)
    except BoardError as exc:
        return PlanState(repo, name, "", False, 0, {}, 0, str(exc)), []
    items = checklist["items"]
    refs = [
        (w["items"], WorkerRef(w["name"], w["harness"], w["model"], w["role"], w["state"]))
        for w in workers["workers"]
    ]
    out = []
    for it in items:
        out.append(BoardItem(
            repo=repo, plan=name, id=it["id"], title=it["title"], status=it["status"],
            tags=tuple(it["tags"]), note=it["note"], ignored=it["ignored"],
            waiting=tuple(waiting_on(checklist, it)),
            waited_by=tuple(o["id"] for o in items if it["id"] in o["waits_on"]),
            workers=tuple(ref for ids, ref in refs if it["id"] in ids),
            done_at=it.get("done_at"), ignored_at=it.get("ignored_at"),
        ))
    needs_you = sum(1 for it in items if it["status"] == "needs-you" and not it["ignored"])
    state = PlanState(repo, name, checklist["title"], checklist["finished"],
                      checklist["rev"], count_columns(checklist), needs_you, None)
    return state, out


def load_board(repos: list[Path], *, include_finished: bool = False) -> BoardData:
    data = BoardData()
    for repo in repos:
        try:
            names = _plan_names(repo)
        except OSError as exc:
            data.unreadable_repos[repo] = str(exc)
            continue
        for name in names:
            state, items = _load_plan(repo, name)
            if state.finished and not include_finished:
                continue
            data.plans.append(state)
            data.items.extend(items)
    return data


def filter_items(data: BoardData, repo: Path | None, plan: str | None) -> list[BoardItem]:
    return [
        i for i in data.items
        if (repo is None or i.repo == repo) and (plan is None or i.plan == plan)
    ]


def deps_lanes(items: list[BoardItem]) -> list[tuple[str, list[list[BoardItem]]]]:
    """One (label, columns) lane per plan; column k holds items whose longest waits_on chain is k.

    Ignored items keep their place. Items stay in the order given within a column.
    """
    plans: dict[tuple[Path, str], list[BoardItem]] = {}
    for item in items:
        plans.setdefault((item.repo, item.plan), []).append(item)
    lanes = []
    for (repo, plan), members in plans.items():
        by_id = {i.id: i for i in members}
        waits = {i.id: [o.id for o in members if i.id in o.waited_by] for i in members}
        depth: dict[int, int] = {}

        def layer(item_id: int, seen: frozenset = frozenset()) -> int:
            if item_id not in depth:
                parents = [p for p in waits[item_id] if p in by_id and p not in seen]
                depth[item_id] = 1 + max((layer(p, seen | {item_id}) for p in parents), default=-1)
            return depth[item_id]

        columns: list[list[BoardItem]] = []
        for item in members:
            k = layer(item.id)
            while len(columns) <= k:
                columns.append([])
            columns[k].append(item)
        lanes.append((f"{repo.name} · {plan}", columns))
    return lanes


def watch_paths(repos: list[Path], home: Path) -> list[Path]:
    """Files and folders whose changes mean the board is stale.

    Includes each repo's plans/ folder (even if missing) and its v*/ folders, so a
    new plan changes the fingerprint even against a stale list. Callers should still
    recompute this every poll, to pick up newly registered repos.
    """
    paths: list[Path] = []
    for repo in repos:
        paths.append(repo / ".oh-my-captain" / "plans")
        try:
            dirs = plan_dirs(repo)
        except OSError:
            continue
        for d in dirs:
            paths.append(d)
            paths.extend(d / n for n in (CHECKLIST, WORKERS) if os.path.exists(d / n))
    paths.append(home / "repos.json")
    return paths


def fingerprint(paths: list[Path]) -> tuple:
    out = []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            out.append((p, None, None))
        else:
            out.append((p, st.st_mtime_ns, st.st_size))
    return tuple(out)
