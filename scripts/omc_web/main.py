import errno
import os
import secrets
import socket
import sys
import webbrowser

import uvicorn
import websockets  # noqa: F401  (uvicorn silently drops WebSockets without it)

from omc.data import Context
from omc_web.security import load_key
from omc_web.server import create_app

HOST = "127.0.0.1"
DEFAULT_PORT = 8642


def _listen(port: int) -> socket.socket:
    # SO_REUSEADDR lets a restart take its port back, but on macOS it also lets us
    # bind over a server listening on every address, so ask whether one answers.
    if port:
        with socket.socket() as probe:
            if probe.connect_ex((HOST, port)) == 0:
                raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
    sock = socket.socket()
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
        sock.listen()
    except BaseException:
        sock.close()
        raise
    return sock


def bind(port: int | None) -> socket.socket:
    if port is not None:
        return _listen(port)
    try:
        return _listen(DEFAULT_PORT)
    except OSError:
        return _listen(0)


def serve(ctx: Context, port: int | None, open_browser: bool) -> int:
    try:
        sock = bind(port)
    except (OSError, OverflowError) as exc:
        print(f"omc: cannot listen on port {port}: {exc}", file=sys.stderr)
        return 2
    with sock:
        port = sock.getsockname()[1]
        key = load_key(ctx.home)
        base = f"http://{HOST}:{port}/"
        # The browser gets a single-use token: its arguments are visible to other users.
        once = secrets.token_urlsafe(32) if open_browser else None
        try:
            print(f"{base}?key={key}", flush=True)
            if once:
                webbrowser.open(f"{base}?once={once}")
            # No access log: it would record the key.
            config = uvicorn.Config(create_app(ctx, key, port, once=once), log_level="warning",
                                    access_log=False, timeout_graceful_shutdown=2)
            uvicorn.Server(config).run(sockets=[sock])
        except KeyboardInterrupt:
            pass
    return 0
