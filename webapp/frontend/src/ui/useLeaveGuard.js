/**
 * useLeaveGuard — D22's leave guard, one hook (build plan §3.3).
 *
 * While `dirty` is true, leaving the page asks first: the browser's own
 * dialog for a tab close or a reload, and the in-app prompt for a click on
 * the Contents, a Back button or any navigation the router sees. Both arm
 * only while there is something to lose. Editors that save themselves
 * (D40) pass `dirty` as "not saved yet", which is the one time they ask.
 */

import { useUnsavedChangesPrompt, useUnsavedChangesWarning } from "../hooks/useUnsavedChangesWarning.jsx";

export function useLeaveGuard(dirty) {
  useUnsavedChangesWarning(Boolean(dirty));
  useUnsavedChangesPrompt(Boolean(dirty));
}
