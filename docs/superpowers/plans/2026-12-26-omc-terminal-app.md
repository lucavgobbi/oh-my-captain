# omc Terminal App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship `omc`, a Textual terminal app in the oh-my-captain repo that shows global and per-folder captain data and lets the user curate lessons and memories.

**Architecture:**
- A new package `scripts/omc_app/` sits next to the existing stdlib package `scripts/omc/`, which it reuses.
- The plain-Python layers have no Textual imports and are tested with plain `unittest`:
  - `data.py`: loading;
  - `edit.py`: span-preserving file edits;
  - `settings.py`: saving the theme.
- `app.py` holds the Textual UI. It is tested with Textual's `run_test()` pilot.
- `pyproject.toml` maps `scripts/` as the package root, so `uv tool install -e <repo>` exposes an `omc` command.

**Tech Stack:** Python ≥3.11, Textual `>=8.2,<9` (8.2.8 current), uv, unittest.

**Spec:** `docs/superpowers/specs/2026-12-26-omc-terminal-app-design.md`

## Global Constraints

- Python ≥3.11.
- `scripts/omc/*` and `scripts/*.py` stay standard-library only. Only modules under `scripts/omc_app/` other than `main.py`, `data.py`, `edit.py` and `settings.py` may import `textual`.
- Dependency pin: `textual>=8.2,<9`.
- Stdlib suite, which must pass without Textual installed (UI tests skip): `PYTHONPATH=scripts python3 -m unittest discover -s tests -v`
- Full suite: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest discover -s tests -v`
- **An edit only touches the file it is made in.** Every line outside the edited entry is kept byte-for-byte, including the file's trailing newline or lack of one.
- Memory line format: `- [YYYY-MM-DD][<scope>][expires:YYYY-MM-DD] text`, where scope is `user` | `project` | `tool:<name>`. New entries get today's date.
- Lesson line format: `- [YYYY-MM-DD][expires:YYYY-MM-DD] text (repo, repo)`. The expires tag is optional. Lessons added by hand carry no repo suffix.
- Lessons file heading: `# oh-my-captain lessons`. Sections: `## user` first, then `## tool:<name>` alphabetically. Only new sections are placed in order; existing sections are never re-sorted.
- Writes are atomic: a temp file in the same directory, then `os.replace`.
- Home is `$OMC_HOME` or `~/.oh-my-captain` (`omc.config.default_home()`).
- The theme is saved as `[app] theme = "<name>"` in `<home>/config.toml`, by a text-level edit that keeps comments.
- Commit at the end of each task. Never push.

## Review Focus

