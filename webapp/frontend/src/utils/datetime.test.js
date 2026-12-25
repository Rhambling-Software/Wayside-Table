/**
 * Tests for the timezone helpers (#95).
 *
 * Everything passes an EXPLICIT IANA zone, so results are independent of the
 * host machine's timezone (the test env does not pin `TZ`). The DST cases are
 * the whole point of the issue: 19:00 campaign-time is a different UTC instant
 * in summer vs winter.
 */

import {
  browserZone,
  dayEndIso,
  dayStartIso,
  todayInput,
  effectiveZone,
  zonedNaiveToUtcIso,
  formatZoned,
  zoneShortLabel,
  formatSessionTime,
  floatingDateToUtcIso,
  formatFloatingDate,
  utcIsoToDateInput,
  utcIsoToZonedNaive,
} from "./datetime.js";

describe("utcIsoToZonedNaive — an instant back to the wall clock it reads as (#730)", () => {
  it("reads the instant in the zone it is given, summer and winter", () => {
    expect(utcIsoToZonedNaive("2026-09-22T01:00:00Z", "America/Chicago")).toBe("2026-09-21T20:00");
    expect(utcIsoToZonedNaive("2026-12-01T02:00:00Z", "America/Chicago")).toBe("2026-11-30T20:00");
  });

  it("is the inverse of zonedNaiveToUtcIso", () => {
    const naive = "2026-10-05T19:30";
    const iso = zonedNaiveToUtcIso(naive, "Europe/London");
    expect(utcIsoToZonedNaive(iso, "Europe/London")).toBe(naive);
  });

  it("says nothing for nothing", () => {
    expect(utcIsoToZonedNaive(null, "America/Chicago")).toBe("");
  });
});

/** Reconstruct the wall-clock "YYYY-MM-DDTHH:MM" an instant shows in a zone. */
function wallClockInZone(iso, timeZone) {
  const f = {};
  for (const p of new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(new Date(iso))) {
    f[p.type] = p.value;
  }
  return `${f.year}-${f.month}-${f.day}T${String(Number(f.hour) % 24).padStart(2, "0")}:${f.minute}`;
}

describe("zonedNaiveToUtcIso — DST-correct conversion", () => {
  it("America/Chicago summer (CDT, UTC-5)", () => {
    expect(zonedNaiveToUtcIso("2026-08-04T19:00", "America/Chicago")).toBe(
      "2026-08-05T00:00:00.000Z",
    );
  });

  it("America/Chicago winter (CST, UTC-6) — same wall-clock, different UTC", () => {
    expect(zonedNaiveToUtcIso("2026-01-15T19:00", "America/Chicago")).toBe(
      "2026-01-16T01:00:00.000Z",
    );
  });

  it("half-hour zone (Asia/Kolkata, UTC+5:30, no DST)", () => {
    expect(zonedNaiveToUtcIso("2026-08-04T19:00", "Asia/Kolkata")).toBe(
      "2026-08-04T13:30:00.000Z",
    );
  });

  it("UTC is identity", () => {
    expect(zonedNaiveToUtcIso("2026-08-04T19:00", "UTC")).toBe(
      "2026-08-04T19:00:00.000Z",
    );
  });

  it("east-of-UTC (Europe/Berlin summer, CEST UTC+2)", () => {
    expect(zonedNaiveToUtcIso("2026-07-01T09:30", "Europe/Berlin")).toBe(
      "2026-07-01T07:30:00.000Z",
    );
  });

  it.each([
    ["America/Chicago", "2026-03-08T03:30", "2026-03-08T08:30:00.000Z"],
    ["America/Chicago", "2026-03-08T04:00", "2026-03-08T09:00:00.000Z"],
    ["America/Chicago", "2026-11-01T03:00", "2026-11-01T09:00:00.000Z"],
    ["Pacific/Auckland", "2026-09-26T19:00", "2026-09-26T07:00:00.000Z"],
  ])("is exact within hours of a clock change: %s %s (#1734, #1763)", (zone, naive, iso) => {
    expect(zonedNaiveToUtcIso(naive, zone)).toBe(iso);
  });

  it("returns '' for empty input", () => {
    expect(zonedNaiveToUtcIso("", "America/Chicago")).toBe("");
    expect(zonedNaiveToUtcIso(null, "America/Chicago")).toBe("");
  });

  it("round-trips: converting then reading back in-zone reproduces the wall-clock", () => {
    // The core invariant, across zones and both DST seasons. Excludes the
    // spring-forward gap (a wall-clock that does not exist).
    const cases = [
      ["2026-08-04T19:00", "America/Chicago"],
      ["2026-01-15T19:00", "America/Chicago"],
      ["2026-06-15T23:45", "Asia/Kolkata"],
      ["2026-12-31T00:15", "Pacific/Auckland"],
      ["2026-07-01T09:30", "Europe/Berlin"],
      ["2026-02-01T09:30", "Europe/Berlin"],
    ];
    for (const [naive, zone] of cases) {
      expect(wallClockInZone(zonedNaiveToUtcIso(naive, zone), zone)).toBe(naive);
    }
  });

  it("fall-back overlap resolves deterministically to a valid instant", () => {
    // 2026-11-01 01:30 in America/Chicago happens twice (01:30 CDT = 06:30Z,
    // then 01:30 CST = 07:30Z). We don't mandate which, only that it's stable
    // and one of the two real instants.
    const out = zonedNaiveToUtcIso("2026-11-01T01:30", "America/Chicago");
    expect(out).toBe(zonedNaiveToUtcIso("2026-11-01T01:30", "America/Chicago"));
    expect(["2026-11-01T06:30:00.000Z", "2026-11-01T07:30:00.000Z"]).toContain(out);
  });

  it("spring-forward gap yields a stable, valid instant", () => {
    // 2026-03-08 02:30 in America/Chicago does not exist (02:00 -> 03:00).
    const out = zonedNaiveToUtcIso("2026-03-08T02:30", "America/Chicago");
    expect(out).toBe(zonedNaiveToUtcIso("2026-03-08T02:30", "America/Chicago"));
    expect(out).toMatch(/^2026-03-08T0[78]:30:00\.000Z$/);
  });
});

