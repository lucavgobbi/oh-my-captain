# oh-my-captain: plugin, model config, central memory — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn oh-my-captain into a plugin with a user-overridable model config, structured repo memory, and an `oh-my-captain:consolidate` skill that harvests repo memories into a curated central memory the captain reads at startup.

**Architecture:** Stdlib Python package `scripts/omc/` (config merge, memory parsing, repo discovery, harvest state) behind two CLIs (`scripts/config.py`, `scripts/harvest.py`). Python does the deterministic work. The two SKILL.md files tell Claude/Codex when to call the CLIs and how to judge what they return. `scripts/install.py` links the repo into `~/.agents/skills` for Codex. Claude Code installs it as a plugin.

**Tech Stack:** Python ≥3.11 stdlib only (`tomllib`, `json`, `hashlib`, `pathlib`, `argparse`, `unittest`, `subprocess`), Markdown skills, Claude Code plugin manifest.

**Spec:** `docs/superpowers/specs/2026-12-23-central-memory-and-config-design.md`

## Global Constraints

- Python 3.11+ standard library only. No pip installs.
- All tests: `PYTHONPATH=scripts python3 -m unittest discover -s tests -v`. Tests never touch the real `~`: every script takes `--home` (default `~/.oh-my-captain`) and harvest/discovery take `--roots`.
- Central memory home layout: `<home>/config.toml`, `<home>/memory/lessons.md`, `<home>/memory/archive.jsonl`, `<home>/state/harvest.json`, `<home>/state/pending.jsonl`.
- Memory entry format: `- [YYYY-MM-DD][<scope>][expires:YYYY-MM-DD] text`. Scope is `tool:<name>` | `user` | `project`, and the expires tag is optional.
- Config layers, most specific last: `skills/oh-my-captain/defaults.toml` → `<home>/config.toml` → `<repo>/.oh-my-captain/config.toml`. Tables merge recursively. Lists are replaced.
- Entry ID: `sha256(repo_name + "\n" + normalized_text).hexdigest()[:12]`.
- Never write `lessons.md` or commit harvest state without the user's approval (enforced in the consolidate skill text).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Messy legacy `memory.md`:** a `# heading`, blank lines, indented continuation lines, nested `  - ` sub-bullets, or a line of prose before the first bullet. Continuations and sub-bullets join the previous bullet, and prose before the first bullet is ignored. *(Task 3: `test_continuations_and_noise`)*
2. **A repo with `.oh-my-captain/plans/` but no `memory.md`.** It is still discovered, and its `workers.md` records are harvested with no crash. *(Task 4: `test_repo_without_memory_md`; Task 5: `test_scan_repo_without_memory`)*
3. **The same repo reached twice,** via `--roots` and via a herdr pane cwd deep inside it, or via a symlinked path. It is reported once. *(Task 4: `test_dedupe_roots_and_herdr`)*
4. **Malformed TOML in the user or repo config.** `config.py` exits 2 with `config error: <path>: <message>` on stderr and no traceback. *(Task 2: `test_cli_bad_toml`)*
5. **Re-running after a partial or repeated commit.** Committing the same decisions twice doesn't duplicate archive rows, a decisions row whose id isn't pending is reported and skipped, and a `conflict` row is rejected. *(Task 5: `test_commit_idempotent`, `test_commit_rejects_conflict`)*

---

### Task 1: Plugin skeleton

**Files:**
- Move: `SKILL.md` → `skills/oh-my-captain/SKILL.md` (currently untracked. `git add` it at the new path. Content unchanged until Task 7.)
- Create: `skills/oh-my-captain/agents/openai.yaml` (copy verbatim from `~/.agents/skills/oh-my-captain/agents/openai.yaml`)
- Create: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
- Create: `scripts/omc/__init__.py` (empty), `tests/__init__.py` (empty)
- Test: `tests/test_layout.py`
- Modify: `README.md` (one paragraph: what it is, the test command, install pointer to Task 8)

**Interfaces:**
- Produces: `REPO = Path(__file__).resolve().parents[1]` convention in tests. The skill paths `skills/oh-my-captain/` and `skills/consolidate/` are used by every later task.

