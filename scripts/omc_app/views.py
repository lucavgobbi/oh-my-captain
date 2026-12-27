from datetime import date, datetime
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import (
    ContentSwitcher,
    DataTable,
    Input,
    Label,
    ListItem,
    ListView,
    Markdown,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
    Tree,
)

from omc_app.edit import (
    Span,
    StaleEdit,
    add_lesson,
    append_memory,
    apply_edit,
    delete_entry,
    format_lesson_line,
    format_memory_line,
    move_lesson,
    parse_spans,
    rebuild,
    replace_entry,
)
from omc_app.forms import MEMORY_SCOPES, ConfirmScreen, EntryForm, FormResult
from omc_app.data import (
    Context,
    Plan,
    archive_rows,
    display_path,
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


class EntryItem(ListItem):
    def __init__(self, span: Span, **kwargs) -> None:
        super().__init__(Label(span.text, markup=False), **kwargs)
        self.span = span


class EntriesView(Vertical):
    """Editable list of the bullet entries in lessons.md or memory.md."""

    kind = ""

    def __init__(self, empty: str = "", **kwargs) -> None:
        super().__init__(**kwargs)
        self.empty = empty
        self.text = ""
        self.spans: list[Span] = []
        self.ctx: Context | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="entry-head"):
            yield ModeLabel("List", classes="mode-label")
            yield Input(placeholder="filter (/)", id=f"{self.kind}-filter", classes="entry-filter")
        with ContentSwitcher(initial="list"):
            yield ListView(id="list")
            yield TextArea("", id="raw", read_only=True)

    def path(self, ctx: Context) -> Path:
        raise NotImplementedError

    def group_of(self, span: Span) -> str | None:
        raise NotImplementedError

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool) -> None:
        self.ctx = ctx
        self.text = read_text(self.path(ctx)).replace("\r\n", "\n")
        self.spans = parse_spans(self.text)
        self._today = today.isoformat()
        self.query_one("#raw", TextArea).load_text(self.text if self.text.strip() else self.empty)
        self._fill()
        self.set_raw(getattr(self.app, "raw", False))

    def _fill(self) -> None:
        needle = self.query_one(Input).value.strip().lower()
        listview = self.query_one(ListView)
        previous = listview.index or 0
        groups: dict[str, list[Span]] = {}
        for span in self.spans:
            if needle and needle not in span.raw.lower():
                continue
            groups.setdefault(self.group_of(span) or "(none)", []).append(span)
        items: list[ListItem] = []
        for name, spans in groups.items():
            items.append(ListItem(Label(name, markup=False), classes="header", disabled=True))
            for span in spans:
                expired = bool(span.expires and span.expires < self._today)
                items.append(EntryItem(span, classes="expired" if expired else ""))
        if not items:
            items.append(ListItem(Label(self.empty, markup=False), classes="header", disabled=True))
        listview.clear()
        listview.extend(items)
        first = next((i for i, item in enumerate(items) if not item.disabled), None)
        listview.index = None if first is None else max(first, min(previous, len(items) - 1))
        if first is not None and items[listview.index].disabled:
            listview.index = first

    def set_raw(self, raw: bool) -> None:
        self.query_one(ContentSwitcher).current = "raw" if raw else "list"
        self.query_one(".entry-filter").display = not raw
        self.query_one(ModeLabel).update("Raw" if raw else "List")

    @on(Input.Changed, ".entry-filter")
    def _filter_changed(self) -> None:
        self._fill()

    @on(Input.Submitted, ".entry-filter")
    def _filter_done(self, event: Input.Submitted) -> None:
        event.stop()
        self.query_one(ListView).focus()

    def current_span(self) -> Span | None:
        item = self.query_one(ListView).highlighted_child
        return item.span if isinstance(item, EntryItem) else None

    def focus_filter(self) -> None:
        if not self.app.raw:
            self.query_one(Input).focus()

    # --- actions (delegated from the app) ---

    def groups(self) -> list[str]:
        raise NotImplementedError

    def _raw_blocked(self) -> bool:
        if self.app.raw:
            self.app.notify("Switch to list view (m) to edit", severity="information")
        return self.app.raw

    def add_entry(self) -> None:
        if self._raw_blocked():
            return
        self.app.push_screen(
            EntryForm(self.kind, self.groups(), group="user"), self._added
        )

    def edit_entry(self) -> None:
        span = self.current_span()
        if self._raw_blocked() or span is None:
            return
        form = EntryForm(
            self.kind, self.groups(), text=span.text,
            group=self.group_of(span), expires=span.expires, editing=True,
        )
        self.app.push_screen(form, lambda result: self._edited(span, result))

    def delete_entry(self) -> None:
        span = self.current_span()
        if self._raw_blocked() or span is None:
            return
        self.app.push_screen(
            ConfirmScreen(f"Delete this {self.kind}?\n\n{span.text}"),
            lambda yes: self._deleted(span, yes),
        )

    def _write(self, change) -> None:
        try:
            apply_edit(self.path(self.ctx), change)
        except StaleEdit:
            self.app.reload_all()
            self.app.notify("File changed on disk; reloaded. Try again.", severity="warning")
            return
        except (OSError, UnicodeError) as error:
            self.app.notify(f"Could not write: {error}", severity="error", markup=False)
            return
        self.app.reload_all()

    def _deleted(self, span: Span, yes: bool | None) -> None:
        if yes:
            self._write(lambda text: delete_entry(text, span.raw))

    def _added(self, result: FormResult | None) -> None:
        raise NotImplementedError

    def _edited(self, span: Span, result: FormResult | None) -> None:
        raise NotImplementedError


