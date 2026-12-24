/**
 * What a recurrence rule says, in words (CAMP-4, `CA-153`; #729, lane 3).
 *
 * Kept apart from the component that draws it because this is the part with a
 * decision in it, and it is the decision this lane is most likely to get
 * backwards.
 *
 * **The clock here is not D17's clock.** D17 — one time, the reader's own,
 * always with its abbreviation — governs *displaying an instant*. A recurrence
 * rule is not an instant: it is a wall clock in a named zone, "8:00 PM, in the
 * campaign's time, whatever the clocks do" (`CA-137`). Printing it in the
 * reader's zone would turn a schedule into a timestamp and make the series
 * drift an hour twice a year. So `time_of_day` is carried as "HH:MM", written
 * straight to and from the control, and never passed through
 * `zonedNaiveToUtcIso` or `whenText`. The sessions a series *made* are
 * instants, and those are printed by `whenText` like every other instant.
 *
 * The abbreviation the summary prints is the campaign zone's **at the series'
 * own first occurrence**, not at "now": an anchor the rule carries is stable
 * under the reader, and it agrees with the "from Mon 22 Sep" beside it.
 */

import { zoneShortLabel, zonedNaiveToUtcIso } from "../utils/datetime.js";

/** 0 = Monday, as the series API counts them. */
export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

/** The lengths the picker offers. A value off the list is kept, not snapped. */
export const DURATIONS = [60, 90, 120, 150, 180, 210, 240, 300, 360];

/** "3 hours", "2 hours 30 minutes". */
export function durationLabel(minutes) {
  const n = Number(minutes);
  if (!Number.isFinite(n) || n <= 0) return "";
  const h = Math.floor(n / 60);
  const m = n % 60;
  return [h ? `${h} hour${h === 1 ? "" : "s"}` : "", m ? `${m} minute${m === 1 ? "" : "s"}` : ""]
    .filter(Boolean)
    .join(" ");
}

/**
 * The same sentence set inside another one: "Session 14 · every other Monday",
 * "The rest follow every other Monday."
 *
 * Only the first letter, and not `toLowerCase()` — the weekday is a proper
 * noun and stays capital wherever the sentence starts.
 */
export const lowerFirst = (s) =>
  typeof s === "string" && s ? s.charAt(0).toLowerCase() + s.slice(1) : "";

/** "Every other Monday" — the sentence a row of the sessions list borrows. */
export function ruleLine(series) {
  if (!series) return "";
  const day = WEEKDAYS[series.weekday] ?? "";
  if (series.cadence === "weekly") return `Every ${day}`;
  if (series.cadence === "biweekly") return `Every other ${day}`;
  return `Every month, on a ${day}`;
}

/** "19:00" to "7:00 PM". No timezone maths: the value is already a wall clock. */
export function timeOfDayLabel(hhmm) {
  if (typeof hhmm !== "string" || !hhmm.includes(":")) return "";
  const [h, m] = hhmm.split(":");
  const h24 = Number(h);
  if (!Number.isFinite(h24)) return "";
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  return `${h12}:${m.slice(0, 2)} ${h24 >= 12 ? "PM" : "AM"}`;
}

/**
 * A calendar date in the campaign's own reckoning — "Mon 22 Sep", unshifted.
 *
 * Formatted at noon UTC and read back in UTC, because this is a *date* and not
 * an instant: "2026-09-21" is the twenty-first wherever the reader is, and
 * anything that put it through a zone would show half the world the twentieth.
 *
 * The order is the reader's locale's ("Mon 21 Sep" here, "Mon, Sep 21" in the
 * United States) and the commas are dropped, because this phrase is read
 * inside a sentence that has its own — "from Mon, Sep 21, no end" is three
 * commas doing two jobs.
 */
export function dateLabel(isoDate) {
  if (typeof isoDate !== "string" || isoDate.length < 10) return "";
  const at = new Date(`${isoDate.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(at.getTime())) return "";
  return at
    .toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    })
    .replace(/,/g, "");
}

/**
 * The zone's abbreviation at the series' first occurrence (see the file note).
 *
 * Empty for a campaign that has set no zone, and deliberately: `zoneShortLabel`
 * falls back to the *reader's* zone, and printing "8:00 PM BST" against a rule
 * that is in no named zone would assert something untrue of it — the very
 * confusion `CA-137` exists to prevent. A rule with no zone has no
 * abbreviation, and the line says "8:00 PM" and stops.
 */
export function ruleZoneLabel(series, timezone) {
  if (!timezone) return "";
  if (!series?.start_date || !series?.time_of_day) return "";
  const at = zonedNaiveToUtcIso(
    `${series.start_date}T${String(series.time_of_day).slice(0, 5)}`,
    timezone,
  );
  return at ? zoneShortLabel(at, timezone) : "";
}

/** How it ends: "no end", "until Mon 1 Jun", "after 12 sessions". */
export function endLine(series) {
  if (series?.until_date) return `until ${dateLabel(series.until_date)}`;
  if (series?.count) return `after ${series.count} session${series.count === 1 ? "" : "s"}`;
  return "no end";
}

/**
 * `CA-153`: "Every other Monday · 8:00 PM CDT · 3 hours · from Mon 22 Sep, no
 * end · titled “Amberwake”".
 */
export function seriesSummary(series, timezone) {
  if (!series) return "";
  const zone = ruleZoneLabel(series, timezone);
  const time = timeOfDayLabel(series.time_of_day);
  const parts = [
    ruleLine(series),
    zone && time ? `${time} ${zone}` : time,
    durationLabel(series.default_duration_minutes),
    `from ${dateLabel(series.start_date)}, ${endLine(series)}`,
  ].filter(Boolean);
  if (series.title_template) parts.push(`titled “${series.title_template}”`);
  return parts.join(" · ");
}

/**
 * What is missing from "Ends", or null: the same rule where a series is made
 * and where it is changed. The server reads an empty date or number as "never
 * ends", so a box left empty has to be caught before it is sent (#1684).
 */
export function endProblem(mode, untilDate, count) {
  if (mode === "until" && !untilDate) return "Choose the day it ends on.";
  if (mode === "count" && !(Number.isInteger(Number(count)) && Number(count) > 0)) {
    return "Say how many sessions it runs for.";
  }
  return null;
}

/** What one of its sessions is called. There is no session numbering (#760). */
export function occurrenceName(item) {
  if (item?.title) return item.title;
  if (item?.confirmed_time) {
    return `the one on ${new Date(item.confirmed_time).toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
    })}`;
  }
  return "an untitled session";
}

/** "A, B and C" — a list a sentence can hold. */
export function names(items) {
  const list = (items ?? []).map(occurrenceName);
  if (list.length === 0) return "";
  if (list.length === 1) return list[0];
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

/**
 * The occurrences a change to the rule could still reach — the server's own
 * filter (`update_series`, `deactivate_series`): still to come, and neither
 * cancelled nor played.
 */
export function reachable(items, now) {
  return (items ?? []).filter(
    (o) =>
      o.confirmed_time &&
      Date.parse(o.confirmed_time) > now &&
      o.status !== "cancelled" &&
      o.status !== "completed",
  );
}
