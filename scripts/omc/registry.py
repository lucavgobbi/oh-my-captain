"""Registry of repos that have plan boards: <home>/repos.json."""
import fcntl
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from omc.board import _write

REGISTRY = "repos.json"


@dataclass(frozen=True)
class RegisteredRepo:
    path: Path
    last_seen: str
    exists: bool


def _read(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        repos = data["repos"]
        if not isinstance(repos, list) or not all(
            isinstance(r, dict) and isinstance(r.get("path"), str)
            and isinstance(r.get("last_seen"), str) for r in repos
        ):
            raise ValueError("bad 'repos' entries")
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"warning: ignoring unreadable {path}: {e}", file=sys.stderr)
        return []
    return repos


def register(home: Path, repo: Path, today: str) -> None:
    home.mkdir(parents=True, exist_ok=True)
    path = home / REGISTRY
    key = str(repo.resolve())
    with open(home / (REGISTRY + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        repos = [r for r in _read(path) if r["path"] != key]
        repos.append({"path": key, "last_seen": today})
        _write(path, {"repos": sorted(repos, key=lambda r: r["path"])})


def load(home: Path) -> list[RegisteredRepo]:
    return [
        RegisteredRepo(Path(r["path"]), r["last_seen"], Path(r["path"]).is_dir())
        for r in _read(home / REGISTRY)
    ]
