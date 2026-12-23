/**
 * The prep sheet, loaded and saving itself (D40).
 *
 * `sheetState.js` says what each event does; this is when the events happen,
 * with the timing it shares with a character sheet in `hooks/useAutosave.js`:
 *
 * - **Typing** saves a second after it stops (`DEBOUNCE`), only the fields
 *   typed in, on the version the page read.
 * - **A failed save** keeps the text and tries again, backing off to half a
 *   minute, and at once when the browser says it is back online. A refusal
 *   (a 4xx) is not tried again by itself: the same words would be refused
 *   again.
 * - **Coming back to the tab** reads the sheet again (PR-068): a clean sheet
 *   takes another window's changes silently; a sheet with typing on it says
 *   so and asks.
 * - **Leaving** sends whatever is waiting, rather than dropping it for want
 *   of a second; the one time it asks first is when a save has failed or met
 *   another window, which is the drawing's rule.
 */

import { useCallback, useEffect } from "react";
import { useAutosave, useLatestReducer } from "../../hooks/useAutosave.js";
import { useLeaveGuard } from "../../ui/index.js";
import { fetchPrepSheet, savePrepSheet } from "../../api/prep.js";
import { dirtyFields, initialSheet, saveBody, sheetReducer, valuesOf } from "./sheetState.js";

export const DEBOUNCE = 1000;

const canSave = (s) =>
  s.status === "ready" && s.save !== "saving" && s.save !== "conflict" && dirtyFields(s).length > 0;

export function useSheet(sessionId) {
  const { state, now, dispatch } = useLatestReducer(sheetReducer, initialSheet);

  const load = useCallback(
    () =>
      fetchPrepSheet(sessionId)
        .then((sheet) => dispatch({ type: "loaded", sheet }))
        .catch((error) => dispatch({ type: "loadFailed", status: error?.status, error })),
    [sessionId, dispatch],
  );

  useEffect(() => {
    load();
  }, [load]);

  /** Try again, from the "could not be loaded" state. */
  const reload = useCallback(() => {
    dispatch({ type: "loading" });
    load();
  }, [load, dispatch]);

  /** Read the sheet again, and let the reducer decide what it changes. */
  const refresh = useCallback(() => {
    const { writes } = now();
    return fetchPrepSheet(sessionId)
      .then((sheet) => dispatch({ type: "fresh", sheet, writes }))
      .catch(() => {
        // A background read that fails changes nothing on screen: the next
        // focus, poll or action asks again.
      });
  }, [sessionId, now, dispatch]);

  /** Take a sheet an action answered with, as a read. */
  const take = useCallback((sheet) => {
    if (sheet) dispatch({ type: "fresh", sheet, writes: now().writes });
  }, [now, dispatch]);

  const send = useCallback(async (s) => {
    const body = saveBody(s);
    const counts = Object.fromEntries(dirtyFields(s).map((f) => [f, s.edits[f]]));
    dispatch({ type: "saveStart" });
    try {
      const sheet = await savePrepSheet(sessionId, body);
      dispatch({ type: "saveOk", sheet, counts });
    } catch (error) {
      if (error?.status === 409 && error.body?.current) {
        dispatch({ type: "saveConflict", current: error.body.current, detail: error.body.detail });
        return;
      }
      const refused = error?.status >= 400 && error?.status < 500;
      dispatch({ type: "saveFailed", retryable: !refused, message: refused ? error.message : null });
    }
  }, [sessionId, dispatch]);

  /** Save now, and wait, for one on its way too: before drafting the plan, which reads what is saved. */
  const flush = useAutosave({
    state,
    now,
    canSave,
    send,
    pending:
      state.status === "ready"
        ? dirtyFields(state)
            .map((f) => `${f}:${state.edits[f]}`)
            .join(",")
        : "",
    debounce: DEBOUNCE,
  });

  /* Coming back reads again (PR-068). */
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState !== "hidden") refresh();
    };
    const onFocus = () => refresh();
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", onFocus);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", onFocus);
    };
  }, [refresh]);

  useLeaveGuard(state.save === "failed" || state.save === "conflict", "this sheet");

  const edit = useCallback((field, value) => dispatch({ type: "edit", field, value }), [dispatch]);
  const keepMine = useCallback(() => dispatch({ type: "keepMine" }), [dispatch]);
  const takeTheirs = useCallback(() => dispatch({ type: "useTheirs" }), [dispatch]);

  return {
    state,
    values: valuesOf(state),
    dirty: dirtyFields(state),
    edit,
    // "Try again" is now, not at the end of the back-off.
    save: flush,
    flush,
    refresh,
    take,
    reload,
    keepMine,
    takeTheirs,
  };
}
