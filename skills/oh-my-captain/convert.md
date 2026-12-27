# Converting old plans to `omc board`

Older plans keep their state in free-text `checklist.md` and `workers.md`. The board reads `checklist.json` and `workers.json`, written only by `omc board`. This guide does the one-time conversion. A model does it by reading the prose, not a parser.

Use it when the user asks to convert old plans in a repo, or when you resume a plan that has only Markdown. Run the startup check from `SKILL.md` first (`command -v omc`, `omc --version`).

## Steps

For each `plans/v*/` that has `checklist.md` or `workers.md` but no `checklist.json`:

1. Read `checklist.md`, `workers.md` and `plan.md`.
2. Create the board: `omc board init --plan v{n} --title "<title>"`. This is allowed on a folder that already has `.md` files.
3. Rebuild the items with `omc board item add --plan v{n} --title "<step>" [--waits-on <ids>]`, in plan order, noting each printed id. Give each item its status with `--status new|in-progress|done`.
   - Anything the prose says is waiting on the user (a decision, a manual check, a PR to merge) becomes `--status needs-you --tag blocked|task --note "<what the user has to do or decide>"`.
   - `done` is refused while the item waits on an open item, so add items in dependency order and set `done` last if needed.
4. Rebuild the workers with `omc board worker add <name> --plan v{n} --role <role> --harness <h> --model <m> [--effort <e>] [--session <id>] --item <id>`. Then record how each ended with `omc board worker set <name> --plan v{n} --state done|failed|cancelled --outcome "<outcome from the old row>"`. Old workers are not running: never leave one `active`.
5. If the checklist says the plan is finished, or nothing is open, run `omc board finish --plan v{n}`.
6. Check the result with `omc board show --plan v{n}`.

## Rules

- Leave `checklist.md` and `workers.md` exactly as they are: never delete, rename or rewrite them. Harvest keeps reading `workers.md` where it exists, so entries already consolidated do not come back as new.
- Do not guess. If the prose is ambiguous about an item's status, use the safer one: `needs-you` with a note beats a wrong `done`.
- Never write the Markdown files again. After conversion, all state goes through `omc board`.
