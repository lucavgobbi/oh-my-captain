import re
from dataclasses import dataclass
from datetime import date

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select

TOOL = "tool:"
NAME = re.compile(r"^[\w.\-]+$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MEMORY_SCOPES = ["user", "project"]


@dataclass(frozen=True)
class FormResult:
    text: str
    group: str | None
    expires: str | None


def valid_date(value: str) -> bool:
    if not DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


class EntryForm(ModalScreen):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        kind: str,
        groups: list[str],
        text: str = "",
        group: str | None = None,
        expires: str | None = None,
        editing: bool = False,
    ) -> None:
        super().__init__()
        self.kind = kind
        self.groups = groups
        self.initial_text = text
        self.initial_group = group
        self.initial_expires = expires or ""
        self.editing = editing

    def _hint(self) -> str:
        if self.kind == "memory" and self.editing:
            return "Editing a memory's text makes it a new entry for the next consolidation."
        return ""

    def compose(self) -> ComposeResult:
        label = "Scope" if self.kind == "memory" else "Section"
        group = self.initial_group
        name = ""
        known = list(self.groups)
        if self.kind == "memory" and group is not None and group.startswith(TOOL):
            name, group = group[len(TOOL):], TOOL
        if group is not None and group not in known and group != TOOL:
            known.append(group)
        options = [(g, g) for g in known]
        options.append((("tool:<name>" if self.kind == "memory" else "new tool:<name>"), TOOL))
        blank = self.kind == "memory" and self.editing and self.initial_group is None
        default = group if group is not None else ("user" if not blank else Select.NULL)
        with Vertical(id="form"):
            yield Label("Edit entry" if self.editing else "Add entry", id="form-title")
            yield Label("Text")
            yield Input(self.initial_text, id="f-text")
            yield Label(label)
            yield Select(options, value=default, allow_blank=blank, id="f-group")
            yield Input(name, placeholder="tool name", id="f-name")
            yield Label("Expires (YYYY-MM-DD, optional)")
            yield Input(self.initial_expires, placeholder="YYYY-MM-DD", id="f-expires")
            yield Label(self._hint(), id="f-hint")
            yield Label("", id="f-error")
            with Horizontal(id="form-buttons"):
                yield Button("Save", variant="primary", id="f-save")
                yield Button("Cancel", id="f-cancel")

    def on_mount(self) -> None:
        self._toggle_name()
        self.query_one("#f-text", Input).focus()

    def _toggle_name(self) -> None:
        self.query_one("#f-name", Input).display = self.query_one("#f-group", Select).value == TOOL

    @on(Select.Changed, "#f-group")
    def _group_changed(self) -> None:
        self._toggle_name()

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.submit()

    @on(Button.Pressed, "#f-save")
    def _save(self) -> None:
        self.submit()

    @on(Button.Pressed, "#f-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)

    def _error(self, message: str) -> None:
        self.query_one("#f-error", Label).update(message)

    def submit(self) -> None:
        text = " ".join(self.query_one("#f-text", Input).value.split())
        if not text:
            return self._error("Text is required.")
        group = self.query_one("#f-group", Select).value
        group = None if group is Select.NULL else str(group)
        if group == TOOL:
            name = self.query_one("#f-name", Input).value.strip()
            if not NAME.match(name):
                return self._error("Enter a tool name (letters, digits, - _ .).")
            group = TOOL + name
        expires = self.query_one("#f-expires", Input).value.strip()
        if expires and not valid_date(expires):
            return self._error("Expiry must be empty or a valid YYYY-MM-DD date.")
        self.dismiss(FormResult(text, group, expires or None))


class ConfirmScreen(ModalScreen):
    BINDINGS = [
        Binding("y", "confirm", "Yes"),
        Binding("n,escape", "decline", "No"),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm"):
            yield Label(self.message, id="confirm-text", markup=False)
            with Horizontal(id="confirm-buttons"):
                yield Button("Yes (y)", variant="error", id="c-yes")
                yield Button("No (n)", id="c-no")

    @on(Button.Pressed, "#c-yes")
    def action_confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#c-no")
    def action_decline(self) -> None:
        self.dismiss(False)
