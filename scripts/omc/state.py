import json
import os
from dataclasses import asdict
from pathlib import Path

from omc.board import BoardError, read_checklist, read_workers
from omc.memory import Entry, parse_memory, parse_workers, worker_entries

ACTIONS = {"add", "merge", "keep-local", "drop"}


def collect(repos: list[Path]) -> list[Entry]:
    entries: list[Entry] = []
    for repo in repos:
        name = repo.name
        oc = repo / ".oh-my-captain"
        memory = oc / "memory.md"
        if memory.is_file():
            text = memory.read_text(encoding="utf-8")
            entries.extend(parse_memory(text, name, "memory.md"))
        plans = oc / "plans"
        if plans.is_dir():
            for plan in sorted(p for p in plans.glob("v*") if p.is_dir()):
                workers = plan / "workers.md"
                if workers.is_file():
                    source = f"plans/{plan.name}/workers.md"
                    text = workers.read_text(encoding="utf-8")
                    entries.extend(parse_workers(text, name, source))
                elif (plan / "workers.json").is_file():
                    try:
                        checklist = read_checklist(plan)
                        if not checklist["finished"]:
                            continue
                        board_workers = read_workers(plan)
                    except BoardError:
                        continue
                    source = f"plans/{plan.name}/workers.json"
                    entries.extend(worker_entries(board_workers, checklist, name, source))
    return entries


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    body = "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)


def _state_path(home: Path) -> Path:
    return home / "state" / "harvest.json"


def _pending_path(home: Path) -> Path:
    return home / "state" / "pending.jsonl"


def _archive_path(home: Path) -> Path:
    return home / "memory" / "archive.jsonl"


def load_state(home: Path) -> dict:
    path = _state_path(home)
    try:
        state = _read_json(path, {})
    except RecursionError:
        raise ValueError(f"{path}: nested too deeply") from None
    # Raise rather than start over: the next scan would overwrite the file.
    if not isinstance(state, dict) or not all(isinstance(r, dict) for r in state.values()):
        raise ValueError(f"{path}: not a harvest state file")
    return state


def scan(home: Path, entries: list[Entry], now: str) -> dict:
    state = load_state(home)

    seen: set[str] = set()
    pending: list[Entry] = []
    for entry in entries:
        if entry.id in seen:
            continue
        seen.add(entry.id)
        record = state.get(entry.id)
        if record is None:
            record = {"repo": entry.repo, "first_seen": now, "ingested_at": None}
            state[entry.id] = record
        if record.get("ingested_at") is None:
            pending.append(entry)

    _write_json(_state_path(home), state)
    _write_jsonl(_pending_path(home), [asdict(e) for e in pending])

    by_repo: dict[str, dict[str, int]] = {}
    for entry in pending:
        scopes = by_repo.setdefault(entry.repo, {})
        scopes[entry.scope] = scopes.get(entry.scope, 0) + 1
    return {"pending": len(pending), "by_repo": by_repo}


class DecisionsError(Exception):
    pass


REQUIRED_KEYS = ("id", "action", "scope")


def read_decisions(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DecisionsError(f"{path}: cannot read: {exc.strerror or exc}") from exc
    rows: list[dict] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DecisionsError(f"{path}:{number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise DecisionsError(f"{path}:{number}: expected a JSON object")
        for key in REQUIRED_KEYS:
            value = row.get(key)
            if not isinstance(value, str) or not value:
                raise DecisionsError(f"{path}:{number}: '{key}' must be a non-empty string")
        rows.append(row)
    return rows


def commit(home: Path, decisions_path: Path, now: str) -> dict:
    rows = read_decisions(decisions_path)

    unique: dict[str, dict] = {}
    for row in rows:
        unique.setdefault(row["id"], row)
    unique_rows = list(unique.values())

    rejected = [
        row["id"]
        for row in unique_rows
        if row["action"] == "conflict" or row["action"] not in ACTIONS
    ]
    if rejected:
        return {"committed": 0, "skipped": [], "rejected": rejected}

    pending = {row["id"]: row for row in _read_jsonl(_pending_path(home))}
    archived = {row.get("id") for row in _read_jsonl(_archive_path(home))}
    state = load_state(home)

    archive_rows: list[dict] = []
    skipped: list[str] = []
    committed_ids: list[str] = []
    for row in unique_rows:
        row_id = row["id"]
        entry = pending.pop(row_id, None)
        if entry is None:
            skipped.append(row_id)
            continue
        if row_id not in archived:
            archive_rows.append(
                {
                    **entry,
                    "scope": row["scope"],
                    "action": row["action"],
                    "note": row.get("note", ""),
                    "ingested_at": now,
                }
            )
        committed_ids.append(row_id)
        if row_id in state:
            state[row_id]["ingested_at"] = now

    if committed_ids:
        if archive_rows:
            archive = _archive_path(home)
            archive.parent.mkdir(parents=True, exist_ok=True)
            with archive.open("a", encoding="utf-8") as f:
                for row in archive_rows:
                    f.write(json.dumps(row, sort_keys=True) + "\n")
        _write_json(_state_path(home), state)
        _write_jsonl(_pending_path(home), list(pending.values()))

    return {"committed": len(committed_ids), "skipped": skipped, "rejected": []}


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]
