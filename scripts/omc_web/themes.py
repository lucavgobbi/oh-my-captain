"""Textual's themes as CSS variables."""
import re

from textual.theme import BUILTIN_THEMES

from omc.data import Context
from omc.settings import load_theme

DEFAULT = "textual-dark"
ANSI_STAND_INS = {"ansi-dark": "textual-dark", "ansi-light": "textual-light"}
# The ones the page may use.
VARIABLES = (
    "background", "surface", "panel", "boost", "foreground", "foreground-muted",
    "primary", "secondary", "accent", "warning", "error", "success",
    "text", "text-muted", "text-disabled", "text-primary", "text-accent",
    "text-warning", "text-error", "text-success", "border", "border-blurred",
)
OFFERED = {name: theme for name, theme in BUILTIN_THEMES.items() if not theme.ansi}
AUTO = re.compile(r"auto (\d+)%")


def css_vars(name: str) -> dict[str, str]:
    theme = OFFERED[name]
    values = {**theme.to_color_system().generate(), **theme.variables}
    mix = r"color-mix(in srgb, var(--foreground) \1%, transparent)"
    return {f"--{key}": AUTO.sub(mix, values[key]) for key in VARIABLES}


def themes(ctx: Context) -> dict:
    saved = load_theme(ctx.user_config)
    saved = ANSI_STAND_INS.get(saved, saved)
    return {
        "current": saved if saved in OFFERED else DEFAULT,
        "themes": [{"name": n, "dark": t.dark, "vars": css_vars(n)} for n, t in OFFERED.items()],
    }
