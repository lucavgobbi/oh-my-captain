import os
import re
import tomllib
from datetime import date, datetime
from pathlib import Path


class ConfigError(Exception):
    pass


def deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> dict:
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def _strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _check_shape(path: Path, cfg: dict) -> None:
    def need(ok: bool, what: str) -> None:
        if not ok:
            raise ConfigError(f"{path}: {what}")

    for key in ("roles", "harness", "consolidate"):
        need(isinstance(cfg.get(key, {}), dict), f"'{key}' must be a table")
    for name, table in cfg.get("harness", {}).items():
        need(isinstance(table, dict), f"'harness.{name}' must be a table")
        need(isinstance(table.get("models", {}), dict), f"'harness.{name}.models' must be a table")
    for role, refs in cfg.get("roles", {}).items():
        need(_strings(refs), f"'roles.{role}' must be a list of strings")
    need(_strings(cfg.get("consolidate", {}).get("roots", [])), "'consolidate.roots' must be a list of strings")


def load_layers(defaults: Path, user: Path, repo: Path | None) -> dict:
    cfg: dict = {}
    for path in (defaults, user, repo):
        if path is None:
            continue
        try:
            found = path.is_file()
        except OSError as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        if found:
            layer = _read_toml(path)
            _check_shape(path, layer)
            cfg = deep_merge(cfg, layer)
    return cfg


def _parse_until(harness: str, value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if value is None or isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ConfigError(f"harness.{harness}.unavailable_until: expected a date, got {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ConfigError(f"harness.{harness}.unavailable_until: invalid date {value!r}") from exc


def resolve(cfg: dict, today: date) -> dict:
    harnesses = cfg.get("harness", {})
    unavailable: dict[str, str] = {}
    for name, table in harnesses.items():
        until = _parse_until(name, table.get("unavailable_until"))
        if until and today < until:
            unavailable[name] = until.isoformat()

    roles: dict[str, list[dict]] = {}
    unknown_refs: list[str] = []
    for role, refs in cfg.get("roles", {}).items():
        entries = []
        for ref in refs:
            harness, _, tier = ref.partition(":")
            model = harnesses.get(harness, {}).get("models", {}).get(tier)
            if model is None:
                if ref not in unknown_refs:
                    unknown_refs.append(ref)
                continue
            if harness in unavailable:
                continue
            entries.append({"ref": ref, "harness": harness, "model": model})
        roles[role] = entries
    return {"roles": roles, "unavailable": unavailable, "unknown_refs": unknown_refs}


def set_unavailable(path: Path, harness: str, until: str) -> None:
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    header = re.compile(rf"^\s*\[harness\.{re.escape(harness)}\]\s*(#.*)?$")
    key = re.compile(r"^\s*unavailable_until\s*=")
    new_line = f'unavailable_until = "{until}"'

    start = next((i for i, line in enumerate(lines) if header.match(line)), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"[harness.{harness}]", new_line]
    else:
        end = next(
            (i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")),
            len(lines),
        )
        existing = next((i for i in range(start + 1, end) if key.match(lines[i])), None)
        if existing is not None:
            lines[existing] = new_line
        else:
            lines.insert(start + 1, new_line)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def default_home() -> Path:
    return Path(os.environ.get("OMC_HOME", "~/.oh-my-captain")).expanduser()
