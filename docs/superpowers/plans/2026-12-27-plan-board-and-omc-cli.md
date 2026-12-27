# Plan board and single `omc` command Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `scripts/config.py`, `scripts/harvest.py` and the `omc` app entry with one `omc` command; add `omc board` with JSON plan state (`checklist.json`, `workers.json`), a repo registry, and board/tree/dependency views with live refresh in `omc tui`.

**Architecture:** All non-UI code lives in the stdlib-only package `scripts/omc/`:
- `cli.py` dispatches subcommands;
- `board.py` owns the plan files: locking, `rev`, validation;
- `registry.py` owns `repos.json`;
- `discover.py` merges the repo sources.

The Textual app (`scripts/omc_app/`) reads through `omc_app/board_data.py` and writes `ignored` only through `omc.board`. The skills call the installed `omc`.

**Tech Stack:** Python ≥ 3.11 stdlib (`argparse`, `json`, `fcntl`), Textual 8.x (app only), uv (install), unittest.

**Spec:** `docs/superpowers/specs/2026-12-27-plan-board-and-omc-cli-design.md`

## Global Constraints

- Python ≥ 3.11. `scripts/omc/` and every subcommand except `tui` are stdlib-only. Textual is imported only inside the `tui` path.
- Statuses: exactly `new`, `in-progress`, `needs-you`, `done`. Meaningful tags: `blocked`, `task`. Any other tag is allowed.
- Files carry `"schema": 1` and a `rev` integer, incremented on every write.
- Writes: exclusive `fcntl.flock` on a sibling `<file>.lock`, re-read, apply one change, write a temp file and `os.replace`.
- `omc board` never sets or changes `ignored`. Only the app does, and only with a matching `rev`.
- The registry is `<home>/repos.json`, where `<home>` is `$OMC_HOME` or `~/.oh-my-captain` (`omc.config.default_home()`).
- `omc --version` prints `omc <version> (cli 1)`. `CLI_PROTOCOL = 1`.
- Package version → `0.2.0` in `pyproject.toml` and `.claude-plugin/plugin.json`.
- Subcommand names win over folder names. `omc tui <path>` opens any folder.
- Old `.md` files are never deleted or rewritten.
- Tests: stdlib suite `PYTHONPATH=scripts python3 -m unittest discover -s tests -v`. Full suite: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest discover -s tests -v`.

## Review Focus

1. **A hand-edited or corrupt `checklist.json` / `workers.json`** (invalid JSON, missing keys, wrong types):
   - `omc board` exits 2 with `board error: <file>: <reason>`;
   - the app shows that plan as `(unreadable)` instead of crashing.
   - Tests: Task 2 (`test_corrupt_file_raises`), Task 6 (`test_unreadable_plan_skipped_with_flag`).
2. **Two `omc board` processes writing the same plan at once** (parallel workers or captains): no lost update.
   - Test: Task 2 (`test_concurrent_adds_keep_all_items`), using `multiprocessing`.
3. **A registered repo whose folder was deleted or moved:**
   - listed greyed out, contributes no items;
   - never removed from `repos.json`, never crashes.
   - Tests: Task 4 (`test_missing_folder_kept_and_flagged`), Task 6.
4. **An ignored item named in another item's `waits_on`:** the waiter is not waiting, and can go `done`.
   - Test: Task 2 (`test_ignored_dependency_does_not_block`).
5. **`omc board` on a plan that was never `init`-ed, or an unknown item id or worker name:** exits 2 with a message naming the fix (`run: omc board init --plan v3 --title ...`), and creates no file.
   - Test: Task 4 (`test_cli_without_init_exits_2`).

---

### Task 1: One `omc` command (config, harvest, tui, --version)

**Files:**
- Create: `scripts/omc/cli.py`, `scripts/omc/__main__.py`, `scripts/omc/cli_config.py`, `scripts/omc/cli_harvest.py`
- Create symlink: `scripts/omc/defaults.toml` → `../../skills/oh-my-captain/defaults.toml`
- Modify: `scripts/omc/__init__.py`, `scripts/omc_app/__init__.py`, `scripts/omc_app/main.py`, `pyproject.toml`, `.claude-plugin/plugin.json`
- Delete: `scripts/config.py`, `scripts/harvest.py`
- Test: `tests/test_cli.py` (new); `tests/test_config.py`, `tests/test_harvest.py`, `tests/test_app_packaging.py` (switch their CLI calls)

**Interfaces:**
- Produces:
  - `omc.DEFAULTS: Path`. This is the packaged `omc/defaults.toml`. `omc_app.DEFAULTS` re-exports it.
  - `omc.CLI_PROTOCOL = 1`.
  - `omc.cli.main(argv: list[str] | None = None) -> int`.
  - `omc.cli.run() -> None`, the console entry, which calls `sys.exit(main())`.
  - `omc.cli_config.register(sub: argparse._SubParsersAction) -> None`.
  - `omc.cli_harvest.register(sub) -> None`.
  - `omc_app.main.run(argv)` keeps its current behaviour, and is what `omc tui` calls.
  - `[project.scripts] omc = "omc.cli:run"`; add `omc = ["defaults.toml"]` to package-data.

- [ ] **Step 1: Write the failing tests** in `tests/test_cli.py`. Each runs `[sys.executable, "-m", "omc", ...]` with `env=PYTHONPATH=<repo>/scripts`:
  - `test_version`: stdout matches `r"^omc \S+ \(cli 1\)$"`, exit 0.
  - `test_config_show_matches_old_shape`: `omc config show --home H --repo R` prints JSON with keys `merged` and `resolved`.
  - `test_harvest_status_runs`: `omc harvest status --home H --roots R --no-herdr` exits 0.
  - `test_bare_path_routes_to_tui`: `omc.cli.route(["/nonexistent/x"])` returns `("tui", ["/nonexistent/x"])`.
  - `test_subcommand_beats_folder`: route `["board", "x"]` returns `("board", ["x"])`, even when cwd holds a folder named `board`.
  - `test_no_args_routes_to_tui`: route `[]` returns `("tui", [])`.
  - `test_tui_without_textual_message`: with `textual` patched unimportable, `main(["tui", "."])` returns 2, and stderr says `omc tui needs Textual; run setup`.

  Then repoint every existing `CONFIG_SCRIPT` / `harvest.py` subprocess call in `tests/test_config.py` and `tests/test_harvest.py` to `[sys.executable, "-m", "omc", "config"|"harvest", ...]`. The assertions stay the same. That proves flags, output and exit codes are unchanged.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_cli tests.test_config tests.test_harvest -v`. Expected: FAIL (`No module named omc.__main__`).

