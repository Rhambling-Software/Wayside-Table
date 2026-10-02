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
 * another tab) but never clobbers what is being typed (TB-036).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useUnsavedChangesWarning } from "../../hooks/useUnsavedChangesWarning.jsx";

export const NOTES_SAVE_DEBOUNCE_MS = 1500;

export function TonightNotes({ card, onSaveNotes, ...textareaProps }) {
  const stored = card.tonight_notes || "";
  const [value, setValue] = useState(stored);
  const timer = useRef(null);

  // Follow the card when it changes underneath us (a reload, a sweep), but
  // never clobber what is being typed right now.
  useEffect(() => {
    if (timer.current === null) setValue(stored);
  }, [stored]);

  useUnsavedChangesWarning(value !== stored);

  const flush = useCallback(
    (next) => {
      if (timer.current !== null) {
        clearTimeout(timer.current);
        timer.current = null;
      }
      if (next !== stored) onSaveNotes(card, next);
    },
    [card, onSaveNotes, stored],
  );

  // What a save would send right now, for the one place that cannot read it
  // from a render: the clean-up below, which runs after the last one.
  const latest = useRef({ card, onSaveNotes, stored, value });
  useEffect(() => {
    latest.current = { card, onSaveNotes, stored, value };
  });

  // Going away with a save still waiting sends it (#536). Cancelling the timer
  // alone threw away whatever was typed in the last second and a half whenever
  // the field left the page without a blur: the opened card closed, or the
  // stage moved to another card (it is keyed by the card, so that is an
  // unmount). Neither is a page unload, so `beforeunload` never asked either.
  useEffect(
    () => () => {
      if (timer.current === null) return;
      clearTimeout(timer.current);
      timer.current = null;
      const now = latest.current;
      if (now.value !== now.stored) now.onSaveNotes(now.card, now.value);
    },
    [],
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
        timer.current = setTimeout(() => {
          timer.current = null;
          if (next !== stored) onSaveNotes(card, next);
        }, NOTES_SAVE_DEBOUNCE_MS);
      }}
      onBlur={(e) => flush(e.target.value)}
    />
  );
}
