/**
 * Resource — `{ current, max, temp }` with the drawing's HP control: the
 * number large, "/ max", temp beside it, and −5 / −1 / +1 / +5 to change it.
 * `steps` is the list of changes (default −5, −1, +1, +5); `onChange(next, step)`
 * gets the new current, clamped to 0..max. Without `onChange` it is read-only
 * and draws no buttons. `onFull` adds a "Full HP"-style button (`fullLabel`),
 * shown only while current < max. `resetLabel` ("Long rest") says what refills it.
 *
 * Buttons are >= 44 px (--touch), named with their own text plus the resource
 * ("−5 Hit points"). At a bound the button is `aria-disabled`, not removed.
 * `busy` holds them while a save is in flight; `disabled` holds them for good
 * (a pool the GM locked: the page says so beside it).
 */

import { cx } from "../cx.js";
import "./Resource.css";

const text = (s) => (s > 0 ? `+${s}` : `−${Math.abs(s)}`);

export function Resource({ current, max, temp, steps = [-5, -1, 1, 5], onChange, onFull, fullLabel = "Full HP", label, resetLabel, busy = false, disabled = false, className, ...rest }) {
  return (
    <div className={cx("res", className)} role="group" aria-label={label} {...rest}>
      <b className="res__cur">{current}</b>
      <span className="res__max muted">/ {max}</span>
      {temp != null && <span className="res__temp rem">temp {temp}</span>}
      {onChange &&
        steps.map((s) => {
          const off = disabled || busy || (s < 0 ? current <= 0 : current >= max);
          return (
            <button
              key={s}
              type="button"
              className="btn btn--ghost res__btn"
              aria-label={`${text(s)} ${label}`}
              aria-disabled={off || undefined}
              aria-busy={busy || undefined}
              onClick={() => {
                if (!off) onChange(Math.min(max, Math.max(0, current + s)), s);
              }}
            >
              {text(s)}
            </button>
          );
        })}
      {onChange && onFull && current < max && (
        <button
          type="button"
          className="btn btn--ghost res__btn res__full"
          aria-disabled={disabled || busy || undefined}
          aria-busy={busy || undefined}
          onClick={() => {
            if (!(disabled || busy)) onFull(max);
          }}
        >
          {fullLabel}
        </button>
      )}
      {resetLabel && <span className="res__reset rem">{resetLabel}</span>}
    </div>
  );
}
