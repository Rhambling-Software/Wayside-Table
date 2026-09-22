/**
 * Toggle — a setting that is on or off: the name and its helper on the left,
 * the switch on the right (shell.css's `.tog`).
 *
 * The switch is a `<button role="switch" aria-checked>`, not a checkbox and
 * not the kit's `aria-pressed` button: a switch is what it is, and a screen
 * reader says "on"/"off" rather than "pressed". Its name comes from the row's
 * own label through `aria-labelledby`, so the words on screen and the words
 * read out are the same string rather than two that can drift.
 *
 * `why`, as on Button: a disabled switch says why, beside it, and stays in the
 * tab order (`aria-disabled`) so the reason can be read. Plain `disabled` is
 * still there for the cases where the page has already said it.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import "./Toggle.css";

export function Toggle({ label, hint, checked = false, onChange, disabled = false, why, className, ...rest }) {
  const auto = useId();
  const labId = `${auto}l`;
  const off = disabled || Boolean(why);
  const described = [hint ? `${auto}h` : null, why ? `${auto}w` : null].filter(Boolean);
  return (
    <div className={cx("tog", className)}>
      <span className="tog__body">
        <b id={labId}>{label}</b>
        {hint && (
          <span className="form__hint" id={`${auto}h`}>
            {hint}
          </span>
        )}
      </span>
      {why && (
        <span className="tog__why" id={`${auto}w`}>
          {why}
        </span>
      )}
      <button
        type="button"
        role="switch"
        className="tog__sw"
        aria-checked={checked}
        aria-labelledby={labId}
        aria-describedby={described.length ? described.join(" ") : undefined}
        aria-disabled={why ? true : undefined}
        disabled={disabled && !why}
        onClick={() => {
          if (!off) onChange?.(!checked);
        }}
        {...rest}
      />
    </div>
  );
}
