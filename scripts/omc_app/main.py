import argparse
import sys
from pathlib import Path

from omc.config import default_home


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omc", description="Browse and curate captain data.")
    parser.add_argument("--repo", metavar="PATH", default=".", help="startup project, listed first and expanded (default: .)")
    parser.add_argument("--home", metavar="PATH", help="global home (default: $OMC_HOME or ~/.oh-my-captain)")
    parser.add_argument("--web", action="store_true", help="serve a web page on 127.0.0.1 instead")
    parser.add_argument("--port", type=int, metavar="N", help="with --web: port (default: 8642, or a free one)")
    parser.add_argument("--no-open", action="store_true", help="with --web: don't open the browser")
    args = parser.parse_args(argv)
    if not args.web and (args.port is not None or args.no_open):
        parser.error("--port and --no-open need --web")

    folder = Path(args.repo).expanduser().resolve()
    if not folder.is_dir():
        print(f"omc: not a directory: {args.repo}", file=sys.stderr)
        return 2

    home = Path(args.home).expanduser() if args.home else default_home()

    from omc.data import Context

    ctx = Context(home=home, folder=folder)
    if args.web:
        try:
            from omc_web.main import serve
        except ImportError:
            print("omc --web needs its web libraries; re-run setup (python3 scripts/install.py)", file=sys.stderr)
            return 2
        return serve(ctx, args.port, not args.no_open)

    from omc_app.app import OmcApp

    OmcApp(ctx).run()
    return 0


def run_cli() -> None:
    """Entry point kept for installs whose console script predates the omc package."""
    from omc.cli import run

    run()
