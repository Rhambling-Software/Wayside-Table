/**
 * Track — N boxes, the first `value` of them filled: dying 0/4, wounded, a
 * hero-point row, death saves' successes and failures, a Blades clock (with
 * `shape="segment"`). `labels` names boxes that carry a word of their own.
 *
 * Read-only it is one `role="img"` whose name says the state ("Dying, 1 of 4").
 * With `onChange` each box is a button (>= 44 px to press, the dot inside it
 * smaller), pressed = filled, named "Dying, box 2 of 4"; pressing the last
 * filled box empties it, so the track can go down as well as up. The state is
 * always in an `aria-label`, never in generated content (#364: Chromium puts
 * `::before` text into a name and jsdom does not). `disabled` keeps the boxes
 * as buttons that cannot be pressed (`aria-disabled`), for a track the GM
 * locked; the page says why beside it.
 */

import { cx } from "../cx.js";
import "./Track.css";

export function Track({ value = 0, size, labels, onChange, label, shape = "dot", disabled = false, className, ...rest }) {
  const state = `${label}, ${value} of ${size}`;
  const boxes = Array.from({ length: size }, (_, n) => n);
  const cls = cx("track", shape === "segment" && "track--segment", className);
  if (!onChange) {
    return (
      <span className={cls} role="img" aria-label={state} {...rest}>
        {boxes.map((n) => (
          <span key={n} className="track__box">
            <i className={n < value ? "on" : undefined} />
            {labels?.[n] ? <span className="track__lbl">{labels[n]}</span> : null}
          </span>
        ))}
      </span>
    );
  }
  return (
    <span className={cls} role="group" aria-label={state} {...rest}>
      {boxes.map((n) => (
        <button
          key={n}
          type="button"
          className="track__box track__box--btn"
          aria-pressed={n < value}
          aria-disabled={disabled || undefined}
          aria-label={`${label}, ${labels?.[n] ? `${labels[n]}, ` : ""}box ${n + 1} of ${size}`}
          onClick={() => {
            if (!disabled) onChange(n + 1 === value ? n : n + 1);
          }}
        >
          <i className={n < value ? "on" : undefined} />
          {labels?.[n] ? <span className="track__lbl">{labels[n]}</span> : null}
        </button>
      ))}
    </span>
  );
}
