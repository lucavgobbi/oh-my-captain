# omc --web and groundwork for agent control: design

"The user's decision" marks what the user chose or said. "My call" marks a choice made while writing, open to correction.

## Intent

The user runs several plans at once, across repos. They want one place to see who needs them, and later to answer from there, instead of hunting through terminal panes. Today that place is the terminal app (`omc`).

This work adds `omc --web`: a local web server with the same features as the terminal app, in a real web page that updates by itself. It also restructures the code so that both interfaces can later control agents through the same shared code.

## Goals

1. `omc --web` serves every feature of today's terminal app, one to one (*the user's decision*).
2. The page updates by itself when files change, over a WebSocket.
3. Both interfaces use one shared core for reading, editing and actions. Neither has its own copy of a rule.
4. Each plan records which herdr pane its captain runs in, so a later version can send messages to it.
5. The repo tells future agents how to add a feature to both interfaces (*the user's decision*).

## Non-goals

- Sending messages to agents, showing their output, or approving their prompts. That is the next round, in both interfaces.
- Showing the recorded captain pane in either interface.
- Access from other machines, accounts, or a phone layout. The user asked for a local server.
- A background service, or notifications when nothing is open.
- New features in the terminal app. Its behaviour doesn't change.
- Changing item status, notes or tags from the app. `ignored` stays the only board edit.

## Anti-goals

- **The two interfaces disagreeing** about counts, columns, what is waiting, or what an edit does.
- **A write landing in the wrong repo, or silently overwriting another write.**
- **Another website, or another user of the computer, reaching the server.** Once it can prompt agents, reaching it means running code. The protection ships now, not then.
- **An install that needs Node or a build step.**

## Approaches considered

- **A. Stream the terminal app into the browser** with Textual's own tool. Cheapest, and one interface to maintain, but it stays a terminal in a tab: no web layout, links or comfortable text entry.
- **B. One shared core, two interfaces. Chosen by the user.** Each new feature needs a screen in both, but the rules live in one place. The plan files already handle several writers through locks and `rev` checks.
- **C. An always-running service with both interfaces as clients.** Best for heavy control and notifications, but the terminal app would depend on a process that must be started, updated and recovered, while the captain still writes files directly. The core from B can move into it later.

For the page, the user chose **the workbench layout**: tree on the left, content in the middle, details on the right. The alternatives opened on the items needing the user, or on one card per plan. Mockup (local, not committed): `.superpowers/brainstorm/25618-1798492179/content/home-layout.html`, option A. Its dashed "Reply to the captain" box belongs to the next round.

## The command

```
omc --web [--repo PATH] [--home PATH] [--port N] [--no-open]
```

- `--repo` and `--home` mean what they mean today.
- It prints the full link, opens the browser, and runs until Ctrl+C. `--no-open` skips opening the browser.
- Without `--port` it uses 8642, or a free port if that is taken. A taken `--port` exits 2 with a message. (*My call.*)
- `--port` and `--no-open` without `--web` are an error (exit 2).
- `omc` with no flags still opens the terminal app.

## Structure

| Part | Contents | May import |
|---|---|---|
| `scripts/omc/` | The shared core: today's code plus everything screen-free from `omc_app` | standard library only |
| `scripts/omc_app/` | Textual screens only | core, Textual |
| `scripts/omc_web/` | Server, and `static/` with the page's HTML, CSS and JavaScript | core, web libraries, Textual's theme data |

Moves into the core:

- `omc_app/data.py`, `board_data.py`, `edit.py` and `settings.py`. They already have no Textual import.
- Actions now inside Textual views: add, edit and delete an entry; ignore and un-ignore an item. Each takes the project explicitly, returns the result, and raises an error either interface can show. Entry validation (text required, tool name, expiry date) moves too, out of `forms.py`.
- Display rules now inside Textual views: board columns and order, done groups, repo discovery for the board, attention counts, plan labels, the item titles behind "waits".

The terminal app is switched to these. Its existing tests must keep passing, with only import paths changed.

`omc board`, `omc config` and `omc harvest` stay standard library only and don't import the web libraries.

**Dependencies** (*my call*): Starlette, uvicorn and websockets for the server, and markdown-it-py for Markdown, which Textual already installs. They are normal dependencies in `pyproject.toml`, so the usual install and update steps are enough. The conversation said "one small library"; a WebSocket server in fact needs those three packages. `static/` must be included in the wheel.

## The page

### Layout

- **Left:** the same tree as the terminal app, with the same labels, counts and order. Global first, then the startup project expanded, then the others collapsed.
- **Middle:** the selected view.
- **Right:** details of the selected board item. Hidden on views that have no details.
- **Top bar:** Reload, Raw/Rendered, Theme, Help, and the connection state.

### Feature parity

| Terminal app | On the page |
|---|---|
| Lessons, Memory | Grouped list, expired entries dimmed, filter, add, edit, delete with confirmation, raw view |
| Config, Config override | The same merged values, resolved roles, unavailable harnesses, unknown refs and errors; the override's raw text |
| Archive | Table with filter |
| Pending by repo | Table with totals and pending counts |
| Board (all repos and per project) | Board, tree and dependency views; plan filter, plus repo filter for all repos; done groups that expand; details; ignore and un-ignore with confirmation |
| Plans | Tabs for `plan.md`, `checklist.md` and `workers.md` when present, and the working folder's file list |
| Special states | `(unreadable)` plans and projects with no captain data, as today. A repo whose folder is gone isn't listed, which is what the app does now |
| Live refresh | Pushed by the server (below) |
| Theme picker | The same themes and the same saved setting, so both interfaces match |
| Keys | `g f m r t ? a e d / v i`, active when no text field or dialog has focus and no modifier is held. Arrows and Enter move through the tree. Every action also has a visible control. |

Differences from the terminal app (*my calls*):

- It opens on Board (all repos), as in the mockup. The terminal app opens on Lessons.
- The address records the selected view, so reload, back and bookmarks work.
- `q` and the `ctrl+p` command palette are left out. The browser owns closing the tab and `ctrl+p`.
- Item details sit on the right, not below the board.
- The two `ansi-*` themes depend on terminal colours and aren't offered. If one is saved, the page uses `textual-dark` or `textual-light` to match it, and doesn't change the setting.

### How it is built

- Plain HTML, CSS and JavaScript modules, with no framework and no CDN. It works offline.
- The server computes everything that involves a rule (columns, groups, lanes, counts, labels). The JavaScript only draws and sends actions, so the rules are tested in Python.
- Markdown is rendered on the server with raw HTML disabled.
- Theme colours come from Textual's theme data, sent as CSS variables. Its `auto N%` text values aren't valid CSS, so those are derived from the foreground colour.

## Live updates

- One watcher in the server checks file changes about every 2 seconds, however many tabs are open. When something changed, it sends "changed" over the WebSocket and each page fetches its tree and current view again.
- It watches what the terminal app watches (plan JSON and `repos.json`), plus the other files the page shows: lessons, memories, configs, archive and plan Markdown (*my call*; the terminal app still needs `r` for those).
- A refresh keeps the selection, expanded nodes, filters and scroll position. While a dialog is open, it waits until the dialog closes, so typing is never lost.
- Reload (`r`) also looks for new projects, as today. That can take seconds because it asks herdr, so it must not block other requests.
- If the connection drops, the page says so and reconnects by itself with growing delays, then fetches fresh data.
- The WebSocket carries typed JSON messages, so agent output and replies can use it later.

## Writes

- The page sends what it based the change on: the entry's original text for edits and deletes, the plan's `rev` for ignore.
- If the file changed since, nothing is written. The page refreshes and asks the user to try again, as the terminal app does. In an edit dialog, the typed text is kept.
- The browser sends a project and a plan name, never a file path to open. The server accepts only projects in its current list and plans found in them.
- A removed project folder gives an error and is not recreated.

## Security

- The server listens on 127.0.0.1 only. There is no flag to change that.
- Access needs a random key. The printed link carries it as `?key=…`; the server then sets an HTTP-only, same-site cookie and redirects to an address without the key. The cookie name includes the port.
- Every request except that first one needs the cookie, including the WebSocket and static files. A missing or wrong key gets a 403 page saying to use the full link.
- The server also rejects any `Host` other than its own localhost address, and any write or WebSocket whose `Origin` is missing or different.
- The key is kept in `<home>/state/web.json`, readable by the user only, so an open tab reconnects after a restart (*my call*). Deleting the file makes a new key.
- A content security policy allows only the server's own files. Text from files is inserted as text, never as HTML, except the Markdown rendered on the server.

## Groundwork for control

`checklist.json` gains an optional `captain` value:

```json
"captain": {"kind": "herdr", "pane": "wE:p1", "socket": "/Users/x/.config/herdr/herdr.sock", "seen": "2026-12-28T10:00:00"}
```

- `omc board` fills it from the herdr environment variables on every write to `checklist.json`, and sets it to `null` outside herdr, so a resumed captain never leaves an old pane behind. The skill text doesn't change.
- Worker commands and the app's ignore action don't touch it.
- The file stays at `"schema": 1` and the protocol at `cli 1`: older versions keep the extra value and ignore it. A missing value is valid. A malformed one counts as unknown and never makes the plan unreadable.
- It is a hint, not proof: a person running `omc board` by hand also sets it. The next round must confirm that a live agent is in that pane, in that repo, before sending anything.
- Sub-agents live inside the captain's session and can only be reached through the captain. The next round starts with "answer the captain about this item".

## Instructions for future agents

A root `AGENTS.md` holds the instructions (Codex and opencode read it). A root `CLAUDE.md` contains only `@AGENTS.md`, so Claude Code reads the same text. Neither exists today. They are for agents working on this repo, and are separate from the captain skills, which ship to users.

`AGENTS.md` stays short, about one page:

- **The rule:** every user-facing feature ships in both the terminal app and the page, in the same change. If one of them can't have it, the exception is listed in `AGENTS.md` with its reason. It starts with the differences listed under Feature parity.
- **Where things go:** rules, reading and writing in the core; only drawing and input in the two interfaces.
- **Steps for a new feature:** core function and its tests, terminal screen and its tests, server data or action and its tests, page, help text and keys in both, README and screenshots, then a check of both by hand.
- **Rules not to break:** the core and the `omc board`, `config` and `harvest` commands stay standard library only; writes go through the core with their stale checks; the browser never sends file paths; the server's access checks stay on every route.
- **Commands** to run the tests, each interface, and the screenshots.

It must describe the code as built, so it is written at the end of this work and checked against it.

A test backs the rule up (*my call*): the core lists the views and actions, and the test fails when either interface lacks one that isn't a listed exception. Instructions alone can be missed.

## Tests

- **Core:** each moved action, including stale edits, validation and the right repo being written; `captain` set, cleared, missing, malformed, and kept by an ignore.
- **Terminal app:** the existing suite passes.
- **Server:** key, cookie, `Host` and `Origin` checks; every view's data; every action, including refusals; unknown projects and plans refused; a file change reaches a connected WebSocket.
- **Parity:** for the same demo data, the server's tree labels, counts and board columns match the terminal app's.
- **Packaging:** the wheel contains `omc_web` and its static files; `omc board` works without the web libraries.
- **Page:** no automated browser tests (*my call*). Before it is called done, every row of the parity table is checked in a real browser with the demo data from `make_screenshots.py`.
- The standard-library test run still works without Textual or the web libraries; those tests are skipped.

README: the command, the page with a screenshot, security notes, the new layout of the code, and the need to re-run the installer once for the new dependencies. It also corrects the README's claim that removed repos are shown greyed out.

## Left to the builder

- Module names in the core and the server, the request and message formats, and the visual details within the chosen layout.
- The order of work, as long as the core move lands first with the terminal app working on it.
