/**
 * DateTime — the structured date and time picker (CA-214): a day, then the
 * hour, the minute and AM/PM, each its own control, so a time cannot be typed
 * into a wrong shape.
 *
 * The four sit inside one `role="group"` named by the row's label, so a screen
 * reader hears "When: Day … Hour … Minute … AM or PM" rather than four loose
 * selects. Their own names are the kit's.
 *
 * Two things worth knowing:
 *
 * - **The value is a wall clock, not an instant.** `value` is read and written
 *   as `YYYY-MM-DDTHH:MM` and is never converted: a session is at eight in the
 *   campaign's own clock, and passing this through the browser's zone would
 *   shift the time on a laptop that travelled. A trailing `Z` or offset on an
 *   incoming string is therefore ignored, not honoured. The date alone
 *   (`YYYY-MM-DD`) is a value too: a day is chosen, a time is not yet.
 * - **The minute offers quarter hours, and never snaps.** A time already set
 *   off the quarter — 8:07, from an older picker — keeps its minute as a fifth
 *   option rather than being rounded the moment the form opens (CA-215). Say
 *   so under the row with `hint`; the component will not quietly change a time
 *   nobody touched.
 *
 * With no day chosen the three time controls are disabled and the row says
 * why, because a time with no day is not a value this can report.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
/* The row, the label, the hint, the error and `.field` itself are the form's,
   from Field.css; this file adds only the picker's own layout. */
import "../Field/Field.css";
import "./DateTime.css";

const ISO = /^(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}):(\d{2}))?/;
const HOURS = [12, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const QUARTERS = [0, 15, 30, 45];
/* What an unfinished time falls back to when one part is set and the others
   are not: the evening the prototype draws. It is shown the moment it applies,
   so nothing is decided behind anyone's back. */
const FALLBACK_H = 19;

const pad = (n) => String(n).padStart(2, "0");

function read(value) {
  const m = typeof value === "string" ? ISO.exec(value) : null;
  if (!m) return { date: "", h24: null, min: null };
  return {
    date: m[1],
    h24: m[2] == null ? null : Number(m[2]),
    min: m[3] == null ? null : Number(m[3]),
  };
}

function compose(date, h24, min) {
  if (!date) return null;
  if (h24 == null && min == null) return date;
  return `${date}T${pad(h24 ?? FALLBACK_H)}:${pad(min ?? 0)}`;
}

const to24 = (h12, meridiem) => (h12 % 12) + (meridiem === "PM" ? 12 : 0);

export function DateTime({ value, onChange, label, hint, error, className, ...rest }) {
  const auto = useId();
  const { date, h24, min } = read(value);
  const hour12 = h24 == null ? "" : String(h24 % 12 === 0 ? 12 : h24 % 12);
  const meridiem = h24 == null ? "" : h24 >= 12 ? "PM" : "AM";
  const minutes = min == null || QUARTERS.includes(min) ? QUARTERS : [...QUARTERS, min].sort((a, b) => a - b);
  const noDay = !date;

  const described = [noDay ? `${auto}w` : null, hint ? `${auto}h` : null, error ? `${auto}e` : null].filter(Boolean);
  const say = (next) => onChange?.(next);

  return (
    <div className={cx("form__row", className)}>
      <span className="form__lab" id={`${auto}l`}>
        {label}
      </span>
      <div
        className="dtp"
        role="group"
        aria-labelledby={`${auto}l`}
        aria-describedby={described.length ? described.join(" ") : undefined}
        {...rest}
      >
        <input
          type="date"
          className="field dtp__day"
          aria-label="Day"
          aria-invalid={error ? true : undefined}
          value={date}
          onChange={(e) => say(compose(e.target.value, h24, min))}
        />
        <select
          className="field dtp__t"
          aria-label="Hour"
          disabled={noDay}
          value={hour12}
          onChange={(e) => say(compose(date, to24(Number(e.target.value), meridiem || "PM"), min ?? 0))}
        >
          {hour12 === "" && <option value="">&mdash;</option>}
          {HOURS.map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>
        <select
          className="field dtp__t"
          aria-label="Minute"
          disabled={noDay}
          value={min == null ? "" : pad(min)}
          onChange={(e) => say(compose(date, h24, Number(e.target.value)))}
        >
          {min == null && <option value="">&mdash;</option>}
          {minutes.map((m) => (
            <option key={m} value={pad(m)}>
              :{pad(m)}
            </option>
          ))}
        </select>
        <select
          className="field dtp__t"
          aria-label="AM or PM"
          disabled={noDay}
          value={meridiem}
          onChange={(e) => say(compose(date, to24(Number(hour12 || 7), e.target.value), min ?? 0))}
        >
          {meridiem === "" && <option value="">&mdash;</option>}
          <option value="AM">AM</option>
          <option value="PM">PM</option>
        </select>
      </div>
      {noDay && (
        <p className="form__hint" id={`${auto}w`}>
          Pick a day, and the time opens.
        </p>
      )}
      {hint && (
        <p className="form__hint" id={`${auto}h`}>
          {hint}
        </p>
      )}
      {error && (
        <p className="form__err" role="alert" id={`${auto}e`}>
          <Icon name="warning" />
          {error}
        </p>
      )}
    </div>
  );
}
