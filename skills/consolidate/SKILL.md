---
name: consolidate
description: "Consolidate oh-my-captain memories into the central memory. Use when the user asks to consolidate, harvest, or curate oh-my-captain memories or lessons across repos into the central lessons file."
---

# Consolidate

Harvest new repo memory entries into `<home>/memory/lessons.md`. Python does the collection, IDs, and state. You classify, propose, and wait for approval.

`<home>` is `$OMC_HOME`, or `~/.oh-my-captain` if unset.
`<base>` is this skill's directory, resolved with `realpath` so the `~/.agents/skills` symlink points into the repo. The plugin cache also works.
Script: `python3 "<base>/../../scripts/harvest.py"`. In the steps below, `harvest.py` means that script.

## Steps

1. **Scan.** Run `harvest.py scan [--home <home>]`.
   - Prints `nothing new` → run `harvest.py status`. If it lists repos, report that nothing is new and stop. If it lists none, show this config and stop. Do not guess roots:
     ```toml
     # ~/.oh-my-captain/config.toml
     [consolidate]
     roots = ["~/_desenv", "~/code"]
     ```
2. **Read.** Read `<home>/state/pending.jsonl` (one entry per line: `id, repo, source, scope, date, expires, text`) and `<home>/memory/lessons.md` if it exists. First run: no file yet.
3. **Classify each pending entry.** Scope is `tool:<name>`, `user`, or `project`. Pick one action:
   - `add`: new lesson.
   - `merge`: folds into an existing lesson. Cite it in `note`.
   - `conflict`: contradicts an existing lesson or another pending entry. Never merge silently.
   - `keep-local`: project facts that belong in the repo, not the central file.
   - `drop`: status, expired (`expires` before today), or one-off.
   - Entries from `workers` sources (`plans/v*/workers.md`): derive a lesson only with at least 3 consistent records across at least 2 repos. Otherwise `drop` with note `insufficient evidence`.
4. **Write proposals** to `<home>/state/`:
   - `lessons.proposed.md`: the full new file.
   - `decisions.jsonl`: one row per pending id, `{"id","scope","action","note"}`. Every pending id needs a row, or it stays pending.
   Format for `lessons.md`:
   - Heading `# oh-my-captain lessons`.
   - Sections in this order: `## user` first, then `## tool:<name>` alphabetically.
   - Lines `- [YYYY-MM-DD][expires:YYYY-MM-DD] text (repo, repo)`. The expires tag is optional.
   - Target: 150 lines or fewer.
5. **Show the user.**
   - Diff: `diff -u <home>/memory/lessons.md <home>/state/lessons.proposed.md`. On the first run, show the full file.
   - Conflicts: a numbered list. For each one, show the competing claims side by side with their repos and dates.
   - Counts of `drop` and `keep-local`.
   - Line count of the proposal.
6. **Wait for approval.** Do not write `<home>/memory/lessons.md` or run `commit` without an explicit yes.
   - The user rules on each conflict. Rewrite those rows to `merge`, `add`, or `drop` in `decisions.jsonl`, and update `lessons.proposed.md` to match.
   - On approval: copy `lessons.proposed.md` over `<home>/memory/lessons.md`, then run `harvest.py commit --decisions <home>/state/decisions.jsonl [--home <home>]`.
   - Exit 1 (`rejected`): a `conflict` or unknown action is still in the file. Nothing was written. Fix the rows and commit again.
   - Exit 2 (`decisions error:`): the file is malformed. Fix it and retry.
   - On rejection by the user: do not commit. Entries stay pending.
7. **Report.** Give the final line count of `lessons.md`. If it is over 150, propose specific cuts (superseded, expired, or merged-away lines) and wait for approval before applying them.

`harvest.py status` lists each repo with its total and pending counts. Use it when the user asks what is pending.

## lessons.md skeleton

```markdown
# oh-my-captain lessons

## user
- [2026-11-02][expires:2027-06-30] Ask before merging any PR; never auto-merge. (bike-trainer, retire-plan)

## tool:herdr
- [2026-11-20] Read pane output before sending keys to a pane. (retire-plan)
```
