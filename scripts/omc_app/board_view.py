"""Board and tree views over the JSON plan state."""
import asyncio
from datetime import date, datetime
from pathlib import Path

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Select, Static, Tree

from omc.actions import ProjectGone, ignore_item
from omc.board import BoardError, StaleRevision
from omc.config import ConfigError
from omc.board_data import (
    BoardData,
    BoardItem,
    PlanState,
    column_of,
    deps_lanes,
    filter_items,
    in_done_window,
    load_board,
)
from omc.data import Context, _repos
from omc_app.board_cards import (
    COLUMNS,
    STATUS_STYLE,
    Card,
    Column,
    DoneGroup,
    badge,
    item_key,
    plural,
)
from omc_app.forms import ConfirmScreen

MODES = ("board", "tree", "deps")
ANY = ""


STATUS_GLYPH = {"needs-you": "!", "new": "○", "in-progress": "●", "done": "✓"}


def all_board_repos(ctx: Context, use_herdr: bool) -> list[Path]:
    try:
        return _repos(ctx, use_herdr)
    except ConfigError:
        return [ctx.folder] if ctx.has_captain_data else []


def board_repos(ctx: Context, use_herdr: bool) -> list[Path]:
    """Every repo either board view may show."""
    repos = all_board_repos(ctx, use_herdr)
    return repos if ctx.folder in repos else [*repos, ctx.folder]


def load_all(ctx: Context, use_herdr: bool) -> BoardData:
    return load_board(all_board_repos(ctx, use_herdr))


def need_you_total(data: BoardData) -> int:
    return sum(p.needs_you for p in data.plans)


def attention_label(name: str, plans) -> Text:
    """`name  ! N · ● M`: items that need you and items in progress, when there are any."""
    plans = list(plans)
    need = sum(p.needs_you for p in plans)
    busy = sum(p.counts.get("in-progress", 0) for p in plans)
    label = Text(name)
    parts = []
    if need:
        parts.append(Text(f"! {need}", style="bold red"))
    if busy:
        parts.append(Text(f"● {busy}", style="yellow"))
    if parts:
        label.append("  ")
        label.append(Text(" · ").join(parts))
    return label


