/**
 * A sheet that saves itself (lane 11 PR 10, #737; D40).
 *
 * `editState.js` says what each event does; this is when the events happen,
 * as `pages/prep/useSheet.js` does for the prep sheet:
 *
 * - **Typing** saves 800 ms after it stops, only what was typed, on the
 *   version the edits sit on (`expected_version`).
 * - **A failed save** keeps the draft on screen and on this device
 *   (`localStorage`, per sheet), tries again on its own with a back-off, and
 *   at once when the browser is back online. A refusal (a 4xx) is not tried
 *   again by itself: the same words would be refused again.
 * - **Somebody else saved first** (409) stops saving and says so; nothing is
 *   sent until the person keeps theirs or takes the other.
 * - **A field the GM locked** (403) says which, and the sheet is read again so
 *   the lock is on it.
 * - **Leaving** sends whatever is waiting rather than dropping it for want of
 *   an 800 ms.
 */

import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import { toWire, useLeaveGuard } from "../../ui/index.js";
import { fetchSheet, patchSheet } from "../../api/sheets.js";
import { DEBOUNCE, EMPTY_DRAFT, editorReducer, initialEditor, isDirty, readDraft, same, saveBody, writeDraft } from "./editState.js";
import { liveSheet } from "./live.js";

const BACKOFF_MAX = 30_000;

const canSave = (s) => Boolean(s.server) && s.save !== "saving" && s.save !== "conflict" && isDirty(s);

const isLockRefusal = (error) => error?.status === 403 && /locked by the GM/i.test(error.message ?? "");

