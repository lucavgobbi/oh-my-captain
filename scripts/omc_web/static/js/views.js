import { get } from "./api.js";
import { boardView } from "./board.js";
import { h, markdown } from "./dom.js";

const project = (route) => `/api/projects/${encodeURIComponent(route.project)}`;

const matches = (cells, needle) => cells.some((cell) => cell.toLowerCase().includes(needle.trim().toLowerCase()));

const scroll = (key, ...children) => h("div", { class: "scroll", "data-key": `scroll-${key}` }, children);

const head = (title, ...children) =>
  h("div", { class: "view-head", "data-key": "head" }, h("h1", null, title), children);

const rawText = (text) => h("pre", { class: "raw" }, text);

const filterBox = (state, name, placeholder, action) => h("input", {
  type: "search",
  class: "filter",
  placeholder,
  "aria-label": "Filter",
  "data-action": action,
  "data-filter": name,
  "data-value": state.filters[name],
});

function table(columns, rows, key) {
  return h("table", { "data-key": key },
    h("thead", null, h("tr", null, columns.map((name) => h("th", { scope: "col" }, name)))),
    h("tbody", null, rows.map((row) => h("tr", null, row.map((cell, i) =>
      h("td", { class: `col-${columns[i]}` }, cell))))));
}

// --- lessons and memory ---

const shownSections = (data, needle) => data.sections
  .map((s) => ({ name: s.name, entries: s.entries.filter((e) => matches([e.raw], needle)) }))
  .filter((s) => s.entries.length);

/* The entry that e and d act on: the one last picked, or whatever is now in its place. */
function selected(sections, pick) {
  const list = sections.flatMap((s) => s.entries);
  return list.find((e) => e.raw === pick.raw) ?? list[Math.min(pick.index, list.length - 1)];
}

const button = (label, attrs) => h("button", { type: "button", ...attrs }, label);

function entryRow(entry, current) {
  return h("li", {
    class: entry.expired ? "entry expired" : "entry",
    "data-key": entry.raw, "data-click": "entry", "data-raw": entry.raw,
    "aria-current": entry === current && "true", tabindex: entry === current ? 0 : -1,
  },
    h("span", { class: "entry-text" }, entry.text),
    entry.expired && h("span", { class: "chip" }, "expired"),
    button("Edit", { "data-action": "edit", "data-raw": entry.raw }),
    button("Delete", { "data-action": "delete", "data-raw": entry.raw }));
}

function entries(kind, title, path) {
  return {
    kind,
    load: (route) => get(path(route)),
    selected: (data, state) => selected(shownSections(data, state.filters[kind]), state.entry),
    render(data, state) {
      // In raw view Add stays, disabled, to show where it went.
      const add = button("Add", { "data-action": "add", disabled: state.raw });
      if (state.raw) return [head(title, add), scroll("raw", rawText(data.raw))];
      const sections = shownSections(data, state.filters[kind]);
      const current = selected(sections, state.entry);
      return [
        head(title, filterBox(state, kind, "filter (/)", "focus_filter"), add),
        scroll("list",
          sections.map((s) => h("section", { class: "entries", "data-key": s.name },
            h("h2", null, s.name),
            h("ul", null, s.entries.map((e) => entryRow(e, current))))),
          !sections.length && h("p", { class: "empty" }, kind === "lesson" ? "no lessons" : "no memory")),
      ];
    },
  };
}

// --- config ---

function fold(state, key, label, ...children) {
  const id = `${location.hash}|${key}`;
  return h("details", { open: !state.folded.has(id), "data-fold": id, "data-key": key },
    h("summary", null, label),
    h("div", { class: "fold" }, children));
}

const isTable = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

function values(state, value, path) {
  if (!isTable(value)) return h("div", { class: "leaf" }, JSON.stringify(value));
  return Object.entries(value).map(([key, child]) => (isTable(child)
    ? fold(state, `${path}.${key}`, key, values(state, child, `${path}.${key}`))
    : h("div", { class: "leaf", "data-key": `${path}.${key}` }, `${key} = ${JSON.stringify(child)}`)));
}

