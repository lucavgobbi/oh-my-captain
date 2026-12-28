import { get } from "./api.js";
import { h } from "./dom.js";

export const MODES = ["board", "tree", "deps"];
const MODE_LABELS = { board: "Board", tree: "Tree", deps: "Dependencies" };

export const newBoard = () => ({ mode: "board", project: null, plan: "", repo: "", selected: null, open: new Set() });

const keyOf = (item) => `${item.project}/${item.plan}/${item.id}`;

function select(name, label, any, options, value) {
  return h("select", { "aria-label": label, "data-action": "focus_filter", "data-select": name, "data-value": value, "data-key": name },
    h("option", { value: "" }, any),
    options.map(([id, text]) => h("option", { value: id, "data-key": id }, text)));
}

function header(data, board, scope) {
  const { filters, summary } = data;
  const cut = summary.lastIndexOf(" need you") + " need you".length;
  return h("div", { class: "view-head", "data-key": "head" },
    h("h1", null, summary.slice(0, cut), h("span", { class: "error" }, summary.slice(cut))),
    select("plan", "Plan", "any plan", filters.plans.map((p) => [p, p]), filters.plan),
    scope === "all" && select("repo", "Project", "any repo", filters.repos.map((r) => [r.id, r.name]), filters.repo),
    h("div", { class: "modes", role: "group", "aria-label": "View mode" }, MODES.map((mode) =>
      h("button", {
        type: "button", "aria-pressed": String(mode === board.mode),
        "data-action": "cycle_mode", "data-mode": mode,
      }, MODE_LABELS[mode]))));
}

const ignored = (item) => item.ignored && h("span", { class: "chip" }, "ignored");

// --- columns ---

function card(data, board, key) {
  const item = data.items[key];
  return h("button", {
    type: "button", class: `card ${item.status}${item.ignored ? " is-ignored" : ""}`,
    "aria-pressed": String(board.selected === key), "data-click": "item", "data-item": key, "data-key": key,
  },
    h("span", { class: "card-title" }, item.title),
    (item.tags.length > 0 || item.ignored) && h("span", { class: "chips" },
      item.tags.map((tag) => h("span", { class: "chip tag" }, tag)),
      ignored(item)),
    item.card_note && h("span", { class: "card-note" }, item.card_note),
    item.card_workers.length > 0 && item.workers.filter((w) => w.state === "active").map((w) =>
      h("span", { class: "card-worker" }, `▶ ${w.harness}/${w.model} ${w.name}`)),
    item.waits_on.length > 0 && h("span", { class: "muted" }, `waits: ${item.waits_on.join(", ")}`),
    item.badge && h("span", { class: "muted badge" }, item.badge));
}

function column(data, board, col) {
  const groups = col.groups.map((group) => {
    const id = `${group.project}/${group.plan}`;
    const open = board.open.has(id);
    return [
      h("button", {
        type: "button", class: "done-group", "aria-expanded": String(open),
        "data-click": "done", "data-group": id, "data-key": id,
      }, `${open ? "▾" : "▸"} ${group.label}`),
      open && group.items.map((key) => card(data, board, key)),
    ];
  });
  return h("section", { class: `column ${col.status}`, "aria-label": col.title, "data-key": col.status },
    h("h2", null, col.title),
    h("div", { class: "cards" },
      col.items.map((key) => card(data, board, key)),
      groups,
      col.count === 0 && h("p", { class: "nothing", "data-key": "nothing" }, "Nothing here")));
}

// --- tree ---

function treeItem(data, board, key) {
  const item = data.items[key];
  return h("li", { "data-key": key },
    h("button", {
      type: "button", class: `row ${item.status}`, "aria-pressed": String(board.selected === key),
      "data-click": "item", "data-item": key,
    },
      h("span", { class: "glyph", "aria-hidden": "true" }, item.glyph),
      h("span", null, `#${item.id} ${item.title}`),
      ignored(item)),
    item.workers.length > 0 && h("ul", { class: "workers" }, item.workers.map((w) =>
      h("li", { class: "muted" }, `▶ ${w.name} ${w.harness}/${w.model} (${w.state})`))));
}