- [ ] **Step 3: Implement.**
  - Move the bodies of `scripts/config.py` and `scripts/harvest.py` into `cli_config.register` / `cli_harvest.register`: same parsers, same `func`s, `DEFAULTS` = `omc.DEFAULTS`.
  - Add `omc.cli.route(argv) -> tuple[str, list[str]]`. The first token is the command if it's one of `tui`, `config`, `harvest`, `board`. A first token of `--version` is handled by `main`. Anything else (empty, a path, `--home`) goes to `tui` with the argv unchanged.
  - `main` catches `ConfigError` and prints `config error: …` with exit 2, as both old scripts did.
  - `tui` imports `omc_app.main` lazily. On `ImportError` it prints the message above and returns 2.
  - `--version` reads `importlib.metadata.version("oh-my-captain")`, falling back to `"dev"`.
  - Delete the two old scripts.
  - Bump the version to `0.2.0` in both manifests.
  - `test_layout.py` is untouched here: the skills keep their old text until Task 9.

- [ ] **Step 4: Run** the stdlib suite. Expected: all pass. `test_wheel_contains_packages_and_defaults` should also assert `omc/defaults.toml` and `omc/cli.py` are in the wheel; add those two asserts.

- [ ] **Step 5: Commit** `omc: single command with config, harvest, tui subcommands`.

### Task 2: Board store: items, locking, `rev`, rules

**Files:**
- Create: `scripts/omc/board.py`
- Test: `tests/test_board.py`

