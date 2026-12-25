/**
 * When a thing is, said the way a person would (lane 1, #727; lane 3, #729).
 *
 * These answers were written for Home's campaign cards and lifted out of
 * `pages/Home.jsx` when This week (CAMP-1) and the sessions list (CAMP-2)
 * needed the same ones. Two surfaces printing the same session's time have to
 * print the same string, so there is one implementation and the pages import
 * it.
 *
 * **A session's time is the reader's own, always with its abbreviation, and a
 * line reconciles it to the table's only when their days differ.** That is
 * D17, it supersedes `IS-003`, and `whenText` is where it is enforced — see
 * its own comment for the reason and for why it takes no zone.
 *
 * `useMinute` is here for the same reason as the rest: one interval per page,
 * shared by however many countdowns are on it.
 */

import { useSyncExternalStore } from "react";

export const MINUTE = 60_000;

/* The clock a countdown reads, as an external store: one interval for the
   whole page, a snapshot in whole minutes, so a render never reads the time
   itself and a card only re-renders when the minute changes (SH-065). */
function subscribeMinutes(onChange) {
  const t = setInterval(onChange, MINUTE);
  return () => clearInterval(t);
}
const minuteNow = () => Math.floor(Date.now() / MINUTE);

export function useMinute() {
  return useSyncExternalStore(subscribeMinutes, minuteNow, minuteNow) * MINUTE;
}

export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** "4 days, 22 hours" — the gap, in the two largest units that are not zero. */
export function gap(iso, now) {
  const ms = Date.parse(iso) - now;
  if (!Number.isFinite(ms) || ms <= 0) return null;
  const minutes = Math.floor(ms / MINUTE);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const two = (n, word, m, smaller) => (m > 0 ? `${plural(n, word)}, ${plural(m, smaller)}` : plural(n, word));
  if (days > 0) return two(days, "day", hours, "hour");
  if (hours > 0) return two(hours, "hour", minutes % 60, "minute");
  return plural(Math.max(1, minutes), "minute");
}

/**
 * "Mon, 22 Sep, 8:00 PM CDT" — **the reader's own zone, always carrying its
 * abbreviation** (D17).
 *
 * `IS-003` asked for the campaign's zone and the reader's side by side. Two
 * times make the reader work out which one is theirs, and the wrong guess is
 * the expensive one — so there is one time and it is the reader's. The
 * abbreviation stays because **it is what tells a traveller their device has
 * moved**: a bare "8:00 PM" is the same string in every airport.
 *
 * The campaign's zone is still carried on every payload that has a session
 * time on it, and it is still needed — but to be *reconciled to*, not to be
 * displayed. When the reader's day is not the table's, `tableDay` and
 * `zoneShift` are what the reconciling line is drawn from (This week, CAMP-1).
 *
 * There is deliberately no zone parameter. This function had one, and the
 * pages passed the campaign's, which is the direction D17 rules out; a
 * parameter that can reinstate a retired decision is a parameter that will.
 */
export function whenText(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

/**
 * The weekday the *table* calls an instant — "Monday" — read in the campaign's
 * zone. Half of D17's reconciling line; `dayKey` decides whether to draw it at
 * all. Null when the campaign has set no zone, and then there is nothing to
 * reconcile to.
 */
export function tableDay(iso, timeZone) {
  if (!iso || !timeZone) return null;
  try {
    return new Date(iso).toLocaleDateString(undefined, { weekday: "long", timeZone });
  } catch {
    return null;
  }
}

/** The wall-clock reading of an instant in a zone, in minutes, for comparison. */
function wallMinutes(date, timeZone) {
  const opts = {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  };
  const parts = new Intl.DateTimeFormat(
    "en-GB",
    timeZone ? { ...opts, timeZone } : opts,
  ).formatToParts(date);
  const at = (type) => Number(parts.find((p) => p.type === type)?.value);
  // Some implementations say "24" for midnight under an h24 cycle.
  const hour = at("hour") === 24 ? 0 : at("hour");
  return Date.UTC(at("year"), at("month") - 1, at("day"), hour, at("minute")) / MINUTE;
}

/**
 * "6 hours ahead" — how far the reader's clock is from the table's *at that
 * instant*, which is not the same as the difference between the two zones in
 * general: one of them may be on summer time and the other not.
 *
 * Null when there is nothing to say (no zone, the same clock, or a zone this
 * browser does not know), so the caller can leave the tail off the sentence
 * rather than print an empty one.
 */
export function zoneShift(iso, timeZone) {
  if (!iso || !timeZone) return null;
  const date = new Date(iso);
  let minutes;
  try {
    minutes = wallMinutes(date, undefined) - wallMinutes(date, timeZone);
  } catch {
    return null;
  }
  if (!Number.isFinite(minutes) || minutes === 0) return null;
  const way = minutes > 0 ? "ahead" : "behind";
  const size = Math.abs(minutes);
  const hours = Math.floor(size / 60);
  const rest = size % 60;
  if (hours === 0) return `${plural(rest, "minute")} ${way}`;
  if (rest === 0) return `${plural(hours, "hour")} ${way}`;
  return `${plural(hours, "hour")}, ${plural(rest, "minute")} ${way}`;
}

/** A day, said the way a person would: the weekday this week, the date beyond it. */
export function dayText(iso, now) {
  if (!iso) return null;
  const date = new Date(iso);
  const age = now - date.getTime();
  if (age >= 0 && age < 7 * 24 * 60 * MINUTE) {
    return date.toLocaleDateString(undefined, { weekday: "long" });
  }
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/**
 * Which calendar day an instant falls on, in a given zone, as a sortable
 * string. The one question the reconciliation line on This week asks: the
 * table's day and the reader's day are not always the same day, and only then
 * is there anything to reconcile (D17).
 */
export function dayKey(iso, timeZone) {
  if (!iso) return null;
  const opts = { year: "numeric", month: "2-digit", day: "2-digit" };
  const date = new Date(iso);
  try {
    return date.toLocaleDateString("en-CA", timeZone ? { ...opts, timeZone } : opts);
  } catch {
    return date.toLocaleDateString("en-CA", opts);
  }
}
