from datetime import date, datetime
from pathlib import Path

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import (
    ContentSwitcher,
    DataTable,
    Input,
    Label,
    Markdown,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
    Tree,
)

from omc_app.data import (
    Context,
    Plan,
    archive_rows,
    list_working_folder,
    load_config,
    pending_by_repo,
)


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def count_entries(path: Path) -> int:
    return sum(1 for line in read_text(path).splitlines() if line.startswith("- "))


class ModeLabel(Label):
    """Header label showing Rendered/Raw; clicking it toggles the mode."""

    def on_click(self) -> None:
        self.app.action_toggle_raw()


class MarkdownPane(Vertical):
    """A Markdown file shown rendered or raw (read-only)."""

    def __init__(self, path: Path | None = None, empty: str = "(missing)", **kwargs) -> None:
        super().__init__(**kwargs)
        self.path = path
        self.empty = empty

    def compose(self) -> ComposeResult:
        yield ModeLabel("Rendered", classes="mode-label")
        with ContentSwitcher(initial="rendered"):
            yield Markdown("", id="rendered")
            yield TextArea("", id="raw", read_only=True)

    def on_mount(self) -> None:
        self.load()

    def load(self, path: Path | None = None) -> None:
        if path is not None:
            self.path = path
        text = read_text(self.path) if self.path else ""
        if not text.strip():
            text = self.empty
        self.query_one("#rendered", Markdown).update(text)
        self.query_one("#raw", TextArea).load_text(text)
        self.set_raw(getattr(self.app, "raw", False))

    def set_raw(self, raw: bool) -> None:
        self.query_one(ContentSwitcher).current = "raw" if raw else "rendered"
        self.query_one(ModeLabel).update("Raw" if raw else "Rendered")


class LessonsView(MarkdownPane):
    """Read-only for now; Task 6 replaces this with an editable list view."""

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        self.load(ctx.lessons_path)


class MemoryView(MarkdownPane):
    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        self.load(ctx.memory_path)


class ConfigOverrideView(Vertical):
    def compose(self) -> ComposeResult:
        yield TextArea("", id="override-text", read_only=True)

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        text = read_text(ctx.repo_config) if ctx.repo_config.is_file() else ""
        self.query_one(TextArea).load_text(text if text.strip() else "none")


class ConfigView(Vertical):
    def compose(self) -> ComposeResult:
        yield Tree("config", id="config-tree")

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        tree = self.query_one(Tree)
        tree.clear()
        tree.show_root = False
        view = load_config(ctx, today)
        if view.error:
            tree.root.add_leaf(f"error: {view.error}")
            return
        merged = tree.root.add("merged", expand=True)
        self._add_value(merged, view.merged)
        resolved = view.resolved
        roles = tree.root.add("resolved roles", expand=True)
        for role, entries in resolved["roles"].items():
            node = roles.add(role, expand=True)
            for entry in entries:
                node.add_leaf(f"{entry['ref']} → {entry['model']}")
        for harness, until in resolved["unavailable"].items():
            tree.root.add_leaf(f"unavailable: {harness} until {until}")
        if resolved["unknown_refs"]:
            tree.root.add_leaf("unknown_refs: " + ", ".join(resolved["unknown_refs"]))

    def _add_value(self, node, value) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(child, dict):
                    self._add_value(node.add(str(key), expand=True), child)
                else:
                    node.add_leaf(f"{key} = {child!r}")
        else:
            node.add_leaf(repr(value))


class ArchiveView(Vertical):
    COLUMNS = ("date", "repo", "scope", "action", "text")

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.rows: list[tuple[str, ...]] = []

    def compose(self) -> ComposeResult:
        yield Input(placeholder="filter", id="archive-filter")
        yield DataTable(id="archive-table", cursor_type="row")

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns(*self.COLUMNS)

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        self.rows = [
            (
                str(r.get("date") or str(r.get("ingested_at") or "")[:10]),
                str(r.get("repo", "")),
                str(r.get("scope", "")),
                str(r.get("action", "")),
                str(r.get("text", "")),
            )
            for r in archive_rows(ctx)
        ]
        self._fill()

    def _fill(self) -> None:
        needle = self.query_one(Input).value.strip().lower()
        table = self.query_one(DataTable)
        table.clear()
        for row in self.rows:
            if not needle or any(needle in cell.lower() for cell in row):
                table.add_row(*row)

    @on(Input.Changed)
    def _filter_changed(self) -> None:
        self._fill()


class PendingView(Vertical):
    def compose(self) -> ComposeResult:
        yield Static("", id="pending-status")
        yield DataTable(id="pending-table", cursor_type="row")

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("repo", "total", "pending")

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        self.query_one("#pending-status", Static).update("loading…")
        self._fetch(ctx, use_herdr)

    @work(thread=True, exclusive=True)
    def _fetch(self, ctx: Context, use_herdr: bool) -> None:
        statuses, error = pending_by_repo(ctx, use_herdr=use_herdr)
        self.app.call_from_thread(self._show, statuses, error)

    def _show(self, statuses, error) -> None:
        table = self.query_one(DataTable)
        table.clear()
        for s in statuses:
            table.add_row(str(s.repo), str(s.total), str(s.pending))
        self.query_one("#pending-status", Static).update(f"error: {error}" if error else "")


class PlanView(Vertical):
    def compose(self) -> ComposeResult:
        yield TabbedContent(id="plan-tabs")

    async def show_plan(self, plan: Plan) -> None:
        tabs = self.query_one(TabbedContent)
        await tabs.clear_panes()
        for name, path in plan.files.items():
            await tabs.add_pane(TabPane(name, MarkdownPane(path)))
        table = DataTable(cursor_type="row")
        table.add_columns("name", "size", "modified")
        entries, extra = list_working_folder(plan.path / "working_folder")
        for e in entries:
            name = e.name + "/" if e.is_dir else e.name
            modified = datetime.fromtimestamp(e.mtime).strftime("%Y-%m-%d %H:%M")
            table.add_row(name, "" if e.is_dir else str(e.size), modified)
        if extra:
            table.add_row(f"+{extra} more", "", "")
        await tabs.add_pane(TabPane("Working folder", table))


class NoDataView(Static):
    pass