**Interfaces:**
- Produces (all in `omc.board`; `now` is an ISO-seconds string, injected for tests):
  - Constants: `STATUSES = ("new", "in-progress", "needs-you", "done")`, `ATTENTION_TAGS = ("blocked", "task")`.
  - `class BoardError(Exception)`, and `class StaleRevision(BoardError)`.
  - `plan_dir(repo: Path, plan: str) -> Path`, which returns `repo/.oh-my-captain/plans/<plan>`.
  - `read_checklist(d: Path) -> dict` and `read_workers(d: Path) -> dict`. They validate shape and raise `BoardError(f"{path}: {reason}")`.
  - `init(d: Path, plan: str, title: str, now: str) -> dict`. Creates both files if missing (`rev: 1`, `finished: false`, `created: now[:10]`) and returns the checklist. Idempotent: if the files exist, it returns them unchanged.
  - `add_item(d, title, now, status="new", tags=(), waits_on=(), note="") -> dict`
  - `set_item(d, item_id: int, now, *, status=None, add_tags=(), remove_tags=(), waits_on: list[int] | None = None, note=None, title=None) -> dict`
  - `set_ignored(d, item_id: int, ignored: bool, expect_rev: int, now) -> dict`
  - `waiting_on(checklist: dict, item: dict) -> list[int]`: the ids in `waits_on` whose item is neither `done` nor ignored.
  - `_mutate(path: Path, fn: Callable[[dict], T], expect_rev: int | None = None) -> T`: locks, reads, checks `rev`, applies `fn`, bumps `rev` and `updated`, writes atomically. `fn` raises `BoardError` to abort without writing.

