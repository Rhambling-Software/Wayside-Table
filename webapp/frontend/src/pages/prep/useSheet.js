/**
 * The prep sheet, loaded and saving itself (D40).
 *
 * `sheetState.js` says what each event does; this is when the events happen:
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

import { useCallback, useEffect, useReducer, useRef } from "react";
import { useLeaveGuard } from "../../ui/index.js";
import { fetchPrepSheet, savePrepSheet } from "../../api/prep.js";
import { dirtyFields, initialSheet, saveBody, sheetReducer, valuesOf } from "./sheetState.js";

export const DEBOUNCE = 1000;
const BACKOFF_MAX = 30_000;

const canSave = (s) =>
  s.status === "ready" && s.save !== "saving" && s.save !== "conflict" && dirtyFields(s).length > 0;

export function useSheet(sessionId) {
  const [state, dispatch] = useReducer(sheetReducer, initialSheet);
  // The latest state, for callbacks that outlive the render they were made in.
  const ref = useRef(state);
  useEffect(() => {
    ref.current = state;
  });

  const load = useCallback(
    () =>
      fetchPrepSheet(sessionId)
        .then((sheet) => dispatch({ type: "loaded", sheet }))
        .catch((error) => dispatch({ type: "loadFailed", status: error?.status, error })),
    [sessionId],
  );

  useEffect(() => {
    load();
  }, [load]);

  /** Try again, from the "could not be loaded" state. */
  const reload = useCallback(() => {
    dispatch({ type: "loading" });
    load();
  }, [load]);

  /** Read the sheet again, and let the reducer decide what it changes. */
  const refresh = useCallback(() => {
    const writes = ref.current.writes;
    return fetchPrepSheet(sessionId)
      .then((sheet) => dispatch({ type: "fresh", sheet, writes }))
      .catch(() => {
        // A background read that fails changes nothing on screen: the next
        // focus, poll or action asks again.
      });
  }, [sessionId]);

  /** Take a sheet an action answered with, as a read. */
  const take = useCallback((sheet) => {
    if (sheet) dispatch({ type: "fresh", sheet, writes: ref.current.writes });
  }, []);

  const save = useCallback(async () => {
    const s = ref.current;
    if (!canSave(s)) return;
    const body = saveBody(s);
    const counts = Object.fromEntries(dirtyFields(s).map((f) => [f, s.edits[f]]));
    dispatch({ type: "saveStart" });
    // Straight away, not at the next render: a second call in the same tick
    // (a blur and a timer) must not send the same words twice.
    ref.current = { ...s, save: "saving" };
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
  }, [sessionId]);

  /* Typing saves itself a second after it stops; a failure tries again. */
  const dirtyKey = dirtyFields(state)
    .map((f) => `${f}:${state.edits[f]}`)
    .join(",");
  const { status, save: saving, failures, retryable } = state;
  useEffect(() => {
    if (!dirtyKey || status !== "ready") return undefined;
    if (saving === "saving" || saving === "conflict") return undefined;
    if (saving === "failed" && !retryable) return undefined;
    const delay =
      saving === "failed" ? Math.min(BACKOFF_MAX, 2000 * 2 ** Math.max(0, failures - 1)) : DEBOUNCE;
    const timer = setTimeout(save, delay);
    return () => clearTimeout(timer);
  }, [dirtyKey, status, saving, failures, retryable, save]);

  /* Back online: now, not at the end of the back-off. */
  useEffect(() => {
    const onOnline = () => save();
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [save]);

  /* Coming back reads again (PR-068); going away sends what is waiting. */
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") save();
      else refresh();
    };
    const onFocus = () => refresh();
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("focus", onFocus);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("focus", onFocus);
    };
  }, [save, refresh]);

  /* Leaving the page inside the second after typing: send it anyway. */
  useEffect(
    () => () => {
      const s = ref.current;
      if (canSave(s)) savePrepSheet(sessionId, saveBody(s)).catch(() => {});
    },
    [sessionId],
  );

  useLeaveGuard(state.save === "failed" || state.save === "conflict", "this sheet");

  const edit = useCallback((field, value) => dispatch({ type: "edit", field, value }), []);
  const keepMine = useCallback(() => dispatch({ type: "keepMine" }), []);
  const takeTheirs = useCallback(() => dispatch({ type: "useTheirs" }), []);

  /** Save now, and wait: before drafting the plan, which reads what is saved. */
  const flush = useCallback(async () => {
    if (canSave(ref.current)) await save();
  }, [save]);

  return {
    state,
    values: valuesOf(state),
    dirty: dirtyFields(state),
    edit,
    save,
    flush,
    refresh,
    take,
    reload,
    keepMine,
    takeTheirs,
  };
}
