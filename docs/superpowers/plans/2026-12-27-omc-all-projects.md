# omc: every project in one window — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `omc` lists every known project as its own menu section (headed by folder name); `--repo PATH` only picks which section is first and expanded.

**Architecture:** The menu tree gets one section per project, each node carrying its project folder in its `data`. Per-project views (Memory, Config override, repo Board, no-data) are shared widgets that the app re-points at the selected node's project by calling `refresh_data(Context(home, folder), …)`; the app remembers that context as `project_ctx` so refreshes and writes stay on the project on screen. Two pure helpers in `omc_app/data.py` order and label the projects.

**Tech Stack:** Python ≥3.11, Textual 8.x (`textual>=8.2,<9`), stdlib `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-27-omc-all-projects-design.md`

## Global Constraints

- `omc` always lists every known project; no single-project mode, no `--all-repos`.
- Project section header = folder name; same-name projects: `name (parent-folder-name)`, e.g. `api (work)`.
- `--repo PATH` (default `.`) replaces the positional folder argument; the positional form is rejected (argparse exit 2). No backwards compatibility.
- `--home` unchanged (`$OMC_HOME` still respected).
- Known projects = `board_repos(ctx, use_herdr)` (registry, herdr panes, consolidate roots, plus the startup folder).
- Order: startup project first and expanded; others sorted by folder name (case-insensitive, then full path) and collapsed. Header shows `attention_label(name, plans)` (`! n · ● m`, plain when zero).
- Startup folder without captain data still gets the first section, containing `no captain data` and `Memory (0)`.
- Each project section contains: `Memory (n)`, `Board  ! n · ● m`, `Plans` (expanded) with plan leaves, `Config override (none|present)` — exactly what "This folder" has today.
- `f` focuses the startup project's section. No "This folder" text remains in the app, help, palette or README.
- Memory add/edit/delete writes only the memory file of the project whose Memory view is shown.
- A project registered after start appears on `r` (full reload); the 2 s poll does not add sections.
- Cursor and expanded/collapsed state survive refreshes, even when header counts change.
- Run tests: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest discover -s tests -t .` and stdlib-only `PYTHONPATH=scripts python3 -m unittest discover -s tests -t .`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. The same repo reached by two spellings (symlinked path, e.g. `/tmp` vs `/private/tmp`, or startup folder also in the registry) must show one section, not two. → Task 2, `test_project_order_dedupes_by_resolved_path`.
2. Counts in a project header change between refreshes; its expanded/collapsed state must not reset (state is keyed by label today). → Task 2, `test_refresh_keeps_expansion_when_counts_change`.
3. The Memory view of project B is open when the poll fires; it must still show B afterwards, and a following add must go to B. → Task 2, `test_refresh_keeps_other_project_memory`.
4. A listed project's folder is deleted while `omc` is open; the next refresh must not crash. → Task 2, `test_deleted_project_does_not_crash_refresh`.
5. Selecting a project header or a `Plans` node must not blank or switch the right-hand view. → Task 2, `test_selecting_section_header_keeps_view`.

---

### Task 1: `--repo` replaces the folder argument

**Files:**
- Modify: `scripts/omc_app/main.py` (`run`)
- Modify: `scripts/omc/cli.py` (tui help string)
- Modify: `README.md` (usage block around line 297)
- Test: `tests/test_app_packaging.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `omc_app.main.run(argv) -> int` accepting `--repo PATH` (default `.`) and `--home PATH`; returns 2 with `omc: not a directory: <value>` on stderr for a non-directory `--repo`.

- [ ] **Step 1: Write the failing tests** in `tests/test_app_packaging.py` (next to `test_not_a_directory_exits_2`, which changes to use `--repo`):

```python
def test_not_a_directory_exits_2(self):
    from omc_app.main import run
    with redirect_stderr(io.StringIO()) as err:
        code = run(["--repo", "/nonexistent/x"])
    self.assertEqual(code, 2)
    self.assertIn("not a directory: /nonexistent/x", err.getvalue())

def test_positional_folder_rejected(self):
    from omc_app.main import run
    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
        run(["/tmp"])
    self.assertEqual(caught.exception.code, 2)

def test_repo_flag_opens_that_folder(self):
    # patch omc_app.app.OmcApp; run(["--repo", str(tmp), "--home", str(home)])
    # assert the Context passed has folder == tmp.resolve() and home == home
```

Keep whatever imports/patching style the file already uses.

- [ ] **Step 2: Run them, expect FAIL** (positional still accepted; `--repo` unknown).

