import { get, post } from "./api.js";
import { MODES, newBoard } from "./board.js";
import { confirm, entryForm, help, isOpen, themePicker } from "./dialogs.js";
import { patch, syncValues } from "./dom.js";
import { connect } from "./live.js";
import { findPath, hashFor, renderNav, sameView, visibleNodes } from "./nav.js";
import { VIEWS } from "./views.js";

const HOME = { name: "board-all" };
const KEYS = {
  g: "focus_global",
  f: "focus_startup",
  v: "cycle_mode",
  i: "ignore",
  m: "toggle_raw",
  a: "add",
  e: "edit",
  d: "delete",
  "/": "focus_filter",
  r: "reload",
  t: "change_theme",
  "?": "help",
};
const HELP = {
  focus_global: "focus the Global section",
  focus_startup: "focus the startup project",
  cycle_mode: "cycle board / tree / deps",
  ignore: "ignore / un-ignore the selected board item",
  toggle_raw: "toggle rendered / raw Markdown",
  add: "add an entry (Lessons, Memory)",
  edit: "edit the selected entry",
  delete: "delete the selected entry",
  focus_filter: "filter entries",
  reload: "reload all data",
  change_theme: "theme picker",
  help: "this help",
};
const HELP_NOTES = [
  "Click a tree node or press Enter to open it.",
  "In the tree: arrows, Home and End move, Left and Right close and open.",
  "Press Escape to close this help.",
];
const STATUS = {
  live: "● Live",
  reconnecting: "○ Reconnecting…",
  refused: "✕ Open the link printed by omc --web again",
};

export const state = {
  route: HOME,
  nav: null,
  data: null,          // the current view's payload; null while loading
  error: null,
  raw: false,
  tab: null,
  entry: { raw: null, index: 0 }, // the picked lesson or memory
  treeFocus: null,
  filters: { lesson: "", memory: "", archive: "" },
  boards: { all: newBoard(), repo: newBoard() },
  expanded: new Map(), // nav node key -> open, where the user chose
  folded: new Set(),   // closed <details>
};

const $ = (selector) => document.querySelector(selector);
const view = () => VIEWS[state.route.name];

// --- rendering ---

function render() {
  if (state.nav) {
    document.title = state.nav.title;
    patch($("#tree"), renderNav(state.nav.nodes, state.route, state.expanded, state.treeFocus));
  }
  let content;
  if (state.error) content = [message("error", state.error)];
  else if (state.data) content = view().render(state.data, state);
  else content = [message("empty", "loading…")];
  const focused = document.activeElement?.closest('#view .entry, #view [data-item], #view [role="tab"]');
  patch($("#view"), ...content);
  syncValues($("#view"));
  // A card under another column, or an edited entry, is a new node: the focus goes with it.
  // A tab whose file is gone hands it to the tab now shown.
  if (focused && !focused.isConnected) {
    if (focused.dataset.item !== undefined) focusItem(focused.dataset.item);
    else $('#view .entry[aria-current="true"], #view [role="tab"][aria-selected="true"]')?.focus();
  }

  const detail = state.data && !state.error ? view().detail?.(state.data, state) : null;
  $("#detail").hidden = !detail;
  patch($("#detail"), ...(detail ?? []));

  const raw = $("#raw-toggle");
  raw.textContent = state.raw ? "Raw" : "Rendered";
  raw.setAttribute("aria-pressed", String(state.raw));
}

function focusItem(key) {
  [...document.querySelectorAll("#view [data-item]")].find((el) => el.dataset.item === key)?.focus();
}

function message(className, text) {
  const p = document.createElement("p");
  p.className = className;
  p.textContent = text;
  return p;
}

let noticeTimer;

function notice(text) {
  $("#notice").textContent = text;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("#notice").textContent = ""), 6000);
}

// --- loading ---

let latest = 0; // a response that a newer request has overtaken is dropped

async function loadView() {
  const request = ++latest;
  const { route } = state;
  try {
    const data = await view().load(route, state);
    if (request !== latest) return;
    view().accept?.(data, state);
    state.data = data;
    state.error = null;
  } catch (error) {
    if (request !== latest) return;
    if (error.status === 404) return goneHome(); // only an unknown project or plan is a 404
    // Offline and refused show in the connection state; keep what is on screen.
    if (state.data && (error.status === 0 || error.status === 403)) return;
    state.error = error.message;
  }
  render();
}

