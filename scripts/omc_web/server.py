from collections.abc import Callable
from datetime import date
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket

from omc.data import Context
from omc_web.security import Guard

STATIC = Path(__file__).with_name("static")


async def index(request: Request) -> FileResponse:
    return FileResponse(STATIC / "index.html")


async def reload(request: Request) -> JSONResponse:
    return JSONResponse({})


async def updates(websocket: WebSocket) -> None:
    await websocket.accept()
    await websocket.close()


def create_app(ctx: Context, key: str, port: int, *, use_herdr: bool = True,
               today: Callable[[], date] = date.today, interval: float = 2.0) -> Starlette:
    routes = [
        Route("/", index),
        Route("/api/reload", reload, methods=["POST"]),
        WebSocketRoute("/ws", updates),
        Mount("/static", StaticFiles(directory=STATIC)),
    ]

    class App(Starlette):
        # Outside Starlette's own error handler, so its 500s get the headers too.
        def build_middleware_stack(self):
            return Guard(super().build_middleware_stack(), key, port)

    return App(routes=routes)
