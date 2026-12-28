import json
import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

from omc import registry

MARKER = ".oh-my-captain"
HERDR_TIMEOUT = 5


def _is_repo(path: Path, excluded: set[Path]) -> bool:
    try:
        return (path / MARKER).is_dir() and (path / MARKER).resolve() not in excluded
    except OSError:  # can't tell; a registered project is still listed
        return False


def _repo_for_cwd(cwd: Path, excluded: set[Path]) -> Path | None:
    for candidate in (cwd, *cwd.parents):
        if _is_repo(candidate, excluded):
            return candidate
    return None


def find_repos(
    roots: list[Path],
    herdr_cwds: list[Path] | None = None,
    exclude: Iterable[Path] = (),
) -> list[Path]:
    excluded = {Path(e).resolve() for e in exclude}
    found: set[Path] = set()
    for root in roots:
        try:
            children = list(root.iterdir()) if root.is_dir() else []
        except OSError:
            continue
        for child in children:
            if _is_repo(child, excluded):
                found.add(child.resolve())
    for cwd in herdr_cwds or []:
        if not os.path.isdir(cwd):
            continue
        repo = _repo_for_cwd(cwd.resolve(), excluded)
        if repo is not None:
            found.add(repo.resolve())
    return sorted(found)


def _herdr(*args: str) -> object:
    result = subprocess.run(
        ["herdr", *args],
        capture_output=True,
        text=True,
        timeout=HERDR_TIMEOUT,
        check=True,
    )
    return json.loads(result.stdout)


def herdr_pane_cwds() -> list[Path]:
    if os.environ.get("HERDR_ENV") != "1":
        return []
    try:
        workspaces = _herdr("workspace", "list")["result"]["workspaces"]
        cwds: list[Path] = []
        for workspace in workspaces:
            panes = _herdr("pane", "list", "--workspace", workspace["workspace_id"])["result"]["panes"]
            cwds.extend(Path(p["cwd"]) for p in panes if p.get("cwd"))
        return cwds
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return []


def all_repos(
    home: Path, roots: list[Path], use_herdr: bool, extra: Iterable[Path] = ()
) -> list[Path]:
    cwds = herdr_pane_cwds() if use_herdr else []
    found = {r.resolve(): r for r in find_repos(roots, cwds, exclude=[home])}
    registered = [r.path for r in registry.load(home) if r.exists]
    home_resolved = home.resolve()
    for path in (*registered, *extra):
        resolved = Path(path).resolve()
        if (
            resolved == home_resolved
            or home_resolved in resolved.parents
            or (resolved / MARKER).resolve() == home_resolved
        ):
            continue
        found.setdefault(resolved, Path(path))
    return sorted(found.values())