let themes = null;

function applyTheme(theme) {
  const root = document.documentElement.style;
  for (const [name, value] of Object.entries(theme.vars)) root.setProperty(name, value);
  root.setProperty("color-scheme", theme.dark ? "dark" : "light");
}

async function loadTheme() {
  const found = await get("/api/themes");
  if (isOpen()) {
    wanted = true; // don't paint over a preview
    return;
  }
  themes = found;
  applyTheme(found.themes.find((t) => t.name === found.current));
}

// A bookmarked view must be visible in the tree.
function reveal() {
  const path = state.nav && findPath(state.nav.nodes, state.route);
  for (const node of path?.slice(0, -1) ?? []) state.expanded.set(node.key, true);
}

async function loadNav() {
  const first = !state.nav;
  state.nav = await get("/api/nav");
  if (first) reveal();
  if (state.route.name !== HOME.name && !findPath(state.nav.nodes, state.route)) return lost();
  render();
}

let running = null;
let wanted = false;

/* Fetches the tree and the current view again. Calls made while one is running add one more round,
   and calls made while a dialog is open wait until it closes. */
export function refresh() {
  wanted = true;
  if (isOpen()) return Promise.resolve();
  running ??= (async () => {
    try {
      while (wanted && !isOpen()) {
        wanted = false;
        for (const result of await Promise.allSettled([loadNav(), loadTheme(), loadView()])) {
          const error = result.reason;
          if (error && error.status !== 0 && error.status !== 403) notice(error.message ?? String(error));
        }
      }
    } finally {
      running = null;
    }
  })();
  return running;
}

// --- addressing ---

function parse(hash) {
  try {
    const [name, project, plan] = hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
    return Object.hasOwn(VIEWS, name) ? { name, project, plan } : HOME;
  } catch {
    return HOME;
  }
}

function show(route) {
  state.route = route;
  state.data = null;
  state.error = null;
  state.tab = null;
  state.entry = { raw: null, index: 0 };
  $("#view").replaceChildren();
  $("#detail").replaceChildren();
  reveal();
  render();
}

function goneHome() {
  notice("That project or plan is gone.");
  history.replaceState(null, "", hashFor(HOME));
  show(HOME);
  return loadView();
}

/* The tree no longer has the route. "No captain data" goes away when its project gains some, so
   that one moves to the project's Memory. */
function lost() {
  const memory = { name: "memory", project: state.route.project };
  if (state.route.name !== "nodata" || !findPath(state.nav.nodes, memory)) return goneHome();
  history.replaceState(null, "", hashFor(memory));
  show(memory);
  return loadView();
}

addEventListener("hashchange", () => {
  show(parse(location.hash));
  // This view fetches nothing, so only the tree can tell that its project is gone.
  if (state.route.name === "nodata" && state.nav && !findPath(state.nav.nodes, state.route)) lost();
  else loadView();
});

// --- actions ---

const board = () => state.boards[view().scope];
const entryKind = () => (state.data && !state.error ? view().kind : undefined);

/* Refresh is held while a dialog is open. */
async function dialog(opened) {
  const result = await opened;
  if (wanted) refresh();
  return result;
}

/* A write that was confirmed rather than typed: say why it failed, and fetch what is there now. */
async function write(path, body) {
  try {
    await post(path, body);
    return true;
  } catch (error) {
    notice(error.message);
    return false;
  } finally {
    refresh();
  }
}

const entryTarget = () => {
  const kind = entryKind();
  return kind === "memory" ? { kind, project: state.route.project } : { kind };
};

function pickEntry(raw) {
  const rows = [...document.querySelectorAll("#view .entry")];
  state.entry = { raw, index: rows.findIndex((row) => row.dataset.raw === raw) };
  render();
}

/* The entry `edit` and `delete` act on, or null with the reason shown. */
function targetEntry(button) {
  if (!entryKind()) return null;
  if (state.raw) {
    notice("Switch to list view (m) to edit");
    return null;
  }
  if (button?.dataset.raw !== undefined) pickEntry(button.dataset.raw);
  return view().selected(state.data, state) ?? null;
}

async function entryDialog(target, options, send) {
  const saved = await dialog(entryForm({
    ...options,
    kind: target.kind,
    groups: state.data.groups,
    async save(values) {
      try {
        await send({ ...target, ...values });
      } catch (error) {
        if (error.code === "stale") refresh();
        throw error;
      }
    },
  }));
  if (saved) refresh();
}

