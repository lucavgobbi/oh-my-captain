import os
import re
import tomllib
from datetime import date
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
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def load_layers(defaults: Path, user: Path, repo: Path | None) -> dict:
    cfg: dict = {}
    for path in (defaults, user, repo):
        if path is not None and path.is_file():
            cfg = deep_merge(cfg, _read_toml(path))
    return cfg


def resolve(cfg: dict, today: date) -> dict:
    harnesses = cfg.get("harness", {})
    unavailable: dict[str, str] = {}
    for name, table in harnesses.items():
        until = table.get("unavailable_until")
        if until and today < date.fromisoformat(until):
            unavailable[name] = until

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