- [ ] **Step 1: Write the failing tests** in `tests/test_board.py`, in a temp repo:
  - `test_init_creates_both_files`: `schema == 1`, `rev == 1`, `items == []`, `workers == []`, `finished is False`.
  - `test_init_idempotent`: a second `init` leaves the `rev` unchanged.
  - `test_add_item_ids_increment_never_reused`: ids are 1, 2, 3; the ids keep counting from `max(existing) + 1` via a stored `next_id`.
  - `test_needs_you_requires_attention_tag_and_note`: `status="needs-you"` without `blocked`/`task` raises `BoardError`. With a tag but `note=""`, it raises. With both, it succeeds.
  - `test_leaving_needs_you_drops_attention_tags_keeps_note`: other tags survive.
  - `test_waits_on_unknown_and_cycle_refused`: `waits_on=[99]` raises; 1→2 then 2→1 raises.
  - `test_done_refused_while_waiting`.
  - `test_in_progress_allowed_while_waiting`.
  - `test_done_sets_done_at_and_leaving_done_clears_it`.
  - `test_ignored_dependency_does_not_block`: item 2 waits on 1; `set_ignored(1, True, rev)`; `waiting_on(2) == []`; item 2 can go `done`.
  - `test_set_item_on_ignored_refused`: message is exactly `item 1 was ignored by the user: skip it`.
  - `test_set_item_never_changes_ignored`: after `set_ignored`, `set_item` on another item keeps item 1's `ignored is True` and its `ignored_at`.
  - `test_set_ignored_stale_rev_raises`: `StaleRevision`; the file is unchanged.
  - `test_unignore_restores_status`: the status is untouched throughout, and `ignored_at` goes back to `None`.
  - `test_tags_additive_and_untag`.
  - `test_waits_on_replace_and_clear`: `[]` clears the list.
  - `test_rev_increments_each_write`.
  - `test_corrupt_file_raises`: for invalid JSON, a missing `items` key, or `items` not a list, `read_checklist` raises `BoardError` whose message contains the path.
  - `test_concurrent_adds_keep_all_items`: 4 `multiprocessing` processes × 10 `add_item` calls give 40 unique ids.
  - `test_atomic_write_leaves_no_tmp`.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_board -v`. Expected: FAIL (`No module named omc.board`).

- [ ] **Step 3: Implement `omc/board.py`** to the interfaces and the spec's data format.
  - Item keys: `id`, `title`, `status`, `tags`, `waits_on`, `note`, `ignored`, `ignored_at`, `done_at`, `updated`.
  - Checklist keys: `schema`, `plan`, `title`, `finished`, `created`, `updated`, `rev`, `next_id`, `items`.
  - JSON is written with `indent=2`.
  - Cycle check: DFS over `waits_on` from the changed item.

- [ ] **Step 4: Run** the test module. Expected: PASS.

- [ ] **Step 5: Commit** `board: checklist store with locking, rev and rules`.

### Task 3: Board store: workers and finish

**Files:**
- Modify: `scripts/omc/board.py`
- Test: `tests/test_board.py`

**Interfaces:**
- Consumes: `_mutate`, `read_checklist`, `read_workers`, `BoardError` from Task 2.
- Produces:
  - `add_worker(d, name, now, *, role, harness, model, effort="default", kind="subagent", where="", session="", items=()) -> dict`
  - `set_worker(d, name, now, *, state=None, items=(), outcome=None, where=None) -> dict`
  - `finish(d, now) -> dict`
  - `active_workers(workers: dict, item_id: int) -> list[dict]`
  - `WORKER_STATES = ("active", "done", "failed", "cancelled")`
  - `KINDS = ("herdr", "subagent")`

- [ ] **Step 1: Write the failing tests:**
  - `test_add_worker_defaults_active_and_started`.
  - `test_duplicate_worker_name_refused`.
  - `test_worker_items_accumulate_and_must_exist`: an unknown item id raises.
  - `test_done_refused_while_active_worker_lists_item`: the message names the worker. After `set_worker(state="done")`, `done` succeeds.
  - `test_worker_done_while_item_in_progress_allowed`.
  - `test_finish_refused_with_open_items_lists_them`: the message contains each open id and title. Ignored and `done` items don't count.
  - `test_finish_sets_finished`.
  - `test_unknown_worker_name_raises`.
  - `test_bad_state_or_kind_refused`.

- [ ] **Step 2: Run** the test module. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - Worker keys follow the spec: `name`, `role`, `harness`, `model`, `effort`, `kind`, `where`, `session`, `items`, `state`, `outcome`, `started`, `updated`.
  - The "done while active worker" rule reads `workers.json` inside the checklist's `_mutate` callback. Lock order is always checklist then workers.

- [ ] **Step 4: Run** the tests. Expected: PASS.

- [ ] **Step 5: Commit** `board: workers and finish`.

### Task 4: Registry and the `omc board` subcommand

**Files:**
- Create: `scripts/omc/registry.py`, `scripts/omc/cli_board.py`
- Modify: `scripts/omc/cli.py`
- Test: `tests/test_registry.py`, `tests/test_cli_board.py`

**Interfaces:**
- Consumes: everything from Tasks 2 and 3; `omc.config.default_home()`.
- Produces:
  - `omc.registry`:
    - `register(home: Path, repo: Path, today: str) -> None`: a locked write; resolves the path; updates `last_seen`.
    - `@dataclass(frozen=True) class RegisteredRepo: path: Path; last_seen: str; exists: bool`
    - `load(home: Path) -> list[RegisteredRepo]`: a missing or corrupt file gives `[]`, and a corrupt file also emits a warning to stderr.
  - `omc.cli_board.register(sub) -> None`.
  - Subcommands:
    - `init --plan --title`
    - `item add|set|list`
    - `worker add|set`
    - `finish`
    - `show`
  - Flags exactly as in the spec's `omc board` table.
  - Common flags: `--repo` (default `.`), `--home`, `--plan` (required).
  - `--tag` and `--untag` are repeatable; `--item` is repeatable; `--waits-on` takes comma-separated ints, and `""` means clear.
  - Output is the resulting item, worker or summary as JSON on stdout.
  - Exit codes: `BoardError` gives 2 with `board error: <msg>`; argparse errors keep argparse's own.

- [ ] **Step 1: Write the failing tests.** Registry:
  - `test_register_creates_and_updates_last_seen`.
  - `test_register_dedupes_resolved_paths`.
  - `test_missing_folder_kept_and_flagged`: `exists is False`, and it's still in the file after another `register`.
  - `test_corrupt_registry_loads_empty`.

  CLI, via `python -m omc board ...`:
  - `test_cli_init_registers_repo`.
  - `test_cli_item_add_prints_id`.
  - `test_cli_item_set_needs_you_requires_note`: exit 2, stderr starts with `board error:`.
  - `test_cli_without_init_exits_2`: stderr contains `run: omc board init --plan v3 --title`, and no files are created.
  - `test_cli_has_no_ignore_flag`: `item set 1 --ignored` is an argparse error.
  - `test_cli_item_list_shows_waiting_and_ignored`.
  - `test_cli_show_summary`: one JSON object with `plan`, `title`, `finished`, `items` (each with a derived `waiting`), and `workers`.
  - `test_cli_every_write_registers`.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_registry tests.test_cli_board -v`. Expected: FAIL.