const config = {
  load: () => get("/api/config"),
  render(data, state) {
    if (data.error) return [head("Config"), scroll("config", h("p", { class: "error" }, `error: ${data.error}`))];
    const { roles, unavailable, unknown_refs: unknown } = data.resolved;
    return [
      head("Config"),
      scroll("config", h("div", { class: "config" },
        fold(state, "merged", "merged", values(state, data.merged, "merged")),
        fold(state, "roles", "resolved roles", Object.entries(roles).map(([role, list]) =>
          fold(state, `roles.${role}`, role,
            list.map((entry) => h("div", { class: "leaf" }, `${entry.ref} → ${entry.model}`))))),
        Object.entries(unavailable).map(([harness, until]) =>
          h("p", { class: "warning" }, `unavailable: ${harness} until ${until}`)),
        unknown.length > 0 && h("p", { class: "warning" }, `unknown_refs: ${unknown.join(", ")}`))),
    ];
  },
};

const override = {
  load: (route) => get(`${project(route)}/override`),
  render: (data) => [head("Config override"), scroll("raw", rawText(data.raw))],
};

// --- tables ---

const archive = {
  load: () => get("/api/archive"),
  render(data, state) {
    const needle = state.filters.archive;
    const rows = data.rows.filter((row) => !needle.trim() || matches(row, needle));
    return [
      head("Archive", filterBox(state, "archive", "filter")),
      scroll("archive",
        table(["date", "repo", "scope", "action", "text"], rows, "table"),
        !rows.length && h("p", { class: "empty" }, "no rows")),
    ];
  },
};

const pending = {
  load: () => get("/api/pending"),
  render: (data) => [
    head("Pending by repo"),
    scroll("pending",
      data.error && h("p", { class: "error", "data-key": "error" }, `error: ${data.error}`),
      table(["repo", "total", "pending"], data.rows.map((row) => row.map(String)), "table")),
  ],
};

// --- plans ---

const FOLDER = "Working folder";
const tabId = (name) => `tab-${name.replaceAll(" ", "-")}`; // an id in a reference can't hold spaces

function folderTable(data) {
  const rows = data.folder.map((f) => [f.name, f.size, f.modified]);
  if (data.more) rows.push([`+${data.more} more`, "", ""]);
  return [
    table(["name", "size", "modified"], rows, "folder"),
    !rows.length && h("p", { class: "empty" }, "empty"),
  ];
}

const plan = {
  load: (route) => get(`${project(route)}/plans/${encodeURIComponent(route.plan)}`),
  render(data, state) {
    const names = [...data.files.map((f) => f.name), FOLDER];
    // Remembered, so a file that appears before it doesn't take its place.
    const tab = (state.tab = names.includes(state.tab) ? state.tab : names[0]);
    const file = data.files.find((f) => f.name === tab);
    let body = folderTable(data);
    if (file) body = state.raw ? rawText(file.raw) : markdown(file.html);
    return [
      head(data.name),
      h("div", { class: "tabs", role: "tablist", "data-key": "tabs" }, names.map((name) =>
        h("button", {
          type: "button", role: "tab", id: tabId(name), "aria-controls": "plan-panel",
          "aria-selected": String(name === tab), tabindex: name === tab ? 0 : -1,
          "data-click": "tab", "data-tab": name, "data-key": name,
        }, name))),
      h("div", {
        class: "scroll", role: "tabpanel", id: "plan-panel", "aria-labelledby": tabId(tab), "data-key": `panel-${tab}`,
      }, body),
    ];
  },
};

const nodata = {
  load: async () => ({}),
  render: () => [h("p", { class: "empty", "data-key": "nodata" }, "no captain data")],
};

export const VIEWS = {
  "lessons": entries("lesson", "Lessons", () => "/api/lessons"),
  "config": config,
  "archive": archive,
  "pending": pending,
  "memory": entries("memory", "Memory", (route) => `${project(route)}/memory`),
  "plan": plan,
  "override": override,
  "board-all": boardView("all"),
  "board-repo": boardView("repo"),
  "nodata": nodata,
};