class LessonsView(EntriesView):
    kind = "lesson"

    def path(self, ctx: Context) -> Path:
        return ctx.lessons_path

    def group_of(self, span: Span) -> str | None:
        return span.section

    def groups(self) -> list[str]:
        sections = ["user"]
        for span in self.spans:
            if span.section and span.section not in sections:
                sections.append(span.section)
        return sections

    def _added(self, result: FormResult | None) -> None:
        if result is None:
            return
        line = format_lesson_line(result.text, self.app.today.isoformat(), result.expires)
        self._write(lambda text: add_lesson(text, result.group, line))

    def _edited(self, span: Span, result: FormResult | None) -> None:
        if result is None:
            return
        line = rebuild(span, result.text, None, result.expires, "lesson")
        if result.group == span.section:
            self._write(lambda text: replace_entry(text, span.raw, line))
        else:
            self._write(lambda text: move_lesson(text, span.raw, result.group, line))


class MemoryView(EntriesView):
    kind = "memory"

    def path(self, ctx: Context) -> Path:
        return ctx.memory_path

    def group_of(self, span: Span) -> str | None:
        return span.scope

    def groups(self) -> list[str]:
        return list(MEMORY_SCOPES)

    def _write(self, change) -> None:
        if not self.ctx.folder.is_dir():
            self.app.notify(f"Project folder is gone: {self.ctx.folder}", severity="error", markup=False)
            self.app.reload_all()
            return
        super()._write(change)

    def _added(self, result: FormResult | None) -> None:
        if result is None:
            return
        line = format_memory_line(
            result.text, result.group, self.app.today.isoformat(), result.expires
        )
        self._write(lambda text: append_memory(text, line))

    def _edited(self, span: Span, result: FormResult | None) -> None:
        if result is None:
            return
        line = rebuild(span, result.text, result.group, result.expires, "memory")
        self._write(lambda text: replace_entry(text, span.raw, line))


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
            tree.root.add_leaf(Text(f"error: {view.error}"))
            return
        merged = tree.root.add("merged", expand=True)
        self._add_value(merged, view.merged)
        resolved = view.resolved
        roles = tree.root.add("resolved roles", expand=True)
        for role, entries in resolved["roles"].items():
            node = roles.add(Text(str(role)), expand=True)
            for entry in entries:
                node.add_leaf(Text(f"{entry['ref']} → {entry['model']}"))
        for harness, until in resolved["unavailable"].items():
            tree.root.add_leaf(Text(f"unavailable: {harness} until {until}"))
        if resolved["unknown_refs"]:
            tree.root.add_leaf(Text("unknown_refs: " + ", ".join(resolved["unknown_refs"])))

    def _add_value(self, node, value) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(child, dict):
                    self._add_value(node.add(Text(str(key)), expand=True), child)
                else:
                    node.add_leaf(Text(f"{key} = {child!r}"))
        else:
            node.add_leaf(Text(repr(value)))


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
                table.add_row(*(Text(cell) for cell in row))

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
        try:
            statuses, error = pending_by_repo(ctx, use_herdr=use_herdr)
        except (OSError, UnicodeError) as exc:
            statuses, error = [], str(exc)
        self.app.call_from_thread(self._show, statuses, error)

    def _show(self, statuses, error) -> None:
        table = self.query_one(DataTable)
        table.clear()
        for s in statuses:
            table.add_row(Text(display_path(s.repo)), str(s.total), str(s.pending))
        self.query_one("#pending-status", Static).update(Text(f"error: {error}" if error else ""))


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
            table.add_row(Text(name), "" if e.is_dir else str(e.size), modified)
        if extra:
            table.add_row(Text(f"+{extra} more"), "", "")
        await tabs.add_pane(TabPane("Working folder", table))


class NoDataView(Static):
    pass