- [ ] **Step 1: Write `tests/test_layout.py`**
  - `test_plugin_manifest`: `json.loads(.claude-plugin/plugin.json)["name"] == "oh-my-captain"`
  - `test_marketplace_lists_plugin`: marketplace JSON has a `plugins` entry with `name == "oh-my-captain"` and `source == "./"`
  - `test_captain_skill_frontmatter`: `skills/oh-my-captain/SKILL.md` starts with `---\nname: oh-my-captain\n`
- [ ] **Step 2: Run the tests.** Expected: 3 failures, because the files are missing.
- [ ] **Step 3: Create the files.** Check field names against current Claude Code plugin docs (the `claude-code-guide` agent or code.claude.com): `plugin.json` needs `name`, `description` and `version: "0.1.0"`, and `marketplace.json` needs `name: "oh-my-captain"`, `owner` and `plugins`. Use `git mv`-equivalent: `mkdir -p skills/oh-my-captain && mv SKILL.md skills/oh-my-captain/`.
- [ ] **Step 4: Run the tests.** Expected: 3 PASS.
- [ ] **Step 5: Commit** `.claude-plugin/ skills/ scripts/omc/__init__.py tests/ README.md` with the message "Restructure as Claude Code plugin".

---

### Task 2: Model config (`omc.config` + `scripts/config.py` + `defaults.toml`)

