import asyncio
import contextlib
import json
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from omc.actions import (
    TOOL,
    InvalidEntry,
    ProjectGone,
    add_entry,
    edit_entry,
    entry_groups,
    entry_path,
    ignore_item,
    make_entry,
    remove_entry,
    require_project,
)
from omc.board import BoardError, StaleRevision, plan_dir, read_checklist
from omc.cli import version
from omc.config import ConfigError
from omc.data import Context, list_plans, read_entries
from omc.edit import StaleEdit, find_entry
from omc.present import STALE_ENTRY, STALE_PLAN, discover_projects, entry_group
from omc.settings import save_theme
from omc_web import payloads, themes
from omc_web.live import Hub, page_paths, watch
from omc_web.security import Guard

STATIC = Path(__file__).with_name("static")
KINDS = ("lesson", "memory")


class Projects:
    """The project list, filled at startup and by reload."""

    def __init__(self, ctx: Context, use_herdr: bool) -> None:
        self.ctx = ctx
        self.use_herdr = use_herdr
        self._lock = threading.Lock()
        self.reload()

    def reload(self) -> None:
        found = discover_projects(self.ctx, self.use_herdr)
        with self._lock:
            self._paths = found

    def paths(self) -> list[Path]:
        with self._lock:
            return list(self._paths)

    def find(self, project: str) -> Path:
        for path in self.paths():
            if payloads.project_id(path) == project:
                return path
        raise HTTPException(404, "Unknown project.")

    def context(self, project: str) -> Context:
        return Context(home=self.ctx.home, folder=self.find(project))


class Json(JSONResponse):
    def render(self, content) -> bytes:
        # TOML dates become strings; escaping keeps a stray surrogate from failing the page.
        return json.dumps(content, default=str, separators=(",", ":"), allow_nan=False).encode("ascii")


def _error(status: int, code: str, message: str) -> Json:
    return Json({"code": code, "message": message}, status_code=status)


def _on(status: int, code: str, message: str | None = None):
    def handle(request: Request, exc: Exception) -> Json:
        return _error(status, code, message or str(exc))

    return handle


ERRORS = {
    404: lambda request, exc: _error(404, "unknown", exc.detail),
    InvalidEntry: _on(400, "invalid"),
    StaleEdit: _on(409, "stale", STALE_ENTRY),
    StaleRevision: _on(409, "stale", STALE_PLAN),
    ProjectGone: _on(410, "gone"),
    BoardError: _on(500, "failed"),
    OSError: _on(500, "failed"),
    UnicodeError: _on(500, "failed"),
    ConfigError: _on(500, "failed"),
    Exception: _on(500, "failed"),
}


# --- reading ---
# Plain functions, so Starlette runs them in its thread pool.

def index(request: Request) -> FileResponse:
    return FileResponse(STATIC / "index.html")


def get_nav(request: Request) -> Json:
    state = request.app.state
    return Json(payloads.nav(state.ctx, state.projects.paths()))


def get_lessons(request: Request) -> Json:
    state = request.app.state
    return Json(payloads.entries(state.ctx, "lesson", state.today()))


def get_memory(request: Request) -> Json:
    state = request.app.state
    ctx = state.projects.context(request.path_params["project"])
    return Json(payloads.entries(ctx, "memory", state.today()))


def get_config(request: Request) -> Json:
    state = request.app.state
    return Json(payloads.config(state.ctx, state.today()))


def get_override(request: Request) -> Json:
    ctx = request.app.state.projects.context(request.path_params["project"])
    return Json(payloads.override(ctx))


def get_archive(request: Request) -> Json:
    return Json(payloads.archive(request.app.state.ctx))


def get_pending(request: Request) -> Json:
    state = request.app.state
    return Json(payloads.pending(state.ctx, state.projects.paths()))


def _board(request: Request, repos: list[Path], folder: Path | None) -> Json:
    query = request.query_params
    today = request.app.state.today()
    return Json(payloads.board(repos, folder, today, query.get("plan", ""), query.get("repo", "")))


def get_board(request: Request) -> Json:
    # By path, as a freshly loaded terminal app lists them.
    return _board(request, sorted(request.app.state.projects.paths()), None)


def get_repo_board(request: Request) -> Json:
    folder = request.app.state.projects.find(request.path_params["project"])
    return _board(request, [folder], folder)


def _plan(ctx: Context, name: str):
    found = next((p for p in list_plans(ctx) if p.name == name), None)
    if found is None:
        raise HTTPException(404, "Unknown plan.")
    return found


def get_plan(request: Request) -> Json:
    ctx = request.app.state.projects.context(request.path_params["project"])
    return Json(payloads.plan(_plan(ctx, request.path_params["plan"])))


def get_themes(request: Request) -> Json:
    return Json(themes.themes(request.app.state.ctx))


# --- writing ---

async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise InvalidEntry("The request body must be a JSON object.")
    return body


def _field(body: dict, name: str, kind: type, *, default=None, null: bool = False):
    value = body.get(name, default)
    if type(value) is kind or (null and value is None and name in body):
        return value
    raise InvalidEntry(f"'{name}' is missing or has the wrong type.")


def _entry_target(state, body: dict) -> tuple[str, Context]:
    kind = _field(body, "kind", str)
    if kind not in KINDS:
        raise InvalidEntry("'kind' must be lesson or memory.")
    if kind == "lesson":
        return kind, state.ctx
    ctx = state.projects.context(_field(body, "project", str))
    require_project(ctx.folder)  # before reading it: a gone file would look stale
    return kind, ctx


