"""Install oh-my-captain skills for Codex by linking them into ~/.agents/skills.

Idempotent: running it again after a successful install plans only the note.
Every step asks for confirmation unless --yes is given. Real directories are
renamed to a backup, never deleted.
"""

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

MARKETPLACE_NOTE = (
    "In Claude Code run: /plugin marketplace add {repo}  then  "
    "/plugin install oh-my-captain@oh-my-captain"
)
REMOVE_NOTE = (
    "Remove symlink {path} -> {link_target} (only after the oh-my-captain plugin is "
    "installed in Claude Code, so Claude doesn't load the skill twice)"
)
CODEX_REMOVE_NOTE = (
    "Remove symlink {path} -> {link_target} (Codex already reads ~/.agents/skills, "
    "so this duplicate would load the skill twice)"
)
APP_INSTALL_NOTE = (
    "Install omc (required; the skills and the terminal app call it): "
    "uv tool install --reinstall --editable {repo}"
)
UV_MISSING_NOTE = (
    "uv is required to install omc, and it is not installed, so setup is incomplete: the "
    "skills will not run without omc. Install uv with "
    "brew install uv  or  curl -LsSf https://astral.sh/uv/install.sh | sh  "
    "then re-run this installer."
)
CACHE_NOTE = (
    "This copy lives in the Claude plugin cache, so omc was not installed from it. omc is "
    "required and setup is incomplete without it. Install it from GitHub: "
    "uv tool install git+https://github.com/lucavgobbi/oh-my-captain"
)


@dataclass
class Action:
    kind: str  # backup | symlink | remove | note | command
    path: Path
    target: Path | None
    description: str
    command: list[str] | None = None


def _backup_path(path: Path) -> Path:
    base = f"{path.name}.bak-{date.today():%Y%m%d}"
    candidate = path.with_name(base)
    n = 2
    while candidate.exists() or candidate.is_symlink():
        candidate = path.with_name(f"{base}-{n}")
        n += 1
    return candidate


def _link_actions(path: Path, target: Path) -> list[Action]:
    if path.is_symlink():
        if path.resolve() == target.resolve():
            return []
        return [
            Action(
                "symlink",
                path,
                target,
                f"Replace symlink {path} (currently -> {path.resolve()}) with a link to {target}",
            )
        ]
    if path.is_dir():
        backup = _backup_path(path)
        return [
            Action("backup", path, backup, f"Rename existing directory {path} to {backup}"),
            Action("symlink", path, target, f"Link {path} -> {target}"),
        ]
    if path.exists():
        return [
            Action(
                "note",
                path,
                None,
                f"{path} is a regular file; it was left alone. Move it aside to get the link.",
            )
        ]
    return [Action("symlink", path, target, f"Link {path} -> {target}")]


def plan_actions(
    home_dir: Path, repo: Path, which: Callable[[str], str | None] = shutil.which
) -> list[Action]:
    skills = home_dir / ".agents" / "skills"
    actions = []
    actions += _link_actions(skills / "oh-my-captain", repo / "skills" / "oh-my-captain")
    actions += _link_actions(skills / "oh-my-captain-consolidate", repo / "skills" / "consolidate")
    actions.append(Action("note", repo, None, MARKETPLACE_NOTE.format(repo=repo)))
    for name in ("oh-my-captain", "oh-my-captain-consolidate"):
        duplicate = home_dir / ".codex" / "skills" / name
        if duplicate.is_symlink():
            actions.append(
                Action(
                    "remove",
                    duplicate,
                    None,
                    CODEX_REMOVE_NOTE.format(path=duplicate, link_target=os.readlink(duplicate)),
                )
            )
    legacy = home_dir / ".claude" / "skills" / "oh-my-captain"
    if legacy.is_symlink():
        actions.append(
            Action(
                "remove",
                legacy,
                None,
                REMOVE_NOTE.format(path=legacy, link_target=os.readlink(legacy)),
            )
        )
    if "/.claude/plugins/cache/" in repo.as_posix():
        actions.append(Action("note", repo, None, CACHE_NOTE))
    elif which("uv"):
        command = ["uv", "tool", "install", "--reinstall", "--editable", str(repo)]
        actions.append(
            Action(
                "command",
                repo,
                None,
                APP_INSTALL_NOTE.format(repo=repo),
                command=command,
            )
        )
    else:
        actions.append(Action("note", repo, None, UV_MISSING_NOTE))
    return actions


def apply(
    actions: list[Action],
    confirm: Callable[[str], bool],
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> None:
    for action in actions:
        if action.kind == "note":
            print(action.description)
            continue
        if not confirm(action.description):
            continue
        if action.kind == "backup":
            action.path.rename(action.target)
        elif action.kind == "symlink":
            if action.path.exists() and not action.path.is_symlink():
                print(f"skipped: {action.path} is still a real directory or file; not replaced")
                continue
            if action.path.is_symlink():
                action.path.unlink()
            action.path.parent.mkdir(parents=True, exist_ok=True)
            action.path.symlink_to(action.target)
        elif action.kind == "remove":
            if action.path.is_symlink():
                action.path.unlink()
        elif action.kind == "command":
            result = run(action.command)
            if result.returncode != 0:
                print(f"failed: {' '.join(action.command)} (exit {result.returncode})")


def _ask(description: str) -> bool:
    print(description)
    try:
        answer = input("Proceed? [y/N] ").strip().lower()
    except EOFError:
        print()
        return False
    return answer in ("y", "yes")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--home-dir", type=Path, default=Path.home())
    parser.add_argument("--yes", action="store_true", help="apply every step without asking")
    args = parser.parse_args(argv)

    repo = Path(__file__).resolve().parents[1]
    actions = plan_actions(args.home_dir, repo)
    confirm = (lambda _: True) if args.yes else _ask
    apply(actions, confirm)
    return 0


if __name__ == "__main__":
    sys.exit(main())
