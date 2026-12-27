from collections.abc import Iterable
from datetime import date

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import ModalScreen
from textual.widgets import ContentSwitcher, Footer, Header, Static, Tree

from omc_app.board_data import fingerprint, load_board, watch_paths
from omc_app.board_view import BoardView, attention_label, board_repos
from omc_app.data import Context, archive_rows, list_plans
from omc_app.settings import load_theme, save_theme
from omc_app.views import (
    ArchiveView,
    ConfigOverrideView,
    ConfigView,
    EntriesView,
    LessonsView,
    MemoryView,
    NoDataView,
    PendingView,
    PlanView,
    count_entries,
)

HELP = """\
[b]Keys[/b]

  q        quit
  g        focus the Global tree
  f        focus the This folder tree
  v        cycle board / tree / deps
  i        ignore / un-ignore the selected board item
  m        toggle rendered / raw Markdown
  a e d    add / edit / delete an entry (Lessons, Memory)
  /        filter entries
  r        reload all data
  t        theme picker
  ?        this help
  ctrl+p   command palette

Click a tree node or press Enter to open it.
Press Escape to close this help."""


class HelpScreen(ModalScreen):
    BINDINGS = [Binding("escape,question_mark,q", "app.pop_screen", "Close")]

    def compose(self) -> ComposeResult:
        yield Static(HELP, id="help-text")


