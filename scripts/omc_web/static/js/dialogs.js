/* The dialogs, as native <dialog> elements: the browser traps the focus in them. */
import { h } from "./dom.js";

const TOOL = "tool:";
const STALE_ADVICE = "Copy your text, close this and open the entry again.";

export const isOpen = () => document.querySelector("dialog[open]") !== null;

/* Resolves to true when submitted, false when cancelled. An `onSubmit` that throws keeps the dialog
   open with its message. */
function show({ title, body = [], describedBy, submit, cancel, onSubmit, onKey }) {
  const returnTo = document.activeElement;
  const error = h("p", { class: "error", role: "alert" });
  const submitButton = submit && h("button", { type: "submit" }, submit);
  const cancelButton = h("button", { type: "button" }, cancel);
  const form = h("form", { novalidate: true },
    h("h2", { id: "dialog-title" }, title),
    body,
    error,
    h("div", { class: "buttons" }, submitButton, cancelButton));
  const dialog = h("dialog", { "aria-labelledby": "dialog-title", "aria-describedby": describedBy }, form);
  let busy = false;
  let submitted = false;

  const lock = (locked) => {
    busy = locked;
    for (const button of [submitButton, cancelButton]) if (button) button.disabled = locked;
  };
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    lock(true);
    error.textContent = "";
    try {
      await onSubmit?.();
      submitted = true;
      dialog.close();
    } catch (failure) {
      error.textContent = failure.code === "stale" ? `${failure.message} ${STALE_ADVICE}` : failure.message;
    } finally {
      lock(false);
      // Disabling the focused button dropped the focus: a refused save goes back to it.
      if (!submitted && !form.contains(document.activeElement)) submitButton.focus();
    }
  });
  cancelButton.addEventListener("click", () => dialog.close());
  // Escape: a write already sent can't be taken back, so wait for its answer.
  dialog.addEventListener("cancel", (event) => busy && event.preventDefault());
  dialog.addEventListener("keydown", (event) => {
    if (!event.ctrlKey && !event.metaKey && !event.altKey) onKey?.(event, { form, dialog });
  });

  return new Promise((resolve) => {
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (returnTo?.isConnected) returnTo.focus();
      resolve(submitted);
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

const field = (label, control) => h("label", { class: "field" }, h("span", null, label), control);

/* The terminal app's entry form. `save` gets {text, group, tool, expires}. */
export function entryForm({ kind, groups, editing = false, text = "", group = null, expires = "", save }) {
  const memory = kind === "memory";
  let chosen = group;
  let toolName = "";
  if (memory && group?.startsWith(TOOL)) [toolName, chosen] = [group.slice(TOOL.length), TOOL];
  const known = [...groups];
  if (chosen !== null && chosen !== TOOL && !known.includes(chosen)) known.push(chosen);
  // A memory without a scope stays without one unless the user picks one.
  const blank = memory && editing && group === null;

  const textInput = h("input", { type: "text", name: "text", autofocus: true });
  const select = h("select", { name: "group" },
    blank && h("option", { value: "" }, "(none)"),
    known.map((name) => h("option", { value: name }, name)),
    h("option", { value: TOOL }, memory ? "tool:<name>" : "new tool:<name>"));
  const nameInput = h("input", { type: "text", name: "tool", placeholder: "tool name", "aria-label": "Tool name" });
  const expiresInput = h("input", { type: "text", name: "expires", placeholder: "YYYY-MM-DD" });
  textInput.value = text;
  select.value = chosen ?? (blank ? "" : "user");
  nameInput.value = toolName;
  expiresInput.value = expires ?? "";
  const toggleName = () => (nameInput.hidden = select.value !== TOOL);
  select.addEventListener("change", toggleName);
  toggleName();

  return show({
    title: editing ? "Edit entry" : "Add entry",
    body: [
      field("Text", textInput),
      field(memory ? "Scope" : "Section", select),
      nameInput,
      field("Expires (YYYY-MM-DD, optional)", expiresInput),
      memory && editing && h("p", { class: "muted" },
        "Editing a memory's text makes it a new entry for the next consolidation."),
    ],
    submit: "Save",
    cancel: "Cancel",
    onSubmit: () => save({
      text: textInput.value,
      group: select.value || null,
      tool: nameInput.value,
      expires: expiresInput.value,
    }),
  });
}

export function confirm(message) {
  const [question, ...rest] = message.split("\n\n");
  return show({
    title: question,
    body: h("p", { class: "quote", id: "dialog-quote" }, rest.join("\n\n")),
    describedBy: "dialog-quote",
    submit: "Yes (y)",
    cancel: "No (n)",
    onKey(event, { form, dialog }) {
      if (event.key !== "y" && event.key !== "n") return;
      event.preventDefault();
      if (event.key === "y") form.requestSubmit();
      else dialog.close();
    },
  });
}

/* `preview` only changes the page; `save` is called when another theme than `current` is confirmed. */
export function themePicker({ themes, current, preview, save }) {
  const saved = themes.find((t) => t.name === current);
  let selected = saved;
  const list = h("fieldset", { class: "themes", "aria-label": "Theme" }, themes.map((theme) => {
    const radio = h("input", {
      type: "radio", name: "theme", value: theme.name,
      checked: theme === saved, autofocus: theme === saved,
    });
    radio.addEventListener("change", () => {
      selected = theme;
      preview(theme);
    });
    return h("label", null, radio, theme.name, h("span", { class: "muted" }, theme.dark ? "dark" : "light"));
  }));
  return show({
    title: "Theme",
    body: list,
    submit: "Save",
    cancel: "Cancel",
    onSubmit: () => selected !== saved && save(selected),
  }).then((confirmed) => {
    if (!confirmed) preview(saved);
    return confirmed;
  });
}

export function help(keys, notes) {
  return show({
    title: "Keys",
    body: [
      h("dl", { class: "keys" }, keys.map(([key, text]) => [h("dt", null, h("kbd", null, key)), h("dd", null, text)])),
      notes.map((note) => h("p", null, note)),
    ],
    cancel: "Close",
    onKey(event, { dialog }) {
      if (event.key !== "?" && event.key !== "q") return;
      event.preventDefault();
      dialog.close();
    },
  });
}
