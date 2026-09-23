/**
 * When a thing is, said the way a person would (lane 1, #727; lane 3, #729).
 *
 * These four answers were written for Home's campaign cards and lifted out of
 * `pages/Home.jsx` unchanged when This week (CAMP-1) and the sessions list
 * (CAMP-2) needed the same ones. Two surfaces printing the same session's time
 * have to print the same string: a card on Home reading "Mon, 22 Sep, 8:00 PM
 * CDT" beside a page reading "Tue, 2:00 AM BST" is two clocks, which is the
 * thing D17 exists to stop. So there is one implementation and the pages
 * import it.
 *
 * `useMinute` is here for the same reason: one interval per page, shared by
 * however many countdowns are on it.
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
  if (days > 0) return `${plural(days, "day")}, ${plural(hours, "hour")}`;
  if (hours > 0) return `${plural(hours, "hour")}, ${plural(minutes % 60, "minute")}`;
  return plural(Math.max(1, minutes), "minute");
}

/**
 * "Mon, 22 Sep, 8:00 PM CDT" — in the *campaign's* zone, not the reader's.
 * That is the night the table agreed on; a player travelling should still see
 * the same one. An unknown zone falls back to the browser's rather than
 * throwing the card away.
 */
export function whenText(iso, timeZone) {
  if (!iso) return null;
  const opts = {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  };
  const date = new Date(iso);
  try {
    return date.toLocaleString(undefined, timeZone ? { ...opts, timeZone } : opts);
  } catch {
    return date.toLocaleString(undefined, opts);
  }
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
