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
 *   options  [{ value, title, description }]
 *   value    the chosen one
 *   onChange called with the new value
 *   side     lay them out side by side where there is room (the kit's grid)
 */

import { cx } from "../cx.js";
import "./Choices.css";

export function Choices({ legend, name, options = [], value, onChange, side = false, className, ...rest }) {
  return (
    <fieldset className={cx("choices", className)} {...rest}>
      {legend && <legend className="form__lab">{legend}</legend>}
      <div className={side ? "choice-grid" : "choices"}>
        {options.map((o) => (
          <label key={o.value} className={cx("choice", o.value === value && "choice--on")}>
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={o.value === value}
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
