/**
 * A sheet that saves itself (lane 11 PR 10, #737; D40).
 *
 * `editState.js` says what each event does; this is when the events happen,
 * with the timing it shares with the prep sheet in `hooks/useAutosave.js`:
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

import { useCallback, useEffect, useMemo } from "react";
import { useAutosave, useLatestReducer } from "../../hooks/useAutosave.js";
import { toWire, useLeaveGuard } from "../../ui/index.js";
import { fetchSheet, patchSheet } from "../../api/sheets.js";
import { DEBOUNCE, editorReducer, initialEditor, isDirty, readDraft, same, saveBody, writeDraft } from "./editState.js";
import { liveSheet } from "./live.js";

const canSave = (s) => Boolean(s.server) && s.save !== "saving" && s.save !== "conflict" && isDirty(s);

const isLockRefusal = (error) => error?.status === 403 && /locked by the GM/i.test(error.message ?? "");

/** The server names a row by its place in the save (`entries.update[0].qty`); the page knows it by its id. */
const rowProblem = (problem, body) => {
  const at = /^entries\.(update|remove)\[(\d+)\](?:\.fields)?(.*)$/.exec(String(problem?.path ?? ""));
  const row = at && body.entries?.[at[1]]?.[Number(at[2])];
  return row ? { ...problem, path: `entries.${row.id ?? row}${at[3]}` } : problem;
};

export function useSheetEditor({ campaignId, entryId, result, enabled = true, reread = null }) {
  const incoming = result?.sheet ?? null;
  const definition = result?.definition ?? null;
  const { state, now, dispatch, send: dispatchInRender } = useLatestReducer(editorReducer, initialEditor);

  // A sheet arrives (or a different one): start from it, and from whatever
  // was typed on it and not saved, if this device kept that.
  if (incoming && state.from !== incoming) {
    dispatchInRender({ type: "reset", sheet: incoming, definition, restored: readDraft(incoming.id) });
  }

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
  }, [campaignId, entryId, reread, definition, dispatch]);

  const send = useCallback(async (s) => {
    const body = saveBody(s, toWire);
    // The answer is about this sheet, whichever is open when it comes back.
    const sheetId = s.server.id;
    const sent = { data: s.draft.data, visibility: s.draft.visibility, locks: s.draft.locks, entries: s.draft.entries, creation: s.draft.creation };
    dispatch({ type: "saveStart" });
    try {
      const sheet = await patchSheet(campaignId, sheetId, body);
      dispatch({ type: "saveOk", sheetId, sheet, sent });
    } catch (error) {
      if (error?.status === 409 && error.body?.current) {
        dispatch({ type: "conflict", sheetId, current: error.body.current, detail: error.body.detail });
        return;
      }
      if (isLockRefusal(error)) {
        dispatch({ type: "refused", sheetId, message: error.message });
        refetch(sheetId);
        return;
      }
      const refused = error?.status >= 400 && error?.status < 500;
      dispatch({
        type: "saveFailed",
        sheetId,
        retryable: !refused,
        message: refused ? error.message : null,
        problems: Array.isArray(error?.body?.errors) ? error.body.errors.map((p) => rowProblem(p, body)) : [],
      });
    }
  }, [campaignId, refetch, dispatch]);

  const dirty = isDirty(state);
  const flushDraft = useAutosave({
    state,
    now,
    canSave,
    send,
    pending: dirty && state.server ? state.draft : null,
    debounce: DEBOUNCE,
    enabled,
    // No page is left to keep the device's copy up with what landed since:
    // that is done here, unless it has been typed over in the meantime.
    onLeft: (left) => {
      const id = left.server?.id;
      const kept = id ? readDraft(id) : null;
      const landed = now();
      if (kept && kept.base === left.base && same(kept.draft, left.draft)) writeDraft(id, landed.base, landed.draft);
    },
  });

  // The one time leaving asks: the words have not reached the server.
  useLeaveGuard(state.save === "failed" || state.save === "conflict", "this sheet");

  const edit = useCallback((path, value) => dispatch({ type: "edit", path, value }), [dispatch]);
  const setAudience = useCallback((key, audience) => dispatch({ type: "audience", key, audience }), [dispatch]);
  const setLock = useCallback((key, on) => dispatch({ type: "lock", key, on }), [dispatch]);
  const editEntry = useCallback((id, key, value) => dispatch({ type: "entry", id, key, value }), [dispatch]);
  const removeEntry = useCallback((id) => dispatch({ type: "entry", id, remove: true }), [dispatch]);
  const choose = useCallback((part, key, value) => dispatch({ type: "creation", part, key, value }), [dispatch]);
  const rolled = useCallback((roll) => dispatch({ type: "rolled", roll }), [dispatch]);
  const hot = useCallback((answer, mine = false) => dispatch({ type: "hot", hot: answer, mine }), [dispatch]);
  const hotRefused = useCallback((message) => dispatch({ type: "hotRefused", message }), [dispatch]);
  const keepMine = useCallback(() => dispatch({ type: "keepMine" }), [dispatch]);
  const takeTheirs = useCallback(() => dispatch({ type: "takeTheirs" }), [dispatch]);
  const adopt = useCallback((sheet) => dispatch({ type: "adopt", sheetId: sheet?.id, sheet, keepDraft: false }), [dispatch]);
  /** A save made another way (a row added from the content): the server's sheet, with what is typed kept. */
  const adoptKeeping = useCallback((sheet) => dispatch({ type: "adopt", sheetId: sheet?.id, sheet, definition, keepDraft: true }), [definition, dispatch]);
  /** Save now, and wait, for one on its way too: `{status, version}`, before a version is put back. */
  const flush = useCallback(async () => {
    const status = await flushDraft();
    return { status, version: now().base };
  }, [flushDraft, now]);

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
    // "Try again" is now, not at the end of the back-off (a refused draft too).
    retry: flush,
    flush,
  };
}
