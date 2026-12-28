# Working on this repo

`omc` has two interfaces over the same data: the terminal app (`omc`, `scripts/omc_app/`) and the web page (`omc --web`, `scripts/omc_web/`).

## The rule

Every user-facing feature ships in both, in the same change. If one of them can't have it, list the exception here with its reason. `tests/test_parity.py` compares both with `scripts/omc/features.py`; for a whole missing view or action, add it to `EXCEPTIONS` there, with the same reason on one line here:

- `quit` (web): the browser closes its own tabs

Other deliberate differences in the page:

- It opens on Board (all repos), not Lessons. The address records the view, so reload, Back and bookmarks work.
- No `ctrl+p` command palette, and no search in the theme picker.
- Item details sit on the right, not below the board.
- The `ansi-*` themes aren't offered. A saved one shows as `textual-dark` or `textual-light`, and stays saved.
- Text filtering is done in the page. Filtered memory groups keep their order.
- It refreshes on a change to any file it shows; the terminal app only on plan JSON and `repos.json`.
- Pending by repo refreshes only when opened, on Reload or after a reconnect.
- Expired entries are labelled as well as dimmed. Config values use JSON notation. Markdown images show as alt text.

## Where things go

- `scripts/omc/`: rules, reading and writing. `present.py` (what both show: tree, labels, counts, columns), `actions.py` (every write and its validation), `data.py` and `board_data.py` (reading), `features.py` (views and actions).
- `scripts/omc_app/` (Textual) and `scripts/omc_web/` (server, and the page in `static/`): only drawing and input. A rule needed by both goes in the core; the page's JavaScript computes none.

## Adding a feature

Do these in order. In each step, write the code first, then its tests.

1. **Core.** A function in the module above; a write goes in `actions.py`, takes the `Context` or project folder, and raises on refusal. Add the name to `VIEWS` or `ACTIONS` in `features.py`.
2. **Terminal.** An action: `BINDINGS` in `omc_app/app.py` (`x`, or `entry('x')` / `board('x')`, which `action_entry` / `action_board` pass to the view), `get_system_commands` if wanted, and the method in `views.py` or `board_view.py`. A view `x`: a widget with `refresh_data(ctx, today, use_herdr)`, yielded in `OmcApp.compose` with id `view-x` (add to `PROJECT_VIEWS` if per project), and a node in `present.build_nav`.
3. **Server** (`omc_web/`). Data: a function in `payloads.py`, a plain `def get_x` and its `Route` in `server.py`. A write: `_x(state, body)` reading fields with `_field`, routed as `_writes(_x)`; map any new exception in `ERRORS`. A newly shown file: add it to `page_paths` in `live.py`.
4. **Page** (`omc_web/static/`). An action: a handler in `ACTIONS` in `js/main.js` and a visible control with `data-action="x"` (HTML) or `"data-action": "x"` (JavaScript), name written out. A view: an entry `x` in the `VIEWS` object in `js/views.js`, with `load` and `render`. Styles go in `app.css`; the security policy blocks inline script and style.
5. **Keys and help, both.** Terminal: `BINDINGS` and `HELP` in `app.py`. Page: `KEYS` and `HELP` in `js/main.js`.
6. **README** (text and the Keys table), and screenshots if the look changed.
7. **Check both by hand** with demo data.

## Rules not to break

- `scripts/omc/`, and the `omc board`, `config` and `harvest` commands, use the standard library only.
- Writes go through the core with their stale checks: an entry's original text, a plan's `rev`.
- The browser sends a project id and a plan name, never a file path.
- Every route stays behind `Guard` (`omc_web/security.py`). Text from files is inserted as text; the only HTML is server-rendered Markdown.
- Implement first, then test. Never commit failing tests.
- Work in your own git worktree. The installed `omc` runs from the main clone, so edits there are live; don't run `scripts/install.py` from a worktree.
- Never use the user's browser. Run the page with `--no-open`; the visual check is the user's step, so say what to look at.

## Commands

From the repo root. Run both test commands before committing; the first skips what needs Textual or the web libraries.

```sh
PYTHONPATH=scripts python3 -m unittest discover -s tests

# The same with the libraries installed:
libs() { PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' --with 'starlette>=1.11,<2' --with 'uvicorn>=0.58,<1' --with 'websockets>=17,<18' --with 'markdown-it-py>=3,<5' "$@"; }
libs --with httpx2 python -m unittest discover -s tests
claude plugin validate .

# Each interface, on demo data only (HERDR_ENV=0 keeps your real repos out):
D=$(mktemp -d) && PYTHONPATH=scripts python3 -c 'import sys; from pathlib import Path; from tests.demo import seed; seed(Path(sys.argv[1]))' "$D" && rm "$D/home/config.toml"
HERDR_ENV=0 libs python -m omc --repo "$D/projects/trail-app" --home "$D/home"
HERDR_ENV=0 libs python -m omc --web --no-open --repo "$D/projects/trail-app" --home "$D/home"

# Terminal screenshots for the README (rewrites docs/images/*.svg):
PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py
```