function tree(data, board, state) {
  const fold = (key, label, ...children) => {
    const id = `${location.hash}|${key}`;
    return h("details", { open: !state.folded.has(id), "data-fold": id, "data-key": key },
      h("summary", null, label), h("div", { class: "fold" }, children));
  };
  return data.tree.map((group, index) => {
    const name = group.label ?? "";
    const statuses = group.statuses.map((s) => fold(`${name}/${s.status}`, s.label,
      s.items.length > 0 && h("ul", null, s.items.map((key) => treeItem(data, board, key)))));
    return group.label === null
      ? h("div", { "data-key": `group-${index}` }, statuses)
      : fold(name, group.label, statuses);
  });
}

// --- dependencies ---

function lane(data, lane) {
  return h("section", { class: "lane", "data-key": lane.label },
    h("h2", null, lane.label),
    h("ol", { class: "lane-cells" }, lane.columns.map((cell) => h("li", { class: "lane-cell" },
      cell.done > 0 && h("div", { class: "lane-done" }, `[✓ … ${cell.done}]`),
      cell.items.map((key) => {
        const item = data.items[key];
        return h("div", { class: `dep ${item.status}`, "data-key": key },
          h("span", { class: "glyph", role: "img", "aria-label": item.status }, item.glyph),
          h("span", null, item.title),
          ignored(item));
      })))));
}

// --- details ---

function detail(data, state, scope) {
  const board = state.boards[scope];
  if (board.mode === "deps") return null;
  const item = data.items[board.selected];
  if (!item) return [h("p", { class: "empty", "data-key": "none" }, "Select an item to see its details.")];
  const line = (label, text) => text.length > 0 && h("p", { "data-key": label },
    h("span", { class: "muted" }, `${label}: `), text);
  return [h("div", { class: "detail", "data-key": keyOf(item) },
    h("h2", null, `#${item.id} ${item.title}`),
    h("p", { class: "chips" },
      h("span", { class: `chip status ${item.status}` }, `${item.glyph} ${item.status}`),
      ignored(item)),
    line("note", item.note),
    line("tags", item.tags.join(", ")),
    line("waits on", item.waits_on.join(", ")),
    line("waited by", item.waited_by.join(", ")),
    item.workers.map((w) => line("worker", `${w.name} ${w.role} ${w.harness}/${w.model} (${w.state})`)),
    h("button", { type: "button", "data-action": "ignore" }, item.ignored ? "Un-ignore" : "Ignore"))];
}

export function boardView(scope) {
  return {
    load(route, state) {
      const board = state.boards[scope];
      if (scope === "repo" && board.project !== route.project) {
        Object.assign(board, newBoard(), { mode: board.mode, project: route.project });
      }
      const base = scope === "all" ? "/api/board" : `/api/projects/${encodeURIComponent(route.project)}/board`;
      return get(`${base}?${new URLSearchParams({ plan: board.plan, repo: board.repo })}`);
    },
    // The server drops a filter whose value is gone.
    accept(data, state) {
      Object.assign(state.boards[scope], { plan: data.filters.plan, repo: data.filters.repo });
    },
    render(data, state) {
      const board = state.boards[scope];
      let body;
      if (board.mode === "board") {
        body = h("div", { class: "columns", "data-key": "columns" }, data.columns.map((c) => column(data, board, c)));
      } else if (board.mode === "tree") {
        body = h("div", { class: "scroll board-tree", "data-key": "tree" }, tree(data, board, state));
      } else {
        body = h("div", { class: "scroll", "data-key": "deps" },
          data.lanes.map((l) => lane(data, l)),
          !data.lanes.length && h("p", { class: "empty" }, "no items"));
      }
      return [header(data, board, scope), body];
    },
    detail: (data, state) => detail(data, state, scope),
    scope,
  };
}
