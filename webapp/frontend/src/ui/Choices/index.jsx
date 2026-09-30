/**
 * Choices — one of a short set, each with a sentence saying what it means
 * (shell.css "a set of choices with reasons"; drawn on HOME-2 and CAMP-14).
 *
 * A real `<fieldset>` of real radios, so the group has a name, arrow keys walk
 * it and a screen reader says "2 of 4". Not a segmented control and not a
 * `<select>`: "How do you want to start?" and "who may suggest a time" are
 * decisions, and a decision wants its consequence written beside it rather
 * than discovered afterwards.
 *
 *   legend   the question
 *   name     the radio group's name
 *   options  [{ value, title, description, disabled? }] — a disabled choice
 *            says why in its description (a disabled control says why)
 *   value    the chosen one
 *   onChange called with the new value
 *   side     lay them out side by side where there is room (the kit's grid)
 */

import { useId } from "react";
import { cx } from "../cx.js";
import "./Choices.css";

export function Choices({ legend, name, options = [], value, onChange, side = false, className, ...rest }) {
  return (
    <fieldset className={cx("choices", className)} {...rest}>
      {legend && <legend className="form__lab">{legend}</legend>}
      <div className={side ? "choice-grid" : "choices"}>
        {options.map((o) => (
          <label key={o.value} className={cx("choice", o.value === value && "choice--on", o.disabled && "choice--off")}>
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={o.value === value}
              disabled={o.disabled || undefined}
              onChange={() => onChange?.(o.value)}
            />
            <span className="choice__body">
              <span className="choice__t">{o.title}</span>
              {o.description && <span className="choice__d">{o.description}</span>}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/**
 * Check — one of the same rows on its own, for the single thing somebody has
 * to say yes to before moving on (PUB-8's "I have kept a copy somewhere safe").
 *
 * A checkbox rather than a radio: it is one acknowledgement, not one of a set,
 * and a radio that cannot be unticked is the wrong control for something a
 * person may want to take back. It lives in this folder because it is this
 * stylesheet's row — a second copy of `.choice` elsewhere is how a kit stops
 * being one.
 *
 *   label   what is being agreed to
 *   hint    the consequence, read when focus lands (aria-describedby)
 */
export function Check({ label, hint, checked = false, onChange, className, ...rest }) {
  const auto = useId();
  return (
    <label className={cx("choice", checked && "choice--on", className)}>
      <input
        type="checkbox"
        checked={checked}
        aria-describedby={hint ? `${auto}h` : undefined}
        onChange={(e) => onChange?.(e.target.checked)}
        {...rest}
      />
      <span className="choice__body">
        <span className="choice__t">{label}</span>
        {hint && (
          <span className="choice__d" id={`${auto}h`}>
            {hint}
          </span>
        )}
      </span>
    </label>
  );
}
