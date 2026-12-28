import { get, post } from "./api.js";
import { MODES, newBoard } from "./board.js";
import { patch, syncValues } from "./dom.js";
import { connect } from "./live.js";
import { findPath, hashFor, renderNav } from "./nav.js";
import { VIEWS } from "./views.js";

const HOME = { name: "board-all" };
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
    patch($("#nav"), renderNav(state.nav.nodes, state.route, state.expanded));
  }
  let content;
  if (state.error) content = [message("error", state.error)];
  else if (state.data) content = view().render(state.data, state);
  else content = [message("empty", "loading…")];
  patch($("#view"), ...content);
  syncValues($("#view"));

  const detail = state.data && !state.error ? view().detail?.(state.data, state) : null;
  $("#detail").hidden = !detail;
  patch($("#detail"), ...(detail ?? []));

  const raw = $("#raw-toggle");
  raw.textContent = state.raw ? "Raw" : "Rendered";
  raw.setAttribute("aria-pressed", String(state.raw));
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

let themes = "";

async function loadTheme() {
  const found = await get("/api/themes");
  const theme = found.themes.find((t) => t.name === found.current);
  const next = JSON.stringify(theme);
  if (next === themes) return;
  themes = next;
  const root = document.documentElement.style;
  for (const [name, value] of Object.entries(theme.vars)) root.setProperty(name, value);
  root.setProperty("color-scheme", theme.dark ? "dark" : "light");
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
  if (state.route.name !== HOME.name && !findPath(state.nav.nodes, state.route)) goneHome();
  else render();
}

let running = null;
let wanted = false;
let wantPending = false;

/* Fetches the tree and the current view again. Calls made while one is running add one more round.
   Pending asks herdr, so it is fetched again only when `all` is set. */
export function refresh({ all = false } = {}) {
  wanted = true;
  wantPending ||= all;
  running ??= (async () => {
    try {
      while (wanted) {
        const pending = wantPending;
        wanted = wantPending = false;
        const parts = [loadNav(), loadTheme()];
        if (pending || state.route.name !== "pending") parts.push(loadView());
        for (const result of await Promise.allSettled(parts)) {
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

function open(route) {
  state.route = route;
  state.data = null;
  state.error = null;
  state.tab = null;
  $("#view").replaceChildren();
  $("#detail").replaceChildren();
  reveal();
  render();
}

function goneHome() {
  notice("That project or plan is gone.");
  history.replaceState(null, "", hashFor(HOME));
  open(HOME);
  return loadView();
}

addEventListener("hashchange", () => {
  open(parse(location.hash));
  // This view fetches nothing, so only the tree can tell that its project is gone.
  if (state.route.name === "nodata" && state.nav && !findPath(state.nav.nodes, state.route)) goneHome();
  else loadView();
});

// --- input ---

const board = () => state.boards[view().scope];

// Buttons that do one of the terminal app's actions, by the name in omc.features.
const ACTIONS = {
  async reload(button) {
    button.disabled = true; // asking herdr can take seconds
    try {
      await post("/api/reload", {});
      await refresh({ all: true });
      notice("Reloaded");
    } catch (error) {
      notice(error.message);
    } finally {
      button.disabled = false;
    }
  },
  toggle_raw() {
    state.raw = !state.raw;
    render();
  },
  cycle_mode(button) {
    const current = board();
    current.selected = null;
    current.mode = button.dataset.mode ?? MODES[(MODES.indexOf(current.mode) + 1) % MODES.length];
    render();
  },
};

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

let connected = false;

open(parse(location.hash));
refresh({ all: true });
connect({
  onMessage(message) {
    if (message.type === "changed") refresh();
    // Anything may have changed while there was no connection.
    else if (message.type === "hello") {
      refresh({ all: connected });
      connected = true;
    }
  },
  onStatus(status) {
    const el = $("#connection");
    el.dataset.state = status;
    el.textContent = STATUS[status];
  },
});
