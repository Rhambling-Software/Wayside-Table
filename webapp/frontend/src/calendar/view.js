// What the date picker and the pages need from the engine, in one place (#126).
//
// Everything here is a thin layer over `engine.js`: no arithmetic of its own
// except the picker's view (which month is on show, and where the cursor goes).
// A *cursor* is a day-precision date that exists in the calendar.

import {
  CalendarError,
  MAX_YEAR,
  entriesInYear,
  formatDate,
  formatRange,
  fromSort,
  moonPhases,
  toSort,
  weekday,
} from "./engine.js";

export const kindOf = (e) => e.kind || "month";

/** A date as text, or "" for a date the calendar does not have. Never throws. */
export function safeFormat(defn, date) {
  if (!defn || !date) return "";
  try {
    return formatDate(defn, date);
  } catch (err) {
    if (err instanceof CalendarError) return "";
    throw err;
  }
}

export function safeRange(defn, start, end) {
  if (!defn || !start || !end) return "";
  try {
    return formatRange(defn, start, end);
  } catch (err) {
    if (err instanceof CalendarError) return "";
    throw err;
  }
}

/** Whether the date exists in this calendar. */
export function isValid(defn, date) {
  try {
    toSort(defn, date);
    return true;
  } catch (err) {
    if (err instanceof CalendarError) return false;
    throw err;
  }
}

/**
 * The year's months as groups: each month, with the festival and leap days that
 * follow it (they are drawn as separate cells under it). Festival days before
 * the first month form a group of their own. `entries` are [index, entry].
 */
export function groupsInYear(defn, y) {
  const groups = [];
  for (const pair of entriesInYear(defn, y)) {
    const [, entry] = pair;
    if (kindOf(entry) === "month" || groups.length === 0) {
      groups.push({ head: pair[0], entry, entries: [pair] });
    } else {
      groups[groups.length - 1].entries.push(pair);
    }
  }
  return groups;
}

/** The index of the group of `y` that holds the entry at `m`. */
export function groupIndexOf(groups, m) {
  const i = groups.findIndex((g) => g.entries.some(([idx]) => idx === m));
  return i < 0 ? 0 : i;
}

/** The first day of a year (its first present entry). */
export function firstDayOf(defn, y) {
  const [idx] = entriesInYear(defn, y)[0];
  return { y, m: idx, d: 1, precision: "day", about: false };
}

/** A cursor for any date: its exact day, or the first day of its month or year. */
export function cursorOf(defn, date) {
  const dt = { y: date.y, m: date.m ?? 0, d: date.d ?? 1, precision: "day", about: false };
  if (date.precision === "year") return firstDayOf(defn, date.y);
  if (date.precision === "month") dt.d = 1;
  return dt;
}

/** The year before or after `y`, skipping the year 0 that does not exist. */
export const stepYear = (y, by) => {
  let next = y + by;
  if (next === 0) next += by > 0 ? 1 : -1;
  return Math.max(-MAX_YEAR, Math.min(MAX_YEAR, next));
};

/** The cursor moved by `n` days, or unchanged at the edge of the supported years. */
export function shiftDays(defn, cursor, n) {
  try {
    return fromSort(defn, toSort(defn, cursor) + n);
  } catch (err) {
    if (err instanceof CalendarError) return cursor;
    throw err;
  }
}

/** The same position in year `y` (the same entry, else the one before it; the same day, else the last). */
export function inYear(defn, cursor, y) {
  const here = entriesInYear(defn, cursor.y).find(([i]) => i === cursor.m);
  const present = entriesInYear(defn, y);
  const hit = here && present.find(([, e]) => e.id && e.id === here[1].id);
  if (hit) return { y, m: hit[0], d: Math.min(cursor.d, hit[1].days), precision: "day", about: false };
  // The entry is absent that year (a leap day): the last present entry before it.
  let pick = present[0];
  for (const pair of present) if (pair[0] <= cursor.m) pick = pair;
  return { y, m: pick[0], d: Math.min(cursor.d, pick[1].days), precision: "day", about: false };
}

/** The cursor in the group `by` months on (negative for back), same day where there is one. */
export function inGroup(defn, cursor, by) {
  let y = cursor.y;
  let groups = groupsInYear(defn, y);
  let at = groupIndexOf(groups, cursor.m) + by;
  while (at < 0 || at >= groups.length) {
    const next = stepYear(y, at < 0 ? -1 : 1);
    if (next === y) return cursor; // the edge of the supported years
    y = next;
    groups = groupsInYear(defn, y);
    at = at < 0 ? at + groups.length : at - groups.length;
  }
  const g = groups[at];
  return {
    y,
    m: g.head,
    d: Math.min(kindOf(g.entry) === "month" ? cursor.d : 1, g.entry.days),
    precision: "day",
    about: false,
  };
}

/** The cursor on the first day of a group. */
export const groupStart = (y, group) => ({ y, m: group.head, d: 1, precision: "day", about: false });

/** The date at the precision asked for, cut from a cursor. */
export function atPrecision(cursor, precision, about = false) {
  if (precision === "year") return { y: cursor.y, m: 0, d: 1, precision, about };
  if (precision === "month") return { y: cursor.y, m: cursor.m, d: 1, precision, about };
  return { y: cursor.y, m: cursor.m, d: cursor.d, precision: "day", about };
}

export function sameDay(a, b) {
  return Boolean(a && b && a.y === b.y && a.m === b.m && a.d === b.d);
}

/** The week's columns, whether to head them, and the weekday of a day's column. */
export function weekShape(defn) {
  const week = defn.week || { length: 7, names: null };
  const wide = week.length > 10;
  return { cols: wide ? 7 : week.length, names: wide ? null : week.names || null, wide };
}

/** The column (0-based) a day falls in, or null for a day outside the week. */
export function columnOf(defn, date) {
  const wd = weekday(defn, date);
  if (!wd) return null;
  return wd[0] % weekShape(defn).cols;
}

/** The weekday's name for a day (null when the week has no names or the day is outside it). */
export function weekdayName(defn, date) {
  const wd = weekday(defn, date);
  return wd ? wd[1] : null;
}

/** Each moon's phase on a day, as text: "Selûne full". */
export function moonText(defn, date) {
  if (!defn.moons || defn.moons.length === 0) return [];
  return moonPhases(defn, date).map((m) => `${m.name} ${m.phase}`);
}

/** Whether any moon is new or full that day, for the cell's little mark. */
export function moonMark(defn, date) {
  if (!defn.moons || defn.moons.length === 0) return null;
  const phases = moonPhases(defn, date).map((m) => m.phase);
  if (phases.includes("full")) return "full";
  if (phases.includes("new")) return "new";
  return null;
}

/** The era's two labels, with words to fall back on when the calendar has none. */
export function eraWords(defn) {
  const era = defn.era || {};
  return {
    // An empty label stays empty: a calendar with no era shows the bare year.
    after: era.label || "",
    before: era.before_label || (era.label ? "before year 1" : ""),
  };
}

let idSeq = 0;
/** A short, unique id for a new entry (the editor makes these; they are never shown). */
export function newEntryId(taken = []) {
  const used = new Set(taken);
  for (;;) {
    idSeq += 1;
    const id = `e${Date.now().toString(36).slice(-4)}${Math.random().toString(36).slice(2, 6)}${idSeq}`;
    if (!used.has(id)) return id.slice(0, 24);
  }
}
