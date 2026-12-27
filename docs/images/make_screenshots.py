"""Regenerate the README screenshots of the omc app from made-up demo data.

Run from the repo root:
    PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py
"""

import asyncio
import json
import os
import tempfile
from datetime import date
from pathlib import Path

from textual.widgets import Tree

from omc_app.app import OmcApp
from omc_app.data import Context

OUT = Path(__file__).resolve().parent
TODAY = date(2026, 12, 26)
SIZE = (130, 36)

LESSONS = """# oh-my-captain lessons

## user
- [2026-11-02] Ask before merging any PR; never auto-merge. (trail-app, recipe-box)
- [2026-11-20] Keep commits small, one concern each. (trail-app)
- [2026-12-03][expires:2026-12-20] Freeze deploys during the holiday break. (recipe-box)

## tool:claude
- [2026-12-10] Start herdr workers in acceptEdits mode; approving prompts from the captain is blocked. (trail-app)

## tool:herdr
- [2026-11-20] Read pane output before sending keys to a pane. (recipe-box)
- [2026-12-01] Name every worker; names make agent prompt and wait reliable. (trail-app, recipe-box)

## tool:opencode
- [2026-12-12] Two different free reviewers find disjoint real bugs; run both. (trail-app)
"""

MEMORY = """- [2026-12-05][project] The map tiles come from a self-hosted server on port 8081.
- [2026-12-08][user] Prefers screenshots in PR descriptions for UI changes.
- [2026-12-15][tool:claude][expires:2027-03-01] Sonnet handles the route-import parser well; skip Opus there.
- [2026-12-20][project] GPX export must keep elevation in metres.
"""

PLAN = """# v2 — Offline maps

Let riders save a region and use the map with no signal.

## Steps
1. Tile cache with a size cap.
2. Region picker on the map screen.
3. Background download with progress.
4. Settings page to clear the cache.
"""

CHECKLIST = """- [x] Tile cache with a size cap
- [x] Region picker on the map screen
- [x] Background download with progress
- [ ] Settings page to clear the cache
- [ ] Docs and release notes
"""

WORKERS = """# Workers

| name | harness | model | task |
|---|---|---|---|
| cache | claude | sonnet | tile cache |
| picker | opencode | small | region picker |
| review | claude | sonnet | review each step |
"""

ARCHIVE = [
    {"id": f"{i:012x}", "repo": repo, "scope": scope, "action": action, "text": text,
     "ingested_at": f"2026-12-{day:02d}T10:00:00+00:00"}
    for i, (repo, scope, action, text, day) in enumerate([
        ("trail-app", "user", "add", "Ask before merging any PR", 2),
        ("trail-app", "tool:herdr", "merge", "Name every worker", 2),
        ("recipe-box", "project", "keep-local", "Uses SQLite with WAL mode", 3),
        ("recipe-box", "status", "drop", "Step 3 done", 3),
        ("trail-app", "workers", "drop", "insufficient evidence", 10),
        ("trail-app", "tool:opencode", "add", "Run two free reviewers", 12),
    ])
]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def seed(root: Path) -> Context:
    home = root / "home"
    projects = root / "projects"
    repo = projects / "trail-app"
    write(home / "config.toml", '[consolidate]\nroots = ["~/projects"]\n')
    write(home / "memory" / "lessons.md", LESSONS)
    write(home / "memory" / "archive.jsonl", "".join(json.dumps(r) + "\n" for r in ARCHIVE))
    cap = repo / ".oh-my-captain"
    write(cap / "memory.md", MEMORY)
    write(cap / "config.toml", '[roles]\nreview = ["claude:medium", "opencode:small"]\n')
    v1 = cap / "plans" / "v1"
    write(v1 / "plan.md", "# v1 — Route import\n")
    write(v1 / "checklist.md", "- [x] Parser\n- [x] Import screen\n- [x] Tests\n")
    v2 = cap / "plans" / "v2"
    write(v2 / "plan.md", PLAN)
    write(v2 / "checklist.md", CHECKLIST)
    write(v2 / "workers.md", WORKERS)
    write(v2 / "working_folder" / "tile-cache-notes.md", "notes\n")
    write(v2 / "working_folder" / "review-step-2.md", "review\n")
    other = projects / "recipe-box" / ".oh-my-captain"
    write(other / "memory.md", "- [2026-12-21][project] Search must ignore accents.\n")
    return Context(home=home, folder=repo)


async def select(app, pilot, label: str) -> None:
    tree = app.query_one("#nav", Tree)
    stack = [tree.root]
    while stack:
        node = stack.pop()
        if str(node.label).startswith(label):
            tree.select_node(node)
            tree.move_cursor(node)
            await pilot.pause(0.3)
            return
        stack.extend(node.children)
    raise SystemExit(f"no node {label}")


async def shoot(ctx: Context, name: str, label: str, keys: tuple[str, ...] = (), theme: str | None = None) -> None:
    app = OmcApp(ctx, today=TODAY, use_herdr=False)
    async with app.run_test(size=SIZE) as pilot:
        if theme:
            app.theme = theme
        await pilot.pause(0.3)
        await select(app, pilot, label)
        for key in keys:
            await pilot.press(key)
            await pilot.pause(0.2)
        await pilot.pause(0.3)
        app.save_screenshot(f"{name}.svg", str(OUT))
        print(OUT / f"{name}.svg")


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        os.environ["HOME"] = str(root)  # paths show as ~/projects/...
        ctx = seed(root)
        await shoot(ctx, "omc-lessons", "Lessons")
        await shoot(ctx, "omc-plan", "v2")
        await shoot(ctx, "omc-add-memory", "Memory", keys=("a", *("space" if c == " " else c for c in "Run the e2e suite before pushing")))
        await shoot(ctx, "omc-config", "Config (roles")
        await shoot(ctx, "omc-pending", "Pending")
        await shoot(ctx, "omc-raw-theme", "Memory", keys=("m",), theme="gruvbox")


if __name__ == "__main__":
    asyncio.run(main())
