import hashlib
import re
from dataclasses import dataclass

_TAG = re.compile(r"^\[([^\]]+)\]\s*")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TOOL = re.compile(r"^tool:[^\s\]]+$")
_EXPIRES = re.compile(r"^expires:(\d{4}-\d{2}-\d{2})$")
_LEADING_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})\b")
_SEPARATOR = re.compile(r"^\|[\s:|-]+\|$")


@dataclass
class Entry:
    id: str
    repo: str
    source: str
    scope: str
    date: str | None
    expires: str | None
    text: str


def _peel(text: str) -> tuple[dict, str]:
    """Strip recognized leading tags repeatedly; stop at the first unknown one."""
    found: dict = {}
    while True:
        m = _TAG.match(text)
        if not m:
            break
        tag = m.group(1)
        if _DATE.match(tag):
            found.setdefault("date", tag)
        elif tag in ("user", "project"):
            found.setdefault("scope", tag)
        elif _TOOL.match(tag):
            found.setdefault("scope", tag)
        elif (e := _EXPIRES.match(tag)):
            found.setdefault("expires", e.group(1))
        else:
            break
        text = text[m.end():]
    return found, text


def normalize(text: str) -> str:
    _, rest = _peel(text)
    return " ".join(rest.split())


def entry_id(repo: str, text: str) -> str:
    digest = hashlib.sha256((repo + "\n" + normalize(text)).encode("utf-8"))
    return digest.hexdigest()[:12]


def _make_entry(raw: str, repo: str, source: str) -> Entry | None:
    tags, rest = _peel(raw)
    text = " ".join(rest.split())
    if not text:
        return None
    date = tags.get("date")
    if date is None:
        m = _LEADING_DATE.match(text)
        if m:
            date = m.group(1)
    return Entry(
        id=entry_id(repo, text),
        repo=repo,
        source=source,
        scope=tags.get("scope", "unknown"),
        date=date,
        expires=tags.get("expires"),
        text=text,
    )


def parse_memory(text: str, repo: str, source: str = "memory.md") -> list[Entry]:
    bullets: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("- "):
            current = [line[2:]]
            bullets.append(current)
        elif line.strip() == "":
            continue
        elif line[0].isspace() and current is not None:
            current.append(line)
        else:
            current = None
    entries = []
    for parts in bullets:
        entry = _make_entry(" ".join(parts), repo, source)
        if entry is not None:
            entries.append(entry)
    return entries


def parse_workers(text: str, repo: str, source: str) -> list[Entry]:
    entries = []
    header_seen = False
    for line in text.splitlines():
        if line.startswith("- "):
            body = line[2:].strip()
            if body:
                entries.append(_worker_entry(body, repo, source))
        elif line.startswith("|"):
            if not header_seen:
                header_seen = True
                continue
            if _SEPARATOR.match(line.strip()):
                continue
            entries.append(_worker_entry(line.strip(), repo, source))
    return entries


def _worker_entry(text: str, repo: str, source: str) -> Entry:
    return Entry(
        id=entry_id(repo, text),
        repo=repo,
        source=source,
        scope="workers",
        date=None,
        expires=None,
        text=text,
    )


def worker_entries(workers: dict, checklist: dict, repo: str, source: str) -> list[Entry]:
    titles = {item["id"]: item["title"] for item in checklist["items"]}
    entries = []
    for w in workers["workers"]:
        item_titles = "; ".join(titles[i] for i in w["items"] if i in titles)
        text = (
            f"{w['name']} | {w['role']} | {w['harness']} {w['model']} {w['effort']}"
            f" | {item_titles} | {w['outcome']}"
        )
        entries.append(_worker_entry(text, repo, source))
    return entries
