/**
 * Beats (IS-259; the old Beat Planner folds in here, #534): the session as a
 * numbered list, written in place.
 *
 * Each beat is its own line of text, because the list is the document — there
 * is no editor to open and no Save (D40). The keys are the ones a list in a
 * word processor has: Enter starts the next beat (splitting this one at the
 * caret), Backspace at the start of an empty beat takes it away, and a paste
 * of several lines is several beats. They are stored as the session's
 * `beat_notes`, one a line, which is what the plan and This week read.
 */

import { useEffect, useRef, useState } from "react";
import { Button, Icon } from "../../ui/index.js";

export function Beats({ beats, onChange }) {
  const fields = useRef([]);
  // Where focus goes once the list the key press made has been drawn:
  // `[index, caret]`. Held in state, and acted on in an effect, because the
  // beat it points at does not exist until then.
  const [focus, setFocus] = useState(null);

  useEffect(() => {
    if (!focus) return;
    const [i, caret] = focus;
    const el = fields.current[i];
    if (el) {
      el.focus();
      const at = caret ?? el.value.length;
      el.setSelectionRange?.(at, at);
    }
  }, [focus]);

  const set = (i, value) => {
    // A paste of several lines is several beats.
    const lines = value.split("\n");
    const next = [...beats.slice(0, i), ...lines, ...beats.slice(i + 1)];
    onChange(next);
    if (lines.length > 1) setFocus([i + lines.length - 1, null]);
  };

  const onKeyDown = (i) => (e) => {
    const el = e.currentTarget;
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent?.isComposing) {
      e.preventDefault();
      const at = el.selectionStart ?? el.value.length;
      const before = beats[i].slice(0, at);
      const after = beats[i].slice(at);
      onChange([...beats.slice(0, i), before, after, ...beats.slice(i + 1)]);
      setFocus([i + 1, 0]);
      return;
    }
    if (e.key === "Backspace" && beats[i] === "" && beats.length > 0) {
      e.preventDefault();
      onChange([...beats.slice(0, i), ...beats.slice(i + 1)]);
      if (i > 0) setFocus([i - 1, null]);
    }
  };

  const add = () => {
    onChange([...beats, ""]);
    setFocus([beats.length, 0]);
  };

  return (
    <>
      {beats.length ? (
        <ol className="beats">
          {beats.map((beat, i) => (
            <li key={i}>
              <textarea
                ref={(el) => {
                  fields.current[i] = el;
                }}
                className="beats__field"
                rows={1}
                value={beat}
                aria-label={`Beat ${i + 1}`}
                onChange={(e) => set(i, e.target.value)}
                onKeyDown={onKeyDown(i)}
              />
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted beats__none">No beats yet.</p>
      )}
      <Button size="sm" variant="ghost" className="beats__add" onClick={add}>
        <Icon name="add" /> Add a beat
      </Button>
    </>
  );
}
