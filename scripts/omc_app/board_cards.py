"""Card and column widgets for the board view."""
from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import Static

from omc_app.board_data import BoardItem

COLUMNS = (
    ("needs-you", "Needs you"),
    ("new", "New"),
    ("in-progress", "In progress"),
    ("done", "Done"),
)
STATUS_STYLE = {"needs-you": "bold red", "new": "", "in-progress": "yellow", "done": "green"}


def item_key(item: BoardItem) -> tuple:
    return (item.repo, item.plan, item.id)


def badge(item: BoardItem) -> str:
    return f"{item.repo.name} · {item.plan}"


def plural(n: int, word: str = "item") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class Card(Static, can_focus=True):
    def __init__(self, item: BoardItem, titles: dict[int, str], show_badge: bool) -> None:
        super().__init__()
        self.item = item
        text = Text()
        text.append(item.title, style="bold")
        if item.tags:
            text.append("  " + " ".join(f"[{t}]" for t in item.tags), style="cyan")
        if item.ignored:
            text.append("  ignored", style="dim italic")
        if item.status == "needs-you" and not item.ignored and item.note:
            text.append(f"\n{item.note}", style="red")
        for w in item.workers:
            if w.state == "active":
                text.append(f"\n▶ {w.harness}/{w.model} {w.name}", style="green")
        if item.waiting:
            names = ", ".join(titles.get(i, f"#{i}") for i in item.waiting)
            text.append(f"\nwaits: {names}", style="dim")
        if show_badge:
            text.append(f"\n{badge(item)}", style="dim")
        self.text = text
        self.update(text)


class DoneGroup(Static, can_focus=True):
    """One collapsed line per plan in the Done column."""

    def __init__(self, repo_name: str, plan: str, count: int, key: tuple, expanded: set, on_toggle) -> None:
        super().__init__()
        self.key = key
        self.expanded = expanded
        self.on_toggle = on_toggle
        mark = "▾" if key in expanded else "▸"
        self.text = Text(f"{mark} {repo_name} · {plan}: {plural(count)}", style="green")
        self.update(self.text)

    def toggle(self) -> None:
        self.expanded.symmetric_difference_update({self.key})
        self.on_toggle()

    def on_click(self) -> None:
        self.toggle()

    def key_enter(self) -> None:
        self.toggle()


class Column(VerticalScroll):
    def __init__(self, title: str, count: int, cards: list) -> None:
        head = Static(f"{title} ({count})", classes="col-head")
        super().__init__(head, *cards, classes="column")
