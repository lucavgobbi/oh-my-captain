import re
import tomllib
from pathlib import Path

from omc_app.edit import apply_edit

APP_HEADER = re.compile(r"^\s*\[app\]\s*(#.*)?$")
THEME_KEY = re.compile(r"^\s*theme\s*=")


def load_theme(user_config: Path) -> str | None:
    try:
        with Path(user_config).open("rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    theme = data.get("app", {}).get("theme")
    return theme if isinstance(theme, str) else None


def _theme_line(theme: str) -> str:
    escaped = theme.replace("\\", "\\\\").replace('"', '\\"')
    return f'theme = "{escaped}"'


def _set_theme(text: str, theme: str) -> str:
    if not text:
        return f"[app]\n{_theme_line(theme)}\n"
    lines = text.split("\n")
    header = next((i for i, line in enumerate(lines) if APP_HEADER.match(line)), None)
    if header is None:
        if not text.endswith("\n"):
            text += "\n"
        return f"{text}\n[app]\n{_theme_line(theme)}\n"
    end = next(
        (i for i in range(header + 1, len(lines)) if lines[i].lstrip().startswith("[")),
        len(lines),
    )
    existing = next((i for i in range(header + 1, end) if THEME_KEY.match(lines[i])), None)
    if existing is not None:
        lines[existing] = _theme_line(theme)
    else:
        lines.insert(header + 1, _theme_line(theme))
    return "\n".join(lines)


def save_theme(user_config: Path, theme: str) -> None:
    apply_edit(Path(user_config), lambda text: _set_theme(text, theme))
