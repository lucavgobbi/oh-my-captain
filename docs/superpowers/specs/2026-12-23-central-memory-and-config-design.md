# oh-my-captain: plugin layout, model config, structured memory, central memory

Date: 2026-12-23

## Intent

oh-my-captain runs in several repos (bike-trainer, retire-plan, lucavgobbi.github.io so far). Each run leaves `.oh-my-captain/` behind, and `memory.md` is where the value is. Today every repo relearns the same lessons on its own: opencode's TUI has no `-m` (seen in all three), Codex quota exhaustion (all three), the auto-mode classifier blocking approval keys (two), Codex's sandbox being unable to write `.git` (two). The skill also hard-codes model names that go stale ("codex use lua" while the repos run gpt-6-luna).

The goal is for lessons learned in one repo to reach the captain in every other repo. Models should be configured by the user instead of written into the skill. The skill itself should be cleaned up.

## Goals

1. A user-overridable model/harness config instead of hard-coded models.
2. Structured, dated, scoped entries in each repo's `memory.md`, so consolidation is mostly mechanical.
3. A consolidation skill, `oh-my-captain:consolidate`, that harvests repo memories into a central memory. Python does the deterministic part and Claude does the judgement.
4. The captain reads the central memory at startup.
5. Fix the review findings in `SKILL.md`.
6. Package the repo as a Claude Code plugin, keep it usable from Codex, and make the installed skill come from this repo instead of a hand-copied duplicate.

## Non-goals

- Consolidating `working_folder/` contents (briefs, reviews, reports). They are plan-specific and large. The harvester reads only `memory.md` and `workers.md`.
- Rewriting the coordination workflow (coding / review / validate) beyond the fixes listed.
- Any hosted service or database. Plain files only.

## Anti-goals

- **The central memory turns into a dump.** If the captain's startup file grows past what it can usefully read, the feature has failed even if the scripts work. Curated and short beats complete.
- **Silent merging of conflicting lessons.** Example: bike-trainer says free opencode reviewers "caught real bugs every wave", while retire-plan and the site repo say they were low quality or never gave a verdict. Conflicts go to the user.
- **Writing to the central memory without the user seeing the change.**
- **Personal or project-confidential facts leaking into the cross-project file.** Project facts stay in their repo.

## Constraints

- Python 3.11+ standard library only (`tomllib`, `json`, `hashlib`, `pathlib`, `argparse`). No pip installs. Machine has 3.13.6.
- The skill is used by both Claude Code and Codex (`~/.agents/skills/oh-my-captain/agents/openai.yaml` exists). Plugin namespacing (`oh-my-captain:consolidate`) is Claude Code only.
- `.oh-my-captain/` is gitignored in every repo, so harvested files are not under version control there.
- Existing `memory.md` files are untagged free-form bullets. The harvester must accept them.

## Approaches considered (central memory)

- **A. All-Claude.** The consolidate skill tells Claude to read every `memory.md` and rewrite a central file. Simple, but each run re-reads everything, can't tell what is new, and is non-deterministic about what it saw.
- **B. Python harvest + Claude curate (chosen).** A script finds repos, parses entries, gives each a stable ID, and records which IDs were already ingested. Claude only sees new entries, classifies and merges them, and shows the user a diff before writing. Cheap to re-run, auditable, and makes the anti-goals enforceable.
- **C. Fully scripted.** Rules and keyword matching sort entries with no LLM. Deterministic, but can't merge paraphrased duplicates or judge conflicts, and the legacy untagged entries defeat it.

The user's initial direction (Python for efficiency, a skill to kick it off) matches B.

## Decisions

### Who reads the central memory (captain's call, open to override)

Both the captain and the user. There are two files with different jobs:

- `~/.oh-my-captain/memory/lessons.md` is **curated and short**. The captain reads it at startup. It holds tool/harness lessons and the user's standing rules only. Target: under ~150 lines. Consolidation prunes expired and superseded entries.
- `~/.oh-my-captain/memory/archive.jsonl` is **everything harvested**, with provenance (repo, plan version, date, original text, classification, and what happened to it). The user reads and refines it, and it is the source for re-curating `lessons.md`. It is append-only, and a status field records merged / dropped / superseded.

### Plugin layout

```
.claude-plugin/plugin.json          # name: oh-my-captain
.claude-plugin/marketplace.json     # local marketplace so it can be installed from this repo
skills/oh-my-captain/SKILL.md       # the captain (moved from ./SKILL.md)
skills/oh-my-captain/agents/openai.yaml   # Codex metadata, brought in from the installed copy
skills/oh-my-captain/defaults.toml
skills/consolidate/SKILL.md
scripts/config.py
scripts/harvest.py
scripts/omc_lib/...                 # shared parsing (builder's call on module split)
tests/                              # unittest, stdlib
install.sh
```

