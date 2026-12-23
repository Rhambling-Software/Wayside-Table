/**
 * Whether anything on screen is unsaved (#1341).
 *
 * The leave guards (`useUnsavedChangesWarning` and, through it,
 * `useUnsavedChangesPrompt`) register here while their editor is dirty and
 * withdraw when it is clean or gone. Nothing else writes to it, so every
 * current caller of the guards is covered without a line in any editor. The
 * automatic update asks `hasUnsavedWork()` before reloading the page, and
 * `hasTypedText()` for the boxes that have no guard.
 */

const dirty = new Set();

/** Mark one editor dirty. Returns the function that withdraws it. */
export function registerUnsavedWork() {
  const token = Symbol("unsaved");
  dirty.add(token);
  return () => {
    dirty.delete(token);
  };
}

export function hasUnsavedWork() {
  return dirty.size > 0;
}

/*
 * Text typed into a box no editor guards: a reply, a note, a rename (#1755).
 * The boxes are remembered, not the text, so leaving the page, sending the
 * reply or clearing the box lets go without anyone having to say so.
 */
const typedIn = new Set();
const NOT_TEXT = new Set(["checkbox", "radio", "range", "color", "button", "submit", "reset", "file"]);

function noteTyping(event) {
  const el = event.target;
  if (!(el instanceof HTMLElement)) return;
  if (el.isContentEditable || el instanceof HTMLTextAreaElement) typedIn.add(el);
  else if (el instanceof HTMLInputElement && !NOT_TEXT.has(el.type)) typedIn.add(el);
}

/** Start remembering which boxes are typed in. Returns the function that stops. */
export function watchTyping() {
  document.addEventListener("input", noteTyping, true);
  return () => {
    document.removeEventListener("input", noteTyping, true);
    typedIn.clear();
  };
}

/** Whether a box typed in is still on the page with text in it. */
export function hasTypedText() {
  for (const el of typedIn) {
    const text = "value" in el ? el.value : el.textContent;
    if (!el.isConnected || !text?.trim()) typedIn.delete(el);
  }
  return typedIn.size > 0;
}