Run: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest tests.test_app_packaging -v`

- [ ] **Step 3: Implement.** In `run`, drop the `path` positional, add `parser.add_argument("--repo", metavar="PATH", default=".", help="startup project, listed first and expanded (default: .)")`. Update the tui subparser help in `cli.py` to `"open the browser (default; also: omc --repo PATH)"`. README: replace the two usage lines with

```
omc                       # every known project, the current folder first (same as `omc tui`)
omc --repo /path/to/repo  # the same, with that repo first and expanded
```

- [ ] **Step 4: Run both full suites, expect PASS.** Fix any other test that passed a positional folder.

- [ ] **Step 5: Commit** `omc: --repo replaces the folder argument`.

---

### Task 2: One menu section per project

**Files:**
- Modify: `scripts/omc_app/data.py` (add helpers)
- Modify: `scripts/omc_app/app.py` (tree, selection, reload, keys, help, palette)
- Modify: `scripts/omc_app/views.py` (`EntriesView` keeps its context)
- Modify: `scripts/omc_app/board_view.py` (repo top bar uses the view's own context)
- Modify: `tests/test_app_ui.py` (`select` helper, "This folder" assertion)
- Create: `tests/test_app_projects.py`
- Test: `tests/test_app_data.py`

**Interfaces:**
- Consumes: `board_repos(ctx, use_herdr) -> list[Path]`, `attention_label(name, plans) -> Text`, `load_board(repos) -> BoardData`, `list_plans(ctx)`, `count_entries(path)`.
- Produces:
  - `omc_app.data.project_order(startup: Path, repos: Iterable[Path]) -> list[Path]`: `startup` (as given) first; every other repo once, skipping any whose `.resolve()` equals an already-kept one's; the rest sorted by `(path.name.lower(), str(path))`.
  - `omc_app.data.project_labels(projects: list[Path]) -> dict[Path, str]`: `path.name`, or `f"{path.name} ({path.parent.name})"` when two or more projects share the name.
  - Node `data` values: global leaves keep their string ids (`"view-lessons"`, …, `"view-board-all"`). Project nodes: header `("project", folder)`, plans group `("plans", folder)`, leaves `("view-memory", folder)`, `("view-board-repo", folder)`, `("view-override", folder)`, `("view-nodata", folder)`, plan leaves `("plan", folder, plan_name)`. Global header `("section", "global")`.
  - `OmcApp.startup_root` (replaces `folder_root`), `OmcApp.project_ctx: Context` (context of the last shown project view; starts as the startup context), `OmcApp._full_repos` now holds `project_order(ctx.folder, board_repos(...))`.
  - `UiCase.select(app, pilot, label, under: str | None = None)`: searches the startup section first, then Global, then the other sections (depth-first inside each); with `under`, only inside the section whose header label starts with `under`.

- [ ] **Step 1: Write the failing helper tests** in `tests/test_app_data.py` (stdlib, no Textual):

```python
def test_project_order_startup_first_rest_by_name(self):
    a, b, c = root / "zeta", root / "Alpha", root / "beta"   # dirs created
    self.assertEqual(project_order(a, [c, a, b]), [a, b, c])

def test_project_order_dedupes_by_resolved_path(self):
    real = root / "real"; link = root / "link" -> symlink to real
    self.assertEqual(project_order(real, [link, real]), [real])

def test_project_labels_disambiguates_same_name(self):
    p1, p2, p3 = root/"work"/"api", root/"home"/"api", root/"web"
    self.assertEqual(project_labels([p1, p2, p3]),
                     {p1: "api (work)", p2: "api (home)", p3: "web"})
```

- [ ] **Step 2: Write the failing UI tests** in `tests/test_app_projects.py`, a `UiCase` subclass whose `setUp` makes a second project `self.other = root / "other"` with `.oh-my-captain/memory.md` holding one entry `"other fact"`, a JSON plan `v1` (via `omc.board.init`/`add_item`, one item `status="needs-you", tags=["blocked"], note="?"`), and registers it with `registry.register(self.home, self.other, "2026-12-26")`. The startup folder (`self.folder`) gets a memory entry `"folder fact"`. Tests:

  - `test_sections_named_by_folder_startup_first`: top-level labels, in order, are `Global`, then one starting with `folder` (its counts depend on the seed), then exactly `other  ! 1` (header text via `str(node.label)`); `folder` section expanded, `other` collapsed; no label contains `"This folder"`.
  - `test_other_project_memory_and_board`: `select(app, pilot, "Memory", under="other")` → Memory view lists `"other fact"`, not `"folder fact"`; `select(..., "Board", under="other")` → repo board cards include the `v1` item; board top bar starts with `other`.
  - `test_add_memory_goes_to_selected_project`: open `other`'s Memory, press `a`, fill the form with `"new fact"`, submit → `other/.oh-my-captain/memory.md` contains `new fact`; `folder`'s memory file does not.
  - `test_other_project_plan_and_override`: selecting `other`'s plan `v1` shows the plan view with that plan's tabs; `other`'s `Config override` shows `none`.
  - `test_startup_without_data_first`: with a fresh empty startup folder, first project section is that folder with leaves `no captain data`, `Memory (0)`.
  - `test_refresh_keeps_expansion_when_counts_change`: expand `other`, add an in-progress item to its plan, wait for the poll (`REFRESH_SECONDS` patched to 0.2, `pilot.pause(0.8)`) → `other` still expanded, its header now `other  ! 1 · ● 1`; collapse `folder`, poll again → still collapsed.
  - `test_refresh_keeps_other_project_memory`: open `other`'s Memory, change `other`'s plan to trigger a poll reload → cursor still on `other`'s Memory node and the view still lists `"other fact"`.
  - `test_deleted_project_does_not_crash_refresh`: `shutil.rmtree(self.other)`, call `app.reload_all(discover=False)`, pause → app still running, no exception.
  - `test_selecting_section_header_keeps_view`: open `folder`'s Memory, `select(app, pilot, "other")` (header) → `#views` current stays `view-memory`.
  - `test_f_focuses_startup_section`: move cursor into `other`, press `f` → cursor node is the `folder` header.