1. **A `memory.md` with headings, prose, blank lines and untagged multi-line bullets** (bike-trainer's real file). Deleting or editing one entry leaves every other byte unchanged. Test: Task 3 `test_preserves_unrelated_bytes`.
2. **The file changed on disk between load and edit** (a captain appended, or consolidation rewrote lessons). The edit aborts with `StaleEdit` and the UI reloads and notifies. Tests: Task 3 `test_stale_raw_raises` and Task 6 `test_stale_edit_notifies`.
3. **A folder with no `.oh-my-captain/`, or a missing global home.** Empty states, no traceback. Adding a memory or lesson creates the file. Tests: Task 2 `test_empty_context`, Task 3 `test_apply_edit_creates_file`, Task 5 `test_no_captain_data`.
4. **A malformed `config.toml`** (`ConfigError`). The Config view shows the error text and the rest of the app works. Tests: Task 2 `test_config_error_is_reported` and Task 5 `test_config_error_view`.
5. **Large data:** a `working_folder` with thousands of files, or an archive with thousands of rows. The listing is capped at 200 with a "+N more" count, and malformed archive lines are skipped. Test: Task 2 `test_working_folder_cap` and `test_archive_skips_bad_lines`.

---

### Task 1: Packaging and entry point

**Files:**
- Create:
  - `pyproject.toml`
  - `scripts/omc_app/__init__.py`
  - `scripts/omc_app/main.py`
  - `scripts/omc_app/defaults.toml`: a **symlink** to `../../skills/oh-my-captain/defaults.toml`.
- Test: `tests/test_app_packaging.py`

**Interfaces:**
- Produces:
  - `omc_app.main.run(argv: list[str] | None = None) -> int`. Args: positional `path` (default `.`) and `--home PATH`. If `path` is not a directory, it prints `omc: not a directory: <path>` to stderr and returns 2. Otherwise it builds `Context` (Task 2) and runs `OmcApp` (Task 5), importing `omc_app.app` lazily inside `run`.
  - `omc_app.DEFAULTS: Path = Path(__file__).with_name("defaults.toml")`.

`pyproject.toml`:
- `[project]`: name `oh-my-captain`, version `0.1.0`, `requires-python = ">=3.11"`, `dependencies = ["textual>=8.2,<9"]`.
- `[project.scripts]`: `omc = "omc_app.main:run_cli"`, where `run_cli()` calls `sys.exit(run())`.
- `[build-system]`: setuptools.
- `[tool.setuptools]`: `package-dir = {"" = "scripts"}`, `packages = ["omc", "omc_app"]`.
- `[tool.setuptools.package-data]`: `omc_app = ["defaults.toml"]`.

- [ ] **Step 1: Write failing tests**
  - `test_defaults_symlink_matches_skill`: `omc_app.DEFAULTS.resolve() == (repo/"skills/oh-my-captain/defaults.toml").resolve()`.
  - `test_not_a_directory_exits_2`: `run(["/nonexistent/x"]) == 2`, and stderr contains `not a directory`. This test must not need Textual.
  - `test_wheel_contains_packages_and_defaults`: skipped unless `shutil.which("uv")`. Run `uv build --wheel --out-dir <tmp>` and open the wheel with `zipfile`. Its names must include `omc/config.py`, `omc_app/main.py` and `omc_app/defaults.toml`. The `defaults.toml` bytes must equal the skill's file.
- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_app_packaging -v`. Expected: FAIL (`No module named omc_app`).
- [ ] **Step 3: Implement** the files above, with `ln -s ../../skills/oh-my-captain/defaults.toml scripts/omc_app/defaults.toml`. Add `build/`, `dist/`, `*.egg-info/` and `.venv/` to `.gitignore`.
- [ ] **Step 4: Run** the stdlib suite. Expected: PASS (the wheel test runs because uv is present).
- [ ] **Step 5: Commit** with message `omc app: packaging and entry point`.

### Task 2: Data loading (no Textual)

**Files:** Create `scripts/omc_app/data.py`. Test: `tests/test_app_data.py`, with a temp home and a temp folder built in `setUp`.

**Interfaces:**
- Consumes:
  - `omc.config.load_layers`, `resolve`, `ConfigError`, `default_home`;
  - `omc.discover.find_repos`, `herdr_pane_cwds`;
  - `omc.state.collect`, `load_state`;
  - `omc_app.DEFAULTS`.
- Produces:
  - `@dataclass(frozen=True) Context(home: Path, folder: Path)`, with properties:
    - `captain_dir = folder/".oh-my-captain"`;
    - `memory_path = captain_dir/"memory.md"`;
    - `repo_config = captain_dir/"config.toml"`;
    - `lessons_path = home/"memory"/"lessons.md"`;
    - `user_config = home/"config.toml"`;
    - `archive_path = home/"memory"/"archive.jsonl"`;
    - `has_captain_data -> bool`.
  - `@dataclass ConfigView(merged: dict | None, resolved: dict | None, error: str | None)`, and `load_config(ctx, today: date) -> ConfigView`. It passes the repo config only if that file exists.
  - `archive_rows(ctx) -> list[dict]`, newest first by `ingested_at`. Malformed JSON lines are skipped.
  - `@dataclass RepoStatus(repo: Path, total: int, pending: int)`, and `pending_by_repo(ctx, use_herdr: bool = True) -> tuple[list[RepoStatus], str | None]`. It uses the same repo set as `harvest.py status` (configured roots plus herdr pane cwds, excluding home), plus `ctx.folder` when it has captain data. A `ConfigError` returns `([], message)`.
  - `checklist_progress(text: str) -> tuple[int, int]`: (done, total) over lines matching `^\s*- \[([ xX])\]`.
  - `@dataclass Plan(name: str, path: Path, done: int, total: int, files: dict[str, Path])`. `files` maps `plan.md`, `checklist.md` and `workers.md` to the paths that exist.
  - `list_plans(ctx) -> list[Plan]`: `plans/v*` directories, sorted by numeric version, highest first (`v10` before `v9`).
  - `@dataclass FileInfo(name: str, size: int, mtime: float, is_dir: bool)`, and `list_working_folder(path: Path, cap: int = 200) -> tuple[list[FileInfo], int]`, which returns the entries (sorted by name) and the count left out.

- [ ] **Step 1: Write failing tests**
  - `test_empty_context`: home and folder both lack data. Then `has_captain_data is False`, `list_plans == []`, `archive_rows == []`, and `load_config(...).error is None`.
  - `test_config_error_is_reported`: the user config holds `harness = [`. Then `error` is a non-empty string and `merged is None`.
  - `test_config_merges_repo_override`: the repo config sets `[roles] coding = ["claude:small"]`. Then `resolved["roles"]["coding"][0]["model"] == "haiku"`.
  - `test_archive_skips_bad_lines`: 2 valid lines plus `not json`. Expect 2 rows, newest first.
  - `test_pending_counts`: one folder repo whose memory has 2 entries, one of them marked ingested in state. Expect `[RepoStatus(folder, 2, 1)]` with `use_herdr=False`.
  - `test_checklist_progress`: `"- [x] a\n  - [ ] b\n- [X] c\ntext"` gives `(2, 3)`.
  - `test_plans_sorted_numerically`: v2, v10, v9 come back in the order `["v10","v9","v2"]`, each with the files present.
  - `test_working_folder_cap`: 205 files with `cap=200` gives 200 entries and `5` left out.
- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_app_data -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `data.py`.
- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.
- [ ] **Step 5: Commit** with message `omc app: data loading`.

### Task 3: Span-preserving edits (no Textual)

**Files:** Create `scripts/omc_app/edit.py`. Test: `tests/test_app_edit.py`.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Span(start: int, end: int, raw: str, date: str | None, scope: str | None, expires: str | None, text: str, section: str | None)`.
    - `start`/`end` are line indexes, `end` exclusive.
    - `raw` is the span's lines joined with `\n`, without the final newline.
    - `section` is the text of the nearest preceding `## ` heading, or None.
    - Tags are parsed like `omc.memory._peel` (reuse it).
  - `parse_spans(text: str) -> list[Span]`. A span is a line starting with `- ` plus the immediately following non-blank lines that start with whitespace. A blank line or any other line ends it.
  - `format_memory_line(text: str, scope: str, date: str, expires: str | None = None) -> str`.
  - `format_lesson_line(text: str, date: str, expires: str | None = None) -> str`.
  - `rebuild(span: Span, text: str, scope: str | None, expires: str | None, kind: Literal["memory","lesson"]) -> str`:
    - keeps `span.date`;
    - for a memory, if the span had no date and `scope` and `expires` are both None, returns `- {text}` (stays untagged);
    - otherwise emits the full tag form. A missing date becomes today only when tags are added.
  - `class StaleEdit(Exception)`.
  - `delete_entry(text: str, raw: str) -> str`.
  - `replace_entry(text: str, raw: str, new_raw: str) -> str`.
  - `append_memory(text: str, line: str) -> str`: appends at the end. Adds a newline first if the text doesn't end with one, and always ends with a newline.
  - `add_lesson(text: str, section: str, line: str) -> str`:
    - appends at the end of `## {section}`, after that section's last span, before any trailing blank lines;
    - creates a missing section at its ordered position (`user` first, then `tool:*` alphabetically, judged against existing headings);
    - an empty `text` becomes the heading `# oh-my-captain lessons`.
  - `move_lesson(text: str, raw: str, section: str, new_line: str) -> str`: `delete_entry` then `add_lesson`.
  - All `raw`-taking functions raise `StaleEdit` unless `raw` occurs as a whole span exactly once in `parse_spans(text)`.
  - `apply_edit(path: Path, change: Callable[[str], str]) -> None`: reads the file fresh (`""` if missing), applies `change`, creates parent dirs, writes atomically.

- [ ] **Step 1: Write failing tests**, using a fixture string modelled on bike-trainer's `memory.md`: a `#` heading, prose, blank lines, untagged bullets, one bullet with two indented continuation lines, and tagged bullets.
  - `test_spans_include_continuations`: the continued bullet's `raw` has 3 lines. A blank line ends a span.
  - `test_preserves_unrelated_bytes`: `delete_entry` of the middle span. The result equals the original with exactly those lines removed. Run it once with and once without a trailing newline.
  - `test_replace_untagged_stays_untagged`: `rebuild(span,"new",None,None,"memory") == "- new"`.
  - `test_rebuild_keeps_date`: a span dated `2026-12-01`, rebuilt with expires `2027-01-01`, gives `- [2026-12-01][project][expires:2027-01-01] new`.
  - `test_stale_raw_raises`: deleting a raw that isn't present raises `StaleEdit`. So does a raw that appears twice.
  - `test_append_memory_no_trailing_newline`: `append_memory("- a", "- b") == "- a\n- b\n"`.
  - `test_add_lesson_existing_section`: the line lands after the section's last bullet, before the blank line and the next heading.
  - `test_add_lesson_new_section_ordered`: given sections `user`, `tool:codex` and `tool:zsh`, adding `tool:herdr` inserts it between codex and zsh. Other lines are unchanged.
  - `test_add_lesson_to_empty_file`: the result starts with `# oh-my-captain lessons\n\n## user\n- [`.
  - `test_existing_unsorted_sections_untouched`: a file ordered `tool:b`, `user` stays in that order after an add to `tool:b`.
  - `test_move_lesson`: the line leaves the old section and is last in the new one.
  - `test_apply_edit_creates_file`: a missing `<tmp>/x/.oh-my-captain/memory.md` with `append_memory` creates the dirs and the file. No temp files remain in the directory.
- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_app_edit -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `edit.py`.
- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.
- [ ] **Step 5: Commit** with message `omc app: span-preserving edits`.

### Task 4: Theme setting (no Textual)

**Files:** Create `scripts/omc_app/settings.py`. Test: `tests/test_app_settings.py`.

**Interfaces:**
- Produces:
  - `load_theme(user_config: Path) -> str | None`. Reads `[app].theme` with `tomllib`. Returns None if the file is missing, malformed, or has no theme.
  - `save_theme(user_config: Path, theme: str) -> None`. A text-level edit, written atomically:
    - replaces the `theme = …` line inside `[app]`;
    - or adds it right after the `[app]` header;
    - or appends `\n[app]\ntheme = "<theme>"\n`;
    - or creates the file.

- [ ] **Step 1: Write failing tests**
  - `test_save_preserves_comments`: a file with a comment, `[consolidate]` and `[harness.codex]`. After the save, every original line is still present and `load_theme(...) == "nord"`.
  - `test_save_replaces_existing`: saving twice leaves exactly one `theme =` line.
  - `test_save_creates_file`.
  - `test_config_cli_still_reads`: after the save, `config.main(["show","--home",tmp])` returns 0.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.
- [ ] **Step 5: Commit** with message `omc app: theme setting`.

### Task 5: App shell and read-only views (Textual)

**Files:**
- Create:
  - `scripts/omc_app/app.py`
  - `scripts/omc_app/views.py`
  - `scripts/omc_app/omc.tcss`, added to `package-data`.
- Test: `tests/test_app_ui.py`. Each class is decorated `@unittest.skipUnless(importlib.util.find_spec("textual"), "textual not installed")` and uses `unittest.IsolatedAsyncioTestCase` with `app.run_test(size=(120, 40))`.

**Interfaces:**
- Consumes: Tasks 2 and 4.
- Produces: `OmcApp(ctx: Context, today: date | None = None)`.
  - **Title:** `oh-my-captain — <folder name>`.
  - **Left:** a `Tree` with roots `Global` (Lessons, Config, Archive, Pending by repo) and `This folder` (Memory, Plans → one node per plan labelled `v9  ✓ 9/9`, Config override). Its children show counts. Selecting a node, by click or Enter, shows its view on the right (`ContentSwitcher`).
  - **Views:**
    - Config: a tree of `merged`, the resolved roles, and the `unknown_refs`/`error` line.
    - Archive: a `DataTable` (date, repo, scope, action, text) with an `Input` filter.
    - Pending: a `DataTable` (repo, total, pending), loaded in a thread worker.
    - Plan: a `TabbedContent` with a tab per file, plus "Working folder" (a `DataTable` with a "+N more" row).
    - Config override: a raw `TextArea(read_only=True)`, or "none".
    - Markdown views: `Markdown` rendered, or a read-only `TextArea` raw.
  - **Bindings:**
    - `q` quit;
    - `g`/`f` focus the Global/This folder subtree;
    - `m` toggle rendered/raw on the current Markdown view, with a header label showing `Rendered` or `Raw`; clicking the label also toggles it;
    - `r` reload all data;
    - `t` open the theme picker (Textual's built-in change-theme action);
    - `?` show a help screen listing the bindings.
  - **Theme:** on mount, if `load_theme(ctx.user_config)` names an available theme, apply it. When the theme changes, call `save_theme`.

- [ ] **Step 1: Write failing pilot tests**, using a temp home and folder seeded with lessons, an archive, one plan (`v1` with a 1/2 checklist) and a memory:
  - `test_tree_shows_sections`: the tree labels include `Lessons`, `Memory` and `v1  ✓ 1/2`.
  - `test_toggle_raw_rendered`: select `plan.md`. `m` shows a `TextArea` whose text equals the file. `m` again shows `Markdown`.
  - `test_mouse_selects_node`: `pilot.click` on the Archive node shows the archive table with the seeded row count.
  - `test_theme_saved`: set `app.theme = "nord"`, pause, and the user config contains `theme = "nord"`. A new app on the same home starts with `nord`.
  - `test_no_captain_data`: with an empty folder, the "This folder" view shows `no captain data`. No exception.
  - `test_config_error_view`: with a malformed user config, the Config view text contains `error`.
- [ ] **Step 2: Run** the full suite command. Expected: FAIL.
- [ ] **Step 3: Implement.** The layout follows the spec sketch. CSS and widget details are the implementer's call.
- [ ] **Step 4: Run** the full suite and the stdlib suite (the UI tests skip there). Expected: PASS.
- [ ] **Step 5: Commit** with message `omc app: shell and read-only views`.

### Task 6: Lessons and Memory editing views (Textual)

**Files:** Modify `scripts/omc_app/app.py` and `views.py`. Create `scripts/omc_app/forms.py`. Test: `tests/test_app_ui.py`.

**Interfaces:**
- Consumes:
  - Task 3: `parse_spans`, `rebuild`, `format_*`, `delete_entry`, `replace_entry`, `append_memory`, `add_lesson`, `move_lesson`, `apply_edit`, `StaleEdit`.
  - `Context` paths.
- Produces:
  - **The entries list.** The Lessons and Memory views are a `ListView` of spans, grouped under section or scope headers. Expired spans (`expires < today`) get the CSS class `expired` (dimmed). `m` switches to raw text.
  - **Bindings on the list:**
    - `a` add: `EntryForm` modal. For memory, the fields are text, scope (`user`/`project`/`tool:` plus a name) and expiry. For lessons, they are text, section (existing ones or a new `tool:<name>`) and expiry.
    - `e` edit: the same form, prefilled from the span. Its hint line says that editing a memory's text makes it a new entry for the next consolidation.
    - `d` delete: `ConfirmScreen` (`y`/`n`, plus clickable buttons).
    - `/` filter: an `Input` that filters by substring.
  - **Writes** go through `apply_edit` on `ctx.lessons_path` or `ctx.memory_path` only. On `StaleEdit`, the app reloads the view and calls `notify("File changed on disk; reloaded. Try again.", severity="warning")`.
  - **Expiry input:** empty, or a valid `YYYY-MM-DD`. Anything else shows a validation message and doesn't submit.

- [ ] **Step 1: Write failing pilot tests**
  - `test_add_memory_creates_file`: in a folder without `.oh-my-captain`, select Memory, press `a`, type the text, pick `project` and submit. The file equals `- [<today>][project] <text>\n`.
  - `test_delete_memory_confirm`: delete the 2nd of 3 entries with `y`. The file equals the original minus those lines. With `n`, it is unchanged.
  - `test_edit_lesson_moves_section`: edit a lesson and pick another section. It is gone from the old section and last in the new one. The lessons file is the only file whose mtime changed. Snapshot home and folder mtimes before and after.
  - `test_stale_edit_notifies`: load, then append a line to `memory.md` outside the app that changes the target's raw (rewrite the target text). Then delete in the app. The file keeps the outside change, and a warning notification is present.
  - `test_expired_dimmed`: an entry with `expires:2026-01-01` and `today=2026-12-26` has the class `expired`.
  - `test_bad_expiry_rejected`: the expiry `2026-13-40` doesn't submit and the file is unchanged.
- [ ] **Step 2: Run** the full suite. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** both suites. Expected: PASS.
- [ ] **Step 5: Commit** with message `omc app: edit lessons and memories`.

### Task 7: Installer step and README

**Files:** Modify `scripts/install.py`, `tests/test_install.py` and `README.md`.

**Interfaces:**
- Produces:
  - **`Action`:** gains the field `command: list[str] | None = None`. New kind `"command"`: `apply` runs it via an injectable runner, `apply(actions, confirm, run=subprocess.run)`. If the command fails, it prints `failed: <cmd> (exit N)` and carries on.
  - **`plan_actions(home_dir, repo, which=shutil.which)`** appends, last:
    - With `which("uv")`: `Action("command", repo, None, "Install the omc terminal app (browse and curate captain data): uv tool install --reinstall --editable <repo>", command=["uv","tool","install","--reinstall","--editable",str(repo)])`.
    - Without uv: `Action("note", …)` whose text includes `uv is not installed`, `brew install uv`, `curl -LsSf https://astral.sh/uv/install.sh | sh` and "then re-run this installer".
  - Confirmation, `--yes` and EOF-as-No behave as they do today.
  - Before relying on `--reinstall --editable` for both fresh and existing installs, check it in Step 3 against a throwaway `UV_TOOL_DIR`. Adjust the flags if needed and record the result in the report.
  - **README:** a new "Terminal app (omc)" section covering:
    - what it shows and edits;
    - install via the installer, or `uv tool install git+https://github.com/lucavgobbi/oh-my-captain` for Claude-plugin-from-GitHub users;
    - updates (`git pull`, or `uv tool upgrade oh-my-captain`);
    - uninstall (`uv tool uninstall oh-my-captain`);
    - the key bindings and themes;
    - the note that the app and plugin may update separately.
  - Also add the full-suite test command to Development.

- [ ] **Step 1: Write failing tests**
  - `test_app_step_with_uv`: `which=lambda _: "/x/uv"` yields a last action of kind `command` with the exact argv.
  - `test_app_step_without_uv`: `which=lambda _: None` yields a last action of kind `note` containing `brew install uv`.
  - `test_command_declined_not_run`: `confirm=lambda _: False` means the runner is never called.
  - `test_command_failure_continues`: a runner returning `returncode=1` prints `failed:` and doesn't raise.
- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_install -v`. Expected: FAIL.
- [ ] **Step 3: Implement**, and do the uv flag check.
- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.
- [ ] **Step 5: Commit** with message `Installer: optional omc app step; README`.

### Task 8: Real install and hands-on check (with the user)

- [ ] **Step 1:** Run `python3 scripts/install.py`. The user approves the `omc` step. Check that `command -v omc` prints a path.
- [ ] **Step 2:** In a herdr pane, run `omc ~/_desenv/bike-trainer`. Confirm:
  - the tree, the plans' progress and the raw/rendered toggle work;
  - mouse clicks work;
  - picking a theme survives a restart.
- [ ] **Step 3:** The user decides whether to try a real edit (add then delete a test memory in bike-trainer) and checks `git diff` in that repo shows nothing left over.