def _entry(ctx: Context, kind: str, body: dict, raw: str | None):
    """The submitted entry, its group limited to what the terminal form offers."""
    text, spans = read_entries(entry_path(ctx, kind))
    group = _field(body, "group", str, null=True)
    allowed: list[str | None] = [*entry_groups(kind, spans), TOOL]
    if raw is not None:
        own = entry_group(kind, find_entry(text, raw))
        if own is not None or kind == "memory":
            allowed.append(own)
    if group not in allowed:
        raise InvalidEntry("Choose one of the listed groups.")
    return make_entry(
        _field(body, "text", str), group,
        _field(body, "tool", str, default=""), _field(body, "expires", str, default=""),
    )


def _add(state, body: dict) -> None:
    kind, ctx = _entry_target(state, body)
    add_entry(ctx, kind, _entry(ctx, kind, body, None), state.today())


def _edit(state, body: dict) -> None:
    kind, ctx = _entry_target(state, body)
    raw = _field(body, "raw", str)
    section = _field(body, "section", str, null=True)
    edit_entry(ctx, kind, raw, _entry(ctx, kind, body, raw), section)


def _delete(state, body: dict) -> None:
    kind, ctx = _entry_target(state, body)
    remove_entry(ctx, kind, _field(body, "raw", str))


def _ignore(state, body: dict) -> None:
    folder = state.projects.find(_field(body, "project", str))
    name, item = _field(body, "plan", str), _field(body, "item", int)
    ignored, rev = _field(body, "ignored", bool), _field(body, "rev", int)
    # A removed folder has no plans; ignore_item reports it as gone instead.
    if folder.is_dir():
        d = plan_dir(folder, _plan(Context(home=state.ctx.home, folder=folder), name).name)
        if not (d / "checklist.json").is_file() or item not in [i["id"] for i in read_checklist(d)["items"]]:
            raise HTTPException(404, "Unknown item.")
    ignore_item(folder, name, item, ignored, rev, datetime.now().isoformat(timespec="seconds"))


def _set_theme(state, body: dict) -> None:
    name = _field(body, "name", str)
    if name not in themes.OFFERED:
        raise InvalidEntry("Unknown theme.")
    save_theme(state.ctx.user_config, name)


def _writes(change: Callable):
    async def handle(request: Request) -> Json:
        state = request.app.state
        body = await _body(request)

        def run() -> None:
            # One write at a time: two tabs must not both edit the text they read.
            with state.write_lock:
                change(state, body)

        await run_in_threadpool(run)
        return Json({})

    return handle


async def reload(request: Request) -> Json:
    state = request.app.state
    await run_in_threadpool(state.projects.reload)
    await state.hub.broadcast({"type": "changed"})
    return Json({})


# --- live updates ---

async def updates(websocket: WebSocket) -> None:
    hub = websocket.app.state.hub
    await websocket.accept()
    await websocket.send_json({"type": "hello", "version": version()})
    hub.add(websocket)
    try:
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
    finally:
        hub.remove(websocket)


@contextlib.asynccontextmanager
async def lifespan(app: Starlette):
    state = app.state
    ready = asyncio.Event()
    task = asyncio.create_task(watch(
        lambda: page_paths(state.projects.paths(), state.ctx.home), state.hub, state.interval, ready
    ))
    await ready.wait()  # so a change made once the server is up is never missed
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def create_app(ctx: Context, key: str, port: int, *, use_herdr: bool = True,
               today: Callable[[], date] = date.today, interval: float = 2.0,
               once: str | None = None) -> Starlette:
    routes = [
        Route("/", index),
        Route("/api/nav", get_nav),
        Route("/api/lessons", get_lessons),
        Route("/api/projects/{project}/memory", get_memory),
        Route("/api/config", get_config),
        Route("/api/projects/{project}/override", get_override),
        Route("/api/archive", get_archive),
        Route("/api/pending", get_pending),
        Route("/api/board", get_board),
        Route("/api/projects/{project}/board", get_repo_board),
        Route("/api/projects/{project}/plans/{plan}", get_plan),
        Route("/api/themes", get_themes),
        Route("/api/theme", _writes(_set_theme), methods=["POST"]),
        Route("/api/reload", reload, methods=["POST"]),
        Route("/api/entries/add", _writes(_add), methods=["POST"]),
        Route("/api/entries/edit", _writes(_edit), methods=["POST"]),
        Route("/api/entries/delete", _writes(_delete), methods=["POST"]),
        Route("/api/ignore", _writes(_ignore), methods=["POST"]),
        WebSocketRoute("/ws", updates),
        Mount("/static", StaticFiles(directory=STATIC)),
    ]

    class App(Starlette):
        # Outside Starlette's own error handler, so its 500s get the headers too.
        def build_middleware_stack(self):
            return Guard(super().build_middleware_stack(), key, port, once)

    app = App(routes=routes, exception_handlers=ERRORS, lifespan=lifespan)
    app.state.ctx = ctx
    app.state.today = today
    app.state.projects = Projects(ctx, use_herdr)
    app.state.write_lock = threading.Lock()
    app.state.hub = Hub()
    app.state.interval = interval
    return app
