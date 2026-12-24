/**
 * Field, Select and Textarea — a labelled control, its hint and its error.
 *
 * One row, drawn from shell.css's "Forms" block: a real `<label htmlFor>`, the
 * control, then the hint and the error under it. Both of those are joined to
 * the control with `aria-describedby`, so they are read when focus lands
 * rather than being decoration beside it; an error also sets `aria-invalid`,
 * so the control itself says it is wrong instead of leaving that to the colour
 * of a line (#367).
 *
 * `required` marks the label the way the prototype does — "· required", in
 * words — and sets the attribute, so the mark is never the only carrier.
 *
 * Everything else is spread onto the control, so `type`, `placeholder`,
 * `autoComplete`, `rows`, `value`/`onChange` and the rest stay the platform's.
 * `className` lands on the row, which is the thing a page positions.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import "./Field.css";

/** The ids the three shapes share: one control, one hint, one error. */
function useParts({ id, hint, error }) {
  const auto = useId();
  const described = [hint ? `${auto}h` : null, error ? `${auto}e` : null].filter(Boolean);
  return {
    controlId: id ?? `${auto}c`,
    hintId: `${auto}h`,
    errId: `${auto}e`,
    describedBy: described.length ? described.join(" ") : undefined,
  };
}

function Row({ parts, label, required, hint, error, className, children }) {
  return (
    <div className={cx("form__row", className)}>
      <label className="form__lab" htmlFor={parts.controlId}>
        {label}
        {required && <span className="form__req"> · required</span>}
      </label>
      {children}
      {hint && (
        <p className="form__hint" id={parts.hintId}>
          {hint}
        </p>
      )}
      {error && (
        <p className="form__err" role="alert" id={parts.errId}>
          <Icon name="warning" />
          {error}
        </p>
      )}
    </div>
  );
}

export function Field({ label, hint, error, required = false, id, className, ...rest }) {
  const parts = useParts({ id, hint, error });
  return (
    <Row parts={parts} label={label} required={required} hint={hint} error={error} className={className}>
      <input
        className="field"
        id={parts.controlId}
        required={required}
        aria-describedby={parts.describedBy}
        aria-invalid={error ? true : undefined}
        {...rest}
      />
    </Row>
  );
}

/**
 * The same row around a `<select>`. Give it `options` ([{value, label}]) or
 * `<option>` children; options win when both are there.
 */
export function Select({ label, hint, error, required = false, id, className, options, children, ...rest }) {
  const parts = useParts({ id, hint, error });
  return (
    <Row parts={parts} label={label} required={required} hint={hint} error={error} className={className}>
      <select
        className="field"
        id={parts.controlId}
        required={required}
        aria-describedby={parts.describedBy}
        aria-invalid={error ? true : undefined}
        {...rest}
      >
        {options
          ? options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))
          : children}
      </select>
    </Row>
  );
}

export function Textarea({ label, hint, error, required = false, id, className, ...rest }) {
  const parts = useParts({ id, hint, error });
  return (
    <Row parts={parts} label={label} required={required} hint={hint} error={error} className={className}>
      <textarea
        className="field"
        id={parts.controlId}
        required={required}
        aria-describedby={parts.describedBy}
        aria-invalid={error ? true : undefined}
        {...rest}
      />
    </Row>
  );
}
