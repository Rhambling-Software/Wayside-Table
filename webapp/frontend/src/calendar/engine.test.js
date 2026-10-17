// The shared calendar test cases (#126, C5), run in the browser's engine. The
// server runs the very same `cases.json` in
// `webapp/backend/tests/test_world_calendar_cases.py`; if the two disagree on
// any case, CI fails. Expected values were worked out by brute-force day
// enumeration, `datetime` and hand-written text, not by either engine.

import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import * as engine from "./engine.js";

// node:path, not `new URL(rel, import.meta.url)`: jsdom's URL resolves against
// its page (see src/sheets/conformance.test.js).
const HERE = dirname(fileURLToPath(import.meta.url));
const DATA = JSON.parse(readFileSync(join(resolve(HERE), "cases.json"), "utf-8"));
const CALENDARS = DATA.calendars;

const FUNCTIONS = {
  days_in_year: engine.daysInYear,
  entries_in_year: (d, y) => engine.entriesInYear(d, y).map(([, e]) => e.name),
  to_sort: engine.toSort,
  from_sort: engine.fromSort,
  round_trip: (d, n) => engine.toSort(d, engine.fromSort(d, n)),
  validate_date: engine.validateDate,
  add_days: engine.addDays,
  session_range: engine.sessionRange,
  weekday: engine.weekday,
  moon_phases: engine.moonPhases,
  format_date: engine.formatDate,
  format_range: engine.formatRange,
  check_change: (d, next, dates) => engine.checkChange(d, next, dates),
  remap_dates: (d, next, dates) => engine.remapDates(d, next, dates),
  named_age_between: (_d, a, b) => engine.namedAgeBetween(a, b),
};

const resolveArg = (arg) =>
  arg && typeof arg === "object" && !Array.isArray(arg) && Object.keys(arg).join() === "$calendar"
    ? CALENDARS[arg.$calendar]
    : arg;

// Equal, numbers to 1e-9; an object `expected` is a subset of `actual`.
function matches(actual, expected) {
  if (expected === null) return actual === null || actual === undefined;
  if (typeof expected === "number") {
    return typeof actual === "number" && Math.abs(actual - expected) <= 1e-9;
  }
  if (typeof expected === "string" || typeof expected === "boolean") return actual === expected;
  if (Array.isArray(expected)) {
    return (
      Array.isArray(actual) &&
      actual.length === expected.length &&
      expected.every((e, i) => matches(actual[i], e))
    );
  }
  return (
    actual !== null &&
    typeof actual === "object" &&
    Object.entries(expected).every(([k, v]) => k in actual && matches(actual[k], v))
  );
}

describe("shared calendar cases", () => {
  it("has enough cases, every function covered", () => {
    expect(DATA.cases.length).toBeGreaterThanOrEqual(150);
    expect(new Set(DATA.cases.map((c) => c.id)).size).toBe(DATA.cases.length);
    expect(new Set(DATA.cases.map((c) => c.fn))).toEqual(new Set(Object.keys(FUNCTIONS)));
  });

  it.each(DATA.cases.map((c) => [c.id, c]))("%s", (_id, c) => {
    const defn = c.calendar ? CALENDARS[c.calendar] : null;
    const args = c.args.map(resolveArg);
    const fn = FUNCTIONS[c.fn];
    if (c.error) {
      expect(() => fn(defn, ...args), c.note).toThrow(engine.CalendarError);
      return;
    }
    const actual = fn(defn, ...args);
    expect(matches(actual, c.expect), `${c.note || ""}: got ${JSON.stringify(actual)}`).toBe(true);
  });
});
