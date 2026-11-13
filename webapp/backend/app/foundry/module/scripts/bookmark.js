// The "Mark this moment" controls for every user (#1382, D361): a keybinding
// with no default key, and a small button in the chat panel. Both press the
// same thing, `api.bookmark()`. No Foundry globals in here, so the tests drive
// it with fakes. Contract: docs/design/foundry-play-record.md, "Player
// bookmarks (D361)".

export const BUTTON_ID = "quest-board-bookmark";

/**
 * The keybinding's registration data. `editable: []` is "no default key": the
 * user binds one in Configure Controls. It needs no script permission, which is
 * why it exists beside the macro.
 */
export function keybindingSpec({ t, press }) {
  return {
    name: t("QUESTBOARD.Bookmark.KeyName"),
    hint: t("QUESTBOARD.Bookmark.KeyHint"),
    editable: [],
    restricted: false,
    onDown: () => { press(); return true; },
  };
}

/** What to do with the button given whether capture is on and the button is there. */
export function buttonPlan({ capturing, present }) {
  if (capturing && !present) return "add";
  if (!capturing && present) return "remove";
  return "keep";
}

/**
 * Add or remove the button in the chat panel's controls.
 *   root     the element holding the chat controls (or null)
 *   doc      the document, to make the button with
 *   capturing  whether capture is on
 *   label    the button's accessible name and title
 *   press    called when it is pressed
 * Returns what it did: "add", "remove" or "keep".
 */
export function syncButton({ root, doc, capturing, label, press }) {
  if (!root) return "keep";
  const existing = root.querySelector(`#${BUTTON_ID}`);
  const plan = buttonPlan({ capturing, present: Boolean(existing) });
  if (plan === "remove") existing.remove();
  if (plan === "add") {
    const button = doc.createElement("button");
    button.type = "button";
    button.id = BUTTON_ID;
    button.className = "qb-bookmark ui-control icon fa-solid fa-bookmark";
    button.setAttribute("aria-label", label);
    button.title = label;
    button.addEventListener("click", (event) => { event.preventDefault(); press(); });
    root.appendChild(button);
  }
  return plan;
}
