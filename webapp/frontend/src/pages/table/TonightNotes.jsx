/**
 * A card's notes for tonight (TB-035, TB-036), on the opened card and on the
 * stage — saved on a debounce rather than on blur.
 *
 * This is the table's primary writing surface: a GM types into it between
 * scenes, during play. It saved only on `onBlur` once, and Ctrl+W with focus
 * still in the field never fires `onBlur` — so closing the tab mid-note
 * discarded everything typed since the last blur, silently (#410). Debounced
 * because every save is a PATCH; still saved on blur, so leaving the field
 * commits at once; `beforeunload` covers the second or two in between, and a
 * field that leaves the page with a save waiting sends it on the way (#536).
 *
 * It follows the stored value when the card changes underneath it (a reload,
 * another tab) but never clobbers what is being typed (TB-036). A save says
 * which notes the typing began from, so notes another GM saved in between are
 * never written over unseen (#1659).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useUnsavedChangesWarning } from "../../hooks/useUnsavedChangesWarning.jsx";

export const NOTES_SAVE_DEBOUNCE_MS = 1500;

export function TonightNotes({ card, onSaveNotes, ...textareaProps }) {
  const stored = card.tonight_notes || "";
  const [value, setValue] = useState(stored);
  const timer = useRef(null);
  // The stored notes that what is in the field was written from.
  const base = useRef(stored);

  // Follow the card when it changes underneath us (a reload, a sweep), but
  // never clobber what is being typed right now.
  useEffect(() => {
    if (timer.current !== null) return;
    base.current = stored;
    setValue(stored);
  }, [stored]);

  useUnsavedChangesWarning(value !== stored);

  const latest = useRef({ card, onSaveNotes, stored, value });
  useEffect(() => {
    latest.current = { card, onSaveNotes, stored, value };
  });

  /** Send what was typed, or go back to following the card if it is as it was. */
  const save = useCallback((next) => {
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    const now = latest.current;
    const show = (text) => {
      base.current = text;
      setValue(text);
    };
    if (next === base.current) {
      if (next !== now.stored) show(now.stored);
      return;
    }
    if (next === now.stored) {
      base.current = next;
      return;
    }
    Promise.resolve(now.onSaveNotes({ ...now.card, tonight_notes: base.current }, next)).then((theirs) => {
      // Another GM's notes were kept. This field shows them, unless the typing
      // has gone on: then the next save says so again.
      if (typeof theirs === "string" && timer.current === null) show(theirs);
    });
  }, []);

  // Going away with a save still waiting sends it (#536). Cancelling the timer
  // alone threw away whatever was typed in the last second and a half whenever
  // the field left the page without a blur: the opened card closed, or the
  // stage moved to another card (it is keyed by the card, so that is an
  // unmount). Neither is a page unload, so `beforeunload` never asked either.
  useEffect(
    () => () => {
      if (timer.current !== null) save(latest.current.value);
    },
    [save],
  );

  return (
    <textarea
      {...textareaProps}
      className="note"
      value={value}
      onChange={(e) => {
        const next = e.target.value;
        setValue(next);
        if (timer.current !== null) clearTimeout(timer.current);
        timer.current = setTimeout(() => save(next), NOTES_SAVE_DEBOUNCE_MS);
      }}
      onBlur={(e) => save(e.target.value)}
    />
  );
}
