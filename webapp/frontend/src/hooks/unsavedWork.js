/**
 * Whether anything on screen is unsaved (#1341).
 *
 * The leave guards (`useUnsavedChangesWarning` and, through it,
 * `useUnsavedChangesPrompt`) register here while their editor is dirty and
 * withdraw when it is clean or gone. Nothing else writes to it, so every
 * current caller of the guards is covered without a line in any editor. The
 * automatic update asks `hasUnsavedWork()` before reloading the page.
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