- [ ] **Step 3: Implement.**
  - Every write subcommand calls `registry.register(home, repo, today)` after a successful write. `init` registers too.
  - Before any operation other than `init`, check that `checklist.json` exists. If it doesn't, raise `BoardError` with the `run: omc board init …` hint.
  - `now` is `datetime.now().isoformat(timespec="seconds")`.
  - Wire `board` into `cli.route`.

- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.

- [ ] **Step 5: Commit** `omc board: CLI and repo registry`.

### Task 5: Harvest and discovery read the new files

**Files:**
- Modify: `scripts/omc/discover.py`, `scripts/omc/state.py`, `scripts/omc/memory.py`, `scripts/omc/cli_harvest.py`, `scripts/omc_app/data.py` (`_repos`)
- Test: `tests/test_harvest.py`, `tests/test_discover.py`

**Interfaces:**
- Consumes: `omc.registry.load`; `omc.board.read_checklist` / `read_workers`.
- Produces:
  - `omc.discover.all_repos(home: Path, roots: list[Path], use_herdr: bool, extra: Iterable[Path] = ()) -> list[Path]`. The result is roots ∪ herdr ∪ registry entries that still exist ∪ `extra`, excluding `home`, sorted and deduped by resolved path.
  - `omc.memory.worker_entries(workers: dict, checklist: dict, repo: str, source: str) -> list[Entry]`.

