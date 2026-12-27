# oh-my-captain

Oh My Captain is a Claude Code plugin (and Codex skill) that coordinates a fleet of agents to execute a plan. The captain doesn't write or review code itself: it hands the work to sub-agents or to harnesses it starts in herdr (Claude, Codex, opencode), gets the results reviewed and validated by different models, and keeps a record of everything in the repo.

It ships two skills:

| Skill | Claude Code | Codex | What it does |
|---|---|---|---|
| Captain | `oh-my-captain:oh-my-captain` | `$oh-my-captain` | Runs a plan: coding → review → validation, with tracing in `.oh-my-captain/` |
| Consolidate | `oh-my-captain:consolidate` | `$consolidate` | Gathers lessons from every repo's `.oh-my-captain/memory.md` into one central file the captain reads at startup |

It also ships `omc`, an optional [terminal app](#terminal-app-omc) for browsing and curating that data: lessons, memories, plans and model config.

## Requirements

- Python 3.11 or newer (the skills and scripts use only the standard library; the terminal app needs Textual, which uv installs for you)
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

### Codex

Codex reads skills from `~/.agents/skills`. Clone the repo and run the installer, which links both skills there:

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
7. If `uv` is installed, offers to install the omc terminal app (see [Terminal app](#terminal-app-omc)). Without `uv` it prints how to install it.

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
python3 scripts/config.py set-unavailable codex 2027-01-08               # your config
python3 scripts/config.py set-unavailable codex 2027-01-08 --scope repo --repo .   # this repo only
```

### Checking the result

```sh
python3 scripts/config.py show --repo /path/to/repo
```

This prints JSON with `merged` (all layers combined) and `resolved`: each role's usable entries with their model, the harnesses that are unavailable, and any `unknown_refs` (entries naming a harness or tier that doesn't exist). A broken TOML file prints `config error: <file>: <message>` and exits 2.

## Use the captain

In a repo, give the captain a plan to execute:

- Claude Code: "Run this plan with oh-my-captain: …" (or point it at a plan file)
- Codex: `$oh-my-captain` followed by the plan

On startup it reads the model config, the central lessons file (`~/.oh-my-captain/memory/lessons.md`) and the repo's own `.oh-my-captain/memory.md`. Then it:

1. **Codes:** delegates the implementation to sub-agents or herdr workers. With herdr, workers live in a separate `workers` tab.
2. **Reviews:** has a different harness and model review the work, and judges the reviews. After 3 rounds without agreement it stops and gives you the facts.
3. **Validates:** checks the result against the plan, with two validators from different harnesses for complex work.
4. **Wraps up:** writes a short retro to `memory.md` and marks the plan finished.

For quick UI/UX iteration it can skip the workflow, after asking you.

### What it leaves in the repo

The captain creates `.oh-my-captain/` and adds it to `.gitignore`:

```
.oh-my-captain/
├── memory.md                    # lessons from this repo
└── plans/
    └── v1/                      # a new number for each new version of the plan
        ├── plan.md              # copy of the plan being executed
        ├── workers.md           # one line per dispatched worker
        ├── checklist.md         # current progress, enough to resume the work
        └── working_folder/      # briefs, reviews, reports
```

`workers.md` has one bullet per worker:

```
- <name> | <type> | <harness> <model> <effort> | <task summary> | <session id> | <outcome>
```

`memory.md` entries are tagged so they can be consolidated:

```
- [YYYY-MM-DD][<scope>][expires:YYYY-MM-DD] text
```

- `<scope>`: `tool:<name>` (a harness, CLI or environment quirk, e.g. `tool:herdr`), `user` (your standing rules), or `project` (a fact about this repo)
- `expires:` is optional, for facts that go stale
- Progress and status go in `checklist.md`, not `memory.md`

## Consolidate memories

Lessons learned in one repo (a herdr quirk, a Codex sandbox limit, a rule you gave the captain) are useful in every repo. Consolidate gathers them into one curated file, `~/.oh-my-captain/memory/lessons.md`, which the captain reads every time it starts.

### Set up once

Tell it where your repos live in `~/.oh-my-captain/config.toml`:

```toml
[consolidate]
roots = ["~/_desenv", "~/code"]
```

It looks for `*/.oh-my-captain/` one level under each root. Inside herdr it also picks up repos open in your panes.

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

### Harvest CLI

The skill drives this for you, but you can run it directly:

```sh
python3 scripts/harvest.py status                    # repos found, total and pending entries
python3 scripts/harvest.py scan                      # collect new entries into state/pending.jsonl
python3 scripts/harvest.py scan --roots ~/code       # one-off roots instead of the config
python3 scripts/harvest.py commit --decisions FILE   # record decisions (JSONL)
```

All commands take `--home PATH`; `scan` and `status` also take `--no-herdr`.

`commit` reads one JSON object per line: `{"id", "scope", "action", "note"}`, where `action` is `add`, `merge`, `keep-local` or `drop`. If any row is a `conflict` (or an unknown action) the whole commit is rejected and nothing is written (exit 1). A malformed file prints `decisions error: …` and exits 2.

## Terminal app (omc)

`omc` is a terminal app for looking at, and tidying up, everything the captain and consolidate write. Open it on a repo and you see two things side by side: the **global** data in `~/.oh-my-captain` (shared by every repo) and the data of **this folder** (its `.oh-my-captain/`).

```sh
omc                  # the current folder
omc /path/to/repo    # another folder
```

![The Lessons view: the navigation tree on the left, lessons grouped by section on the right](docs/images/omc-lessons.svg)

### What you can see

The tree on the left has two parts.

**Global**

| Node | What it shows |
|---|---|
| Lessons (n) | The central `memory/lessons.md`, grouped by section (`user`, `tool:claude`, …). Expired lessons are dimmed. |
| Config (roles, models) | The config after merging the shipped defaults, your `~/.oh-my-captain/config.toml` and this repo's override, plus which model each role resolves to. A harness taken out with `unavailable_until` is listed with its return date and skipped in the resolved list; references to models that don't exist show under `unknown_refs`. |
| Archive (n) | Every entry consolidate has processed: repo, scope, the decision (`add`, `merge`, `drop`, …) and the text. Type to filter. |
| Pending by repo | Each repo consolidate knows about, with its total and not-yet-consolidated entries. Use it to see when it's worth running consolidate again. |

**This folder**

| Node | What it shows |
|---|---|
| Memory (n) | The repo's `.oh-my-captain/memory.md`: date, scope (`user`, `project`, `tool:<name>`), expiry and text |
| Plans | One node per plan version with checklist progress (`v2 ✓ 3/5`). Open it for tabs: `plan.md`, `checklist.md`, `workers.md` and the working folder's files. |
| Config override | The repo's `.oh-my-captain/config.toml`, if it has one |

A folder with no captain data still shows `Memory (0)`, so you can add its first memory.

![A plan open on its plan.md tab, with progress in the tree](docs/images/omc-plan.svg)

![The Config view: merged settings and the model each role resolves to](docs/images/omc-config.svg)

![Pending by repo: how many entries each repo has, and how many consolidate hasn't seen](docs/images/omc-pending.svg)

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
| `g` / `f` | focus the Global / This folder tree |
| arrows / Enter | move through the tree; Enter expands or collapses a group |
| `m` | toggle rendered / raw Markdown |
| `r` | reload all data from disk |
| `t` | theme picker |
| `?` | help |
| `ctrl+p` | command palette (every action, searchable) |
| `a` / `e` / `d` | add / edit / delete an entry (Lessons, Memory; rendered view) |
| `/` | filter entries (Lessons, Memory) |

### Install, update, uninstall

The installer offers it as an optional step: `python3 scripts/install.py` asks before it runs `uv tool install --reinstall --editable <repo>`. Run it in a terminal so you can answer the prompt, or pass `--yes`. If uv is missing, the installer prints how to install it and asks you to re-run it.

If you use the Claude Code plugin from GitHub and don't have a clone, install the app directly:

```sh
uv tool install git+https://github.com/lucavgobbi/oh-my-captain
```

Update it with `git pull` in your clone (the editable install picks up the change), or with `uv tool upgrade oh-my-captain` for the GitHub install. Uninstall with:

```sh
uv tool uninstall oh-my-captain
```

If a dependency changes in `pyproject.toml`, re-run the installer step (it uses `--reinstall`) so uv picks it up. When the installer runs from the Claude plugin cache it doesn't install the app; use the GitHub command above.

The app and the Claude Code plugin update separately: the plugin refreshes when its version changes, and the app refreshes when you pull or upgrade it.

The screenshots use made-up demo data. Regenerate them with:

```sh
PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python docs/images/make_screenshots.py
```

## Development

Run the tests from the repo root. The stdlib suite runs without Textual (the terminal app's UI tests are skipped):

```sh
PYTHONPATH=scripts python3 -m unittest discover -s tests -v
```

The full suite, including the terminal app's UI tests, needs Textual:

```sh
PYTHONPATH=scripts uv run --no-project --with 'textual>=8.2,<9' python -m unittest discover -s tests -v
```

Validate the plugin manifest:

```sh
claude plugin validate .
```

Layout:

```
.claude-plugin/          plugin and marketplace manifests
skills/oh-my-captain/    captain skill, defaults.toml, Codex metadata
skills/consolidate/      consolidate skill, Codex metadata
scripts/config.py        model config CLI
scripts/harvest.py       memory harvest CLI
scripts/install.py       Codex installer
scripts/omc/             shared code (config, memory parsing, discovery, harvest state)
scripts/omc_app/         terminal app `omc` (Textual UI over scripts/omc)
tests/                   unittest suite
docs/superpowers/        design spec and implementation plan
```
