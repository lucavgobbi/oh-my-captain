"""Regenerate the README screenshots of the omc app from made-up demo data.

Run from the repo root:
    PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py
"""

import asyncio
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

from textual.widgets import Select, Tree

from omc.data import Context
from omc_app.app import OmcApp

OUT = Path(__file__).resolve().parent
sys.path.append(str(OUT.parents[1]))

from tests.demo import seed

TODAY = date(2026, 12, 26)
SIZE = (130, 36)


async def select(app, pilot, label: str) -> None:
    """Select the first node starting with `label`: startup project first, then Global, then the rest."""
    tree = app.query_one("#nav", Tree)
    sections = list(tree.root.children)
    if len(sections) > 1:
        sections = [sections[1], sections[0], *sections[2:]]
    for section in sections:
        stack = [section]
        while stack:
            node = stack.pop(0)
            if str(node.label).startswith(label):
                parent = node.parent
                while parent is not None:
                    parent.expand()
                    parent = parent.parent
                await pilot.pause()
                tree.select_node(node)
                tree.move_cursor(node)
                await pilot.pause(0.3)
                return
            stack = [*node.children, *stack]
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


async def shoot_board(ctx: Context, name: str, label: str, modes: int = 0, plan: str | None = None) -> None:
    app = OmcApp(ctx, today=TODAY, use_herdr=False)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause(0.3)
        await select(app, pilot, label)
        for _ in range(modes):
            await pilot.press("v")
            await pilot.pause(0.3)
        if plan:
            app.query_one("#view-board-repo").query_one("#bb-plan", Select).value = plan
            await pilot.pause(0.5)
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
        await shoot_board(ctx, "omc-board-all", "Board (all repos)")
        await shoot_board(ctx, "omc-board", "Board", plan="v2")
        await shoot_board(ctx, "omc-deps", "Board", modes=2)


if __name__ == "__main__":
    asyncio.run(main())