- [ ] **Step 1: Write the failing tests:**
  - `test_all_repos_includes_registry_outside_roots`.
  - `test_all_repos_skips_missing_registry_paths`.
  - `test_collect_prefers_workers_md_when_both_exist`: the ids equal those from md only.
  - `test_collect_json_workers_only_when_finished`: an unfinished plan yields 0 worker entries; after `finish`, one entry per worker.
  - `test_worker_entry_text_format`: exactly `"rv | review | claude haiku default | Review round 2; Push | LGTM, 2 accepted"`. That is `name | role | harness model effort | item titles joined "; " | outcome`.
  - `test_harvest_cli_uses_registry`: `omc harvest status --home H --roots EMPTY --no-herdr` lists a registered repo.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_harvest tests.test_discover -v`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - `state.collect` reads `workers.md` if present. Otherwise it reads `workers.json` + `checklist.json`, only when `finished`; a `BoardError` there skips the plan.
  - `cli_harvest._repos` and `omc_app.data._repos` both call `all_repos`. The app passes `extra=[ctx.folder]` when it has captain data.

- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.

- [ ] **Step 5: Commit** `harvest: read workers.json for finished plans; registry in discovery`.

### Task 6: App data layer for boards

**Files:**
- Create: `scripts/omc_app/board_data.py`
- Modify: `scripts/omc_app/data.py` (`Plan`, `list_plans`)
- Test: `tests/test_app_board_data.py` (stdlib-only; no Textual import)

**Interfaces:**
- Consumes: `omc.board` readers and `waiting_on`; `omc.discover.all_repos`; `omc.registry.load`.
- Produces:
  - `@dataclass(frozen=True) class WorkerRef: name: str; harness: str; model: str; role: str; state: str`
  - `@dataclass(frozen=True) class BoardItem`, with these fields:
    - `repo: Path`, `plan: str`, `id: int`, `title: str`;
    - `status: str`, `tags: tuple[str, ...]`, `note: str`, `ignored: bool`;
    - `waiting: tuple[int, ...]`, `waited_by: tuple[int, ...]`;
    - `workers: tuple[WorkerRef, ...]`;
    - `done_at: str | None`, `ignored_at: str | None`.
  - `@dataclass(frozen=True) class PlanState`, with these fields:
    - `repo: Path`, `plan: str`, `title: str`, `finished: bool`;
    - `rev: int`, `counts: dict[str, int]`, `needs_you: int`;
    - `unreadable: str | None`.
  - `@dataclass class BoardData: plans: list[PlanState]; items: list[BoardItem]`
  - `column_of(item: BoardItem) -> str`: an ignored item goes to `"done"`; otherwise its status.
  - `in_done_window(item: BoardItem, today: date, days: int = 7) -> bool`: uses `ignored_at` if ignored, else `done_at`.
  - `load_board(repos: list[Path], *, include_finished: bool = False) -> BoardData`.
  - `filter_items(data: BoardData, repo: Path | None, plan: str | None) -> list[BoardItem]`.
  - `watch_paths(repos: list[Path], home: Path) -> list[Path]`: every `checklist.json` / `workers.json` under `plans/v*/`, plus `home/repos.json`.
  - `fingerprint(paths: list[Path]) -> tuple`: `(path, mtime_ns, size)`, or `(path, None, None)` if the file is missing.
  - `Plan` gains `counts: dict[str, int] | None`, which is `None` for md-only plans.

- [ ] **Step 1: Write the failing tests**, building fixtures through `omc.board` calls:
  - `test_load_board_items_with_workers_and_waiting`.
  - `test_finished_plans_excluded_by_default`.
  - `test_md_only_plans_not_on_board`.
  - `test_unreadable_plan_skipped_with_flag`: corrupt JSON gives a `PlanState.unreadable` holding the message, and no items.
  - `test_column_of_ignored_is_done`.
  - `test_ignored_needs_you_not_counted`: `needs_you == 0`.
  - `test_in_done_window_7_days`: done 7 days ago is in; 8 days ago is out.
  - `test_filter_by_repo_and_plan`.
  - `test_fingerprint_changes_on_write`.
  - `test_list_plans_counts_from_json`: `counts == {"new": 1, "in-progress": 0, "needs-you": 1, "done": 2}`.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_app_board_data -v`. Expected: FAIL.

- [ ] **Step 3: Implement** to the interfaces.

- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.

- [ ] **Step 5: Commit** `omc app: board data layer`.

### Task 7: Board and tree views, item detail, ignore

**Files:**
- Create: `scripts/omc_app/board_view.py`
- Modify: `scripts/omc_app/app.py`, `scripts/omc_app/omc.tcss`
- Test: `tests/test_app_board_ui.py` (skipped without Textual, like `test_app_ui.py`)

**Interfaces:**
- Consumes: Task 6's `board_data` API, and `omc.board.set_ignored` / `StaleRevision`; `ConfirmScreen` from `omc_app/forms.py`.
- Produces: `class BoardView(Vertical)`, with:
  - `scope: str`, either `"repo"` or `"all"`;
  - `mode: str`, one of `"board"`, `"tree"`, `"deps"`;
  - `refresh_data(ctx, today, use_herdr)`, the same hook as other views;
  - `selected_item() -> BoardItem | None`.
- App tree nodes:
  - Global gets `Board (all repos) · N need you`, with data `"view-board-all"`.
  - This folder gets `Board`, with data `"view-board-repo"`. It's present only when the folder has captain data.
  - Plan lines show `v3  ! 2 · ● 1 · ○ 2 · ✓ 4` (needs-you, in-progress, new, done) when `counts` is set. Otherwise they keep today's `✓ d/t`.
- Keys:
  - `v` cycles board → tree → deps;
  - `i` ignores or un-ignores the selected item, after confirmation;
  - `/` focuses the filter bar.
