import { h } from "./dom.js";

export const hashFor = ({ name, project, plan }) =>
  "#/" + [name, project, plan].filter(Boolean).map(encodeURIComponent).join("/");

const sameView = (a, b) => a.name === b.name && a.project === b.project && a.plan === b.plan;

/* The nodes from a root down to the one that opens `route`, or null. */
export function findPath(nodes, route) {
  for (const node of nodes) {
    if (node.view && sameView(node.view, route)) return [node];
    const below = findPath(node.children, route);
    if (below) return [node, ...below];
  }
  return null;
}

export function renderNav(nodes, route, expanded) {
  return h("ul", { role: "tree", "aria-label": "Projects and views", "data-key": "tree" },
    nodes.map((node) => item(node, route, expanded, 1)));
}

function item(node, route, expanded, level) {
  const open = node.group && (expanded.get(node.key) ?? node.expanded);
  const selected = Boolean(node.view) && sameView(node.view, route);
  const attrs = {
    role: "treeitem",
    class: `node level-${Math.min(level, 4)}${node.group ? " group" : ""}`,
    "aria-level": level,
    "aria-selected": String(selected),
    "aria-current": selected && "page",
    "data-node": node.key,
  };
  const label = [
    h("span", { class: "twisty", "aria-hidden": "true" }, node.group ? (open ? "▾" : "▸") : ""),
    h("span", { class: "label" }, node.label),
    counts(node),
  ];
  const control = node.view
    ? h("a", { ...attrs, href: hashFor(node.view) }, label)
    : h("button", { ...attrs, type: "button", "aria-expanded": node.group && String(open), "data-click": "node" }, label);
  return h("li", { role: "none", "data-key": node.key },
    control,
    open && h("ul", { role: "group" }, node.children.map((child) => item(child, route, expanded, level + 1))));
}

function counts({ need, busy }) {
  if (!need && !busy) return null;
  return h("span", { class: "counts" },
    need > 0 && h("span", { class: "need", title: "need you" }, `! ${need}`),
    need > 0 && busy > 0 && " · ",
    busy > 0 && h("span", { class: "busy", title: "in progress" }, `● ${busy}`));
}