export function useSheetEditor({ campaignId, entryId, result, enabled = true, reread = null }) {
  const incoming = result?.sheet ?? null;
  const definition = result?.definition ?? null;
  const [state, dispatch] = useReducer(editorReducer, initialEditor);

  // A sheet arrives (or a different one): start from it, and from whatever
  // was typed on it and not saved, if this device kept that.
  if (incoming && state.from !== incoming) {
    dispatch({ type: "reset", sheet: incoming, definition, restored: readDraft(incoming.id) });
  }

  const ref = useRef(state);
  useEffect(() => {
    ref.current = state;
  });

  /* The draft on this device, for a reload or a crash. */
  const sheetId = state.server?.id;
  useEffect(() => {
    if (sheetId) writeDraft(sheetId, state.base, state.draft);
  }, [sheetId, state.base, state.draft]);

  const refetch = useCallback(async (sheetId) => {
    try {
      // A character still being started has no page to read it through (`reread`).
      const fresh = reread ? await reread() : await fetchSheet(campaignId, entryId);
      dispatch({ type: "adopt", sheetId, sheet: fresh, definition, keepDraft: true });
    } catch {
      // The refusal is on screen; the next save or a reload reads it again.
    }
  }, [campaignId, entryId, reread, definition]);

  const save = useCallback(async () => {
    const s = ref.current;
    if (!canSave(s)) return { status: s.save, version: s.base };
    const body = saveBody(s, toWire);
    // The answer is about this sheet, whichever is open when it comes back.
    const sheetId = s.server.id;
    const sent = { data: s.draft.data, visibility: s.draft.visibility, locks: s.draft.locks, entries: s.draft.entries, creation: s.draft.creation };
    dispatch({ type: "saveStart" });
    // Straight away, not at the next render: two calls in one tick (a blur and
    // the timer) must not send the same words twice.
    ref.current = { ...s, save: "saving" };
    try {
      const sheet = await patchSheet(campaignId, sheetId, body);
      dispatch({ type: "saveOk", sheetId, sheet, sent });
      return { status: "saved", version: sheet.version };
    } catch (error) {
      if (error?.status === 409 && error.body?.current) {
        dispatch({ type: "conflict", sheetId, current: error.body.current, detail: error.body.detail });
        return { status: "conflict", version: s.base };
      }
      if (isLockRefusal(error)) {
        dispatch({ type: "refused", sheetId, message: error.message });
        refetch(sheetId);
        return { status: "failed", version: s.base };
      }
      const refused = error?.status >= 400 && error?.status < 500;
      dispatch({
        type: "saveFailed",
        sheetId,
        retryable: !refused,
        message: refused ? error.message : null,
        problems: Array.isArray(error?.body?.errors) ? error.body.errors : [],
      });
      return { status: "failed", version: s.base };
    }
  }, [campaignId, refetch]);

  /* Typing saves itself when it stops; a failure tries again. */
  const { save: saving, failures, retryable, draft, server } = state;
  const dirty = isDirty(state);
  useEffect(() => {
    if (!enabled || !dirty || !server) return undefined;
    if (saving === "saving" || saving === "conflict") return undefined;
    if (saving === "failed" && !retryable) return undefined;
    const delay = saving === "failed" ? Math.min(BACKOFF_MAX, 2000 * 2 ** Math.max(0, failures - 1)) : DEBOUNCE;
    const timer = setTimeout(save, delay);
    return () => clearTimeout(timer);
  }, [enabled, dirty, draft, server, saving, failures, retryable, save]);

  /* Back online: now, not at the end of the back-off. */
  useEffect(() => {
    const onOnline = () => save();
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [save]);

  /* Going away sends what is waiting. */
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") save();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [save]);
  useEffect(
    () => () => {
      const s = ref.current;
      if (!canSave(s)) return;
      const id = s.server.id;
      patchSheet(campaignId, id, saveBody(s, toWire))
        .then(() => {
          // It landed, and no page is left to hear so: the device's copy of
          // these words is done with, unless they have been typed over since.
          const kept = readDraft(id);
          if (kept && kept.base === s.base && same(kept.draft, s.draft)) writeDraft(id, null, EMPTY_DRAFT);
        })
        .catch(() => {});
    },
    [campaignId],
  );

  // The one time leaving asks: the words have not reached the server.
  useLeaveGuard(state.save === "failed" || state.save === "conflict", "this sheet");

  const edit = useCallback((path, value) => dispatch({ type: "edit", path, value }), []);
  const setAudience = useCallback((key, audience) => dispatch({ type: "audience", key, audience }), []);
  const setLock = useCallback((key, on) => dispatch({ type: "lock", key, on }), []);
  const editEntry = useCallback((id, key, value) => dispatch({ type: "entry", id, key, value }), []);
  const removeEntry = useCallback((id) => dispatch({ type: "entry", id, remove: true }), []);
  const choose = useCallback((part, key, value) => dispatch({ type: "creation", part, key, value }), []);
  const rolled = useCallback((roll) => dispatch({ type: "rolled", roll }), []);
  const hot = useCallback((answer, mine = false) => dispatch({ type: "hot", hot: answer, mine }), []);
  const hotRefused = useCallback((message) => dispatch({ type: "hotRefused", message }), []);
  const keepMine = useCallback(() => dispatch({ type: "keepMine" }), []);
  const takeTheirs = useCallback(() => dispatch({ type: "takeTheirs" }), []);
  const adopt = useCallback((sheet) => dispatch({ type: "adopt", sheetId: sheet?.id, sheet, keepDraft: false }), []);
  /** A save made another way (a row added from the content): the server's sheet, with what is typed kept. */
  const adoptKeeping = useCallback((sheet) => dispatch({ type: "adopt", sheetId: sheet?.id, sheet, definition, keepDraft: true }), [definition]);
  // "Try again" is now, not at the end of the back-off (a refused draft too).
  const retry = save;

  /** Save now, and wait: `{status, version}`, before a version is put back. */
  const flush = useCallback(() => save(), [save]);

  const live = useMemo(
    () => (state.server && definition ? liveSheet(state.server, definition, state.draft) : state.server),
    [state.server, state.draft, definition],
  );

  return {
    state,
    sheet: state.server,
    live,
    dirty,
    edit,
    setAudience,
    setLock,
    editEntry,
    removeEntry,
    choose,
    rolled,
    hot,
    hotRefused,
    adoptKeeping,
    keepMine,
    takeTheirs,
    adopt,
    retry,
    flush,
    save,
  };
}