class OmcApp(App):
    REFRESH_SECONDS = 2.0
    CSS_PATH = "omc.tcss"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("g", "focus_global", "Global"),
        Binding("f", "focus_folder", "Folder"),
        Binding("m", "toggle_raw", "Raw/Rendered"),
        Binding("r", "reload", "Refresh"),
        Binding("t", "change_theme", "Theme"),
        Binding("question_mark", "help", "Help"),
        Binding("a", "entry('add')", "Add"),
        Binding("e", "entry('edit')", "Edit"),
        Binding("d", "entry('delete')", "Delete"),
        Binding("slash", "entry('focus_filter')", "Filter"),
        Binding("v", "board('cycle_mode')", "View mode"),
        Binding("i", "board('ignore')", "Ignore"),
    ]

    def __init__(self, ctx: Context, today: date | None = None, use_herdr: bool = True) -> None:
        super().__init__()
        self.ctx = ctx
        self.today = today or date.today()
        self.use_herdr = use_herdr
        self.raw = False
        self.title = f"oh-my-captain — {ctx.folder.name}"
        self.global_root = None
        self.folder_root = None
        self._fingerprint: tuple | None = None
        self._full_repos: list = []

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield Tree("Navigation", id="nav")
            with ContentSwitcher(initial="view-lessons", id="views"):
                yield LessonsView(id="view-lessons", empty="no lessons")
                yield ConfigView(id="view-config")
                yield ArchiveView(id="view-archive")
                yield PendingView(id="view-pending")
                yield MemoryView(id="view-memory", empty="no memory")
                yield PlanView(id="view-plan")
                yield ConfigOverrideView(id="view-override")
                yield BoardView("all", id="view-board-all")
                yield BoardView("repo", id="view-board-repo")
                yield NoDataView("no captain data", id="view-nodata")
        yield Footer()

    def on_mount(self) -> None:
        saved = load_theme(self.ctx.user_config)
        if saved in self.available_themes:
            self.theme = saved
        self._saved_theme = self.theme
        self.theme_changed_signal.subscribe(self, self._theme_changed)
        self.reload_all()
        self.set_interval(self.REFRESH_SECONDS, self._poll)

    def _theme_changed(self, theme) -> None:
        if theme.name != self._saved_theme:
            self._saved_theme = theme.name
            try:
                save_theme(self.ctx.user_config, theme.name)
            except (OSError, UnicodeError) as error:
                self.notify(f"Could not save theme: {error}", severity="error", markup=False)

    # --- data ---

    def _board_fingerprint(self, repos: list) -> tuple:
        return fingerprint(watch_paths(repos, self.ctx.home))

    def _poll_repos(self) -> list:
        """Cheap per-tick repo set: no herdr call, plus the herdr repos from the last reload."""
        cheap = board_repos(self.ctx, False)
        return [*cheap, *(r for r in self._full_repos if r not in cheap)]

    def _poll(self) -> None:
        if len(self.screen_stack) > 1:
            return
        if self._board_fingerprint(self._poll_repos()) != self._fingerprint:
            self.reload_all(discover=False)

    def reload_all(self, discover: bool = True) -> None:
        if discover:
            self._full_repos = board_repos(self.ctx, self.use_herdr)
        self._fingerprint = self._board_fingerprint(self._full_repos)
        tree = self.query_one("#nav", Tree)
        current = tree.cursor_node.data if tree.cursor_node else None
        collapsed = self._collapsed_labels(tree)
        self._build_tree()
        self._restore(tree, current, collapsed)
        for view in self.query("#views > *"):
            refresh = getattr(view, "refresh_data", None)
            if refresh:
                if isinstance(view, BoardView) and not discover:
                    view.refresh_data(self.ctx, self.today, False, repos=self._full_repos)
                else:
                    refresh(self.ctx, self.today, self.use_herdr and discover)

    def _collapsed_labels(self, tree: Tree) -> set[str]:
        found: set[str] = set()
        stack = list(tree.root.children)
        while stack:
            node = stack.pop()
            if node.allow_expand and not node.is_expanded:
                found.add(str(node.label))
            stack.extend(node.children)
        return found

    def _restore(self, tree: Tree, current, collapsed: set[str]) -> None:
        target = None
        stack = list(tree.root.children)
        while stack:
            node = stack.pop()
            if node.allow_expand and str(node.label) in collapsed:
                node.collapse()
            if current is not None and node.data == current:
                target = node
            stack.extend(node.children)
        if target is None:
            target = self.global_root.children[0]
        # A rebuilt tree only knows each node's line after its next render:
        # moving the cursor before then leaves it on no node.
        self.call_after_refresh(tree.move_cursor, target)
        self.call_later(self._show_data, target.data)

    def _build_tree(self) -> None:
        ctx = self.ctx
        tree = self.query_one("#nav", Tree)
        tree.clear()
        tree.show_root = False

        self.global_root = tree.root.add("Global", expand=True)
        lessons = count_entries(ctx.lessons_path)
        self.global_root.add_leaf(f"Lessons ({lessons})", data="view-lessons")
        self.global_root.add_leaf("Config (roles, models)", data="view-config")
        archive = len(archive_rows(ctx))
        self.global_root.add_leaf(f"Archive ({archive})", data="view-archive")
        self.global_root.add_leaf("Pending by repo", data="view-pending")
        data = load_board(self._full_repos)
        self.global_root.add_leaf(attention_label("Board (all repos)", data.plans), data="view-board-all")

        self.folder_root = tree.root.add("This folder", expand=True)
        self._plans = {}
        if not ctx.has_captain_data:
            self.folder_root.data = "view-nodata"
            self.folder_root.add_leaf("no captain data", data="view-nodata")
            self.folder_root.add_leaf("Memory (0)", data="view-memory")
        else:
            self.folder_root.add_leaf(f"Memory ({count_entries(ctx.memory_path)})", data="view-memory")
            here = (p for p in data.plans if p.repo == ctx.folder)
            self.folder_root.add_leaf(attention_label("Board", here), data="view-board-repo")
            plans = list_plans(ctx)
            plans_node = self.folder_root.add("Plans", expand=True)
            self._plans = {p.name: p for p in plans}
            for plan in plans:
                plans_node.add_leaf(Text(self._plan_label(plan)), data=("plan", plan.name))
            override = "none" if not ctx.repo_config.is_file() else "present"
            self.folder_root.add_leaf(f"Config override ({override})", data="view-override")

    @staticmethod
    def _plan_label(plan) -> str:
        c = plan.counts
        if plan.unreadable:
            return f"{plan.name}  (unreadable)"
        if c is None:
            return f"{plan.name}  ✓ {plan.done}/{plan.total}"
        return f"{plan.name}  ! {c['needs-you']} · ● {c['in-progress']} · ○ {c['new']} · ✓ {c['done']}"

    # --- selection ---

    @on(Tree.NodeSelected, "#nav")
    @on(Tree.NodeHighlighted, "#nav")
    async def _node_chosen(self, event) -> None:
        await self._show_data(event.node.data)

    async def _show_data(self, data) -> None:
        if data is None:
            return
        switcher = self.query_one("#views", ContentSwitcher)
        if isinstance(data, tuple):
            plan = self._plans.get(data[1])
            if plan is None:
                return
            await self.query_one(PlanView).show_plan(plan)
            switcher.current = "view-plan"
            self.sync_raw()
        else:
            switcher.current = data

    # --- actions ---

    def action_focus_global(self) -> None:
        self._focus_root(self.global_root)

    def action_focus_folder(self) -> None:
        self._focus_root(self.folder_root)

    def _focus_root(self, node) -> None:
        tree = self.query_one("#nav", Tree)
        tree.focus()
        if node is not None:
            node.expand()
            tree.move_cursor(node)

    def action_toggle_raw(self) -> None:
        self.raw = not self.raw
        self.sync_raw()

    def sync_raw(self) -> None:
        for pane in self.query("MarkdownPane, EntriesView"):
            pane.set_raw(self.raw)

    def action_reload(self) -> None:
        self.reload_all()
        self.notify("Reloaded")

    def _entries_view(self):
        current = self.query_one("#views", ContentSwitcher).current
        view = self.query_one(f"#{current}") if current else None
        return view if isinstance(view, EntriesView) else None

    def _board_view(self):
        current = self.query_one("#views", ContentSwitcher).current
        view = self.query_one(f"#{current}") if current else None
        return view if isinstance(view, BoardView) else None

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action == "entry":
            if parameters == ("focus_filter",) and self._board_view() is not None:
                return True
            return self._entries_view() is not None
        if action == "board":
            return self._board_view() is not None
        return True

    def action_entry(self, name: str) -> None:
        board = self._board_view()
        if name == "focus_filter" and board is not None:
            board.focus_filter()
            return
        view = self._entries_view()
        if view is not None:
            getattr(view, "focus_filter" if name == "focus_filter" else f"{name}_entry")()

    def action_board(self, name: str) -> None:
        view = self._board_view()
        if view is not None:
            getattr(view, f"action_{name}")()

    def get_system_commands(self, screen) -> Iterable[SystemCommand]:
        yield from super().get_system_commands(screen)
        yield SystemCommand("Reload", "Reload all data", self.action_reload)
        yield SystemCommand("Toggle raw / rendered", "Switch between rendered and raw Markdown", self.action_toggle_raw)
        yield SystemCommand("Help", "Show the key reference", self.action_help)
        yield SystemCommand("Focus Global", "Focus the Global tree", self.action_focus_global)
        yield SystemCommand("Focus This folder", "Focus the This folder tree", self.action_focus_folder)
        if self._entries_view() is not None:
            yield SystemCommand("Add", "Add an entry", lambda: self.action_entry("add"))
            yield SystemCommand("Edit", "Edit the selected entry", lambda: self.action_entry("edit"))
            yield SystemCommand("Delete", "Delete the selected entry", lambda: self.action_entry("delete"))
            yield SystemCommand("Filter", "Filter entries", lambda: self.action_entry("focus_filter"))

    def action_help(self) -> None:
        self.push_screen(HelpScreen())
