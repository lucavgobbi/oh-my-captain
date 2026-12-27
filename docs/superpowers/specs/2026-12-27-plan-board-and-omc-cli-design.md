# Plan board and a single `omc` command — design

## Intent

The captain records each plan's progress in `checklist.md` and its workers in `workers.md`, as free text. The format drifts from run to run (bullets, tables, loose `NOTE:` lines, `[x]` items mixed with prose), so nothing can read it reliably. Today `omc` only counts checkboxes (`v2 ✓ 3/5`) and shows the raw files.

The user wants to open `omc` and see at a glance what is going on and what needs them. That means:

- in one repo, or across every repo the captain has worked in;
- several plans running in parallel;
- shown as a board, a tree, or a dependency view;
- including which worker is working on what.

For that, checklists and worker lists become structured JSON. The captain writes them only through a command that validates every change.

In the same change, the scattered scripts (`config.py`, `harvest.py`, the `omc` app) become one command, `omc`, with subcommands. `omc` becomes a hard requirement, installed by setup with uv.

## Goals

1. **One command.**

   | Command | Replaces / adds |
   |---|---|
   | `omc` / `omc tui [path]` | today's `omc [path]` (bare `omc` and `omc <path>` keep working) |
   | `omc config show` / `omc config set-unavailable` | `scripts/config.py` |
   | `omc harvest scan` / `status` / `commit` | `scripts/harvest.py` |
   | `omc board …` | new: the only way the captain writes plan state |

   Each command keeps its current flags, output and exit codes. `scripts/install.py` stays a standalone script.

2. **Structured plan state.** Each plan folder `plans/v{n}/` gets two files, written only by `omc board`:
   - `checklist.json`: plan metadata and items.
   - `workers.json`: workers.

   `plan.md` and `working_folder/` stay as they are.

3. **Four statuses:**
   - `new`
   - `in-progress`
   - `needs-you`
   - `done`

   Items carry tags. Two tags have meaning; any other tag is allowed:
   - `blocked`: needs the user's input or decision.
   - `task`: the user has to do something, such as a visual check or merging a PR.

4. **Dependencies.** An item can wait on other items in the same plan.

5. **Worker ↔ item link.** You can see which worker is, or was, on which item.

6. **`ignored`.**
   - The user can mark an item ignored from the app, and un-ignore it.
   - An ignored item shows in Done with an `ignored` label.
   - It no longer blocks the items that wait on it.
   - The captain must skip it.

7. **Repo registry.**
   - Any `omc board` write in a repo records the repo in `~/.oh-my-captain/repos.json` (`$OMC_HOME` respected), with a last-seen date.
   - The all-repos view and consolidate's discovery both use the registry, alongside the configured `roots` and herdr panes.

8. **Views in `omc tui`.**
   - Three view modes over the same items, switched with a key:
     - board: four columns;
     - tree: grouped by status, or by plan then status in the all-repos view;
     - dependencies: one lane per plan, left to right in dependency order.
   - Two scopes:
     - this repo, filtered by plan version;
     - all repos, filtered by repo and plan.
   - With no filter, every item shows a `folder · version` badge.
   - Approved mockups: `.superpowers/brainstorm/*/content/views.html` and `global-v2.html` (local, not committed).

9. **Live refresh.** The app notices changed plan files within about 2 seconds and redraws, without the `r` key.

10. **One-time conversion** of old `checklist.md` / `workers.md` into the new files, done by a model, not by a parser.

## Non-goals

- The app editing anything about an item other than `ignored`. The user wants the board to take more control later, so nothing in the format or the shared code may assume the captain is the only writer. But only `ignored` is built now.
- History or an audit log of changes.
- Dependencies across plans or repos.
- Keeping `scripts/config.py` and `scripts/harvest.py` working, or keeping plain-`python3` script calls in the skills.

## Anti-goals

- **The board lying.** An item must never show as done, or not needing the user, while the captain is still working on it or still waiting on the user. This is why `ignored` means skip, and why the captain can't write the files directly.
- **The captain overwriting the user's `ignored`.**
- **A write from the app or the captain silently overwriting another one.**
- **Breaking consolidate:** worker lessons must keep flowing, and already-harvested entries must not reappear as new.
- **Losing the old Markdown.** Conversion adds JSON next to the old files and never deletes them.

## Constraints

