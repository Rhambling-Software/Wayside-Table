/**
 * Segmented — two to four choices, one of them the current one, in one strip
 * (shell.css's `.seg`). Vote / direct, Players / Characters, Light / Dark.
 *
 * It is a `role="radiogroup"` of `role="radio"` buttons, so it is announced as
 * one control with one answer rather than as three unrelated buttons. The kit
 * marks the current one with `aria-pressed`, which a radio cannot carry; here
 * it is `aria-checked`, and Segmented.css keys the drawing on that instead.
 *
 * One tab stop, as a radio group has: the arrow keys move the choice (and the
 * focus) along the strip and wrap round, Home and End go to the ends. The key
 * handler sits on each button rather than on the strip, because the button is
 * the thing that has the focus the keys are about.
 */

import { cx } from "../cx.js";
import "./Segmented.css";

const STEP = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

export function Segmented({ options = [], value, onChange, label, className, ...rest }) {
  const onKeyDown = (e) => {
    const btns = Array.from(e.currentTarget.closest('[role="radiogroup"]').querySelectorAll('[role="radio"]'));
    const here = btns.indexOf(e.currentTarget);
    let next = null;
    if (e.key in STEP) next = (here + STEP[e.key] + btns.length) % btns.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = btns.length - 1;
    if (next === null) return;
    e.preventDefault();
    onChange?.(options[next].value);
    btns[next].focus();
  };
  return (
    <div className={cx("seg", className)} role="radiogroup" aria-label={label} {...rest}>
      {options.map((o, i) => {
        const on = o.value === value;
        // With nothing chosen yet the first is the tab stop, so the group is
        // still reachable — "not answered" is a state (Who was there, #730).
        const stop = on || (i === 0 && !options.some((x) => x.value === value));
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            className="seg__btn"
            aria-checked={on}
            tabIndex={stop ? 0 : -1}
            onClick={() => onChange?.(o.value)}
            onKeyDown={onKeyDown}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
