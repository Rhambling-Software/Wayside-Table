/**
 * BeatNotesEditor — the one editor for a session's prep notes (#303).
 *
 * `beat_notes` is a **full-replace** field: a PATCH writes whatever you send
 * over whatever is there. Every rule that makes that safe lives here rather
 * than being re-derived per screen, because each one of them has already been
 * got wrong once:
 *
 *  - Load before you can save. A box that renders empty because the read has
 *    not landed yet, next to a Save button, is a delete button with a friendly
 *    label (#454).
 *  - If the read *failed*, saving is refused outright. An empty draft the GM
 *    never saw the contents of is the worst possible thing to write back, and
 *    a failed read also means no concurrency token, so the write would go
 *    through unconditionally.
 *  - Save is disabled while the draft matches what the server holds. That is
 *    what stops an untouched empty editor from PATCHing `null` over stored
 *    notes (#303) — and it means "Save" only ever appears live when there is
 *    something to save.
 *  - Writes are conditional on `updated_at` (#403), so a second tab or a
 *    second GM loses the race loudly instead of silently.
 *
 * `refreshToken` is for surfaces that write these notes by another route —
 * notably the Session Prep sheet's "Save to this session" (#305/#374). Bump it
 * and the editor reloads, unless the GM has unsaved typing, in which case it
 * says the notes moved and offers the reload rather than taking it.
 */

import { useEffect, useState } from "react";
import { fetchBeatNotes, updateBeatNotes } from "../api/planning.js";
import { useUnsavedChangesWarning } from "../hooks/useUnsavedChangesWarning.jsx";

const PLACEHOLDER = "Intended outcome, planned encounters, hooks to introduce…";

export default function BeatNotesEditor({
  campaignId,
  sessionId,
  rows = 6,
  label = null,
  hint = null,
  placeholder = PLACEHOLDER,
  refreshToken = 0,
  onSaved,
  onDirtyChange,
}) {
  const [draft, setDraft] = useState("");
  // What was last loaded or saved, so an edit can be told from a reload (#410).
  const [committed, setCommitted] = useState("");
  // The concurrency token (#403), from the same read that loaded the notes.
  const [updatedAt, setUpdatedAt] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [saveError, setSaveError] = useState(null);
  const [busy, setBusy] = useState(false);
  // The session a save last landed for, so "Saved." is a statement about the
  // notes on screen rather than a flag something has to remember to clear when
  // the picker moves.
  const [savedFor, setSavedFor] = useState(null);

  // #182 — `loading` and `stale` used to be flags an effect raised on its way
  // past. They are both really one question: are the notes in the box the ones
  // this editor has been asked to show? `wanted` names what is asked for
  // (campaign, session, the owner's refresh token, and any manual reload) and
  // `shown` names what a read actually delivered; everything else follows.
  const [reloadNonce, setReloadNonce] = useState(0);
  const wanted = `${campaignId}|${sessionId}|${refreshToken}|${reloadNonce}`;
  const [shown, setShown] = useState(null);

  const behind = Boolean(sessionId) && shown !== wanted;
  // Typing worth protecting. A failed read means the draft is not the GM's
  // work, so it is not in the way of a reload.
  const blocked = draft !== committed && !loadError;
  // Being behind means one of two things, and they are the same fact seen from
  // either side of that guard: a read is on its way, or one is being held off.
  const loading = behind && !blocked;
  const stale = behind && blocked;

  const isDirty = !loading && !loadError && draft !== committed;
  const saved = savedFor === sessionId;
  useUnsavedChangesWarning(isDirty);

  // The owner of the session picker above this editor needs to know there is
  // unsaved typing before it switches sessions (#410) — it does not own the
  // draft any more, so the editor tells it.
  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  // Load on mount, whenever the target session changes, whenever the owner
  // says the notes moved (#305/#374), and whenever a reload is asked for —
  // but never over unsaved typing, which is what leaves `stale` true instead.
  useEffect(() => {
    if (!sessionId || !behind || blocked) return undefined;
    let cancelled = false;
    fetchBeatNotes(campaignId, sessionId)
      .then(({ beat_notes, updated_at }) => {
        if (cancelled) return;
        setDraft(beat_notes || "");
        setCommitted(beat_notes || "");
        setUpdatedAt(updated_at ?? null);
        setLoadError(null);
        setSaveError(null);
      })
      .catch((e) => {
        if (cancelled) return;
        // Deliberately leave the draft alone rather than blanking it: an empty
        // box is indistinguishable from "this session has no notes", which is
        // the misreading that made Append replace.
        setUpdatedAt(null);
        setSaveError(null);
        setLoadError(e.message);
      })
      .finally(() => {
        if (!cancelled) setShown(wanted);
      });
    return () => {
      cancelled = true;
    };
  }, [campaignId, sessionId, wanted, behind, blocked]);

  const handleSave = async () => {
    if (!sessionId || loading || loadError || !isDirty) return;
    setBusy(true);
    setSaveError(null);
    setSavedFor(null);
    try {
      const result = await updateBeatNotes(
        campaignId,
        sessionId,
        draft || null,
        updatedAt,
      );
      setUpdatedAt(result.updated_at);
      // The draft is now what the server holds, so it is no longer unsaved.
      setCommitted(draft);
      setSavedFor(sessionId);
      // The box now holds something newer than whatever asked for a reload, so
      // the editor is no longer behind — this save is the answer to it.
      setShown(wanted);
      onSaved?.(result);
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const disabled = loading || Boolean(loadError);

  return (
    <div className="space-y-2">
      {label && (
        <div>
          <p className="text-xs text-gray-500 dark:text-gray-500">{label}</p>
          {hint && (
            <p className="text-[11px] text-gray-400 dark:text-gray-600">{hint}</p>
          )}
        </div>
      )}
      {loadError && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          Couldn&apos;t load this session&apos;s prep notes: {loadError} Saving is
          disabled until they load — writing now would replace notes you have
          not seen.{" "}
          <button
            type="button"
            onClick={() => setReloadNonce((n) => n + 1)}
            className="underline hover:text-red-200 transition"
          >
            Try again
          </button>
        </p>
      )}
      {stale && (
        <p className="rounded-lg bg-amber-900/30 border border-amber-800 px-3 py-2 text-xs text-amber-300">
          These prep notes were updated elsewhere. Your unsaved edits are still
          here — save them, or{" "}
          <button
            type="button"
            // Treating the draft as committed unblocks the read the editor is
            // already behind on, so this button only has to stop protecting it.
            onClick={() => setCommitted(draft)}
            className="underline hover:text-amber-200 transition"
          >
            discard them and reload
          </button>
          .
        </p>
      )}
      <textarea
        rows={rows}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          setSavedFor(null);
        }}
        disabled={disabled}
        aria-label="Prep notes"
        placeholder={loading ? "Loading…" : placeholder}
        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-y disabled:opacity-60"
      />
      {saveError && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {saveError}
        </p>
      )}
      <div className="flex items-center justify-between gap-2">
        {saved && !isDirty && <span className="text-xs text-emerald-400">Saved.</span>}
        <button
          type="button"
          onClick={handleSave}
          // Nothing to save is not a save. This is the guard that stops an
          // untouched empty editor from writing null over stored notes (#303).
          disabled={busy || disabled || !isDirty}
          className="ml-auto rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {busy ? "Saving…" : "Save Notes"}
        </button>
      </div>
    </div>
  );
}
