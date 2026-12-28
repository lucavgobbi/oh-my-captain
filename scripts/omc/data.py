import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from omc import DEFAULTS
from omc.board import BoardError, read_checklist
from omc.board_data import count_columns, plan_dirs
from omc.config import ConfigError, load_layers, resolve
from omc.discover import MARKER, all_repos
from omc.edit import Span, parse_spans
from omc.registry import folder_exists
from omc.state import collect, load_state

CHECKBOX = re.compile(r"^\s*- \[([ xX])\]", re.MULTILINE)
PLAN_FILES = ("plan.md", "checklist.md", "workers.md")


def is_file(path: Path) -> bool:
    """False, not an error, inside a folder that can't be entered."""
    try:
        return path.is_file()
    except OSError:
        return False


@dataclass(frozen=True)
class Context:
    home: Path
    folder: Path

    @property
    def captain_dir(self) -> Path:
        return self.folder / ".oh-my-captain"

    @property
    def memory_path(self) -> Path:
        return self.captain_dir / "memory.md"

    @property
    def repo_config(self) -> Path:
        return self.captain_dir / "config.toml"

    @property
    def lessons_path(self) -> Path:
        return self.home / "memory" / "lessons.md"

    @property
    def user_config(self) -> Path:
        return self.home / "config.toml"

    @property
    def archive_path(self) -> Path:
        return self.home / "memory" / "archive.jsonl"

    @property
    def has_captain_data(self) -> bool:
        try:
            return self.captain_dir.is_dir()
        except OSError:  # something is there, but locked
            return True


@dataclass
class ConfigView:
    merged: dict | None
    resolved: dict | None
    error: str | None


def _layers(ctx: Context) -> dict:
    return load_layers(DEFAULTS, ctx.user_config, ctx.repo_config)


def load_config(ctx: Context, today: date) -> ConfigView:
    try:
        merged = _layers(ctx)
        return ConfigView(merged=merged, resolved=resolve(merged, today), error=None)
    except ConfigError as exc:
        return ConfigView(merged=None, resolved=None, error=str(exc))