- Filter bar: a `Select` for the plan; plus a `Select` for the repo in the all-repos scope. Both include "any".

- [ ] **Step 1: Write the failing tests** with `app.run_test()`, a seeded temp repo (and a second repo registered in `home/repos.json`), and `today` injected:
  - `test_board_columns_order_and_counts`: column headers read `Needs you (1)`, `New (1)`, `In progress (1)`, `Done (1)`.
  - `test_needs_you_card_shows_tag_and_note`.
  - `test_card_shows_active_worker`: harness and model are visible.
  - `test_badge_when_unfiltered_hidden_when_plan_filtered`: `folder · v3` text present, then absent.
  - `test_all_repos_includes_second_repo`.
  - `test_done_older_than_7_days_hidden`.
  - `test_tree_mode_groups`: by status for the repo scope; by plan, then status, for the all-repos scope.
  - `test_ignore_moves_card_to_done_with_label`: press `i`, confirm; the item's `ignored` is `true` on disk, and the card shows `ignored`.
  - `test_ignore_stale_rev_reloads_and_notifies`: bump `rev` on disk between load and confirm; the file's `ignored` is unchanged, and a notification asks to retry.
  - `test_plan_node_label_uses_counts`.

- [ ] **Step 2: Run** `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest tests.test_app_board_ui -v`. Expected: FAIL.

- [ ] **Step 3: Implement.**
  - **Board:** four `VerticalScroll` columns of focusable card `Static`s. Done shows only `in_done_window` items, collapsed to one line per plan, which expands on select.
  - **Tree:** a Textual `Tree`, with workers as child leaves.
  - **Item detail:** shown below the board when a card is focused. It includes the note, tags, waits on / waited by (titles), and workers.
  - **Existing tree:** keep the current `t` theme binding, and add the new nodes to `_build_tree`.
  - **Bar:** show `[v] board·tree·deps  [i] ignore  [/] filter` in the top bar.

- [ ] **Step 4: Run** the full suite. Expected: PASS.

- [ ] **Step 5: Commit** `omc app: board and tree views with ignore`.

### Task 8: Dependency view and live refresh

**Files:**
- Modify: `scripts/omc_app/board_view.py`, `scripts/omc_app/app.py`
- Test: `tests/test_app_board_ui.py`

**Interfaces:**
- Consumes: `BoardView`, `fingerprint`, `watch_paths`.
- Produces:
  - `deps_lanes(items: list[BoardItem]) -> list[tuple[str, list[list[BoardItem]]]]`, a pure function in `board_data.py` with a stdlib test. For each plan, it returns `(label, columns)`, where column k holds the items whose longest `waits_on` chain is k.
  - `OmcApp.REFRESH_SECONDS = 2.0`.

- [ ] **Step 1: Write the failing tests:**
  - stdlib `test_deps_lanes_layers`: a chain 1→2→3 plus 4→3 gives columns `[[1, 4], [2], [3]]`. Ignored items stay in place, marked.
  - UI `test_deps_mode_shows_one_lane_per_plan`.
  - UI `test_live_refresh_picks_up_external_write`: `omc.board.set_item` writes from outside the app; after `await pilot.pause(2.5)` the card has moved column, without pressing `r`.
  - UI `test_refresh_held_while_confirm_open`: open the ignore confirmation, write externally, wait; the screen stack is unchanged. After cancel, the refresh applies.
  - UI `test_refresh_keeps_selection`.

- [ ] **Step 2: Run** the board UI tests and `tests.test_app_board_data`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - **Lanes:** render with `Static` + Rich `Text`, coloured by status. Collapse leading runs of done items into `[✓ … n]`.
  - **Refresh:** in `on_mount`, `set_interval(REFRESH_SECONDS, self._poll)`. `_poll` compares `fingerprint(watch_paths(...))` and, if it changed and `len(self.screen_stack) == 1`, calls `reload_all()`.
  - **Markdown and memory views:** these keep their manual `r` and aren't refreshed by the poll.

- [ ] **Step 4: Run** the full suite. Expected: PASS.

