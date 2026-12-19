/**
 * How the session page says a time, a count and a day (#730, lane 4).
 *
 * **Every time is the reader's own, with its abbreviation (D17)**: these read
 * the instant in the browser's zone and never take the campaign's. The table's
 * zone is only ever reconciled *to* — `tableDayIfOther` names the day the
 * table calls it, and only when that is not the reader's day.
 */

import { dayKey, tableDay } from "../../utils/when.js";
import { effectiveZone, zoneShortLabel } from "../../utils/datetime.js";
import { countWord, countWordCap } from "../../components/session/words.js";

/** "Tue, Sep 23" — the date of a time, in the reader's zone. */
export const slotDay = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

/** "Tuesday 20 October at 8:00 pm" — a session's place in a sentence, in the reader's zone. */
export const onDayAt = (iso) => {
  const d = new Date(iso);
  const part = (opts) => d.toLocaleDateString(undefined, opts);
  const time = d
    .toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" })
    .replace(/\s?(AM|PM)(?=\s|$)/, (_, m) => " " + m.toLowerCase());
  return `${part({ weekday: "long" })} ${part({ day: "numeric" })} ${part({ month: "long" })} at ${time}`;
};

/** "8:00 PM CDT" — the time of day, in the reader's zone, with its abbreviation. */
export const slotTime = (iso) =>
  new Date(iso).toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });

/** "Tue, Sep 23, 8:00 PM" — a time's name, for a button's or a banner's words. */
export const slotName = (iso) =>
  new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });

/** "Monday", in the reader's zone. */
export const weekdayOf = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "long" });

/**
 * "Monday" when the table calls this instant a different day from the reader
 * — the other half of D17's reconciling line — and null when there is nothing
 * to reconcile (the same day, or a campaign with no zone set).
 */
export function tableDayIfOther(iso, timeZone) {
  if (!iso || !timeZone) return null;
  if (dayKey(iso, timeZone) === dayKey(iso, undefined)) return null;
  return tableDay(iso, timeZone);
}

/**
 * The abbreviation of the zone a GM *authors* a time in: the campaign's, as
 * the session form does (lane 3, `SessionForm.jsx`) — "Time · CDT". Read at
 * `at`, because summer time moves it.
 */
export const authoringZone = (timeZone, at = new Date()) =>
  zoneShortLabel(at, effectiveZone(timeZone));

/* Counts as words live with the session pieces This week shares. */
export { countWord, countWordCap };

/**
 * How far off a day is, the way a person says it — "today", "tomorrow", "in
 * five days" — counted in the reader's own calendar days (D17), not in
 * 24-hour blocks: Monday evening is "tomorrow" on Sunday morning. Null for a
 * day already gone.
 */
export function daysAway(iso, now = Date.now()) {
  const day = (v) => {
    const [y, m, d] = dayKey(v, undefined).split("-").map(Number);
    return Date.UTC(y, m - 1, d) / 86_400_000;
  };
  const n = day(iso) - day(new Date(now).toISOString());
  if (n < 0) return null;
  if (n === 0) return "today";
  if (n === 1) return "tomorrow";
  return `in ${n} days`;
}

/** "Monday, July 14 at 8:00 PM CDT" — a whole time, in the reader's zone (D17). */
export const longWhen = (iso) =>
  new Date(iso).toLocaleString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });

/** "July 14" — a day of the year, in the reader's zone. */
export const dayOfYear = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
