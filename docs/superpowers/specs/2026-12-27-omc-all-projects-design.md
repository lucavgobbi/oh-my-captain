# omc: every project in one window

Short design, approved in conversation on 2026-12-27.

## Intent

`omc` should show every project the captain knows about in one window, so the
user can watch all their plans, boards and memories without opening `omc` once
per repo. The folder `omc` starts in no longer limits what is shown; it only
decides which project section is expanded and listed first.

## Decisions (the user's)

- `omc` always lists every known project. There is no single-project mode and
  no `--all-repos` flag.
- Each project section is headed by its folder name (no more "This folder").
- The bare folder argument is replaced by `--repo PATH` (default: the current
  folder). It only picks the startup project.
- `--home` stays as it is (global folder; `$OMC_HOME` still respected).
- No backwards compatibility for the removed positional argument.
- Approach A: each project section carries its own folder (its own
  `Context`). Views under a section load from that project, and memory add /
  edit / delete act on that project only. The app no longer has a single
  "current folder"; the startup folder only orders and expands sections.

## Calls made by Claude (approved with the design)

- Known projects = the same discovery Board (all repos) uses: registry
  (`~/.oh-my-captain/repos.json`), herdr panes, consolidate `roots`.
- Order: startup project first and expanded; the others sorted by folder name
  and collapsed. Each section header shows `! n · ● m` (needs you, in
  progress) like the Board nodes, plain when both are zero.
- Two projects with the same folder name: header adds the parent folder,
  e.g. `api (work)`.
- A startup folder with no captain data still gets its section, first
  ("no captain data" + Memory (0)), so a first memory can be added there.
- `f` jumps to the startup project's section.
- Each section holds what "This folder" holds today: Memory, Board, Plans,
  Config override. The per-repo Board shows that project.
- Live refresh covers every listed project. A project registered after `omc`
  started appears on `r` (full refresh, with discovery), as on the board.
- Expanded/collapsed state and the cursor survive refreshes (as now).
- README and screenshots updated.

## Approaches considered

- **A. Per-section folder (chosen).** Each project node carries its own
  context; actions read the context of the section on screen. Bigger change
  (about 20 places read "the folder"), but a memory can't be written to the
  wrong repo.
- **B. One current folder switched on cursor move.** Small diff, but hidden
  state: the 2 s poll and the add/edit/delete dialogs read it at different
  moments, so a write could land in the wrong repo.
- **C. One app per project.** Not one window; dropped.

## Non-goals

- No change to Global, Board (all repos), consolidate or the `omc board`
  subcommands.
- No watching the registry for new projects between full refreshes.

## Tests to cover

- Two projects side by side: both sections present, headed by folder names,
  startup one first and expanded, the other collapsed with its counts.
- Adding a memory under project B writes only B's `memory.md`.
- Selecting B's Board / Plans / Config override shows B's data.
- Same-name projects get the parent-folder suffix.
- Startup folder without captain data still shows first.
- `--repo PATH` picks the startup project; the old positional argument is
  rejected.
- Refresh keeps cursor and expansion across sections.