describe("effectiveZone / browserZone", () => {
  it("uses the given zone when set", () => {
    expect(effectiveZone("America/Chicago")).toBe("America/Chicago");
  });

  it("falls back to the browser zone when unset", () => {
    expect(effectiveZone(null)).toBe(browserZone());
    expect(effectiveZone("")).toBe(browserZone());
  });
});

describe("formatZoned / zoneShortLabel — render in an explicit zone", () => {
  const instant = "2026-08-05T00:00:00.000Z"; // 19:00 CDT / 09:00 JST next day

  it("renders the same instant differently per zone", () => {
    const chicago = formatZoned(instant, "America/Chicago", {
      hour: "numeric",
      minute: "2-digit",
      hourCycle: "h23",
    });
    const tokyo = formatZoned(instant, "Asia/Tokyo", {
      hour: "numeric",
      minute: "2-digit",
      hourCycle: "h23",
    });
    expect(chicago).toContain("19:00");
    expect(tokyo).toContain("9:00");
    expect(chicago).not.toBe(tokyo);
  });

  it("gives a non-empty short zone label", () => {
    expect(zoneShortLabel(instant, "America/Chicago")).toBeTruthy();
  });

  it("returns '' for empty input", () => {
    expect(formatZoned("", "UTC")).toBe("");
    expect(zoneShortLabel("", "UTC")).toBe("");
  });
});

describe("formatSessionTime — labelled campaign-zone display", () => {
  const instant = "2026-08-05T00:00:00.000Z";

  it("includes the time and an appended zone label", () => {
    const out = formatSessionTime(instant, "America/Chicago");
    expect(out).toMatch(/7:00\s?PM/);
    expect(out.trim().length).toBeGreaterThan("Tue, Aug 4, 2026, 7:00 PM".length);
  });

  it("differs by zone for the same instant", () => {
    expect(formatSessionTime(instant, "America/Chicago")).not.toBe(
      formatSessionTime(instant, "Asia/Tokyo"),
    );
  });
});

describe("floating (date-only) milestone helpers", () => {
  it("anchors a date input at UTC noon", () => {
    expect(floatingDateToUtcIso("2026-08-04")).toBe("2026-08-04T12:00:00.000Z");
    expect(floatingDateToUtcIso("")).toBeNull();
  });

  it("displays the same calendar date regardless of anchor (noon or legacy midnight)", () => {
    expect(formatFloatingDate("2026-08-04T12:00:00.000Z")).toContain("Aug 4, 2026");
    // Legacy rows were written at UTC midnight — still correct under UTC display.
    expect(formatFloatingDate("2026-08-04T00:00:00.000Z")).toContain("Aug 4, 2026");
  });

  it("round-trips a stored instant back to the date input value", () => {
    expect(utcIsoToDateInput("2026-08-04T12:00:00.000Z")).toBe("2026-08-04");
    expect(utcIsoToDateInput(floatingDateToUtcIso("2026-12-25"))).toBe("2026-12-25");
  });
});

describe("a date input's day is this browser's own", () => {
  const zone = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = "America/Chicago";
  });
  afterEach(() => {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  });
  it("gives today, and where a day starts and ends", () => {
    expect(todayInput(new Date("2026-03-06T02:30:00Z"))).toBe("2026-03-05");
    expect(dayStartIso("2026-03-05")).toBe("2026-03-05T06:00:00.000Z");
    expect(dayEndIso("2026-03-05")).toBe("2026-03-06T05:59:59.999Z");
  });
});
