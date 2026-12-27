import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from omc import DEFAULTS
from omc.config import default_home, load_layers
from omc.discover import find_repos, herdr_pane_cwds
from omc.state import DecisionsError, collect, commit, load_state, scan


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _home(args) -> Path:
    return Path(args.home).expanduser() if args.home else default_home()


def _roots(args, home: Path) -> list[Path]:
    if args.roots:
        return [Path(r).expanduser() for r in args.roots]
    merged = load_layers(DEFAULTS, home / "config.toml", None)
    return [Path(r).expanduser() for r in merged.get("consolidate", {}).get("roots", [])]


def _repos(args, home: Path) -> list[Path]:
    roots = _roots(args, home)
    cwds = [] if args.no_herdr else herdr_pane_cwds()
    return find_repos(roots, cwds, exclude=[home])


def cmd_scan(args) -> int:
    home = _home(args)
    summary = scan(home, collect(_repos(args, home)), _now())
    print(json.dumps(summary, indent=2, sort_keys=True))
    if summary["pending"] == 0:
        print("nothing new")
    return 0


def cmd_status(args) -> int:
    home = _home(args)
    state = load_state(home)
    for repo in _repos(args, home):
        entries = collect([repo])
        pending = sum(
            1 for e in entries if state.get(e.id, {}).get("ingested_at") is None
        )
        print(f"{repo}\ttotal={len(entries)}\tpending={pending}")
    return 0


def cmd_commit(args) -> int:
    home = _home(args)
    try:
        result = commit(home, Path(args.decisions).expanduser(), _now())
    except DecisionsError as exc:
        print(f"decisions error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["rejected"] else 0


def _add_common(parser) -> None:
    parser.add_argument("--home", type=Path)
    parser.add_argument("--roots", nargs="+")
    parser.add_argument("--no-herdr", action="store_true")


def register(sub) -> None:
    harvest = sub.add_parser("harvest", help="collect and archive repo memory")
    hsub = harvest.add_subparsers(dest="harvest_command", required=True)

    scan_p = hsub.add_parser("scan", help="collect repo memory into pending.jsonl")
    _add_common(scan_p)
    scan_p.set_defaults(func=cmd_scan)

    status_p = hsub.add_parser("status", help="list repos with total and pending counts")
    _add_common(status_p)
    status_p.set_defaults(func=cmd_status)

    commit_p = hsub.add_parser("commit", help="archive decided entries")
    commit_p.add_argument("--decisions", required=True, type=Path)
    commit_p.add_argument("--home", type=Path)
    commit_p.set_defaults(func=cmd_commit)