def read_text(path: Path) -> str:
    """The file's text for showing; empty when it can't be read."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def read_entries(path: Path) -> tuple[str, list[Span]]:
    text = read_text(path).replace("\r\n", "\n")
    return text, parse_spans(text)


def archive_rows(ctx: Context) -> list[dict]:
    path = ctx.archive_path
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in read_text(path).splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, RecursionError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    stamped = [r for r in rows if r.get("ingested_at") is not None]
    unstamped = [r for r in rows if r.get("ingested_at") is None]
    stamped.sort(key=lambda r: str(r["ingested_at"]), reverse=True)
    return stamped + unstamped


@dataclass(frozen=True)
class RepoStatus:
    repo: Path
    total: int
    pending: int


def _discovery_layers(ctx: Context) -> dict:
    # A locked startup project must not hide every other one.
    repo = ctx.repo_config if is_file(ctx.repo_config) else None
    return load_layers(DEFAULTS, ctx.user_config, repo)


def _repos(ctx: Context, use_herdr: bool) -> list[Path]:
    merged = _discovery_layers(ctx)
    roots = [Path(r).expanduser() for r in merged.get("consolidate", {}).get("roots", [])]
    extra = [ctx.folder] if ctx.has_captain_data else []
    return all_repos(ctx.home, roots, use_herdr, extra=extra)


def _known_repos(ctx: Context, known: list[Path]) -> list[Path]:
    """The listed projects as discovery would return them now, without running it."""
    _discovery_layers(ctx)  # a broken config is still reported
    home = ctx.home.resolve()
    return sorted(
        r for r in known
        if (r != ctx.folder or ctx.has_captain_data) and folder_exists(r) and (r / MARKER).resolve() != home
    )


def pending_by_repo(
    ctx: Context, use_herdr: bool = True, known: list[Path] | None = None
) -> tuple[list[RepoStatus], str | None]:
    try:
        repos = _repos(ctx, use_herdr) if known is None else _known_repos(ctx, known)
        state = load_state(ctx.home)
    except (ConfigError, OSError, ValueError) as exc:
        return [], str(exc)
    statuses: list[RepoStatus] = []
    errors: list[str] = []
    for repo in repos:
        try:
            plan_dirs(repo)  # collect skips a plans/ folder it can't list
            entries = collect([repo])
        except (OSError, ValueError) as exc:
            errors.append(f"{display_path(repo)}: {exc}")
            continue
        pending = sum(1 for e in entries if state.get(e.id, {}).get("ingested_at") is None)
        statuses.append(RepoStatus(repo=repo, total=len(entries), pending=pending))
    return statuses, "; ".join(errors) or None


def display_path(path: Path, home: Path | None = None) -> str:
    home = home if home is not None else Path.home()
    try:
        rel = path.relative_to(home)
    except ValueError:
        return str(path)
    return "~" if rel == Path(".") else f"~/{rel}"


def checklist_progress(text: str) -> tuple[int, int]:
    marks = CHECKBOX.findall(text)
    done = sum(1 for m in marks if m in "xX")
    return done, len(marks)


@dataclass(frozen=True)
class Plan:
    name: str
    path: Path
    done: int
    total: int
    files: dict[str, Path] = field(default_factory=dict)
    counts: dict[str, int] | None = None
    unreadable: bool = False


def _version_key(name: str) -> tuple[int, str]:
    digits = name[1:]
    return (int(digits) if digits.isdigit() else -1, name)


def _read_plan(path: Path) -> Plan:
    files = {name: path / name for name in PLAN_FILES if (path / name).is_file()}
    done, total = 0, 0
    checklist = files.get("checklist.md")
    if checklist is not None:
        done, total = checklist_progress(read_text(checklist))
    counts, unreadable = None, False
    if (path / "checklist.json").is_file():
        try:
            counts = count_columns(read_checklist(path))
        except BoardError:
            unreadable = True
    return Plan(name=path.name, path=path, done=done, total=total, files=files,
                counts=counts, unreadable=unreadable)


def list_plans(ctx: Context) -> list[Plan]:
    try:
        found = plan_dirs(ctx.folder)
    except OSError:  # the board data marks the project
        return []
    plans: list[Plan] = []
    for path in sorted(found, key=lambda p: _version_key(p.name), reverse=True):
        try:
            plans.append(_read_plan(path))
        except OSError:
            plans.append(Plan(name=path.name, path=path, done=0, total=0, unreadable=True))
    return plans


@dataclass(frozen=True)
class FileInfo:
    name: str
    size: int
    mtime: float
    is_dir: bool


def list_working_folder(path: Path, cap: int = 200) -> tuple[list[FileInfo], int]:
    try:
        names = sorted(os.listdir(path)) if path.is_dir() else []
    except OSError:
        return [], 0
    kept = names[:cap]
    infos: list[FileInfo] = []
    for name in kept:
        child = path / name
        try:
            st = child.stat()
        except OSError:
            infos.append(FileInfo(name=name, size=0, mtime=0.0, is_dir=False))
            continue
        is_dir = child.is_dir()
        infos.append(
            FileInfo(name=name, size=0 if is_dir else st.st_size, mtime=st.st_mtime, is_dir=is_dir)
        )
    return infos, len(names) - len(kept)


def project_order(startup: Path, repos: Iterable[Path]) -> list[Path]:
    """The startup project first, then every other project once, sorted by folder name."""
    kept = [startup]
    seen = {startup.resolve()}
    rest: list[Path] = []
    for repo in repos:
        resolved = repo.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        rest.append(repo)
    rest.sort(key=lambda p: (p.name.lower(), str(p)))
    return kept + rest


def project_labels(projects: list[Path]) -> dict[Path, str]:
    """Folder name per project; `name (parent)` when names clash, `name (parent path)` if that clashes too."""
    names = [p.name for p in projects]
    with_parent = [f"{p.name} ({p.parent.name})" for p in projects]
    labels: dict[Path, str] = {}
    for p, short in zip(projects, with_parent):
        if names.count(p.name) == 1:
            labels[p] = p.name
        elif with_parent.count(short) == 1:
            labels[p] = short
        else:
            labels[p] = f"{p.name} ({display_path(p.parent)})"
    return labels
