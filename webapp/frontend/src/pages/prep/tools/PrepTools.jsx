/**
 * What every tool in the margin needs from the sheet it sits beside (PREP-2).
 *
 * The margin's tools make things *for this sheet*: a run is made for its
 * session, "Insert into sheet" keeps it here (D39), and "Add to shelf" puts
 * it on this session's shelf, in a scene or none (IS-341, TB-085) — there is
 * no session picker any more. So one context carries the session, the scenes
 * and the sheet's own hooks, rather than threading them through seven drawers
 * and ten tools.
 *
 * On Planning (PREP-4) the same margin has no sheet: `sessionId` is null,
 * what a tool makes is kept For later ("Keep for later", P11(a)) rather than
 * inserted, and there is no shelf to add to (`addToShelf` is null) — a shelf
 * is a session's.
 */

import { createContext, useContext } from "react";

export const PrepToolsContext = createContext(null);

/** The sheet the tools are for. Throws outside one: a tool with no sheet is a bug. */
export function usePrepTools() {
  const ctx = useContext(PrepToolsContext);
  if (!ctx) throw new Error("A margin tool must sit inside a prep sheet (PrepToolsContext).");
  return ctx;
}

/** The words for keeping something, on a sheet or on Planning. */
export const keepWords = (ctx) =>
  ctx.sessionId
    ? { button: "Insert into sheet", short: "Insert", done: "In the sheet", all: "Insert all into sheet" }
    : { button: "Keep for later", short: "Keep", done: "Kept for later", all: "Keep all for later" };

/** What a failed request says, in the margin's words (PR-147). */
export function failure(e) {
  if (e?.status === 503 && e?.message) return e.message;
  if (e?.status >= 400 && e?.status < 500 && e?.message) return e.message;
  return "The model did not answer.";
}
