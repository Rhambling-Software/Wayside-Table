/**
 * What a recurrence rule says, in words (CAMP-4, `CA-153`).
 *
 * The one thing worth testing here twice is the clock. A rule is a wall clock
 * in a named zone — "8:00 PM, in the campaign's time, whatever the clocks do"
 * (`CA-137`) — and not an instant, so none of these answers may move when the
 * reader does. D17's rule, that a *session's* time is printed in the reader's
 * own zone, is `utils/when.js`'s and is tested there.
 *
 * The fiction is the prototype's: The Amberwake Accord meets every other
 * Monday at eight, three hours, from Mon 21 Sep.
 */

import {
  DURATIONS,
  WEEKDAYS,
  dateLabel,
  durationLabel,
  endLine,
  endProblem,
  lowerFirst,
  names,
  occurrenceName,
  reachable,
  ruleLine,
  ruleZoneLabel,
  seriesSummary,
  timeOfDayLabel,
} from "./seriesText.js";

const SERIES = {
  id: "series-1",
  cadence: "biweekly",
  weekday: 0,
  time_of_day: "20:00",
  start_date: "2026-09-21",
  until_date: null,
  count: null,
  default_duration_minutes: 180,
  title_template: null,
  active: true,
};

/* A frozen "now" — nothing here may read the wall clock (#755). */
const NOW = Date.parse("2026-09-23T12:00:00Z");

describe("seriesText · the rule in words", () => {
  it("names the three cadences by what they do", () => {
    expect(ruleLine({ ...SERIES, cadence: "weekly" })).toBe("Every Monday");
    expect(ruleLine(SERIES)).toBe("Every other Monday");
    expect(ruleLine({ ...SERIES, cadence: "monthly_by_weekday", weekday: 3 })).toBe(
      "Every month, on a Thursday",
    );
    expect(ruleLine(null)).toBe("");
  });

  it("counts weekdays from Monday, as the series API does", () => {
    expect(WEEKDAYS[0]).toBe("Monday");
    expect(WEEKDAYS[6]).toBe("Sunday");
    expect(WEEKDAYS).toHaveLength(7);
  });

  it("lower-cases only the first letter, because Monday is a name", () => {
    expect(lowerFirst("Every other Monday")).toBe("every other Monday");
    expect(lowerFirst("")).toBe("");
    expect(lowerFirst(null)).toBe("");
  });

  it("says how long in hours and minutes", () => {
    expect(durationLabel(180)).toBe("3 hours");
    expect(durationLabel(60)).toBe("1 hour");
    expect(durationLabel(150)).toBe("2 hours 30 minutes");
    expect(durationLabel(45)).toBe("45 minutes");
    expect(durationLabel(0)).toBe("");
    expect(durationLabel("nonsense")).toBe("");
    expect(DURATIONS).toContain(180);
  });

  it("says how it ends, in the three ways it can", () => {
    expect(endLine(SERIES)).toBe("no end");
    expect(endLine({ ...SERIES, count: 12 })).toBe("after 12 sessions");
    expect(endLine({ ...SERIES, count: 1 })).toBe("after 1 session");
    expect(endLine({ ...SERIES, until_date: "2027-06-01" })).toMatch(/^until /);
  });
});

/* ── The clock that is not D17's clock (`CA-137`) ─────────────────────────── */

describe("seriesText · the rule's own clock", () => {
  it("reads a wall clock straight off the rule, with no timezone maths", () => {
    expect(timeOfDayLabel("20:00")).toBe("8:00 PM");
    expect(timeOfDayLabel("08:30")).toBe("8:30 AM");
    expect(timeOfDayLabel("00:15")).toBe("12:15 AM");
    expect(timeOfDayLabel("12:00")).toBe("12:00 PM");
    expect(timeOfDayLabel("20:00:00")).toBe("8:00 PM");
    expect(timeOfDayLabel(null)).toBe("");
  });

  it("gives the same time to a reader in another zone", () => {
    const tz = process.env.TZ;
    try {
      for (const zone of ["America/Chicago", "Europe/London", "Pacific/Auckland"]) {
        process.env.TZ = zone;
        expect(timeOfDayLabel(SERIES.time_of_day)).toBe("8:00 PM");
        expect(dateLabel(SERIES.start_date)).toMatch(/Mon/);
        expect(seriesSummary(SERIES, "America/Chicago")).toContain("8:00 PM CDT");
      }
    } finally {
      process.env.TZ = tz;
    }
  });

  it("prints the campaign zone's abbreviation at the series' own first evening", () => {
    // Not at "now": an anchor the rule carries is stable under the reader, and
    // it agrees with the "from Mon 21 Sep" printed beside it.
    expect(ruleZoneLabel(SERIES, "America/Chicago")).toBe("CDT");
    expect(ruleZoneLabel({ ...SERIES, start_date: "2026-12-21" }, "America/Chicago")).toBe("CST");
    expect(ruleZoneLabel(SERIES, null)).toBe("");
    expect(ruleZoneLabel({ ...SERIES, start_date: null }, "America/Chicago")).toBe("");
  });

  it("keeps a date a date, wherever it is read", () => {
    const tz = process.env.TZ;
    try {
      process.env.TZ = "Pacific/Auckland";
      expect(dateLabel("2026-09-21")).toMatch(/^Mon /);
      process.env.TZ = "Pacific/Honolulu";
      expect(dateLabel("2026-09-21")).toMatch(/^Mon /);
    } finally {
      process.env.TZ = tz;
    }
    expect(dateLabel("")).toBe("");
    expect(dateLabel(null)).toBe("");
  });

  it("drops the locale's commas, so the phrase around it keeps its own", () => {
    expect(dateLabel("2026-09-21")).not.toContain(",");
  });
});

