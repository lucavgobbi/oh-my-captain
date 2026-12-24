import argparse
import json
import sys
from datetime import date
from pathlib import Path

from omc.config import ConfigError, default_home, load_layers, resolve, set_unavailable

DEFAULTS = Path(__file__).resolve().parents[1] / "skills" / "oh-my-captain" / "defaults.toml"


def _date(value: str) -> str:
    date.fromisoformat(value)
    return value


def _repo_config(repo: Path | None) -> Path | None:
    return repo / ".oh-my-captain" / "config.toml" if repo else None


def _home(args) -> Path:
    return Path(args.home).expanduser() if args.home else default_home()


def cmd_show(args) -> int:
    home = _home(args)
    today = date.fromisoformat(args.today) if args.today else date.today()
    merged = load_layers(DEFAULTS, home / "config.toml", _repo_config(args.repo))
    print(json.dumps({"merged": merged, "resolved": resolve(merged, today)}, indent=2, default=str))
    return 0


def cmd_set_unavailable(args) -> int:
    if args.scope == "repo":
        if args.repo is None:
            print("config error: --scope repo needs --repo", file=sys.stderr)
            return 2
        path = _repo_config(args.repo)
    else:
        path = _home(args) / "config.toml"
    set_unavailable(path, args.harness, args.date)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="config.py")
    sub = parser.add_subparsers(dest="command", required=True)

    show = sub.add_parser("show", help="print merged config and resolved roles as JSON")
    show.add_argument("--repo", type=Path)
    show.add_argument("--home", type=Path)
    show.add_argument("--today", type=_date)
    show.set_defaults(func=cmd_show)

    unavailable = sub.add_parser("set-unavailable", help="record harness unavailable_until")
    unavailable.add_argument("harness")
    unavailable.add_argument("date", type=_date)
    unavailable.add_argument("--scope", choices=["user", "repo"], default="user")
    unavailable.add_argument("--repo", type=Path)
    unavailable.add_argument("--home", type=Path)
    unavailable.set_defaults(func=cmd_set_unavailable)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
