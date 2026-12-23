/**
 * Two small hot controls that sit inside a resource's line (lane 11 PR 11,
 * #737): the temporary hit points, and a rest that gives that one pool back
 * (Refocus beside the focus points). Hot writes: no version, no dice (D85).
 */

import { useEffect, useId, useRef, useState } from "react";
import { Button } from "../../ui/index.js";
import { quickRestFor } from "./hot.js";

/* ── Temporary hit points ─────────────────────────────────────────────────── */

/** "temp 0", as a number to change: set when it is left or Enter is pressed. */
export function TempInput({ path, label, value, hot, disabled = false }) {
  const id = useId();
  const [text, setText] = useState(String(value ?? 0));
  const ref = useRef(null);
  // Follows the server's figure when it *changes* and the reader is not in the
  // box. Not on mount: the box already starts at `value`, and a mount-time
  // reset that had not flushed yet ran after an edit made straight away and
  // put the typed number back (#1017).
  const seen = useRef(value);
  useEffect(() => {
    if (seen.current === value) return;
    seen.current = value;
    if (document.activeElement !== ref.current) setText(String(value ?? 0));
  }, [value]);
  // Only a number somebody typed is sent: the figure may have moved on under a
  // box that was only visited, and leaving it must not put the old one back (#1749).
  const typed = useRef(false);
  const commit = () => {
    if (disabled) return;
    if (!typed.current) {
      setText(String(value ?? 0));
      return;
    }
    typed.current = false;
    const n = Number(text);
    if (text === "" || !Number.isFinite(n) || n < 0) {
      setText(String(value ?? 0));
      return;
    }
    if (n !== (value ?? 0)) {
      // A write that did not land puts the figure back.
      hot.apply([{ path, op: "set", part: "temp", value: n }]).then((answer) => {
        if (!answer) setText(String(value ?? 0));
      });
    }
  };
  return (
    <span className="cs__temp">
      <label className="rem" htmlFor={id}>
        temp
      </label>
      <input
        ref={ref}
        id={id}
        className="field field--sm cs__num"
        type="number"
        inputMode="numeric"
        min={0}
        value={text}
        readOnly={disabled}
        aria-label={`Temporary ${label.toLowerCase()}`}
        onChange={(e) => {
          typed.current = true;
          setText(e.target.value);
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          }
        }}
      />
    </span>
  );
}

/** A rest that gives this one pool back (Refocus beside the focus points), off with a reason when it is full. */
export function QuickRest({ model, path, hot, current, max }) {
  const found = quickRestFor(model.definition, path);
  if (!found) return null;
  const [key, rest] = found;
  const label = rest.label ?? key;
  const full = current >= max;
  return (
    <Button
      variant="ghost"
      size="sm"
      busy={hot.busy}
      why={full ? `${model.label(path)} are full.` : undefined}
      onClick={() => hot.rest(key)}
    >
      {label}
    </Button>
  );
}
