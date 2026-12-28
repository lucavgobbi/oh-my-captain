"""Core objects to JSON. Every rule comes from the core; this only shapes it."""
import hashlib
import math
from datetime import date
from pathlib import Path
from typing import Literal

from markdown_it import MarkdownIt

from omc.actions import entry_groups, entry_path
from omc.board_data import BoardData, BoardItem, deps_lanes, load_board
from omc.data import (
    Context,
    Plan,
    display_path,
    load_config,
    pending_by_repo,
    read_entries,
    read_text,
)
from omc.present import (
    STATUS_GLYPH,
    NavNode,
    app_title,
    archive_table,
    attention_text,
    board_columns,
    board_summary,
    build_nav,
    card_data,
    column_title,
    done_group_label,
    entry_group,
    filter_options,
    folder_rows,
    group_entries,
    is_expired,
    item_titles,
    kept_filter,
    lane_cell,
    scope_name,
    shown_text,
    tree_groups,
    visible_items,
)

MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")


def project_id(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:12]


def _view(data: str | tuple) -> tuple[str, dict | None]:
    """A navigation node's stable key and the view it opens."""
    if isinstance(data, str):
        return data, {"name": data.removeprefix("view-")}
    kind, target, *rest = data
    if kind == "section":
        return f"{kind}/{target}", None
    project = project_id(target)
    key = "/".join([kind, project, *rest])
    if kind in ("project", "plans"):
        return key, None
    view = {"name": kind.removeprefix("view-"), "project": project}
    if rest:
        view["plan"] = rest[0]
    return key, view


def _node(node: NavNode) -> dict:
    key, view = _view(node.data)
    return {
        "key": key,
        "text": attention_text(node.label, node.need, node.busy),
        "label": node.label,
        "need": node.need,
        "busy": node.busy,
        "group": node.group,
        "expanded": node.expanded,
        "view": view,
        "children": [_node(child) for child in node.children],
    }


def nav(ctx: Context, projects: list[Path]) -> dict:
    found = build_nav(ctx, projects, load_board(projects))
    return {"title": app_title(ctx), "nodes": [_node(node) for node in found.nodes]}


def entries(ctx: Context, kind: Literal["lesson", "memory"], today: date) -> dict:
    text, spans = read_entries(entry_path(ctx, kind))
    return {
        "groups": entry_groups(kind, spans),
        "raw": shown_text(text, kind),
        "sections": [
            {
                "name": name,
                "entries": [
                    {
                        "raw": s.raw,
                        "text": s.text,
                        "date": s.date,
                        "group": entry_group(kind, s),
                        "expires": s.expires,
                        "expired": is_expired(s, today),
                    }
                    for s in members
                ],
            }
            for name, members in group_entries(kind, spans)
        ],
    }


def _finite(value):
    """TOML has inf and nan; JSON doesn't."""
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def config(ctx: Context, today: date) -> dict:
    view = load_config(ctx, today)
    return {"error": view.error, "merged": _finite(view.merged), "resolved": _finite(view.resolved)}


def override(ctx: Context) -> dict:
    return {"raw": shown_text(read_text(ctx.repo_config), "override")}


def archive(ctx: Context) -> dict:
    return {"rows": archive_table(ctx)}


def pending(ctx: Context, projects: list[Path]) -> dict:
    statuses, error = pending_by_repo(ctx, known=projects)
    return {"error": error, "rows": [[display_path(s.repo), s.total, s.pending] for s in statuses]}


def plan(found: Plan) -> dict:
    rows, more = folder_rows(found.path / "working_folder")
    files = []
    for name, path in found.files.items():
        text = shown_text(read_text(path), "plan")
        files.append({"name": name, "raw": text, "html": MARKDOWN.render(text)})
    return {
        "name": found.name,
        "files": files,
        "folder": [
            {"name": name, "size": size, "modified": modified, "is_dir": is_dir}
            for name, size, modified, is_dir in rows
        ],
        "more": more,
    }


def _key(item: BoardItem) -> str:
    return f"{project_id(item.repo)}/{item.plan}/{item.id}"


def _item(data: BoardData, item: BoardItem, show_badge: bool, rev: int) -> dict:
    card = card_data(data, item, show_badge)
    worker = ("name", "role", "harness", "model", "state")
    return {
        "project": project_id(item.repo),
        "plan": item.plan,
        "id": item.id,
        "rev": rev,
        "title": item.title,
        "status": item.status,
        "glyph": STATUS_GLYPH[item.status],
        "tags": item.tags,
        "note": item.note,
        "ignored": item.ignored,
        "waits_on": card.waits,
        "waited_by": item_titles(data, item, item.waited_by),
        "workers": [{k: getattr(w, k) for k in worker} for w in item.workers],
        "badge": card.badge,
        "card_note": card.note,
        "card_workers": [f"▶ {w.harness}/{w.model} {w.name}" for w in card.workers],
    }


def board(repos: list[Path], folder: Path | None, today: date, plan_filter: str, repo_filter: str) -> dict:
    """The board of one project (`folder`), or of all of `repos` when it is None."""
    data = load_board(repos)
    plans, with_plans = filter_options(data)
    by_id = {project_id(r): r for r in with_plans} if folder is None else {}
    plan_filter = kept_filter(plan_filter, plans)
    repo_filter = kept_filter(repo_filter, by_id)
    items = visible_items(data, by_id.get(repo_filter), plan_filter or None, today)
    revs = {(p.repo, p.plan): p.rev for p in data.plans}
    found: dict[str, dict] = {}

    def keys(members, show_badge: bool | None = None) -> list[str]:
        for i in members:
            if show_badge is not None:
                found[_key(i)] = _item(data, i, show_badge, revs[(i.repo, i.plan)])
        return [_key(i) for i in members]

    columns = []
    for column in board_columns(items):
        columns.append({
            "status": column.status,
            "label": column.label,
            "title": column_title(column),
            "count": column.count,
            "items": keys(column.items, not plan_filter),
            "groups": [
                {
                    "project": project_id(g.repo),
                    "plan": g.plan,
                    "label": done_group_label(g),
                    "items": keys(g.items, False),
                }
                for g in column.groups
            ],
        })

    lanes = []
    for label, lane in deps_lanes(items):
        cells = [lane_cell(column) for column in lane]
        lanes.append({"label": label, "columns": [{"done": c.done, "items": keys(c.items)} for c in cells]})

    tree = [
        {
            "label": group.label,
            "project": project_id(group.repo) if group.repo else None,
            "plan": group.plan or "",
            "statuses": [
                {"status": status, "label": label, "items": keys(members)}
                for status, label, members in group.statuses
            ],
        }
        for group in tree_groups(data, items, "all" if folder is None else "repo")
    ]
    return {
        "summary": board_summary(data, items, scope_name(folder)),
        "unreadable": [
            {"project": project_id(p.repo), "plan": p.plan, "error": p.unreadable}
            for p in data.plans if p.unreadable
        ] + [
            {"project": project_id(r), "plan": "", "error": error}
            for r, error in data.unreadable_repos.items()
        ],
        "filters": {
            "plans": plans,
            "repos": [{"id": i, "name": r.name} for i, r in by_id.items()],
            "plan": plan_filter,
            "repo": repo_filter,
        },
        "columns": columns,
        "tree": tree,
        "lanes": lanes,
        "items": found,
    }
