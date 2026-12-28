"""Watch the files the page shows and tell every open tab when they change."""
import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocket

from omc.board_data import fingerprint, watch_paths
from omc.data import PLAN_FILES, Context, list_working_folder

log = logging.getLogger("uvicorn.error")


def _project_paths(ctx: Context) -> list[Path]:
    paths = [ctx.captain_dir, ctx.memory_path, ctx.repo_config, *watch_paths([ctx.folder], ctx.home)]
    for plan in (ctx.captain_dir / "plans").glob("v*"):
        working = plan / "working_folder"
        paths += [*(plan / name for name in PLAN_FILES), working]
        paths += [working / f.name for f in list_working_folder(working)[0]]
    return paths


def page_paths(projects: list[Path], home: Path) -> list[Path]:
    shared = Context(home=home, folder=home)
    paths = [
        shared.lessons_path, shared.user_config, shared.archive_path,
        home / "state" / "harvest.json", *watch_paths([], home),
    ]
    for project in projects:
        try:
            paths += _project_paths(Context(home=home, folder=project))
        except OSError:  # an unreadable project must not stop the others
            pass
    return list(dict.fromkeys(paths))


class Hub:
    """The connected pages."""

    def __init__(self) -> None:
        self._sockets: set[WebSocket] = set()

    def add(self, ws: WebSocket) -> None:
        self._sockets.add(ws)

    def remove(self, ws: WebSocket) -> None:
        self._sockets.discard(ws)

    async def broadcast(self, message: dict) -> None:
        async def send(ws: WebSocket) -> None:
            try:
                await ws.send_json(message)
            except Exception:  # a tab that went away, however the server reports it
                self.remove(ws)

        await asyncio.gather(*(send(ws) for ws in list(self._sockets)))


async def watch(paths: Callable[[], list[Path]], hub: Hub, interval: float,
                ready: asyncio.Event | None = None) -> None:
    """Broadcast `changed` whenever the files differ from the last look. `ready` is set after the first."""
    last = None
    while True:
        try:
            current = await run_in_threadpool(lambda: fingerprint(paths()))
            if last is not None and current != last:
                await hub.broadcast({"type": "changed"})
            last = current
        except Exception:
            log.exception("omc: could not check for changes")
        if ready:
            ready.set()
        await asyncio.sleep(interval)
