"""Made-up demo data for the tests and the README screenshots. Needs no Textual."""
import contextlib
import io
import json
from pathlib import Path

from omc.board import plan_dir, set_ignored
from omc.cli import main as omc_main
from omc.data import Context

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


def board(repo: Path, home: Path, *args: str) -> None:
    """Run `omc board ...` for a demo repo, discarding its JSON output."""
    with contextlib.redirect_stdout(io.StringIO()):
        code = omc_main(["board", *args, "--repo", str(repo), "--home", str(home)])
    if code:
        raise SystemExit(f"omc board {' '.join(args)} failed ({code})")


def seed_boards(projects: Path, home: Path) -> None:
    """Three made-up repos with JSON plans, registered in the demo home."""
    trail = projects / "trail-app"
    board(trail, home, "init", "--plan", "v2", "--title", "Offline maps")
    for n, title in enumerate(["Tile cache with a size cap", "Region picker on the map screen"], 1):
        board(trail, home, "item", "add", "--plan", "v2", "--title", title)
    board(trail, home, "item", "add", "--plan", "v2", "--title", "Background download with progress", "--waits-on", "2")
    board(trail, home, "item", "add", "--plan", "v2", "--title", "Settings page to clear the cache", "--waits-on", "3")
    board(trail, home, "item", "add", "--plan", "v2", "--title", "Ship the map tiles server change?", "--status", "needs-you",
          "--tag", "blocked", "--note", "Tiles move to port 8082 in prod. Approve the config change?")
    board(trail, home, "item", "add", "--plan", "v2", "--title", "Check the picker on a small phone", "--status", "needs-you",
          "--tag", "task", "--note", "Open the app on the 5-inch device and try the region picker.")
    board(trail, home, "item", "add", "--plan", "v2", "--title", "Offline analytics", "--waits-on", "3")
    board(trail, home, "worker", "add", "cache", "--plan", "v2", "--role", "coding", "--harness", "claude",
          "--model", "sonnet", "--kind", "subagent", "--item", "1")
    board(trail, home, "worker", "set", "cache", "--plan", "v2", "--state", "done", "--outcome", "merged, tests pass")
    board(trail, home, "item", "set", "1", "--plan", "v2", "--status", "done")
    board(trail, home, "item", "set", "2", "--plan", "v2", "--status", "in-progress")
    board(trail, home, "worker", "add", "picker", "--plan", "v2", "--role", "coding", "--harness", "opencode",
          "--model", "small", "--kind", "herdr", "--where", "pane-3", "--item", "2")
    board(trail, home, "worker", "add", "review-picker", "--plan", "v2", "--role", "review", "--harness", "codex",
          "--model", "medium", "--kind", "subagent", "--item", "2")
    board(trail, home, "init", "--plan", "v3", "--title", "Route sharing")
    board(trail, home, "item", "add", "--plan", "v3", "--title", "Share link format")
    board(trail, home, "item", "add", "--plan", "v3", "--title", "Open shared routes", "--waits-on", "1")
    board(trail, home, "item", "set", "1", "--plan", "v3", "--status", "in-progress")
    board(trail, home, "worker", "add", "links", "--plan", "v3", "--role", "coding", "--harness", "claude",
          "--model", "sonnet", "--kind", "subagent", "--item", "1")

    recipe = projects / "recipe-box"
    board(recipe, home, "init", "--plan", "v1", "--title", "Accent-insensitive search")
    board(recipe, home, "item", "add", "--plan", "v1", "--title", "Normalise accents in the index")
    board(recipe, home, "item", "add", "--plan", "v1", "--title", "Search box highlights matches", "--waits-on", "1")
    board(recipe, home, "item", "add", "--plan", "v1", "--title", "Rebuild the index on upgrade", "--status", "needs-you",
          "--tag", "blocked", "--note", "Rebuild takes 40s on big libraries. Run it on startup or on demand?")
    board(recipe, home, "item", "set", "1", "--plan", "v1", "--status", "done")
    board(recipe, home, "item", "set", "2", "--plan", "v1", "--status", "in-progress")
    board(recipe, home, "worker", "add", "highlight", "--plan", "v1", "--role", "coding", "--harness", "claude",
          "--model", "sonnet", "--kind", "subagent", "--item", "2")

    garden = projects / "garden-log"
    board(garden, home, "init", "--plan", "v1", "--title", "Watering reminders")
    board(garden, home, "item", "add", "--plan", "v1", "--title", "Reminder schedule per plant")
    board(garden, home, "item", "add", "--plan", "v1", "--title", "Notification permission prompt", "--waits-on", "1")
    board(garden, home, "item", "add", "--plan", "v1", "--title", "Rain delay from the forecast API")
    board(garden, home, "item", "set", "1", "--plan", "v1", "--status", "done")
    board(garden, home, "item", "set", "3", "--plan", "v1", "--status", "done")
    # The user ignores this one in the app, so it stops blocking what waits on it.
    state = json.loads((plan_dir(garden, "v1") / "checklist.json").read_text())
    set_ignored(plan_dir(garden, "v1"), 3, True, state["rev"], "2026-12-26T09:00:00")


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
    seed_boards(projects, home)
    return Context(home=home, folder=repo)
