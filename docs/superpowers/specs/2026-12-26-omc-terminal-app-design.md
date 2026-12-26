# omc: terminal app for oh-my-captain data — design

## Intent

oh-my-captain keeps its knowledge in two places: the global home (`~/.oh-my-captain`, or `$OMC_HOME`) and each repo's `.oh-my-captain/` folder. Today the only way to see or curate that data is to open files one by one. `omc` is a terminal app, opened on a folder, that shows the global data and that folder's data together. You can browse it, read it rendered or raw, and curate the lessons and memories by hand. It ships in the oh-my-captain repo; enabling it during setup is optional.

## Goals

- Opened on a folder (`omc` = current directory, `omc <path>`), show:
  - **Global:**
    - Lessons: `memory/lessons.md`.
    - Config: the merged config and resolved roles, the same data as `config.py show --repo <folder>`.
    - Archive: `memory/archive.jsonl`.
    - Pending by repo: the same data as `harvest.py status`.
  - **This folder:**
    - Memory: `.oh-my-captain/memory.md`.
    - Plans: `plans/v*/`, each with `plan.md`, `checklist.md` and `workers.md`, plus a listing of its `working_folder`.
    - Config override: `.oh-my-captain/config.toml`, if present.
- Keyboard-first and fully mouse-usable. Every action is reachable from both.
- Toggle any Markdown view between rendered and raw.
- Themes, switchable in the app. The choice is saved as `[app] theme = "<name>"` in the user config (`~/.oh-my-captain/config.toml`).
- Curate:
  - Lessons (global): add, edit and delete a line. When adding, pick the section (`user` or `tool:<name>`; a new `tool:` section can be created) and an optional expiry date.
  - Memories (folder): add, edit and delete a line. When adding, pick the scope (`user`, `project` or `tool:<name>`) and an optional expiry date. Lines are written in the captain format: `- [YYYY-MM-DD][<scope>][expires:YYYY-MM-DD] text`, with today's date.
  - Delete asks for confirmation.

## Non-goals

- Editing plans, checklists, worker records, the archive or config files. These are browse-only. The captain owns plan files while it runs, and the archive is harvest's ledger.
- Running consolidation, harvest commits or `set-unavailable` from the app. Maybe later, not now.
- Watching files live while a captain writes them. A manual refresh key (`r`) is enough.

## Anti-goals

- **An edit must never reach beyond the file it is made in.** Deleting a folder memory never touches global lessons, and deleting a lesson never touches any folder. There are no cascades, and no "also remove from…" prompts.
- An edit must never rewrite or reformat lines it did not target. Headings, prose, blank lines and unknown lines in `memory.md` and `lessons.md` are kept byte-for-byte.
- The existing scripts (`config.py`, `harvest.py`, `install.py`, `scripts/omc/*`) must stay standard-library only. Textual is a dependency of the app alone.

## Constraints

- Python ≥3.11, matching the existing scripts (`tomllib`).
- The app reuses `scripts/omc/config.py`, `memory.py` and `state.py` for loading, parsing and status, rather than re-implementing them.
- Known consequence of the ID scheme: an entry's ID is a hash of repo plus normalized text, so editing a folder memory's text makes it a new entry for harvest. The next consolidation sees it as pending. This is intended: the edit is new information. The app says so in the edit form's hint line.

## Approaches considered

UI library:
- **Textual (chosen).** Mouse and keyboard, a Markdown widget, built-in themes, a command palette, and a headless test pilot.
- urwid and curses: no Markdown rendering, and themes would have to be hand-built.
- prompt_toolkit: lower level, so more to build.
- Rich alone: cannot take input.

Install:
- **A. `uv tool install -e <repo>` (chosen).** A `pyproject.toml` declares an `omc` entry point and the Textual dependency. The editable install means repo changes apply without reinstalling, and Textual is isolated in uv's tool environment.
- B. A PEP 723 script run with `uv run`. No install step, but a slow first launch and awkward to split into modules and tests.
- C. A venv built by the installer with pip. No uv needed, but more installer code and manual upgrades.

## Decided by the user

- Read and write, limited to lessons and memories. Edits only touch the file in context.
- Rendered/raw toggle for Markdown.
- Use a Python package to build the UI. Support themes.
- Install approach A. Enabling the app is an opt-in step during setup (`install.py`). Setup checks for `uv`; if it is missing, setup prints install instructions (`brew install uv` or `curl -LsSf https://astral.sh/uv/install.sh | sh`) and skips the app, without failing the rest of setup.

## Layout and interaction (proposal shown to the user)

```
 oh-my-captain — bike-trainer                         [g]lobal  [f]older  [?]help
┌ Global ─────────────────────┐┌ lessons.md ────────────────── Rendered | Raw ───┐
│ ▸ Lessons (32)              ││ ## tool:herdr                                    │
│   Config (roles, models)    ││ ▶ 2026-12-06  agent prompt --wait can return…    │
│   Archive (282)             ││   2026-12-10  agent prompt --timeout requires…   │
│   Pending by repo           ││                                                  │
├ This folder ────────────────┤│                                                  │
│   Memory (43)               ││                                                  │
│   Plans                     ││                                                  │
│     v9  ✓ 9/9               ││                                                  │
│   Config override (none)    ││                                                  │
└─────────────────────────────┘└──────────────────────────────────────────────────┘
 a add  d delete  e edit  m raw/rendered  / filter  t theme  r refresh  q quit
```

