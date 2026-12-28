"""Plan board store: owns each plan's checklist.json and workers.json."""
import fcntl
import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

SCHEMA = 1
STATUSES = ("new", "in-progress", "needs-you", "done")
ATTENTION_TAGS = ("blocked", "task")
CHECKLIST = "checklist.json"
WORKERS = "workers.json"
WORKER_STATES = ("active", "done", "failed", "cancelled")
KINDS = ("herdr", "subagent")
INIT_HINT = "run: omc board init --plan <plan> --title <title>"
KEEP = object()  # leave the stored captain alone


class BoardError(Exception):
    pass


class StaleRevision(BoardError):
    pass


def plan_dir(repo: Path, plan: str) -> Path:
    return repo / ".oh-my-captain" / "plans" / plan


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _validate(path: Path, data, list_key: str) -> dict:
    def bad(reason: str):
        raise BoardError(f"{path}: {reason}")

    if not isinstance(data, dict):
        bad("expected a JSON object")
    for key in ("schema", "plan", "rev", list_key):
        if key not in data:
            bad(f"missing key '{key}'")
    if data["schema"] != SCHEMA:
        bad(f"unsupported schema {data['schema']!r}")
    if not isinstance(data["rev"], int) or isinstance(data["rev"], bool):
        bad("'rev' must be an integer")
    if not isinstance(data[list_key], list):
        bad(f"'{list_key}' must be a list")
    if not all(isinstance(x, dict) for x in data[list_key]):
        bad(f"'{list_key}' must contain objects")
    if list_key == "items":
        for key in ("title", "finished", "next_id"):
            if key not in data:
                bad(f"missing key '{key}'")
        if not _is_int(data["next_id"]):
            bad("'next_id' must be an integer")
        if not isinstance(data["title"], str) or not isinstance(data["finished"], bool):
            bad("'title' must be a string and 'finished' a boolean")
        for it in data["items"]:
            if not _is_int(it.get("id")):
                bad("item without an integer 'id'")
            n = it["id"]
            if it.get("status") not in STATUSES:
                bad(f"item {n}: invalid status {it.get('status')!r}")
            for key in ("title", "note", "updated"):
                if not isinstance(it.get(key), str):
                    bad(f"item {n}: '{key}' must be a string")
            if not isinstance(it.get("tags"), list) or not all(isinstance(t, str) for t in it["tags"]):
                bad(f"item {n}: 'tags' must be a list of strings")
            if not isinstance(it.get("waits_on"), list) or not all(_is_int(w) for w in it["waits_on"]):
                bad(f"item {n}: 'waits_on' must be a list of integers")
            if not isinstance(it.get("ignored"), bool):
                bad(f"item {n}: 'ignored' must be a boolean")
            for key in ("done_at", "ignored_at"):
                if it.get(key) is not None and not isinstance(it[key], str):
                    bad(f"item {n}: '{key}' must be a string or null")
    else:
        for w in data["workers"]:
            name = w.get("name")
            if not isinstance(name, str) or not name:
                bad("worker without a 'name'")
            for key in ("role", "harness", "model", "effort", "where", "session",
                        "outcome", "started", "updated"):
                if not isinstance(w.get(key), str):
                    bad(f"worker {name}: '{key}' must be a string")
            if w.get("kind") not in KINDS:
                bad(f"worker {name}: invalid kind {w.get('kind')!r}")
            if w.get("state") not in WORKER_STATES:
                bad(f"worker {name}: invalid state {w.get('state')!r}")
            if not isinstance(w.get("items"), list) or not all(_is_int(i) for i in w["items"]):
                bad(f"worker {name}: 'items' must be a list of integers")
    return data


def _load(path: Path) -> dict:
    list_key = "items" if path.name == CHECKLIST else "workers"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise BoardError(f"{path}: not found ({INIT_HINT})") from None
    except OSError as e:
        raise BoardError(f"{path}: {e.strerror}") from None
    except UnicodeDecodeError:
        raise BoardError(f"{path}: not UTF-8") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise BoardError(f"{path}: invalid JSON ({e.msg})") from None
    except RecursionError:
        raise BoardError(f"{path}: invalid JSON (nested too deeply)") from None
    return _validate(path, data, list_key)


def read_checklist(d: Path) -> dict:
    return _load(d / CHECKLIST)


def read_workers(d: Path) -> dict:
    return _load(d / WORKERS)