- [ ] **Step 3: Run the new tests, expect FAIL.**

Run: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest tests.test_app_data tests.test_app_projects -v`

- [ ] **Step 4: Implement the helpers** `project_order` and `project_labels` in `scripts/omc_app/data.py` per the Interfaces block.

- [ ] **Step 5: Implement the sections in `app.py`.**
  - `reload_all(discover=True)`: on discover, `self._full_repos = project_order(self.ctx.folder, board_repos(self.ctx, self.use_herdr))`; when not discovering keep the list. `_poll_repos` stays a fingerprint input only (it must not add sections).
  - `_build_tree`: Global section as today (header data `("section", "global")`). Then for each folder in `self._full_repos`, a section headed `attention_label(labels[folder], plans_of_folder)` (plans from one `load_board(self._full_repos)` call per build, matched with `p.repo == folder`) with the leaves listed in Global Constraints, built from `Context(home=self.ctx.home, folder=folder)`. Store plans as `self._plans[(folder, plan.name)]`. The first section is `self.startup_root`.
  - Expansion state: replace `_collapsed_labels` with a map from node `data` to `is_expanded` for every expandable node, captured before the rebuild and reapplied after; keys not seen before take the defaults (Global expanded, startup project expanded, other projects collapsed, every `Plans` expanded).
  - `_show_data(data)`: strings → switch as today. `("project"|"plans"|"section", …)` → return without switching. `("plan", folder, name)` → plan view as today. Otherwise `(view_id, folder)`: set `self.project_ctx = Context(home, folder)`, call that view's `refresh_data(self.project_ctx, self.today, False)` (`BoardView` repo scope included), then switch to `view_id`.
  - `reload_all` view refresh: views with ids `view-memory`, `view-override`, `view-board-repo` refresh with `self.project_ctx`; the rest as today with `self.ctx`. If `project_ctx.folder` is no longer in `_full_repos`, reset it to the startup context.
  - `f`/`action_focus_folder` → `self.startup_root`. Help line becomes `f        focus the startup project`; palette command `"Focus startup project"`.
- [ ] **Step 6:** In `views.py`, `EntriesView.refresh_data` stores `self.ctx = ctx` and `_write` uses `self.ctx` (not `self.app.ctx`). In `board_view.py`, the repo-scope top bar uses `self.ctx.folder.name`.

- [ ] **Step 7: Update test helpers.** `UiCase.select` gains `under` and the search order from the Interfaces block; `tests/test_app_ui.py` assertion `"This folder"` becomes the startup folder name (`self.folder.name`). Keep `BoardCase` tests passing unchanged otherwise (its registered `other` repo now has its own section; the search order keeps "Board" on the startup project).

- [ ] **Step 8: Run both full suites, expect PASS.**

- [ ] **Step 9: Commit** `omc app: one menu section per project`.

---

### Task 3: README and screenshots

**Files:**
- Modify: `README.md` (terminal app intro ~line 294, "This folder" table heading ~319, board paragraph ~338, keys table ~416)
- Modify: `docs/images/make_screenshots.py` (`select` helper: same search order as `UiCase.select`)
- Regenerate: `docs/images/*.svg`

- [ ] **Step 1:** README: the intro says `omc` shows the global data and one section per project the captain knows about (registered repos, herdr panes, consolidate roots), the startup folder first and expanded, the others collapsed with their `! n · ● m` counts. The "**This folder**" table heading becomes "**Each project**" with a line that same-name folders get the parent folder in brackets. "under This folder, **Board**" becomes "under a project, **Board**". Keys table: `g` / `f` → `focus the Global section / the startup project`.
- [ ] **Step 2:** Update `make_screenshots.py`'s `select` to search the startup section, then Global, then the rest, so the existing shots still pick the startup project's nodes.
- [ ] **Step 3:** Regenerate: `PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py`. Render one (e.g. `qlmanage -t -s 1400 -o <scratch> docs/images/omc-board.svg`) and check the menu shows `trail-app` expanded first and `garden-log`, `recipe-box` collapsed below.
- [ ] **Step 4:** `grep -rn "This folder" README.md scripts skills` → no matches.
- [ ] **Step 5: Commit** `README: every project in the menu; screenshots`.
