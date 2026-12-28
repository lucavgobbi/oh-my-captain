/* Building elements and updating the page in place. Views hold no listeners (main.js delegates
   events), so an update can keep the old nodes, and with them focus, caret and scroll. */

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs ?? {})) {
    if (value === false || value === null || value === undefined) continue;
    el.setAttribute(name, value === true ? "" : String(value));
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children) {
    if (Array.isArray(child)) append(el, child);
    else if (child !== null && child !== undefined && child !== false && child !== "") {
      el.append(child instanceof Node ? child : String(child));
    }
  }
}

/* Server-rendered Markdown, the only HTML the page inserts. */
export function markdown(html) {
  // A template is inert: nothing loads before the links and images are dealt with.
  const template = document.createElement("template");
  // The policy blocks the style attribute the renderer aligns table cells with. Text in the
  // document can't match this: its quotes arrive escaped.
  template.innerHTML = html.replace(/ style="text-align:(left|center|right)"/g, ' class="align-$1"');
  for (const link of template.content.querySelectorAll("a[href]")) {
    if (/^(https?|mailto):/i.test(link.getAttribute("href"))) {
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer");
    } else {
      link.removeAttribute("href");
    }
  }
  for (const image of template.content.querySelectorAll("img")) {
    image.replaceWith(image.getAttribute("alt") || image.getAttribute("src") || "");
  }
  const el = h("div", { class: "markdown", "data-html": true });
  el.append(template.content);
  return el;
}

export function patch(parent, ...children) {
  const focused = document.activeElement;
  reconcile(parent, h("div", null, ...children));
  if (focused?.isConnected && document.activeElement !== focused) focused.focus({ preventScroll: true });
}

const keyOf = (node) => (node.nodeType === 1 ? node.getAttribute("data-key") : null);

function reconcile(parent, wanted) {
  const old = [...parent.childNodes];
  const keyed = new Map();
  const plain = [];
  for (const node of old) {
    const key = keyOf(node);
    if (key === null) plain.push(node);
    else keyed.set(key, [...(keyed.get(key) ?? []), node]);
  }
  const kept = new Set();
  [...wanted.childNodes].forEach((next, index) => {
    const key = keyOf(next);
    let node = key === null ? plain.shift() : keyed.get(key)?.shift();
    if (node && node.nodeName === next.nodeName) update(node, next);
    else node = next;
    kept.add(node);
    if (parent.childNodes[index] !== node) parent.insertBefore(node, parent.childNodes[index] ?? null);
  });
  for (const node of [...parent.childNodes]) if (!kept.has(node)) node.remove();
}

function update(node, next) {
  if (node.nodeType !== 1) {
    if (node.data !== next.data) node.data = next.data;
    return;
  }
  for (const { name } of [...node.attributes]) if (!next.hasAttribute(name)) node.removeAttribute(name);
  for (const { name, value } of next.attributes) {
    if (node.getAttribute(name) !== value) node.setAttribute(name, value);
  }
  if (next.hasAttribute("data-html")) {
    if (node.innerHTML !== next.innerHTML) node.innerHTML = next.innerHTML;
    return;
  }
  reconcile(node, next);
}

/* Form values are properties, which attributes stop driving once the user has typed. */
export function syncValues(root) {
  for (const el of root.querySelectorAll("[data-value]")) {
    if (el.value !== el.dataset.value) el.value = el.dataset.value;
  }
}