def _write(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _mutate(path: Path, fn: Callable[[dict], T], expect_rev: int | None = None,
            now: str | None = None, captain=KEEP) -> T:
    """Lock, re-read, check rev, apply fn, bump rev/updated, write atomically."""
    lock = path.with_name(path.name + ".lock")
    if not path.exists():
        raise BoardError(f"{path}: not found ({INIT_HINT})")
    try:
        lock_fh = open(lock, "a")
    except FileNotFoundError:
        raise BoardError(f"{path}: not found ({INIT_HINT})") from None
    with lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        data = _load(path)
        if expect_rev is not None and data["rev"] != expect_rev:
            raise StaleRevision(
                f"{path}: changed since you read it (rev {data['rev']}, expected {expect_rev})"
            )
        result = fn(data)
        if captain is not KEEP:
            data["captain"] = captain
        data["rev"] += 1
        data["updated"] = now or _now()
        _write(path, data)
        return result


def init(d: Path, plan: str, title: str, now: str, captain=KEEP) -> dict:
    d.mkdir(parents=True, exist_ok=True)
    checklist, workers = d / CHECKLIST, d / WORKERS
    if not checklist.exists():
        cl = {
            "schema": SCHEMA, "plan": plan, "title": title, "finished": False,
            "created": now[:10], "updated": now, "rev": 1, "next_id": 1, "items": [],
        }
        if captain is not KEEP:
            cl["captain"] = captain
        _write(checklist, cl)
    if not workers.exists():
        _write(workers, {
            "schema": SCHEMA, "plan": plan, "rev": 1, "updated": now, "workers": [],
        })
    return read_checklist(d)


def waiting_on(checklist: dict, item: dict) -> list[int]:
    by_id = {i["id"]: i for i in checklist["items"]}
    out = []
    for dep in item["waits_on"]:
        other = by_id.get(dep)
        if other is not None and other["status"] != "done" and not other.get("ignored"):
            out.append(dep)
    return out


def _find(data: dict, item_id: int) -> dict:
    for it in data["items"]:
        if it["id"] == item_id:
            return it
    raise BoardError(f"unknown item {item_id}")


def _has_cycle(data: dict, start: int) -> bool:
    graph = {i["id"]: i["waits_on"] for i in data["items"]}
    seen: set[int] = set()
    stack = list(graph.get(start, []))
    while stack:
        node = stack.pop()
        if node == start:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return False


def _dedupe(seq) -> list:
    return list(dict.fromkeys(seq))


def _check(data: dict, item: dict) -> None:
    """Refuse an item state that would make the board lie."""
    i = item["id"]
    if item["status"] not in STATUSES:
        raise BoardError(f"invalid status '{item['status']}' (use: {', '.join(STATUSES)})")
    known = {x["id"] for x in data["items"]}
    for dep in item["waits_on"]:
        if dep not in known:
            raise BoardError(f"item {i} cannot wait on unknown item {dep}")
    if _has_cycle(data, i):
        raise BoardError(f"item {i}: waits_on would create a cycle")
    if item["status"] == "needs-you":
        if not any(t in ATTENTION_TAGS for t in item["tags"]):
            raise BoardError(
                "needs-you requires a tag: blocked (needs your decision) or task (you must do something)"
            )
        if not item["note"].strip():
            raise BoardError("needs-you requires a note saying what the user must do or decide")
    if item["status"] == "done":
        open_ids = waiting_on(data, item)
        if open_ids:
            raise BoardError(f"item {i} cannot be done: still waiting on {open_ids}")


def add_item(d: Path, title: str, now: str, status: str = "new", tags=(),
             waits_on=(), note: str = "", captain=KEEP) -> dict:
    def fn(data: dict) -> dict:
        new_id = max([data["next_id"], *(i["id"] + 1 for i in data["items"])])
        item = {
            "id": new_id, "title": title, "status": status, "tags": _dedupe(tags),
            "waits_on": _dedupe(waits_on), "note": note, "ignored": False,
            "ignored_at": None, "done_at": now if status == "done" else None,
            "updated": now,
        }
        data["items"].append(item)
        _check(data, item)
        data["next_id"] = new_id + 1
        return dict(item)

    return _mutate(d / CHECKLIST, fn, now=now, captain=captain)


def set_item(d: Path, item_id: int, now: str, *, status=None, add_tags=(),
             remove_tags=(), waits_on: list[int] | None = None, note=None,
             title=None, captain=KEEP) -> dict:
    def fn(data: dict) -> dict:
        item = _find(data, item_id)
        if item.get("ignored"):
            raise BoardError(f"item {item_id} was ignored by the user: skip it")
        new = dict(item)
        old_status = item["status"]
        if status is not None:
            new["status"] = status
        if title is not None:
            new["title"] = title
        if note is not None:
            new["note"] = note
        if waits_on is not None:
            new["waits_on"] = _dedupe(waits_on)
        tags = [t for t in _dedupe([*item["tags"], *add_tags]) if t not in remove_tags]
        if old_status == "needs-you" and new["status"] != "needs-you":
            tags = [t for t in tags if t not in ATTENTION_TAGS]
        new["tags"] = tags
        if new["status"] == "done" and old_status != "done":
            new["done_at"] = now
        elif new["status"] != "done":
            new["done_at"] = None
        new["updated"] = now
        if new["status"] == "done" and old_status != "done":
            busy = active_workers(read_workers(d), item_id)
            if busy:
                names = ", ".join(w["name"] for w in busy)
                raise BoardError(
                    f"item {item_id} cannot be done: worker {names} is still active on it"
                )
        _check({**data, "items": [new if i is item else i for i in data["items"]]}, new)
        item.update(new)
        return dict(item)

    return _mutate(d / CHECKLIST, fn, now=now, captain=captain)


def set_ignored(d: Path, item_id: int, ignored: bool, expect_rev: int, now: str) -> dict:
    def fn(data: dict) -> dict:
        item = _find(data, item_id)
        item["ignored"] = ignored
        item["ignored_at"] = now if ignored else None
        item["updated"] = now
        return dict(item)

    return _mutate(d / CHECKLIST, fn, expect_rev=expect_rev, now=now)


def active_workers(workers: dict, item_id: int) -> list[dict]:
    return [w for w in workers["workers"] if w["state"] == "active" and item_id in w["items"]]


def _known_items(d: Path, item_ids) -> list[int]:
    known = {i["id"] for i in read_checklist(d)["items"]}
    for n in item_ids:
        if n not in known:
            raise BoardError(f"unknown item {n}")
    return _dedupe(item_ids)


def add_worker(d: Path, name: str, now: str, *, role: str, harness: str, model: str,
               effort: str = "default", kind: str = "subagent", where: str = "",
               session: str = "", items=()) -> dict:
    if kind not in KINDS:
        raise BoardError(f"invalid kind '{kind}' (use: {', '.join(KINDS)})")

    def fn(data: dict) -> dict:
        if any(w["name"] == name for w in data["workers"]):
            raise BoardError(f"worker '{name}' already exists")
        worker = {
            "name": name, "role": role, "harness": harness, "model": model,
            "effort": effort, "kind": kind, "where": where, "session": session,
            "items": _known_items(d, items), "state": "active", "outcome": "",
            "started": now, "updated": now,
        }
        data["workers"].append(worker)
        return dict(worker)

    return _mutate(d / WORKERS, fn, now=now)


def set_worker(d: Path, name: str, now: str, *, state=None, items=(), outcome=None,
               where=None) -> dict:
    if state is not None and state not in WORKER_STATES:
        raise BoardError(f"invalid state '{state}' (use: {', '.join(WORKER_STATES)})")

    def fn(data: dict) -> dict:
        worker = next((w for w in data["workers"] if w["name"] == name), None)
        if worker is None:
            raise BoardError(f"unknown worker '{name}'")
        added = _known_items(d, items)
        if state is not None:
            worker["state"] = state
        if outcome is not None:
            worker["outcome"] = outcome
        if where is not None:
            worker["where"] = where
        worker["items"] = _dedupe([*worker["items"], *added])
        worker["updated"] = now
        return dict(worker)

    return _mutate(d / WORKERS, fn, now=now)


def finish(d: Path, now: str, captain=KEEP) -> dict:
    def fn(data: dict) -> dict:
        open_items = [i for i in data["items"] if i["status"] != "done" and not i["ignored"]]
        if open_items:
            lines = "; ".join(f"{i['id']} {i['title']}" for i in open_items)
            raise BoardError(f"cannot finish: {len(open_items)} open item(s): {lines}")
        data["finished"] = True
        return dict(data)

    return _mutate(d / CHECKLIST, fn, now=now, captain=captain)