/* ── The one line above the sessions (`CA-153`) ───────────────────────────── */

describe("seriesText · the summary", () => {
  it("says the rule, the time, the length, when it starts and how it ends", () => {
    expect(seriesSummary(SERIES, "America/Chicago")).toMatch(
      /^Every other Monday · 8:00 PM CDT · 3 hours · from Mon (21 Sep|Sep 21), no end$/,
    );
  });

  it("adds what the sessions it makes are called, when it says", () => {
    expect(seriesSummary({ ...SERIES, title_template: "Amberwake" }, "America/Chicago")).toContain(
      "titled “Amberwake”",
    );
  });

  it("leaves the zone out rather than guessing when the campaign has none", () => {
    const line = seriesSummary(SERIES, null);
    expect(line).toContain("8:00 PM");
    expect(line).not.toMatch(/CDT|CST/);
    expect(seriesSummary(null, "America/Chicago")).toBe("");
  });
});

/* ── Which sessions a change could still reach (`CA-154`) ─────────────────── */

describe("seriesText · the sessions it made", () => {
  const made = [
    { id: "a", title: "The Coast Road", status: "completed", confirmed_time: "2026-09-08T01:00:00Z" },
    { id: "b", title: "Ninety Miles of Fog", status: "confirmed", confirmed_time: "2026-09-29T01:00:00Z" },
    { id: "c", title: "A Bell, Slowly Rung", status: "confirmed", confirmed_time: "2026-10-13T01:00:00Z" },
    { id: "d", title: "A Civil Matter", status: "cancelled", confirmed_time: "2026-10-27T01:00:00Z" },
    { id: "e", title: "No time yet", status: "proposed", confirmed_time: null },
  ];

  it("counts only the ones still to come, and neither cancelled nor played", () => {
    expect(reachable(made, NOW).map((o) => o.id)).toEqual(["b", "c"]);
    expect(reachable(null, NOW)).toEqual([]);
  });

  it("names a session by its title, and says when it has none (#760)", () => {
    expect(occurrenceName(made[1])).toBe("Ninety Miles of Fog");
    expect(occurrenceName({ confirmed_time: "2026-09-29T01:00:00Z" })).toMatch(/^the one on /);
    expect(occurrenceName({})).toBe("an untitled session");
  });

  it("puts them in a list a sentence can hold", () => {
    expect(names([])).toBe("");
    expect(names([made[1]])).toBe("Ninety Miles of Fog");
    expect(names([made[1], made[2]])).toBe("Ninety Miles of Fog and A Bell, Slowly Rung");
    expect(names([made[0], made[1], made[2]])).toBe(
      "The Coast Road, Ninety Miles of Fog and A Bell, Slowly Rung",
    );
  });
});

describe("what is missing from the end (#1684)", () => {
  it.each([
    ["open", "", "", null],
    ["until", "2026-12-24", "", null],
    ["until", "", "12", "Choose the day it ends on."],
    ["count", "", "12", null],
    ["count", "2026-12-24", "", "Say how many sessions it runs for."],
    ["count", "", "0", "Say how many sessions it runs for."],
    ["count", "", "-3", "Say how many sessions it runs for."],
    ["count", "", "2.5", "Say how many sessions it runs for."],
  ])("%s, date “%s”, number “%s”", (mode, date, count, problem) => {
    expect(endProblem(mode, date, count)).toBe(problem);
  });
});