**Files:**
- Create: `skills/oh-my-captain/defaults.toml`, `scripts/omc/config.py`, `scripts/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `class ConfigError(Exception)` (message includes the file path)
  - `deep_merge(base: dict, override: dict) -> dict`
  - `load_layers(defaults: Path, user: Path, repo: Path | None) -> dict`. Missing files are skipped, and bad TOML raises `ConfigError`.
  - `resolve(cfg: dict, today: date) -> dict`. Returns `{"roles": {role: [{"ref": "codex:medium", "harness": "codex", "model": "gpt-6-luna"}...]}, "unavailable": {harness: "YYYY-MM-DD"}, "unknown_refs": [str]}`.
  - `set_unavailable(path: Path, harness: str, until: str) -> None`
  - `default_home() -> Path`, which returns `Path(os.environ.get("OMC_HOME", "~/.oh-my-captain")).expanduser()`
- Consumes: nothing.

`defaults.toml` contents are exactly the spec's example **without** the `[consolidate]` table and **without** `unavailable_until`. Add `[consolidate]` with `roots = []`.

- [ ] **Step 1: Write the tests**
  - `test_deep_merge_tables_and_lists`: merging `{"a":{"x":1,"y":[1,2]},"b":1}` with `{"a":{"y":[3]}}` gives `{"a":{"x":1,"y":[3]},"b":1}`.
  - `test_layers_precedence`: repo beats user beats defaults for `harness.codex.models.medium`.
  - `test_missing_layers_ok`: a nonexistent user/repo path returns the defaults.
  - `test_resolve_filters_unavailable`: with codex `unavailable_until="2027-01-08"`, `today=2026-12-23` leaves no codex refs in `roles.review`, and `today=2027-01-08` puts codex back (the until date itself counts as available).
  - `test_resolve_unknown_ref`: `review=["claude:huge"]` gives `unknown_refs == ["claude:huge"]` and an empty review list.
  - `test_set_unavailable_existing_and_new_section`: on a file with `[harness.codex]` and an existing `unavailable_until`, the value is replaced. On a file without the section, `[harness.codex]\nunavailable_until = "…"` is appended. Either way, `tomllib` reloads it with the new value, and the other keys are untouched.
  - `test_cli_show_json`: run `subprocess` `python3 scripts/config.py show --home <tmp> --repo <tmp_repo> --today 2026-12-23`. Exit 0. stdout JSON has keys `merged` and `resolved`.
  - `test_cli_bad_toml`: the user config contains `[[[`. Exit code 2, stderr starts with `config error:` and contains the path, and `"Traceback"` does not appear in stderr.
- [ ] **Step 2: Run** `PYTHONPATH=scripts python3 -m unittest tests.test_config -v`. Expected: ImportError/failures.
- [ ] **Step 3: Implement `omc/config.py`.** `set_unavailable` edits the text line by line, because stdlib can't write TOML:
  - find the line `[harness.<name>]`
  - within that section (until the next `[` line), replace the `unavailable_until =` line, or insert it right after the header
  - if the header is absent, append the section
- [ ] **Step 4: Implement `scripts/config.py`.** Subcommands:
  - `show [--repo PATH] [--home PATH] [--today YYYY-MM-DD]`: prints indented JSON `{"merged":…, "resolved":…}`.
  - `set-unavailable HARNESS DATE [--scope user|repo] [--repo PATH] [--home PATH]`: the default scope is `user`, and the target file is created if missing.

  The defaults path is `Path(__file__).resolve().parents[1] / "skills/oh-my-captain/defaults.toml"`. `ConfigError` is caught in `main`, printed and exits 2.
- [ ] **Step 5: Run the tests.** Expected: all PASS.
- [ ] **Step 6: Commit** "Add layered model config".

---

### Task 3: Memory and workers parsing (`omc.memory`)

**Files:**
- Create: `scripts/omc/memory.py`, `tests/fixtures/memory_legacy.md`, `tests/fixtures/memory_tagged.md`, `tests/fixtures/workers_v6.md`
- Test: `tests/test_memory.py`

**Interfaces:**
- Produces:
  - `@dataclass Entry: id: str, repo: str, source: str, scope: str, date: str | None, expires: str | None, text: str`
    - `source` is the repo-relative path, e.g. `memory.md` or `plans/v6/workers.md`
    - `scope` is one of `tool:<name>`, `user`, `project`, `unknown`, `workers`
  - `normalize(text: str) -> str`: strips leading tags, collapses whitespace, strips the text
  - `entry_id(repo: str, text: str) -> str`
  - `parse_memory(text: str, repo: str, source: str = "memory.md") -> list[Entry]`
  - `parse_workers(text: str, repo: str, source: str) -> list[Entry]`: one Entry per `- ` bullet or non-header table row, with `scope="workers"`, `text` = the line with the leading `- ` removed, and `date=None`
- Consumes: nothing.

Fixtures are trimmed copies of the real shapes:
- legacy: a `# oh-my-captain memory — x` heading, then untagged bullets, including one starting `2026-12-12 12:01 Codex …`, one starting `User (2026-12-06): …`, and one with an indented continuation line
- tagged: the four example lines from the spec
- workers: copied from `bike-trainer/.oh-my-captain/plans/v6/workers.md`

- [ ] **Step 1: Write the tests**
  - `test_tagged_entries`: 4 entries. Scopes are `["tool:herdr","user","project","tool:codex"]`. The last entry has `expires == "2027-01-08"`, every `date == "2026-12-23"`, and `text` has no `[...]` prefix.
  - `test_legacy_entries`: scopes are all `"unknown"`. The `2026-12-12 12:01 Codex…` entry has `date == "2026-12-12"`. The `User (2026-12-06)` entry has `date is None` (only a *leading* date counts).
  - `test_continuations_and_noise`: input `"# H\nintro prose\n- a\n  more a\n  - sub a\n\n- b\n"` gives 2 entries with texts `"a more a - sub a"` (after normalize) and `"b"`.
  - `test_id_stable_and_tag_insensitive`: `entry_id("r","[2026-12-23][user] x  y") == entry_id("r","x y")`, it differs across repos, and its length is 12.
  - `test_unknown_tag_kept_in_text`: `- [WIP] thing` gives scope `unknown` and text `[WIP] thing`. Only recognized tags are stripped: a date, `user`, `project`, `tool:*`, `expires:*`.
  - `test_parse_workers`: the v6 fixture gives 5 entries, all with scope `workers`. The header line `# v6 agents` is excluded.
- [ ] **Step 2: Run the tests.** Expected: fail.
- [ ] **Step 3: Implement `omc/memory.py`.**
  - A bullet starts at a line matching `^- `.
  - Lines that start with whitespace and follow a bullet are joined to it.
  - Blank lines end nothing: a following indented line still continues the bullet.
  - Leading tags are peeled with `^\[([^\]]+)\]` repeatedly, but only while the tag is recognized.
  - With no date tag, a leading `^\d{4}-\d{2}-\d{2}` in the text sets the date, and the text is kept as-is.
  - `entry_id` hashes `normalize(text)`.
  - For `parse_workers`, table rows are lines starting with `|` that aren't the header/separator row. The header is the first `|` row, and the separator matches `^\|[\s:|-]+\|$`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Parse repo memory and worker records".

---

### Task 4: Repo discovery (`omc.discover`)

**Files:**
- Create: `scripts/omc/discover.py`
- Test: `tests/test_discover.py`

**Interfaces:**
- Produces:
  - `find_repos(roots: list[Path], herdr_cwds: list[Path] | None = None) -> list[Path]`: returns sorted, `resolve()`d repo dirs. A repo dir is one that contains a `.oh-my-captain/` directory.
  - `herdr_pane_cwds() -> list[Path]`: returns `[]` unless `os.environ.get("HERDR_ENV") == "1"`. It runs `herdr workspace list`, then `herdr pane list --workspace <id>` for each workspace, and collects `result.panes[].cwd`. Any `OSError`, `CalledProcessError`, timeout (5 s per call) or JSON error gives `[]`.
- Consumes: nothing.

- [ ] **Step 1: Write the tests** (in a temp dir)
  - `test_roots_one_level`: `root/a/.oh-my-captain/memory.md` and `root/b/.oh-my-captain/plans/` are found. `root/c/` (no `.oh-my-captain`) and `root/x/y/.oh-my-captain` (two levels deep) are not.
  - `test_repo_without_memory_md`: `b` above is included.
  - `test_dedupe_roots_and_herdr`: `herdr_cwds=[root/a/src/deep, symlink_to_a]` together with `roots=[root]` gives `a` once. A herdr cwd walks up to the nearest ancestor that contains `.oh-my-captain/`.
  - `test_herdr_absent`: with `HERDR_ENV` unset, `herdr_pane_cwds() == []`. With `HERDR_ENV=1` and `PATH` set to an empty temp dir, it is also `[]`.
- [ ] **Step 2: Run the tests.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Discover oh-my-captain repos".

---

### Task 5: Harvest state and CLI (`omc.state` + `scripts/harvest.py`)

**Files:**
- Create: `scripts/omc/state.py`, `scripts/harvest.py`
- Test: `tests/test_harvest.py`

**Interfaces:**
- Consumes:
  - `omc.memory.parse_memory`, `parse_workers`, `Entry` (Task 3)
  - `omc.discover.find_repos`, `herdr_pane_cwds` (Task 4)
  - `omc.config.load_layers`, `default_home` (Task 2), for `consolidate.roots`
- Produces:
  - `collect(repos: list[Path]) -> list[Entry]`: reads `.oh-my-captain/memory.md` and `.oh-my-captain/plans/v*/workers.md`. `repo` is `repo_dir.name`.
  - `scan(home: Path, entries: list[Entry], now: str) -> dict`
    - updates `<home>/state/harvest.json`, which maps id → `{"repo","first_seen","ingested_at"}`
    - writes `<home>/state/pending.jsonl` (one `asdict(Entry)` per line, holding every entry with `ingested_at is None`)
    - returns `{"pending": int, "by_repo": {repo: {scope: n}}}`
  - `commit(home: Path, decisions_path: Path, now: str) -> dict`
    - Each decisions row is `{"id","scope","action","note"}`, with `action` in `add|merge|keep-local|drop`.
    - For each row whose id is pending: append `{**entry, "scope": row.scope, "action", "note", "ingested_at": now}` to `<home>/memory/archive.jsonl` and set `ingested_at`.
    - Returns `{"committed": n, "skipped": [ids], "rejected": [ids]}`.
    - If any row is `conflict` or has an unknown action, the whole commit is rejected with no writes, and `rejected` lists those ids.
    - Afterwards, `pending.jsonl` is rewritten without the committed ids.
  - CLI:
    - `harvest.py scan|status [--home] [--roots DIR ...] [--no-herdr]`
    - `harvest.py commit --decisions FILE [--home]`
    - Without `--roots`, roots come from the merged config's `consolidate.roots`, with `~` expanded.
    - `scan` prints the summary. It exits 0 even when nothing is pending, printing `nothing new`.
    - `status` prints each repo path, its total entry count and its pending count.
- [ ] **Step 1: Write the tests** (temp home + temp roots built from the Task 3 fixtures)
  - `test_scan_then_rescan`: the first scan has `pending == N`. A second scan with no changes still gives `pending == N`, and `harvest.json` has N keys with the original `first_seen` unchanged.
  - `test_scan_repo_without_memory`: a repo with only `plans/v1/workers.md` contributes `workers` entries.
  - `test_commit_moves_to_archive`: commit decisions for 2 ids. archive.jsonl gains 2 lines with `action` and `ingested_at`, pending drops by 2, and a rescan doesn't bring them back.
  - `test_commit_idempotent`: committing the same decisions file again gives `committed == 0`, `skipped == both ids`, and no new archive lines.
  - `test_commit_rejects_conflict`: one row with `action:"conflict"` rejects the whole commit, the archive file is unchanged, and the CLI exits 1.
  - `test_cli_roots_from_config`: `<home>/config.toml` with `[consolidate] roots=["<tmp_root>"]` makes `harvest.py scan --home <home> --no-herdr` find the fixture repos.
- [ ] **Step 2: Run the tests.** Expected: fail.
- [ ] **Step 3: Implement.** JSON files are written atomically: write to `*.tmp`, then `os.replace`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add harvest scan/commit/status".

---

### Task 6: Consolidate skill

**Files:**
- Create: `skills/consolidate/SKILL.md`
- Test: `tests/test_layout.py` (extend)

**Interfaces:**
- Consumes: the `harvest.py` CLI (Task 5), `config.py show` (Task 2), and the decisions row format `{"id","scope","action","note"}` (Task 5).

The content follows spec section "Consolidate skill", steps 1–7. The decisions are:

- **Frontmatter.** `name: consolidate`. The description says to use it when the user asks to consolidate or harvest oh-my-captain memories into the central memory.
- **Script paths.** `python3 "<this skill's base directory>/../../scripts/harvest.py"`. State in one line that it works through the plugin cache and through the `~/.agents/skills` symlink.
- **Working files.** Proposals are written to `<home>/state/lessons.proposed.md` and `<home>/state/decisions.jsonl`.
- **Showing the change.** Show `diff -u <home>/memory/lessons.md <home>/state/lessons.proposed.md`, or the full file on the first run.
- **Conflicts.** Present each conflict as a numbered item with the competing claims and their repos/dates. After the user rules, rewrite those rows to `merge`/`add`/`drop` before `commit`.
- **Format of `lessons.md`.**
  - The heading is `# oh-my-captain lessons`.
  - Sections go in this order: `## user` first, then `## tool:<name>` alphabetically.
  - Each line is `- [date][expires:…] text (repo, repo)`.
  - The target is ≤150 lines. If over, propose cuts.
- **Never** write `<home>/memory/lessons.md` or run `commit` before explicit approval.
- **The worker rule.** Lessons from `workers` entries need at least 3 consistent records across at least 2 repos. Otherwise they become `drop` with the note `insufficient evidence`.
- **Codex naming.** Check whether Codex names skills by frontmatter `name` or by folder. If it uses frontmatter, a bare `consolidate` is ambiguous there, so add an `agents/openai.yaml` with `display_name: "Oh My Captain: Consolidate"`. Keep `name: consolidate` so Claude's namespaced name stays `oh-my-captain:consolidate`.

- [ ] **Step 1: Extend `test_layout.py`** with `test_consolidate_skill`: the frontmatter `name: consolidate` is present, and the body mentions `harvest.py scan`, `harvest.py commit` and `lessons.proposed.md`.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Write the skill.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add consolidate skill".

---

### Task 7: Captain skill update

**Files:**
- Modify: `skills/oh-my-captain/SKILL.md`
- Test: `tests/test_layout.py` (extend)

**Interfaces:**
- Consumes: `config.py show --repo .` and `config.py set-unavailable` (Task 2), the memory entry format (Global Constraints), and `<home>/memory/lessons.md` (Task 6).

Apply spec section "Captain skill changes", items 1–7:

- **Starting up:** a new section before "Getting Started".
- **Picking Models and Harnesses:** rewritten in terms of roles/tiers. The "use sonnet or haiku / lua / any free model" lines are removed. Keep the workers-tab rule.
- **Memory:** gains the entry format and the rule "status goes in checklist.md".
- **`workers.md` fields:** gain `Outcome`.
- **Wrapping up a plan:** a new section after "Validate Implementation".
- **Description:** "Coordinate a fleet of agents to execute a plan by delegating to sub-agents or herdr-launched harnesses. Use only when the user asks to run a plan with oh-my-captain."
- **Typos:** fixed as listed in the spec.
- **Script paths:** use the same `<this skill's base directory>/../../scripts/…` convention as Task 6.

- [ ] **Step 1: Extend `test_layout.py`** with `test_captain_skill_content`:
  - The text contains `config.py show`, `lessons.md`, `workers.md`, `Outcome`, `checklist.md` and `[tool:`.
  - It does **not** contain `Jira`, `herder`, `lua` or `agents.md`.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Edit the skill.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Update captain skill: config, memory format, startup and wrap-up".

---

### Task 8: Installer

**Files:**
- Create: `scripts/install.py` (implementing the spec's `install.sh` as Python, for testability. The README calls it `python3 scripts/install.py`.)
- Test: `tests/test_install.py`
- Modify: `README.md` (install section)

**Interfaces:**
- Produces: `plan_actions(home_dir: Path, repo: Path) -> list[Action]`, `apply(actions, confirm: Callable[[str], bool]) -> None`, and the CLI `install.py [--home-dir PATH] [--yes]`. `--home-dir` defaults to `Path.home()`.
- `Action` is a dataclass with `kind` (one of `backup`, `symlink`, `remove`, `note`), `path`, `target` and `description`.

The actions, in order:

1. If `~/.agents/skills/oh-my-captain` is a real directory, `backup`: rename it to `oh-my-captain.bak-YYYYMMDD`.
2. `symlink` `~/.agents/skills/oh-my-captain` → `<repo>/skills/oh-my-captain`.
3. `symlink` `~/.agents/skills/oh-my-captain-consolidate` → `<repo>/skills/consolidate`.
4. `note`: print the commands `/plugin marketplace add <repo>` and `/plugin install oh-my-captain@oh-my-captain`.
5. If `~/.claude/skills/oh-my-captain` is a symlink, `remove`, with the description "only after the plugin is installed".

An action that is already satisfied (the symlink already points at the target) is omitted. Each non-note action asks `confirm(description)` unless `--yes` is given. The script never deletes a real directory, only renames it.

- [ ] **Step 1: Write the tests** (fake home in a temp dir)
  - `test_fresh_home`: the actions are 2 symlinks + 1 note.
  - `test_existing_copy_backed_up`: a real dir gives a `backup` first, and after `apply(…, lambda _: True)` the `.bak-*` dir exists with the original `SKILL.md` and the symlink resolves to the repo.
  - `test_idempotent`: after applying, `plan_actions` returns only the note, plus the remove if applicable.
  - `test_declined_step_skipped`: `confirm` returning False leaves the filesystem unchanged.
  - `test_claude_symlink_removed`: a `~/.claude/skills/oh-my-captain` symlink produces a `remove` action, and a real dir there produces no action.
- [ ] **Step 2: Run the tests.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** "Add installer".

---

### Task 9: Install and first consolidation (with the user)

No new code. This is the spec's acceptance run, and every step needs the user present.

- [ ] **Step 1: Run the full suite.** Expected: all PASS.
- [ ] **Step 2: Install.**
  - Show the user the output of `python3 scripts/install.py` (without `--yes`) and get their confirmation for each step.
  - The user runs the two `/plugin` commands.
  - Then confirm removal of the `~/.claude/skills` symlink.
- [ ] **Step 3: Create the user config.** Ask the user before writing `~/.oh-my-captain/config.toml` with `[consolidate] roots = ["~/_desenv"]`. Run `config.py show --repo ../bike-trainer`. Expected: the roles resolve and `unknown_refs` is empty.
- [ ] **Step 4: Check the harvest.** Run `harvest.py status`. Expected: bike-trainer, retire-plan and lucavgobbi.github.io are listed, and the pending count is about 117 memory entries plus the worker records.
- [ ] **Step 5: Run `oh-my-captain:consolidate`.** Acceptance:
  - `lessons.proposed.md` is ≤150 lines.
  - The opencode free-reviewer quality disagreement (bike-trainer vs retire-plan / lucavgobbi.github.io) is presented as a conflict, not merged.
  - Usage-percent lines are `drop`.
  - Project facts are `keep-local`.
- [ ] **Step 6: Commit the state.** After the user approves, the skill writes `lessons.md` and commits the harvest state. Run `harvest.py scan` again. Expected: `nothing new`.