class BoardView(Vertical):
    def __init__(self, scope: str, **kwargs) -> None:
        super().__init__(**kwargs)
        self.scope = scope
        self.ctx: Context | None = None
        self.mode = "board"
        self.data = BoardData()
        self.today = date.today()
        self.plan_filter = ANY
        self.repo_filter = ANY
        self._sel: tuple | None = None
        self._expanded: set = set()
        self._lock = asyncio.Lock()
        self._options: dict[str, list] = {}

    def compose(self) -> ComposeResult:
        yield Static("", id="bb-bar")
        with Horizontal(id="bb-filters"):
            yield Select([("any plan", ANY)], allow_blank=False, value=ANY, id="bb-plan")
            if self.scope == "all":
                yield Select([("any repo", ANY)], allow_blank=False, value=ANY, id="bb-repo")
        yield Vertical(id="bb-body")
        yield Static("", id="bb-detail")

    # --- data ---

    def refresh_data(self, ctx: Context, today: date, use_herdr: bool, repos: list[Path] | None = None) -> None:
        self.today = today
        if self.scope == "repo" and self.ctx is not None and ctx.folder != self.ctx.folder:
            self.plan_filter = ANY
            self.repo_filter = ANY
            self._sel = None
            self._expanded = set()
        self.ctx = ctx
        self.use_herdr = use_herdr
        if self.scope == "all":
            self.data = load_board(repos) if repos is not None else load_all(ctx, use_herdr)
        else:
            self.data = load_board([ctx.folder])
        self._sync_filters()
        self.request_render()

    def _sync_filters(self) -> None:
        plans = sorted({p.plan for p in self.data.plans})
        repos = sorted({p.repo for p in self.data.plans})
        wanted = {"bb-plan": [("any plan", ANY), *((p, p) for p in plans)]}
        if self.scope == "all":
            wanted["bb-repo"] = [("any repo", ANY), *((r.name, str(r)) for r in repos)]
        values = {"bb-plan": self.plan_filter, "bb-repo": self.repo_filter}
        for sid, options in wanted.items():
            if self._options.get(sid) == options:
                continue
            self._options[sid] = options
            select = self.query_one(f"#{sid}", Select)
            keep = values[sid] if values[sid] in {v for _, v in options} else ANY
            with self.prevent(Select.Changed):
                select.set_options(options)
                select.value = keep
            if sid == "bb-plan":
                self.plan_filter = keep
            else:
                self.repo_filter = keep

    @on(Select.Changed)
    def _filter_changed(self, event: Select.Changed) -> None:
        event.stop()
        value = ANY if event.value is Select.BLANK else event.value
        if event.select.id == "bb-plan":
            self.plan_filter = value
        else:
            self.repo_filter = value
        self._sel = None
        self.request_render()

    def visible_items(self) -> list[BoardItem]:
        repo = Path(self.repo_filter) if self.repo_filter else None
        items = filter_items(self.data, repo, self.plan_filter or None)
        return [i for i in items if column_of(i) != "done" or in_done_window(i, self.today)]

    # --- rendering ---

    def request_render(self) -> None:
        if self.is_mounted:
            self.call_later(self._redraw)

    async def _redraw(self) -> None:
        async with self._lock:
            items = self.visible_items()
            self._update_bar(items)
            body = self.query_one("#bb-body", Vertical)
            had_focus = isinstance(self.app.focused, Card) and self.app.focused in self.query(Card)
            await body.remove_children()
            if self.mode == "board":
                await body.mount(self._board(items))
                if had_focus:
                    self._restore_focus()
            elif self.mode == "tree":
                await body.mount(self._tree(items))
            else:
                await body.mount(self._deps(items))
            self._show_detail()

    def _update_bar(self, items: list[BoardItem]) -> None:
        scope = "All repos" if self.scope == "all" else (self.ctx or self.app.ctx).folder.name
        need = sum(1 for i in items if i.status == "needs-you" and not i.ignored)
        bad = sum(1 for p in self.data.plans if p.unreadable)
        bar = Text(f"{scope} · {plural(len(items))} · {need} need you")
        if bad:
            bar.append(f" · {bad} (unreadable)", style="red")
        modes = " · ".join(f"[{m}]" if m == self.mode else m for m in MODES)
        bar.append(f"   [v] {modes}  [i] ignore  [/] filter", style="dim")
        self.query_one("#bb-bar", Static).update(bar)

    def _titles(self) -> dict[tuple, dict[int, str]]:
        out: dict[tuple, dict[int, str]] = {}
        for i in self.data.items:
            out.setdefault((i.repo, i.plan), {})[i.id] = i.title
        return out

    def _board(self, items: list[BoardItem]) -> Horizontal:
        titles = self._titles()
        show_badge = not self.plan_filter
        columns = []
        for status, label in COLUMNS:
            mine = [i for i in items if column_of(i) == status]
            if status != "done":
                cards = [Card(i, titles[(i.repo, i.plan)], show_badge) for i in mine]
            else:
                cards = self._done_cards(mine, titles, show_badge)
            columns.append(Column(label, len(mine), cards))
        return Horizontal(*columns, id="bb-columns")

    def _done_cards(self, mine, titles, show_badge) -> list:
        groups: dict[tuple, list[BoardItem]] = {}
        for i in mine:
            groups.setdefault((i.repo, i.plan), []).append(i)
        cards: list = []
        for key, members in groups.items():
            cards.append(DoneGroup(key[0].name, key[1], len(members), key, self._expanded, self.request_render))
            if key in self._expanded:
                cards.extend(Card(i, titles[key], False) for i in members)
        return cards

    def _deps(self, items: list[BoardItem]) -> VerticalScroll:
        lanes = []
        for label, columns in deps_lanes(items):
            cells = [Static(self._lane_cell(col), classes="lane-cell") for col in columns]
            lanes.append(Vertical(Static(Text(label, style="bold"), classes="lane-head"),
                                  Horizontal(*cells, classes="lane-row"), classes="lane"))
        return VerticalScroll(*lanes, id="bb-lanes")

    @staticmethod
    def _lane_cell(column: list[BoardItem]) -> Text:
        done = [i for i in column if i.status == "done" and not i.ignored]
        rest = [i for i in column if not (i.status == "done" and not i.ignored)]
        text = Text()
        if done:
            text.append(f"[✓ … {len(done)}]", style="green")
        for i in rest:
            if text:
                text.append("\n")
            text.append(f"{STATUS_GLYPH[i.status]} {i.title}", style=STATUS_STYLE[i.status])
            if i.ignored:
                text.append("  ignored", style="dim italic")
        return text

    def _tree(self, items: list[BoardItem]) -> Tree:
        tree: Tree = Tree("items")
        tree.show_root = False
        if self.scope == "all":
            plans = sorted({(i.repo, i.plan) for i in items} | self._unreadable())
            for repo, plan in plans:
                mine = [i for i in items if (i.repo, i.plan) == (repo, plan)]
                need = sum(1 for i in mine if i.status == "needs-you" and not i.ignored)
                label = f"{repo.name} · {plan}"
                if (repo, plan) in self._unreadable():
                    label += " (unreadable)"
                elif need:
                    label += f" — {need} need you"
                self._status_nodes(tree.root.add(label, expand=True), mine)
        else:
            self._status_nodes(tree.root, items)
        return tree

    def _unreadable(self) -> set:
        return {(p.repo, p.plan) for p in self.data.plans if p.unreadable}

    def _status_nodes(self, parent, items: list[BoardItem]) -> None:
        for status, label in COLUMNS:
            mine = [i for i in items if column_of(i) == status]
            node = parent.add(f"{label} ({len(mine)})", expand=True)
            for i in mine:
                text = Text(f"#{i.id} {i.title}", style=STATUS_STYLE[status])
                if i.ignored:
                    text.append("  ignored", style="dim italic")
                if not i.workers:
                    node.add_leaf(text, data=i)
                    continue
                leaf = node.add(text, data=i, expand=True)
                for w in i.workers:
                    leaf.add_leaf(f"▶ {w.name} {w.harness}/{w.model} ({w.state})")

    # --- selection ---

    def selected_item(self) -> BoardItem | None:
        if self._sel is None:
            return None
        return next((i for i in self.data.items if item_key(i) == self._sel), None)

    def _remember(self, item: BoardItem | None) -> None:
        if item is not None:
            self._sel = item_key(item)
            self._show_detail()

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        if isinstance(event.widget, Card):
            self._remember(event.widget.item)

    @on(Tree.NodeHighlighted)
    def _tree_highlight(self, event: Tree.NodeHighlighted) -> None:
        event.stop()
        if isinstance(event.node.data, BoardItem):
            self._remember(event.node.data)

    def _restore_focus(self) -> None:
        if self._sel is None:
            return
        for card in self.query(Card):
            if item_key(card.item) == self._sel:
                card.focus()
                return

    def _show_detail(self) -> None:
        detail = self.query_one("#bb-detail", Static)
        item = self.selected_item()
        if item is None or self.mode == "deps":
            detail.update("")
            return
        titles = self._titles()[(item.repo, item.plan)]
        text = Text(f"#{item.id} {item.title}  [{item.status}]", style="bold")
        if item.ignored:
            text.append("  ignored", style="dim italic")
        if item.note:
            text.append(f"\nnote: {item.note}")
        if item.tags:
            text.append("\ntags: " + ", ".join(item.tags))
        for label, ids in (("waits on", item.waiting), ("waited by", item.waited_by)):
            if ids:
                text.append(f"\n{label}: " + ", ".join(titles.get(i, f"#{i}") for i in ids))
        for w in item.workers:
            text.append(f"\nworker: {w.name} {w.role} {w.harness}/{w.model} ({w.state})")
        detail.update(text)

    # --- actions ---

    def action_cycle_mode(self) -> None:
        self._sel = None
        self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
        self.request_render()

    def focus_filter(self) -> None:
        self.query_one("#bb-plan", Select).focus()

    def action_ignore(self) -> None:
        item = self.selected_item() if self.mode != "deps" else None
        if item is None:
            return
        plan = self._plan_state(item)
        if plan is None:
            return
        verb = "Un-ignore" if item.ignored else "Ignore"
        self.app.push_screen(
            ConfirmScreen(f"{verb} this item?\n\n{item.title}"),
            lambda yes: self._ignore(item, plan, yes),
        )

    def _plan_state(self, item: BoardItem) -> PlanState | None:
        return next((p for p in self.data.plans if (p.repo, p.plan) == (item.repo, item.plan)), None)

    def _ignore(self, item: BoardItem, plan: PlanState, yes: bool | None) -> None:
        if not yes:
            return
        now = datetime.now().isoformat(timespec="seconds")
        try:
            ignore_item(item.repo, item.plan, item.id, not item.ignored, plan.rev, now)
        except StaleRevision:
            self.app.notify("The plan changed on disk; try again.", severity="warning", markup=False)
        except (ProjectGone, BoardError, OSError) as exc:
            self.app.notify(str(exc), severity="error", markup=False)
        else:
            self._expanded.add((item.repo, item.plan))
        self.app.reload_all()
