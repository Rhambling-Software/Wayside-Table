/**
 * useLeaveGuard — D22's leave guard, one hook (build plan §3.3).
 *
 * While `dirty` is true, leaving the page asks first: the browser's own
 * dialog for a tab close or a reload (`SH-035`), and D22's "Leave without
 * saving?" for a click on the Contents, a Back button, a tab or any other
 * navigation the router sees (`SH-036`, `IS-371`). Both arm only while there
 * is something to lose. Editors that save themselves (D40) pass `dirty` as
 * "not saved yet", which is the one time they ask.
 *
 * `what` names the thing being edited, for the dialog's sentence — "Your
 * changes to General are not saved." A settings section passes its label;
 * anything else passes what a person would call it ("the story"). Leave it
 * out and the sentence says "this page".
 *
 * The dialog itself is `ui/LeavePrompt`, mounted once at the root.
 */

import { useUnsavedChangesPrompt } from "../hooks/useUnsavedChangesWarning.jsx";

export function useLeaveGuard(dirty, what) {
  // The prompt hook registers the `beforeunload` half as well; calling
  // `useUnsavedChangesWarning` here too, as this used to, put two identical
  // listeners on the window.
  useUnsavedChangesPrompt(Boolean(dirty), what);
}