function focusNode(key) {
  state.treeFocus = key;
  render();
  [...document.querySelectorAll("#tree [data-node]")].find((el) => el.dataset.node === key)?.focus();
}

function focusRoot(index) {
  const node = state.nav?.nodes[index];
  if (!node) return;
  state.expanded.set(node.key, true);
  focusNode(node.key);
}

let reloading = false;

// The terminal app's actions, by the name in omc.features. Keys and buttons both end up here.
const ACTIONS = {
  focus_global: () => focusRoot(0),
  focus_startup: () => focusRoot(1),
  async reload() {
    if (reloading) return; // asking herdr can take seconds
    reloading = true;
    // Not `disabled`: that would drop the focus.
    const button = $('.top [data-action="reload"]');
    button.setAttribute("aria-disabled", "true");
    try {
      await post("/api/reload", {});
      await refresh();
      notice("Reloaded");
    } catch (error) {
      notice(error.message);
    } finally {
      reloading = false;
      button.removeAttribute("aria-disabled");
    }
  },
  toggle_raw() {
    state.raw = !state.raw;
    render();
  },
  cycle_mode(button) {
    if (!view().scope) return;
    const current = board();
    current.selected = null;
    current.mode = button?.dataset.mode ?? MODES[(MODES.indexOf(current.mode) + 1) % MODES.length];
    render();
  },
  change_theme() {
    if (!themes) return;
    dialog(themePicker({
      themes: themes.themes,
      current: themes.current,
      preview: applyTheme,
      async save(theme) {
        await post("/api/theme", { name: theme.name });
        themes.current = theme.name;
      },
    }));
  },
  help() {
    dialog(help(Object.entries(KEYS).map(([key, name]) => [key, HELP[name]]), HELP_NOTES));
  },
  add() {
    if (!entryKind()) return;
    if (state.raw) return notice("Switch to list view (m) to edit");
    const target = entryTarget();
    entryDialog(target, { group: "user" }, (body) => post("/api/entries/add", body));
  },
  edit(button) {
    const entry = targetEntry(button);
    if (!entry) return;
    // What the form opened on: a later change to the file must be refused, not overwritten.
    const { raw, text, group, expires } = entry;
    entryDialog(entryTarget(), { editing: true, text, group, expires },
      (body) => post("/api/entries/edit", { ...body, raw, section: group }));
  },
  async delete(button) {
    const entry = targetEntry(button);
    if (!entry) return;
    const target = entryTarget();
    if (await dialog(confirm(`Delete this ${target.kind}?\n\n${entry.text}`))) {
      write("/api/entries/delete", { ...target, raw: entry.raw });
    }
  },
  focus_filter() {
    if (view().kind) $("#view [data-filter]")?.focus();
    else if (view().scope) $('#view [data-select="plan"]')?.focus();
  },
  async ignore() {
    if (!view().scope || !state.data || board().mode === "deps") return;
    const item = state.data.items[board().selected];
    if (!item) return;
    const current = board();
    const key = current.selected;
    const { project, plan, id, rev, ignored, title } = item;
    if (!(await dialog(confirm(`${ignored ? "Un-ignore" : "Ignore"} this item?\n\n${title}`)))) return;
    if (await write("/api/ignore", { project, plan, item: id, ignored: !ignored, rev })) {
      current.open.add(`${project}/${plan}`);
      render();
      await refresh();
      focusItem(key);
    }
  },
};

// --- input ---

// Everything else that can be clicked inside the page.
const CLICKS = {
  node(el) {
    state.expanded.set(el.dataset.node, el.getAttribute("aria-expanded") !== "true");
    render();
  },
  item(el) {
    board().selected = el.dataset.item;
    render();
  },
  entry: (el) => pickEntry(el.dataset.raw),
  done(el) {
    const groups = board().open;
    if (!groups.delete(el.dataset.group)) groups.add(el.dataset.group);
    render();
  },
  tab(el) {
    state.tab = el.dataset.tab;
    render();
  },
};

document.addEventListener("click", (event) => {
  const el = event.target.closest("button[data-action], [data-click]");
  if (!el || el.disabled) return;
  if (el.dataset.click) CLICKS[el.dataset.click](el);
  else ACTIONS[el.dataset.action]?.(el);
});