The captain skill is invoked as `oh-my-captain:oh-my-captain` in Claude Code. That is accepted.

### Installation

`install.sh` does the following:

- symlinks `~/.agents/skills/oh-my-captain` → `<repo>/skills/oh-my-captain`, replacing the hand-copied folder after backing it up
- symlinks `~/.agents/skills/oh-my-captain-consolidate` → `<repo>/skills/consolidate`, for Codex
- tells the user how to install the plugin in Claude Code (`/plugin marketplace add <repo>`, then `/plugin install`)
- removes the `~/.claude/skills/oh-my-captain` symlink so Claude doesn't load the skill twice, but only after the plugin is installed

Each step prints what it will change and asks first. The script must be idempotent.

Skills reference scripts by a path relative to the skill directory (`../../scripts/...`). For Claude, this resolves through the plugin root. For Codex, it resolves through the symlink into the repo.

### Model config

Three TOML layers are merged key by key. The most specific wins:

1. `skills/oh-my-captain/defaults.toml` (ships with the skill)
2. `~/.oh-my-captain/config.toml` (the user's settings for every repo)
3. `<repo>/.oh-my-captain/config.toml` (one repo)

```toml
[harness.claude]
models = { small = "haiku", medium = "sonnet" }      # always latest

[harness.codex]
models = { medium = "gpt-6-luna" }
unavailable_until = "2027-01-08"                     # optional; skip harness until this date

[harness.opencode]
models = { small = "opencode/deepseek-v4.1-flash-free" }

[roles]                       # in order of preference
coding   = ["claude:medium", "codex:medium"]
review   = ["codex:medium", "claude:medium", "opencode:small"]
validate = ["claude:small", "opencode:small"]

[consolidate]
roots = ["~/_desenv"]         # where to look for */.oh-my-captain (user config, not in defaults)
```

- Tables merge recursively. Lists (e.g. a role's preference list) are **replaced**, not concatenated, so a user can reorder.
- `python3 scripts/config.py show [--repo PATH]` prints the merged config as JSON, plus a `resolved` section:
  - for each role, the preference list with unavailable harnesses filtered out (today's date vs `unavailable_until`)
  - each `harness:tier` reference resolved to a model id
  - unknown references are reported, not fatal
- `config.py set-unavailable <harness> <date> [--scope user|repo]` writes `unavailable_until`, so the captain can record a quota exhaustion in config instead of memory.
- The skill stops naming models. It refers to tiers and roles only, plus one rule: when there are two reviewers or validators, they come from different harnesses where the resolved config allows.
- The defaults reflect what the three repos actually used: Claude haiku/sonnet, Codex gpt-6-luna, opencode free. The skill's old "codex use lua" line is dropped.

### Structured repo memory (`memory.md` entry format)

A new entry has this format:

```
- [2026-12-23][tool:herdr] `pane wait-output --match X` also matches the echoed command; use --regex "(?m)^X\s*$".
- [2026-12-23][user] Approve worker prompts one at a time; never "don't ask again".
- [2026-12-23][project] retire-plan master blocks direct pushes; changes need a PR.
- [2026-12-23][tool:codex][expires:2027-01-08] Codex quota exhausted.
```

- Scopes are `tool:<name>` (any harness, CLI or environment, including `tool:claude-code` and `tool:shell`), `user` (standing rules/preferences from the user), and `project`.
- `expires:` is optional.
- Status (usage percentages, "M2 done at <sha>", which panes are open) goes in `checklist.md`, never in `memory.md`.
- Legacy untagged bullets stay as they are. The harvester marks them `scope: unknown`, and Claude classifies them during consolidation. Existing files are not rewritten.

### Harvester (`scripts/harvest.py`)

- **Discovery:** for each `roots` dir, find `*/.oh-my-captain/memory.md` one level deep. If `HERDR_ENV=1`, also add the cwds of live herdr panes (`herdr pane list`), walking up to the dir containing `.oh-my-captain/`. Herdr failures are ignored. Results are de-duplicated by resolved path.
- **Parsing:**
  - `memory.md` is split into top-level bullets. Continuation lines (indented) belong to the previous bullet. The `# heading` is skipped. Tags are parsed when present, and a leading date in the text (e.g. `2026-12-12 12:01`) is used when there is no tag.
  - `plans/v*/workers.md` gives worker records: `type | harness | model | task | outcome`. The format is free-form today, so the parsing is best-effort. Worker records are harvested as `scope: workers` so Claude can derive reviewer-quality lessons from them. They never go into `lessons.md` directly.
- **IDs:** `sha256(repo_name + "\n" + normalized_text)[:12]`. Normalizing collapses whitespace and strips tags. Editing an entry's wording makes it a new entry, which is accepted.
- **State:** `~/.oh-my-captain/state/harvest.json` maps id → `{repo, first_seen, ingested_at|null}`.
- **Commands:**
  - `harvest.py scan` writes `~/.oh-my-captain/state/pending.jsonl` with entries not yet ingested and prints counts per repo/scope.
  - `harvest.py commit --ids-from <file>` marks ids as ingested and appends their final record (classification + action) to `archive.jsonl`. The file is the decisions JSONL Claude produced.
  - `harvest.py status` prints repos found, totals, and pending counts.
- A `scan` with nothing new says so and exits 0.

### Consolidate skill (`skills/consolidate/SKILL.md`)

Steps:

1. Run `harvest.py scan`. If nothing is pending, stop.
2. Read `pending.jsonl` and the current `lessons.md`.
3. Classify each pending entry as `tool:<name>` / `user` / `project` / `status` / `workers`. Choose one action:
   - `add` (new lesson)
   - `merge` (into an existing lesson; cite which)
   - `conflict` (contradicts an existing or another pending entry)
   - `keep-local` (project facts)
   - `drop` (status, expired, one-off)
4. Derive reviewer/model-quality lessons from `workers` entries only when several entries point the same way. Otherwise record nothing.
5. Write the proposed new `lessons.md` and a decisions JSONL to `~/.oh-my-captain/state/`. Show the user the diff of `lessons.md`, the list of conflicts with the competing claims side by side, and counts of dropped / kept-local.
6. After the user approves (conflicts resolved by the user), replace `lessons.md`, then run `harvest.py commit`. If the user rejects, nothing is committed and the entries stay pending.
7. Report: the line count of `lessons.md`, and if it is over the ~150-line target, propose cuts.

`lessons.md` is grouped by scope (`## user`, `## tool:herdr`, `## tool:codex`, ...). Each line keeps its date, its `expires:` tag, and the source repos, e.g. `(bike-trainer, retire-plan)`.

### Captain skill changes (`skills/oh-my-captain/SKILL.md`)

1. **New "Starting up" step** (before taking the plan):
   - run `config.py show --repo .`
   - read `~/.oh-my-captain/memory/lessons.md` if it exists
   - read `.oh-my-captain/memory.md`
   - ignore lessons whose `expires:` has passed
2. Model picking section rewritten in terms of roles/tiers from the resolved config (see Model config). If a harness hits its quota mid-run, use `config.py set-unavailable`.
3. **Memory section** documents the entry format (tags, scope, expiry) and the rule that status goes in `checklist.md`.
4. `workers.md` gains an **Outcome** field: for reviewers and validators, whether they reached a verdict and how many findings were accepted or rejected; for coders, whether the work needed rework. The section was already renamed from `agents.md` (done 2026-12-23: 17 files in three repos renamed, and one reference in `retire-plan` `plans/v1/checklist.md` updated).
5. **New "Wrapping up a plan" step:**
   - after validation passes, write a short retro to `memory.md`: lessons tagged with scope, and which workers' outputs held up
   - suggest running `oh-my-captain:consolidate` if the repo's pending count is large
6. Description: drop "Jira-backed". Nothing in the skill uses Jira.
7. Typo fixes: "herder" → `herdr`, "an manage" → "and manage", "progress though" → "progress through", the "How Are You?" heading → "Who you are", "live of that tab" → "live in that tab".

The approval-key / auto-mode-classifier lesson is **not** written into the skill. It is environment behaviour, and it will arrive via the first consolidation as a `tool:claude-code` lesson.

### First run

After implementation, run consolidate once over the three repos. This seeds `lessons.md` from the ~117 existing bullets. Expect many `conflict` and `keep-local` items. That run is the acceptance test for the anti-goals: the result must be short, and the opencode-reviewer conflict must be shown to the user, not merged.

## Testing

- `unittest` (stdlib) tests for:
  - config merging (table merge, list replace, unavailability by date, unknown refs)
  - memory parsing (tagged, legacy, continuation lines, leading-date extraction)
  - ID stability
  - scan/commit state transitions
  - discovery with herdr absent
- Fixtures are trimmed copies of real `memory.md` shapes, stored in `tests/fixtures/`, with no personal data beyond what is already in this repo.
- Scripts take `--home` (default `~/.oh-my-captain`) and `--roots` overrides so tests never touch the real home directory.

## Left to the builder

- Internal module split under `scripts/`, CLI output formatting, and the exact `workers.md` parsing heuristics.
- Wording of the two SKILL.md files, within the content listed above.
- Whether `install.sh` is bash or a Python script.
- `plugin.json` / `marketplace.json` details, following current Claude Code plugin docs.
- The Codex-side skill name for consolidate (`oh-my-captain-consolidate` proposed). Check that Codex reads the name from frontmatter and adjust if needed.
