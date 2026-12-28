"""Who the captain is: a hint about the herdr pane the captain runs in."""
from collections.abc import Mapping


def current_captain(env: Mapping[str, str], now: str) -> dict | None:
    if env.get("HERDR_ENV") != "1" or not env.get("HERDR_PANE_ID"):
        return None
    return {
        "kind": "herdr",
        "pane": env["HERDR_PANE_ID"],
        "socket": env.get("HERDR_SOCKET_PATH", ""),
        "seen": now,
    }


def captain_of(checklist: dict) -> dict | None:
    cap = checklist.get("captain")
    if not isinstance(cap, dict):
        return None
    keys = ("kind", "pane", "socket", "seen")
    if not all(isinstance(cap.get(k), str) for k in keys):
        return None
    return {k: cap[k] for k in keys}