- [ ] **Step 5: Commit** `omc app: dependency lanes and live refresh`.

### Task 9: Skills, conversion guide, installer

**Files:**
- Modify: `skills/oh-my-captain/SKILL.md`, `skills/consolidate/SKILL.md`, `scripts/install.py`
- Create: `skills/oh-my-captain/convert.md`
- Test: `tests/test_layout.py`, `tests/test_install.py`

**Interfaces:**
- Consumes: the CLI surface from Tasks 1 and 4 (exact flags).

- [ ] **Step 1: Update the tests first.**
  - `test_captain_skill_content`:
    - needles: `omc config show`, `omc board init`, `omc board item add`, `omc board worker add`, `omc board finish`, `needs-you`, `ignored`, `command -v omc`, `cli 1`, `convert.md`, `lessons.md`, `[tool:`;
    - banned: `config.py`, `harvest.py`, `workers.md` as a file to write (allowed only inside `convert.md`).
  - `test_consolidate_skill`: needles are `omc harvest scan`, `omc harvest commit`, `command -v omc`.
  - New `test_convert_guide`: mentions `checklist.md`, `workers.md`, `omc board`, and `never delete`.
  - `test_install.py`:
    - `test_app_step_with_uv`: the step's description says it's required and no longer says optional.
    - `test_app_step_without_uv`: the note says uv is required, and setup is incomplete until `omc` is installed.

- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_layout tests.test_install -v`. Expected: FAIL.

- [ ] **Step 3: Rewrite the skill text per the spec's "The skills" section.**
  - **Startup check (both skills):** run `command -v omc` and then `omc --version`.
    - If `omc` is missing: tell the user to run setup (`python3 scripts/install.py` in a clone, or `uv tool install git+https://github.com/lucavgobbi/oh-my-captain`), and stop.
    - If `(cli N)` with N < 1: tell the user to update (`git pull` or `uv tool upgrade oh-my-captain`), and stop.
  - **Captain tracing:** replace the `workers.md` / `checklist.md` sections with when to call each `omc board` subcommand, the ignored-means-skip rule (stop and cancel active workers on ignored items), and "set needs-you with tag and note before stopping for the user".
  - **Resume:** run `omc board show`. If the plan has only Markdown, follow `convert.md` first.
  - **`convert.md`:** the spec's Conversion steps, verbatim in intent.
  - **Installer:** the uv step's copy becomes required. The behaviour is otherwise the same, and plugin cache users still get the GitHub command.

- [ ] **Step 4: Run** the stdlib suite. Expected: PASS.

- [ ] **Step 5: Commit** `skills: use omc board; conversion guide; omc required`.

### Task 10: README and screenshots

**Files:**
- Modify: `README.md`, `docs/images/make_screenshots.py`
- Create: `docs/images/omc-board.svg`, `docs/images/omc-board-all.svg`, `docs/images/omc-deps.svg` (generated)

- [ ] **Step 1: Update the README.**
  - Requirements: uv is required.
  - Install: the `omc` step is required.
  - Every `python3 scripts/config.py` / `harvest.py` becomes `omc config` / `omc harvest`.
  - "What it leaves in the repo": `checklist.json` / `workers.json` with short examples and the status and tag meanings.
  - The `omc` section: the Board nodes, the three modes, the filters, `i` ignore, live refresh, and keys `v` `i` `/`.
  - New subsection "omc board" with the command table.
  - Development: test commands are unchanged.
  - Layout: drop `config.py` and `harvest.py`, add `omc/cli*.py`, `board.py`, `registry.py`.

- [ ] **Step 2: Extend `make_screenshots.py`.** Seed three demo repos through `omc.board` (made-up names, as with the existing demo data), registered in the demo home. Capture board (all repos, unfiltered), board (repo, filtered) and deps.

- [ ] **Step 3: Run** `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py`. Expected: the three new SVGs are written. Check that they show the badges and columns.

- [ ] **Step 4: Run** the full suite and `claude plugin validate .`. Expected: all pass, and the manifest is valid.

- [ ] **Step 5: Commit** `README: omc command, board, screenshots`.
