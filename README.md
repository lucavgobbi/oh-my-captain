# oh-my-captain

Oh My Captain is a Claude Code plugin (and Codex skill) that coordinates a fleet of agents to execute a plan. The captain doesn't write or review code itself: it hands the work to sub-agents or to harnesses it starts in herdr (Claude, Codex, opencode), gets the results reviewed and validated by different models, and keeps a record of everything in the repo.

It ships two skills:

| Skill | Claude Code | Codex | What it does |
|---|---|---|---|
| Captain | `oh-my-captain:oh-my-captain` | `$oh-my-captain` | Runs a plan: coding → review → validation, with tracing in `.oh-my-captain/` |
| Consolidate | `oh-my-captain:consolidate` | `$consolidate` | Gathers lessons from every repo's `.oh-my-captain/memory.md` into one central file the captain reads at startup |

It also ships `omc`, one command that the skills call and that you can use too: a [terminal app](#terminal-app-omc) and a [web page](#web-page-omc---web) for browsing and curating lessons, memories, plans and model config, a [board](#the-board) of every plan's progress across your repos, and the `config`, `harvest` and `board` subcommands. `omc` is required: the skills stop and ask you to run setup if it is missing.

## Requirements

- Python 3.11 or newer (everything except the terminal app and the web page uses only the standard library)
- [uv](https://docs.astral.sh/uv/) (required): it installs `omc` and the libraries the terminal app and the web page need
- Claude Code and/or Codex
- herdr (optional): lets the captain run workers in separate terminal panes and lets consolidate find repos from open panes. Without it, the captain uses sub-agents.

## Install

### Claude Code

Add this repo as a marketplace, then install the plugin. From GitHub:

```
/plugin marketplace add lucavgobbi/oh-my-captain
/plugin install oh-my-captain@oh-my-captain
```

Or from a local clone:

```
/plugin marketplace add /path/to/oh-my-captain
/plugin install oh-my-captain@oh-my-captain
```

Restart Claude Code (or start a new session) to load the skills.

Then install `omc`, which the skills need. Without a clone, install it from GitHub:

```sh
uv tool install git+https://github.com/lucavgobbi/oh-my-captain
```

If `omc` is missing, or older than the skills expect, they stop and ask you to run setup. Update an old install with `uv tool upgrade oh-my-captain`. For the editable install, `git pull` in your clone and then re-run `python3 scripts/install.py`.

### Codex

Codex reads skills from `~/.agents/skills`. Clone the repo and run the installer, which links both skills there and installs `omc`:

```sh
git clone https://github.com/lucavgobbi/oh-my-captain.git
cd oh-my-captain
python3 scripts/install.py
```

The installer prints each step and asks before doing it (default: no):

1. If `~/.agents/skills/oh-my-captain` is a real folder (an old hand-copied install), it renames it to `oh-my-captain.bak-YYYYMMDD`.
2. Links `~/.agents/skills/oh-my-captain` → `<repo>/skills/oh-my-captain`.
3. Links `~/.agents/skills/oh-my-captain-consolidate` → `<repo>/skills/consolidate`.
4. Prints the Claude Code plugin commands above.
5. If `~/.codex/skills/oh-my-captain` or `~/.codex/skills/oh-my-captain-consolidate` is a symlink (an old manual Codex install), offers to remove it. Codex already reads `~/.agents/skills`, so a second link would load the skill twice.
6. If `~/.claude/skills/oh-my-captain` is a symlink (an old manual Claude install), offers to remove it so Claude doesn't load the skill twice. Accept this only after the plugin is installed.
7. Offers to install `omc` with `uv tool install --reinstall --editable <repo>` (see [Install, update, uninstall](#install-update-uninstall)). This step is required for the skills to work. Without `uv` it says how to install it and stops at this step. From the Claude plugin cache it doesn't install, and prints the GitHub command above instead.

Things to know:

- It never deletes a real folder or file. It only renames folders to a backup and only removes symlinks.
- Running it again is safe. Steps that are already done are skipped.
- `--yes` applies every step without asking, including steps 5, 6 and 7. Step 7 installs the app into your real uv tool directory, even with `--home-dir`. Install the Claude Code plugin first if you use it.
- `--home-dir PATH` installs into another home directory (useful for testing).

### Updating

- **Claude Code:** new releases are picked up when the `version` in `.claude-plugin/plugin.json` changes. Refresh with `/plugin marketplace update oh-my-captain`, or from the `/plugin` menu.
- **Codex:** the skills are symlinks into your clone, so `git pull` updates them immediately.

### Uninstalling

- **Claude Code:** `/plugin uninstall oh-my-captain@oh-my-captain`, then optionally `/plugin marketplace remove oh-my-captain`.
- **Codex:** `rm ~/.agents/skills/oh-my-captain ~/.agents/skills/oh-my-captain-consolidate` (both are symlinks). To go back to an old copy, rename the `.bak-YYYYMMDD` folder back.

## Configure models

The captain never hard-codes model names. It asks the config which harness and model to use for each role. Three layers are merged, later ones winning key by key:

1. `skills/oh-my-captain/defaults.toml`, shipped with the skill
2. `~/.oh-my-captain/config.toml`, your settings for every repo
3. `<repo>/.oh-my-captain/config.toml`, settings for one repo

Tables merge recursively. Lists (such as a role's preference list) are replaced, not appended, so you can reorder them.

The defaults:

```toml
[harness.claude]
models = { small = "haiku", medium = "sonnet" }

[harness.codex]
models = { medium = "gpt-6-luna" }

[harness.opencode]
models = { small = "opencode/deepseek-v4.1-flash-free" }

[roles]                       # in order of preference
coding   = ["claude:medium", "codex:medium"]
review   = ["codex:medium", "claude:medium", "opencode:small"]
validate = ["claude:small", "opencode:small"]
```

Each role entry is `<harness>:<tier>`. The captain takes the first entry whose tier fits the task, and uses two different harnesses when it wants two reviewers or validators.

Example `~/.oh-my-captain/config.toml` that adds a large tier and prefers Claude for reviews:

```toml
[harness.claude]
models = { small = "haiku", medium = "sonnet", large = "opus" }

[roles]
review = ["claude:medium", "codex:medium"]
```

### Taking a harness out for a while

When a harness runs out of quota, mark it unavailable until a date. Role lists skip it until that day, and it comes back on its own:

```toml
[harness.codex]
unavailable_until = "2027-01-08"
```

The captain records this itself when it hits a quota mid-run. You can do it from the shell too:

```sh
omc config set-unavailable codex 2027-01-08               # your config
omc config set-unavailable codex 2027-01-08 --scope repo --repo .   # this repo only
```

### Checking the result

```sh
omc config show --repo /path/to/repo
```

This prints JSON with `merged` (all layers combined) and `resolved`: each role's usable entries with their model, the harnesses that are unavailable, and any `unknown_refs` (entries naming a harness or tier that doesn't exist). A broken TOML file prints `config error: <file>: <message>` and exits 2.

## Use the captain

In a repo, give the captain a plan to execute:

- Claude Code: "Run this plan with oh-my-captain: …" (or point it at a plan file)
- Codex: `$oh-my-captain` followed by the plan

On startup it reads the model config, the central lessons file (`~/.oh-my-captain/memory/lessons.md`) and the repo's own `.oh-my-captain/memory.md`. Then it:

1. **Codes:** delegates the implementation to sub-agents or herdr workers. With herdr, workers live in a separate `workers` tab. Each one is the harness's own interactive app, so you can watch it and step in.
2. **Reviews:** has a different harness and model review the work, and judges the reviews. After 3 rounds without agreement it stops and gives you the facts.
3. **Validates:** checks the result against the plan, with two validators from different harnesses for complex work.
4. **Wraps up:** writes a short retro to `memory.md` and marks the plan finished.

For quick UI/UX iteration it can skip the workflow, after asking you.

### What it leaves in the repo

The captain creates `.oh-my-captain/` and adds it to `.gitignore`. Progress lives in two JSON files that the captain writes only through [`omc board`](#omc-board):

```
.oh-my-captain/
├── memory.md                    # lessons from this repo
└── plans/
    └── v1/                      # a new number for each new version of the plan
        ├── plan.md              # copy of the plan being executed
        ├── checklist.json       # the plan's items: status, tags, dependencies, notes
        ├── workers.json         # one entry per dispatched worker
        └── working_folder/      # briefs, reviews, reports
```

`checklist.json` (trimmed; every file also carries `schema` and a `rev` that increases on each write):

```json
{
  "schema": 1,
  "plan": "v3",
  "title": "Route sharing",
  "finished": false,
  "items": [
    {"id": 1, "title": "Share link format", "status": "done", "tags": [], "waits_on": [], "note": "", "ignored": false},
    {"id": 2, "title": "Open shared routes", "status": "needs-you", "tags": ["task"], "waits_on": [1],
     "note": "Open a shared link on a phone and check it lands on the route.", "ignored": false}
  ]
}
```

`workers.json` (trimmed):

```json
{
  "schema": 1,
  "plan": "v3",
  "workers": [
    {"name": "links", "role": "coding", "harness": "claude", "model": "sonnet", "effort": "default",
     "kind": "subagent", "where": "in-session", "session": "", "items": [1],
     "state": "done", "outcome": "merged, tests pass"}
  ]
}
```

Statuses are `new`, `in-progress`, `needs-you` and `done`. Tags are free, and two have a meaning:

- `blocked`: the captain needs your decision.
- `task`: you have to do something, such as a visual check or merging a PR.

An item in `needs-you` always has one of these tags and a note saying what you have to do or decide. An item can wait on other items of the same plan (`waits_on`); it counts as waiting until they are `done` or ignored. A worker's `state` is `active`, `done`, `failed` or `cancelled`, and `items` lists every item it has worked on.

`ignored` is yours: you set it in the [app](#the-board), and the captain skips an ignored item, which no longer blocks the items that wait on it. The captain can't set or change it.

Every repo where the captain writes a board is recorded in `~/.oh-my-captain/repos.json`, so the app and consolidate can find it. A repo whose folder is gone stays in that file, but the app doesn't list it.

Older plans have `checklist.md` and `workers.md` instead. Those files are never deleted or rewritten. To bring such a plan onto the board, ask the captain to convert it: it follows `skills/oh-my-captain/convert.md`, rebuilding the JSON through `omc board` while leaving the Markdown alone. The captain also converts a plan it resumes that has only Markdown. Until a plan is converted, it still opens in the app as before, but is left off the boards. Consolidate keeps reading `workers.md` where it exists, so entries it already took in don't come back as new.

`memory.md` entries are tagged so they can be consolidated:

```
- [YYYY-MM-DD][<scope>][expires:YYYY-MM-DD] text
```

- `<scope>`: `tool:<name>` (a harness, CLI or environment quirk, e.g. `tool:herdr`), `user` (your standing rules), or `project` (a fact about this repo)
- `expires:` is optional, for facts that go stale
- Progress and status go on the board (`omc board`), not in `memory.md`

## Consolidate memories

Lessons learned in one repo (a herdr quirk, a Codex sandbox limit, a rule you gave the captain) are useful in every repo. Consolidate gathers them into one curated file, `~/.oh-my-captain/memory/lessons.md`, which the captain reads every time it starts.

### Set up once

Tell it where your repos live in `~/.oh-my-captain/config.toml`:

```toml
[consolidate]
roots = ["~/_desenv", "~/code"]
```

It looks for `*/.oh-my-captain/` one level under each root. Inside herdr it also picks up repos open in your panes, and repos recorded in `repos.json` by `omc board`.

### Run it

- Claude Code: "consolidate my oh-my-captain memories" or `oh-my-captain:consolidate`
- Codex: `$consolidate`

What happens:

1. It collects every memory entry it hasn't seen before. If there's nothing new, it says so and stops.
2. It sorts each entry: add as a new lesson, merge into an existing one, keep it local to its repo (project facts), drop it (status, expired, one-off), or flag it as a conflict.
3. It shows you the proposed change to `lessons.md` as a diff, the conflicts side by side with their repos and dates, and how many entries it dropped or kept local.
4. Nothing is written until you approve. You decide each conflict; one you don't want to decide now stays pending for next time.
5. After approval it records the decisions and updates `lessons.md`. If the file grows past about 150 lines, it proposes cuts.

### Where things are kept

All under `~/.oh-my-captain/` (set `OMC_HOME` to use another folder):

| Path | What |
|---|---|
| `config.toml` | your config |
| `memory/lessons.md` | the curated lessons the captain reads |
| `memory/archive.jsonl` | every harvested entry, with its repo, date and what was decided |
| `state/harvest.json` | which entries have already been taken in |
| `state/pending.jsonl` | entries waiting for a decision |
| `state/web.json` | the key for [`omc --web`](#web-page-omc---web) |
| `repos.json` | repos where the captain has written a plan board, with a last-seen date |

### Harvest CLI

The skill drives this for you, but you can run it directly:

```sh
omc harvest status                    # repos found, total and pending entries
omc harvest scan                      # collect new entries into state/pending.jsonl
omc harvest scan --roots ~/code       # one-off roots instead of the config
omc harvest commit --decisions FILE   # record decisions (JSONL)
```

All commands take `--home PATH`; `scan` and `status` also take `--no-herdr`.

Workers are harvested too. A plan with `workers.md` is read from that file. A plan with only `workers.json` is read once the plan is finished, because worker outcomes keep changing until then. Each worker becomes one entry: `name | role | harness model effort | item titles | outcome`.

`commit` reads one JSON object per line: `{"id", "scope", "action", "note"}`, where `action` is `add`, `merge`, `keep-local` or `drop`. If any row is a `conflict` (or an unknown action) the whole commit is rejected and nothing is written (exit 1). A malformed file prints `decisions error: …` and exits 2.

## Terminal app (omc)

`omc` is a terminal app for looking at, and tidying up, everything the captain and consolidate write. It shows the **global** data in `~/.oh-my-captain` (shared by every repo) and one section per project the captain knows about (registered repos, herdr panes, consolidate roots). The folder you start in comes first and is expanded; the other projects are collapsed below it, each with its `! n · ● m` counts.

```sh
omc                       # every known project, the current folder first (same as `omc tui`)
omc --repo /path/to/repo  # the same, with that repo first and expanded
```

![The Lessons view: the navigation tree on the left, lessons grouped by section on the right](docs/images/omc-lessons.svg)

### What you can see

The tree on the left has a Global part and one part per project.

**Global**

| Node | What it shows |
|---|---|
| Lessons (n) | The central `memory/lessons.md`, grouped by section (`user`, `tool:claude`, …). Expired lessons are dimmed. |
| Config (roles, models) | The config after merging the shipped defaults, your `~/.oh-my-captain/config.toml` and this repo's override, plus which model each role resolves to. A harness taken out with `unavailable_until` is listed with its return date and skipped in the resolved list; references to models that don't exist show under `unknown_refs`. |
| Archive (n) | Every entry consolidate has processed: repo, scope, the decision (`add`, `merge`, `drop`, …) and the text. Type to filter. |
| Pending by repo | Each repo consolidate knows about, with its total and not-yet-consolidated entries. Use it to see when it's worth running consolidate again. |
| Board (all repos)  ! n · ● m | The [board](#the-board) over every repo the captain has written to. `! n` is how many items need you (in red) and `● m` how many are in progress; each part shows only when it isn't zero. |

**Each project**, headed by its folder name (two folders with the same name show the parent folder too, e.g. `api (work)`)

| Node | What it shows |
|---|---|
| Memory (n) | The repo's `.oh-my-captain/memory.md`: date, scope (`user`, `project`, `tool:<name>`), expiry and text |
| Board  ! n · ● m | The [board](#the-board) for this repo only, with the same counts for this repo. |
| Plans | One node per plan version with progress: `v2  ! 2 · ● 1 · ○ 3 · ✓ 1` (needs you, in progress, new, done) for a plan with `checklist.json`, or checkbox counts (`v1  ✓ 3/3`) for an old Markdown plan. Open it for tabs: `plan.md`, the old `checklist.md` / `workers.md` if present, and the working folder's files. |
| Config override | The repo's `.oh-my-captain/config.toml`, if it has one |

A folder with no captain data still shows `Memory (0)`, so you can add its first memory.

![A plan open on its plan.md tab, with progress in the tree](docs/images/omc-plan.svg)

![The Config view: merged settings and the model each role resolves to](docs/images/omc-config.svg)

![Pending by repo: how many entries each repo has, and how many consolidate hasn't seen](docs/images/omc-pending.svg)

### The board

Open **Board (all repos)** or, under a project, **Board**. It shows the items of every plan that has a `checklist.json`, in three views of the same data. Press `v` to cycle through them; the top bar shows the scope, the number of items, how many need you, and the current view.

**Board** has four columns: Needs you, New, In progress and Done. A card shows the item's title, its tags (`[blocked]`, `[task]`), the note for a `needs-you` item, the workers on it (`▶ claude/sonnet name`), `waits: …` when it's waiting on other items, and a `folder · version` badge when you haven't filtered to one plan. Done holds the items finished in the last 7 days, collapsed to one line per plan (`▸ trail-app · v2: 1 item`); Enter or a click expands it. Selecting an item shows its note, tags, what it waits on, what waits on it and its workers below the board.

![The board for all repos: columns with cards, tags, notes, workers and plan badges](docs/images/omc-board-all.svg)

Filter by plan (and by repo, in the all-repos view) with the selectors above the board. With a plan selected the badge goes away:

![The board for one repo, filtered to plan v2](docs/images/omc-board.svg)

**Tree** groups items by status (Needs you, New, In progress, Done), or by plan and then status in the all-repos view, where a plan's line says how many need you. Workers nest under their items.

**Deps** draws one lane per plan, items left to right in dependency order and coloured by status (`!` needs you, `●` in progress, `○` new). Finished prefixes collapse into `[✓ … n]`.

![Dependency lanes: one per plan, in dependency order](docs/images/omc-deps.svg)

Two more things to know:

- **Ignore (`i`):** marks the selected item ignored, or un-ignores it, after a confirmation. An ignored item shows in Done with an `ignored` label, stops blocking the items that wait on it, and is skipped by the captain. Its status is kept, so un-ignoring puts it back. If the plan changed on disk since the app read it, the change is refused and you are asked to try again.
- **Live refresh:** the app notices changed plan files and `repos.json` within about two seconds and redraws, keeping your selection. A plan whose JSON is corrupt shows as `(unreadable)` and the rest of the board keeps working. A registered repo whose folder is gone isn't listed and contributes no items. The Markdown and memory views still reload with `r`.

### omc board

`omc board` is how the captain writes plan state, and you can call it too. Every change is validated, written atomically under a lock, and printed as JSON. All commands take `--plan vN` (required) and `--repo PATH` (default: the current directory); `--home PATH` selects another home. A refused change exits 2 with `board error: <reason>`.

| Command | What it does |
|---|---|
| `omc board init --plan v3 --title T` | Creates `checklist.json` and `workers.json` if missing and registers the repo. Allowed on a folder that has old `.md` files. |
| `omc board item add --plan v3 --title T [--waits-on 1,2] [--status S] [--tag X] [--note N]` | Adds an item and prints its id. |
| `omc board item set ID --plan v3 [--status S] [--tag X] [--untag X] [--waits-on 1,2] [--note N] [--title T]` | Changes an item. `--tag` adds, `--untag` removes, `--waits-on` replaces the list (`""` clears it). |
| `omc board item list --plan v3 [--status S]` | Lists items with their `ignored` flag and derived `waiting`. |
| `omc board worker add NAME --plan v3 --role R --harness H --model M [--effort E] [--kind herdr\|subagent] [--where W] [--session S] [--item ID]` | Records a worker. |
| `omc board worker set NAME --plan v3 [--state S] [--item ID] [--outcome O] [--where W]` | Changes a worker. `--item` adds an item to it. |
| `omc board finish --plan v3` | Marks the plan finished (finished plans are hidden from the boards). |
| `omc board show --plan v3` | Prints both files in one summary. |

The rules that keep the board honest:

- `needs-you` needs a `blocked` or `task` tag and a note. Leaving `needs-you` drops those two tags and keeps the note.
- `done` is refused while the item waits on an open item, or while an `active` worker lists it. `finish` is refused while any item is open (not `done`, not ignored), and lists them.
- `waits_on` must name items of the same plan and can't form a cycle.
- No flag sets `ignored`, and `item set` on an ignored item is refused with `item N was ignored by the user: skip it`.
- A hand-edited or corrupt file, a plan that was never `init`-ed, or an unknown item or worker is refused with a message naming the fix, and creates no file.
- Two processes writing the same plan at once never lose an update.

### Curating lessons and memories

On the Lessons and Memory views you can:

- **add** an entry (`a`): type the text, pick the scope (memory) or section (lessons) and an optional expiry date. New entries get today's date.
- **edit** the selected entry (`e`). The original date is kept. Changing a lesson's section moves it to that section.
- **delete** the selected entry (`d`), after a confirmation.
- **filter** the list (`/`).

![Adding a memory: text, scope and an optional expiry](docs/images/omc-add-memory.svg)

Edits are careful:

- An edit changes only the file you're looking at: deleting a lesson doesn't touch the repo memories it came from, and nothing else is updated behind your back.
- Only the lines of the entry you touched change. The rest of the file, including comments, blank lines and line endings, is kept byte for byte.
- If the file changed on disk since the app read it (say consolidate ran in another pane), the edit is not applied. The app reloads and asks you to try again.
- Writes are atomic, so a crash never leaves a half-written file.

Editing a memory's text makes consolidate treat it as a new entry, since an entry's identity is its text.

### Rendered or raw, and themes

`m` switches every Markdown view between rendered and raw text, which is handy to see the exact lines on disk. `t` opens the theme picker; your choice is saved in `[app] theme` in `<home>/config.toml` (home is `$OMC_HOME` or `~/.oh-my-captain`) and used the next time.

![Raw view of a repo's memory, in the gruvbox theme](docs/images/omc-raw-theme.svg)

### Keys

Everything works with the mouse too: click a tree node to open it, click tabs, rows and buttons, and scroll with the wheel. With the keyboard, moving through the tree opens each node as you go.

| Key | Action |
|---|---|
| `q` | quit |
| `g` / `f` | focus the Global section / the startup project |
| arrows / Enter | move through the tree; Enter expands or collapses a group |
| `v` | cycle the board between board, tree and deps |
| `i` | ignore / un-ignore the selected board item |
| `m` | toggle rendered / raw Markdown |
| `r` | reload all data from disk |
| `t` | theme picker |
| `?` | help |
| `ctrl+p` | command palette (every action, searchable) |
| `a` / `e` / `d` | add / edit / delete an entry (Lessons, Memory; rendered view) |
| `/` | filter entries (Lessons, Memory); on a board, focus the plan filter |

## Web page (omc --web)

`omc --web` serves the same data and actions as the terminal app as a web page on your own machine, and the page updates by itself.

```sh
omc --web                          # start the server and open the page
omc --web --repo /path/to/repo     # that repo first and expanded
omc --web --port 9000 --no-open    # pick the port, don't open the browser
```

It prints the full link, opens your browser and runs until Ctrl+C. `--repo` and `--home` mean what they do for the terminal app. Without `--port` it uses 8642, or a free port if that one is taken. If a port you asked for is taken, it says so and exits 2.

![The web page on the board for all repos: the tree on the left, columns of cards in the middle, item details on the right](docs/images/omc-web-board.png)

### What the page offers

The page has the tree on the left, the selected view in the middle and, on the board, the selected item's details on the right. A top bar has Reload, Raw/Rendered, Theme, Help and the connection state. Every view and action of the terminal app is there, with the same labels, counts, edit rules, themes and saved theme setting. The [keys](#keys) work too, except `q` and `ctrl+p`, when no text field or dialog has focus and no modifier key is held. Every action also has a button or other control.

Where it differs:

- It opens on Board (all repos). The address records the view, so reload, Back and bookmarks work.
- There is no command palette, the theme picker has no search, and closing the tab is how you quit.
- The `ansi-dark` and `ansi-light` themes depend on terminal colours and aren't offered. If one is saved, the page uses `textual-dark` or `textual-light` and leaves your setting alone.
- Item details are on the right, not below the board.
- Expired entries are labelled as well as dimmed, config values are written as JSON, and images in Markdown show as their alt text.
- Filtering a memory list keeps the groups in their order.

### Live updates

The server checks the files the page shows about every two seconds: lessons, memories, configs, the archive, plan files and `repos.json`. Open tabs redraw and keep your selection, filters and scroll position; while a dialog is open they wait, so typing isn't lost. Reload also looks for new projects. If the connection drops, the page says so, reconnects by itself and fetches fresh data.

### The link and the key

The printed link carries a random key, and opening it gives your browser a cookie. Anyone without the key gets a page telling them to use the full link, so treat the link like a password. The server only listens on 127.0.0.1, and no flag changes that.

The key is kept in `~/.oh-my-captain/state/web.json`, readable only by you, so an open tab reconnects after a restart on the same port. To get a new key, stop the server, delete that file and start `omc --web` again.

**Known limit:** browsers send the omc cookie to other local servers on the same address, so don't open local servers you don't trust in that browser while using `omc --web`.

## Install, update, uninstall

`omc` is required, and uv installs it. `python3 scripts/install.py` asks before it runs `uv tool install --reinstall --editable <repo>`. Run it in a terminal so you can answer the prompt, or pass `--yes`. If uv is missing, the installer prints how to install it (`brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`) and asks you to re-run it.

If you use the Claude Code plugin from GitHub and don't have a clone, install the app directly:

```sh
uv tool install git+https://github.com/lucavgobbi/oh-my-captain
```

Update it with `git pull` in your clone (the editable install picks up the change), or with `uv tool upgrade oh-my-captain` for the GitHub install. Re-run `python3 scripts/install.py` after a pull when the entry point or dependencies change; for this release (0.3) that is needed once, to get the web page's libraries; until then `omc --web` asks you to do it and the terminal app keeps working. An `omc` older than 0.2 has no `--version`, so the skills treat it as outdated. Uninstall with:

```sh
uv tool uninstall oh-my-captain
```

If a dependency changes in `pyproject.toml`, re-run the installer step (it uses `--reinstall`) so uv picks it up. When the installer runs from the Claude plugin cache it doesn't install the app; use the GitHub command above.

`omc --version` prints the version and the command protocol the skills check, for example `omc 0.3.0 (cli 1)`. If the installed `omc` is older than the skills expect, they stop and ask you to update it.

`omc` and the Claude Code plugin update separately: the plugin refreshes when its version changes, and `omc` refreshes when you pull or upgrade it.

The screenshots use made-up demo data. The web page's (`omc-web-board.png`) is taken by hand in a browser. Regenerate the others with:

```sh
PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py
```

## Development

Run the tests from the repo root. The stdlib suite skips what needs Textual or the web libraries:

```sh
PYTHONPATH=scripts python3 -m unittest discover -s tests
```

The full suite:

```sh
PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' --with 'starlette>=1.11,<2' \
  --with 'uvicorn>=0.58,<1' --with 'websockets>=17,<18' --with 'markdown-it-py>=3,<5' --with httpx2 \
  python -m unittest discover -s tests
```

A feature goes into both the terminal app and the web page; [AGENTS.md](AGENTS.md) says how.

Validate the plugin manifest:

```sh
claude plugin validate .
```

Layout:

```
.claude-plugin/          plugin and marketplace manifests
skills/oh-my-captain/    captain skill, defaults.toml, Codex metadata
skills/consolidate/      consolidate skill, Codex metadata
scripts/install.py       Codex installer
scripts/omc/             the shared core and the `omc` command, stdlib only: cli.py dispatches to
                         cli_config.py, cli_harvest.py and cli_board.py; present.py (what both
                         interfaces show), actions.py (every write), features.py (views and
                         actions), data.py and board_data.py (reading), board.py (plan files),
                         registry.py (repos.json), config, memory parsing, discovery, harvest state
scripts/omc_app/         `omc tui` (Textual screens over scripts/omc)
scripts/omc_web/         `omc --web`: the server, and the page's HTML, CSS and JavaScript in static/
tests/                   unittest suite
docs/superpowers/        design spec and implementation plan
```