/* Arrows, Home, End, Left and Right in the tree. Moving opens each view, as in the terminal app. */
function treeKey(event, key) {
  const shown = visibleNodes(state.nav.nodes, state.expanded);
  const at = shown.findIndex((v) => v.node.key === key);
  const { node, parent } = shown[at];
  const open = event.target.getAttribute("aria-expanded") === "true";
  let next;
  if (event.key === "ArrowDown") next = shown[at + 1]?.node;
  else if (event.key === "ArrowUp") next = shown[at - 1]?.node;
  else if (event.key === "Home") next = shown[0].node;
  else if (event.key === "End") next = shown.at(-1).node;
  else if (event.key === "ArrowRight") {
    if (node.group && !open) state.expanded.set(key, true);
    else if (node.group) next = node.children[0];
  } else if (event.key === "ArrowLeft") {
    if (open) state.expanded.set(key, false);
    else next = parent;
  } else return false;
  if (!next) render();
  else {
    if (next.view && !sameView(next.view, state.route)) {
      // Replaced, not pushed: Back shouldn't walk through every node passed on the way.
      history.replaceState(null, "", hashFor(next.view));
      show(next.view);
      loadView();
    }
    focusNode(next.key);
  }
  return true;
}

/* Left, Right, Home and End between the plan's tabs, showing each one. */
function tabKey(event, tab) {
  const tabs = [...tab.parentElement.children];
  const at = tabs.indexOf(tab);
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: -1 }[event.key];
  if (to === undefined) return false;
  const next = tabs.at(to % tabs.length);
  CLICKS.tab(next);
  next.focus();
  return true;
}

/* Up and Down in the list of lessons or memories. */
function entryKey(event, row) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return false;
  const rows = [...document.querySelectorAll("#view .entry")];
  const next = rows[rows.indexOf(row) + step];
  if (next) {
    pickEntry(next.dataset.raw);
    next.focus();
  }
  return true;
}

document.addEventListener("keydown", (event) => {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || isOpen()) return;
  const el = event.target;
  // Not a board filter: the app keys work there, as in the terminal app. Arrows, Enter, Space
  // and Escape aren't among them, so the select keeps those.
  if (el.matches("input, textarea")) {
    if (event.key === "Enter" && el.dataset.filter) $('#view .entry[aria-current="true"]')?.focus();
    return;
  }
  const handled =
    (el.dataset.node !== undefined && treeKey(event, el.dataset.node)) ||
    (el.matches(".entry") && entryKey(event, el)) ||
    (el.matches('[role="tab"]') && tabKey(event, el));
  if (handled) return event.preventDefault();
  if (!Object.hasOwn(KEYS, event.key)) return;
  event.preventDefault(); // or the key lands in the field the action focuses
  ACTIONS[KEYS[event.key]]();
});

// Focus picks a card or an entry, as in the terminal app, and moves the tree's tab stop.
document.addEventListener("focusin", (event) => {
  const { node, item } = event.target.dataset;
  const row = event.target.closest(".entry");
  if (row && row.dataset.raw !== state.entry.raw) pickEntry(row.dataset.raw);
  else if (node !== undefined) state.treeFocus = node;
  else if (item !== undefined && view().scope && board().selected !== item) {
    board().selected = item;
    render();
  }
});

document.addEventListener("input", (event) => {
  const name = event.target.dataset.filter;
  if (name === undefined) return;
  state.filters[name] = event.target.value;
  render();
});

document.addEventListener("change", (event) => {
  const name = event.target.dataset.select;
  if (name === undefined) return;
  Object.assign(board(), { [name]: event.target.value, selected: null });
  render();
  loadView();
});

// `toggle` doesn't bubble.
document.addEventListener("toggle", (event) => {
  const id = event.target.dataset.fold;
  if (id === undefined) return;
  if (event.target.open) state.folded.delete(id);
  else state.folded.add(id);
}, true);

// --- start ---

show(parse(location.hash));
refresh();
connect({
  onMessage(message) {
    // "hello" too: anything may have changed while there was no connection.
    if (message.type === "changed" || message.type === "hello") refresh();
  },
  onStatus(status) {
    const el = $("#connection");
    el.dataset.state = status;
    el.textContent = STATUS[status];
  },
});
