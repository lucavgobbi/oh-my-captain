"""The views and actions every interface offers, and the allowed exceptions."""

VIEWS = (
    "lessons", "config", "archive", "pending", "memory", "plan", "override",
    "board-all", "board-repo", "nodata",
)
ACTIONS = (
    "quit", "focus_global", "focus_startup", "toggle_raw", "reload", "change_theme", "help",
    "add", "edit", "delete", "focus_filter", "cycle_mode", "ignore",
)
EXCEPTIONS = {("web", "quit"): "the browser closes its own tabs"}
