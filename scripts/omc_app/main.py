import argparse
import sys
from pathlib import Path

from omc.config import default_home


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="omc", description="Browse and curate captain data.")
    parser.add_argument("--repo", metavar="PATH", default=".", help="startup project, listed first and expanded (default: .)")
    parser.add_argument("--home", metavar="PATH", help="global home (default: $OMC_HOME or ~/.oh-my-captain)")
    args = parser.parse_args(argv)

    folder = Path(args.repo).expanduser().resolve()
    if not folder.is_dir():
        print(f"omc: not a directory: {args.repo}", file=sys.stderr)
        return 2

    home = Path(args.home).expanduser() if args.home else default_home()

    from omc_app.app import OmcApp
    from omc_app.data import Context

    OmcApp(Context(home=home, folder=folder)).run()
    return 0


def run_cli() -> None:
    """Entry point kept for installs whose console script predates the omc package."""
    from omc.cli import run

    run()
