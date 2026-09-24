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

/** "Tue, Sep 23" — the date of a time, in the reader's zone. */
export const slotDay = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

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

const WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];

/** "four", or "12": a count written out while it is small enough to read as a word. */
export const countWord = (n) => (n >= 0 && n < WORDS.length ? WORDS[n] : String(n));

/** The same, starting a sentence. */
export const countWordCap = (n) => {
  const w = countWord(n);
  return w.charAt(0).toUpperCase() + w.slice(1);
};