- **Left:** a navigation tree with Global and This folder sections. Plans show a checklist progress count (checked over total `- [ ]`/`- [x]` items).
- **Right:** the selected view.
  - Lessons and Memory: a list of entry lines, grouped by section and scope, with `a`, `e` and `d` acting on the highlighted line. The `m` key switches between this list and the raw file text.
  - Plan files: Markdown, with `m` toggling rendered and raw. Plans open as one tab per file.
  - Config and Pending: read-only tables or trees.
  - Archive: a read-only table with filter.
- **Expired entries** (expiry before today) are dimmed.
- **`/` filters** the current list. `?` shows all key bindings. `ctrl+p` opens Textual's command palette, which also reaches every action.
- **Folder with no `.oh-my-captain/`:** the folder side shows "no captain data". Adding a memory creates `.oh-my-captain/memory.md`.
- **Missing global home:** the global side shows empty states. Adding a lesson creates `memory/lessons.md` with the `# oh-my-captain lessons` heading.

## File writes

- Writes are atomic: write a temp file in the same directory, then `os.replace`.
- **Reload check:** before writing, the app re-reads the file. If the target line is no longer where it was (for example, a captain or consolidation changed the file since it was loaded), it aborts, reloads and tells the user. It never writes over changes it didn't load.
- Lessons keep the format set out in the consolidate skill:
  - sections ordered `## user`, then `## tool:*` alphabetically;
  - lines `- [YYYY-MM-DD][expires:YYYY-MM-DD] text (repos)`.
  - Lessons added by hand carry no repo suffix.
- Memory lines are appended at the end of `memory.md`, keeping its trailing newline.

## Setup changes

- `pyproject.toml` at the repo root: project `oh-my-captain`, `requires-python >=3.11`, dependency `textual`, script `omc = "omc_app.main:run"` (module location left to the builder).
- `install.py` gains an opt-in step: "Install the omc terminal app?".
  - On yes, with `uv` on PATH: run `uv tool install -e <repo>`, or `--reinstall` if it is already installed.
  - Without `uv`: print the install instructions and continue.
  - It respects `--yes` and treats end of input as No, like the other steps.
- The README documents `omc`, its keys, themes, and how to uninstall it (`uv tool uninstall oh-my-captain`).
- **Install routes.** The app doesn't depend on how the skill was installed. One install serves Claude and Codex, and both read the same `~/.oh-my-captain`.
  - **From a clone** (the Codex route, or a Claude plugin added from a local clone): the `install.py` step above runs `uv tool install -e <clone>`. `git pull` updates the app.
  - **Claude plugin installed straight from GitHub, with no clone:** the README documents `uv tool install git+https://github.com/lucavgobbi/oh-my-captain`, and `uv tool upgrade oh-my-captain` to update.
  - **Never from the Claude plugin cache:** that copy is replaced on every version bump, so an install pointing at it would break.
  - **No auto-install from a plugin hook.**
- **Version drift.** With the GitHub route, the app and the plugin update separately. The app must tolerate data written by an older or newer skill:
  - lines and sections it doesn't recognise are shown as raw text and kept untouched;
  - unknown config tables are ignored;
  - a missing file shows an empty state, never an error.

## Calls made after the builder check (Claude's, for the user to check)

1. **What an entry is.** An entry is a bullet span: a `- ` line plus its indented continuation lines, exactly as `parse_memory` reads it. Untagged bullets (common in older `memory.md` files) can be edited and deleted too. Deleting an entry removes its whole span. Editing re-writes only that span: an untagged bullet stays untagged unless the user fills in scope or expiry in the form.
2. **What edit changes.** Edit keeps the original `[date]`. It can change the text, the scope (for memories) or section (for lessons), and the expiry. A lesson whose section changes moves to the end of the new section.
3. **Where added lines go.** A new lesson goes at the end of its section. A new `tool:` section is inserted at its alphabetical position among the sections. Existing sections are never re-sorted, so out-of-order files stay as they are. New memories are appended at the end of `memory.md`.
4. **Reload check.** The target is found by the exact raw text of its span. If that text is not in the re-read file exactly once, the app aborts, reloads and tells the user.
5. **Theme save.** This is the one write to a config file. The app makes a text-level edit of only the `[app]` table in the user `config.toml` (it adds the table if missing) and keeps comments and every other line as they are. `config.py` already ignores unknown tables (checked: `show` succeeds with `[app] theme = "nord"`), so the stdlib scripts are unchanged.
6. **Packaging.** The app lives in `scripts/omc_app/`. `pyproject.toml` maps `scripts/` as the package root (`[tool.setuptools] package-dir = {"" = "scripts"}`, packages `omc` and `omc_app`), so `import omc` works both in the editable install and in the existing scripts. The console command is `omc = "omc_app.main:run"`. A command name and an import name don't clash.
7. **Plan progress and working folder.** Progress counts `- [ ]` / `- [x]` items in `checklist.md` only. `working_folder` is shown as a flat listing (name, size, modified), capped at 200 entries with a "+N more" line.

## Left to the builder

- Module layout inside the repo, widget choices and CSS.
- The exact key for anything not named above.
- How the Config view is laid out (tree or table).
- Test strategy. Textual's `App.run_test()` pilot is expected for interaction tests. The file-editing logic should be plain functions, tested without the UI.
