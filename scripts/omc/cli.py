import argparse
import sys
from importlib import metadata

from omc import CLI_PROTOCOL, cli_board, cli_config, cli_harvest
from omc.board import BoardError
from omc.config import ConfigError

COMMANDS = ("tui", "config", "harvest", "board")


def route(argv: list[str]) -> tuple[str, list[str]]:
    if argv and argv[0] in COMMANDS:
        return argv[0], argv[1:]
    return "tui", argv


def version() -> str:
    try:
        return metadata.version("oh-my-captain")
    except metadata.PackageNotFoundError:
        return "dev"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omc")
    parser.add_argument("--version", action="store_true", help="print version and CLI protocol")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tui", help="open the terminal app (default; also: omc --repo PATH), or the web page with --web")
    cli_config.register(sub)
    cli_harvest.register(sub)
    cli_board.register(sub)
    return parser


def _tui(argv: list[str]) -> int:
    try:
        import textual  # noqa: F401
    except ImportError:
        print("omc tui needs Textual; run setup", file=sys.stderr)
        return 2
    from omc_app.main import run

    return run(argv)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["--version"]:
        print(f"omc {version()} (cli {CLI_PROTOCOL})")
        return 0
    if argv[:1] in (["-h"], ["--help"]):
        _parser().parse_args(argv[:1])
    command, rest = route(argv)
    if command == "tui":
        return _tui(rest)
    args = _parser().parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    except BoardError as exc:
        print(f"board error: {exc}", file=sys.stderr)
        return 2


def run() -> None:
    sys.exit(main())