- Python ≥ 3.11. The shared code (`scripts/omc/`) and every subcommand except `tui` stay standard-library only. Textual is imported only by `omc tui`, so the stdlib test suite still runs without Textual.
- uv is now required. `scripts/install.py` always offers to install `omc` (`uv tool install --reinstall --editable <repo>`); it is no longer an optional step. Without uv, it says how to get it and stops at that step.
- When the installer runs from the Claude plugin cache, it still doesn't install from there. It prints `uv tool install git+https://github.com/lucavgobbi/oh-my-captain` instead.
- Skills start by checking that `omc` is on the `PATH` (`command -v omc`). If it is missing, the skill tells the user to run setup, shows the two install commands (from a clone, or from GitHub), and stops.
- Writes are atomic (temp file + rename), as today.
- Concurrent writers (*builder's call, settled in review*):
  - Every write takes an exclusive `fcntl` lock on a sibling `.lock` file, then re-reads, applies one change, and replaces the file atomically.
  - Each file carries a `rev` integer, incremented on every write.
  - The app passes the `rev` it read. If it differs, the write is refused, and the app reloads and asks the user to retry, as the current memory editing does.
  - `omc board` always works on the latest file under the lock.
  - macOS and Linux only, like the rest of the tool (herdr, uv tool).
- Version skew (*my call*):
  - `omc --version` prints the package version and a `cli` protocol integer (starting at 1).
  - The skills' startup check requires the protocol they were written for. If `omc` is older, the skill tells the user to update it (`git pull` in the clone, or `uv tool upgrade oh-my-captain`) and stops.
- A subcommand name always wins over a folder of the same name. To open the app on a folder called `board`, use `omc tui board`.

## Approaches considered

1. **The captain edits the JSON directly.** Nothing new to build on the captain's side, but a model hand-editing JSON breaks it or drops fields, and has no way to respect an `ignored` the user set in between. The old files show how much free-form writing drifts. Rejected.
2. **The captain writes only through a validating command (`omc board`).** Every change is checked, writes are atomic, and `ignored` is protected. The app and consolidate read through the same shared code. **Chosen by the user.**
3. **An append-only event log replayed into state.** Safest with two writers, and it keeps history, but it is the most work to read and history wasn't asked for. Rejected.

For the CLI: the user chose **`omc` required, installed by uv**, over keeping a plain-Python fallback script.

## Data format

Version the files with `"schema": 1`.

### `checklist.json`

```json
{
  "schema": 1,
  "plan": "v3",
  "title": "Coffee links on all sites",
  "finished": false,
  "created": "2026-12-20",
  "updated": "2026-12-21T14:03:00",
  "items": [
    {
      "id": 5,
      "title": "Push + publish each",
      "status": "new",
      "tags": [],
      "waits_on": [4],
      "note": "",
      "ignored": false,
      "updated": "2026-12-21T14:03:00"
    },
    {
      "id": 7,
      "title": "Concierge prod deploy also ships the admin UI?",
      "status": "needs-you",
      "tags": ["blocked"],
      "waits_on": [],
      "note": "Last prod deploy ~151 days ago; deploying now also ships phase2 admin UI. Ship it?",
      "ignored": false,
      "updated": "2026-12-21T13:40:00"
    }
  ]
}
```

- `id`: an integer, unique within the plan, assigned by `omc board`, never reused.
- `status` `needs-you` requires a tag `blocked` or `task`, and a non-empty `note` saying what the user has to do or decide. The note is the first thing the user reads on the card.
- `waits_on`: ids in the same plan. Unknown ids and cycles are refused.
- An item is "waiting" when any item in `waits_on` is neither `done` nor ignored. This is derived, not stored.
- `finished: true` is set at wrap-up. Finished plans are hidden from the board views by default.
- Both files also carry `rev` (see Constraints).
- Items also carry `done_at` and `ignored_at` (timestamps or `null`):
  - `done_at` is set when the status becomes `done`, and cleared if it leaves `done`.
  - `ignored_at` is set by the app.
  - The Done column's 7-day window uses whichever of these is set.
- **Ignored items** (*my call*):
  - `status` is left untouched while ignored, so un-ignoring restores the card to where it was.
  - Ignored items don't count in any "needs you" or open totals.
  - The card still lists its workers, dimmed.
  - When the captain finds an ignored item with an active worker, it stops that worker and sets the worker to `cancelled`.

### `workers.json`

```json
{
  "schema": 1,
  "plan": "v3",
  "workers": [
    {
      "name": "rv-haiku-home",
      "role": "review",
      "harness": "claude",
      "model": "haiku",
      "effort": "default",
      "kind": "subagent",
      "where": "in-session",
      "session": "",
      "items": [6],
      "state": "active",
      "outcome": "",
      "started": "2026-12-21T12:10:00",
      "updated": "2026-12-21T12:10:00"
    }
  ]
}
```

- `role`: `coding`, `review`, `validate`, or another short word.
- `kind`: `herdr` or `subagent`.
- `where`: a pane id or `in-session`.
- `items`: every item this worker has worked on. A reused worker accumulates items.
- `state`: `active`, `done`, `failed` or `cancelled`.
- `outcome`: the same meaning as today's last `workers.md` column.
- "Who is working on what" means workers with `state: active` and the items they list.

### `~/.oh-my-captain/repos.json`

```json
{"repos": [{"path": "/Users/x/_desenv/bike-trainer", "last_seen": "2026-12-27"}]}
```

- A path whose folder no longer exists is shown greyed out in the app and never removed automatically.

## `omc board`

The captain's only interface to plan state. It acts on the plan given by `--plan v{n}` (required) in the repo given by `--repo` (default: the current directory). Every subcommand prints the resulting item or worker as JSON. On a refused change it exits non-zero with a one-line reason the captain can act on.

| Subcommand | What it does |
|---|---|
| `init --plan vN --title T` | creates both files if they are missing; registers the repo |
| `item add --title T [--waits-on 1,2] [--status S] [--tag X] [--note N]` | adds an item and prints its id |
| `item set ID [--status S] [--tag X ...] [--untag X] [--waits-on …] [--note N] [--title T]` | changes an item |
| `item list [--status S]` | lists items, including `ignored` and derived `waiting` |
| `worker add NAME --role R --harness H --model M [--effort E] [--kind K] [--where W] [--session S] [--item ID ...]` | records a worker |
| `worker set NAME [--state S] [--item ID ...] [--outcome O] [--where W]` | changes a worker |
| `finish` | sets `finished: true` |
| `show` | prints both files merged into one summary, so a captain can resume |

Rules:

- There is no flag that sets `ignored`. The command never changes it, and it always keeps the value on disk.
- `item set` on an ignored item is refused with `item N was ignored by the user: skip it`.
- Every write updates `repos.json`.
- Flags (*my call*):
  - `--tag` adds a tag; `--untag` removes one.
  - `--waits-on` on `item set` replaces the whole list; `--waits-on ""` clears it.
  - `--item` on `worker set` adds to the worker's items.
- Transitions refused, so the board can't lie (*my call*):
  - `done` while the item is still waiting on an open item.
  - `done` while an `active` worker lists the item. Set the worker's state first.
  - `finish` while any item is open (not `done` and not ignored). The error lists the open items.
- Transitions allowed:
  - `in-progress` while waiting, because work can start in parallel.
  - A worker set to `done` while its item stays `in-progress`, because one item can have several workers.
- Leaving `needs-you` removes the `blocked` and `task` tags. The note is kept as a record of what was asked.

## The skills

### Captain skill (`skills/oh-my-captain/SKILL.md`)

- **Startup:**
  1. Check for `omc`, as described under Constraints.
  2. Run `omc config show --repo .` instead of the script path.
- **Tracing section:** `checklist.md` and `workers.md` are replaced by `omc board`. The instructions say when to call it:
  - `init` when the plan version is created;
  - `item add` for each plan step, with `--waits-on` where order matters;
  - `worker add` when a worker is dispatched, and `worker set --state` when it finishes;
  - `needs-you` with a tag and a note whenever the captain stops for the user (an unresolved review after 3 rounds, an off-track validation, a decision, a manual check);
  - `finish` at wrap-up.
- **Resuming and checking state:** run `omc board show` / `item list`. Skip ignored items, and treat them as no longer blocking what waits on them.
- **Before stopping for the user:** set the item to `needs-you` first, so the board shows it.

### Consolidate skill

- Startup check for `omc`, and calls to `omc harvest …` instead of the script path.

### Conversion

A section, or a small reference file next to the captain skill, describing the one-time conversion. When the user asks to convert old plans in a repo, a model does the following:

1. For each `plans/v*/` with `checklist.md` or `workers.md` but no `checklist.json`, read the Markdown and `plan.md`.
2. Rebuild the plan through `omc board` calls: items with their status, and with `needs-you` plus a tag and note for anything the prose says waits on the user. Workers get their role, harness, model and outcome.
3. Mark the plan `finished` if the checklist says so, or if nothing is open.
4. Leave the Markdown files untouched.

**Plans in flight when this ships** (*my call*):
- When the captain resumes a plan that has only Markdown, it converts that plan first, with the steps above, and then continues with `omc board`. It never writes the Markdown again.
- `omc board init` on a folder that already has `.md` files is allowed, since that's how conversion works.

## Consolidate / harvest

- For a plan folder that has `workers.md`, harvest keeps reading `workers.md` and ignores `workers.json`. Converted old plans therefore keep their already-harvested entry ids and don't come back as new.
- For a plan folder with only `workers.json`, harvest reads workers only once the plan is `finished`. Before that, outcomes are still changing, and since an entry's id is its text, each change would create a new entry.
  - Each worker becomes one entry, as one line: `name | role | harness model effort | items' titles | outcome`.
- Repo discovery = configured roots ∪ herdr panes ∪ `repos.json`.
- The app's all-repos view uses the same discovery set, plus the folder it was opened on (*my call*). Existing repos therefore show up on the first run. Only repos with JSON plans contribute items; the rest just aren't on the board.

## The app (`omc tui`)

### Navigation

- **Global:** a new node, `Board (all repos)`, with a count of items needing you.
- **This folder:**
  - a new node, `Board`, for this repo;
  - under `Plans`, each plan's progress line comes from `checklist.json` when it exists, with counts per status.
- **Plans without JSON:** shown exactly as today (Markdown tabs, checkbox counts), and left off the boards.

### Board, tree, dependencies

- `b` / `t` / `d` switch view modes. The `t` key is taken by the theme picker today, so the builder picks free keys and shows them in the bar.
- A top bar shows:
  - the scope;
  - the plan filter (and repo filter in the all-repos view);
  - item counts, and how many need you.
- **Board:** columns in the order Needs you, New, In progress, Done. A card shows:
  - its title;
  - its tags;
  - the `note`, for `needs-you` items;
  - active workers, with harness and model;
  - "waits: …" when waiting;
  - the `folder · version` badge when not filtered to one plan.
- **Done column:** only items done in the last 7 days, collapsed per plan ("github.io · v3: 4 items"). Ignored items show here with an `ignored` label.
- **Tree:**
  - single repo: grouped by status;
  - all repos: grouped by plan (with "n need you" on the plan line), then by status;
  - workers nest under their items.
- **Dependencies:** one lane per plan, items left to right in dependency order, colored by status.
- **Item detail:** selecting an item shows its note, tags, what it waits on, what waits on it, and its workers.
- **Ignore / un-ignore:** a key with confirmation, on the selected item. Written through the shared code, with the version check described under Constraints.

### Live refresh

- Poll the modification times of the `checklist.json` / `workers.json` files in scope, and of `repos.json`, about every 2 seconds. Redraw what changed and keep the selection.
- While a form or confirmation is open, hold the refresh until it closes.
- The existing Markdown and memory views keep the manual `r`.

## README and tests

- **README:**
  - The install steps say uv is required.
  - Command examples move to `omc …`.
  - The tracing section shows the new files.
  - The omc section covers the board views and keys.
  - Screenshots for the board.
- **Tests:**
  - CLI dispatch;
  - each `omc board` rule (ids, needs-you requires tag and note, waits_on validation and cycles, `ignored` preserved and refused, registry updated, atomic write);
  - harvest's behavior on md / json / finished plans;
  - the app's board, tree and dependency views, the ignore action and refresh, in the Textual UI tests.
- Add `.superpowers/` to `.gitignore`.

## Left to the builder

- Module layout inside `scripts/omc/` and `scripts/omc_app/`, and how the dispatcher is wired into `[project.scripts]`.
- The exact keys for the view modes and ignore, and the card and lane rendering in Textual.
- How the dependency lanes lay out wide or branching graphs in a terminal. Readable beats complete; long chains may collapse done prefixes (`[✓ … 4]`), as in the mockup.
- Wording of skill text and error messages.
