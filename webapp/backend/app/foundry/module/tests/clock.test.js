import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createClock, readDate, coreDate, MIN_GAP_MS } from "../scripts/clock.js";

// The world's clock, read only (#1382, D387). The module reports
// { world_time, date_label } and never sets the time.

const fx = JSON.parse(readFileSync(new URL("./fixtures/pf2e_world_clock.json", import.meta.url), "utf8"));
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

// pf2e 8.7's WorldClock#dateAsString for the Golarion (AR) theme, written from
// its source (see the fixture): luxon's UTC date, English long names mapped
// through the system's own strings, the day as an English ordinal.
function pf2eDateAsString(createdOn, worldTime, theme = "AR") {
  const d = new Date(Date.parse(createdOn) + worldTime * 1000);
  const rule = new Intl.PluralRules("en", { type: "ordinal" }).select(d.getUTCDate());
  const day = fx.OrdinalNumber.replace("{value}", d.getUTCDate()).replace("{suffix}", fx.OrdinalSuffixes[rule]);
  return fx.Date.replace("{weekday}", fx[theme].Weekdays[WEEKDAYS[d.getUTCDay()]])
    .replace("{day}", day)
    .replace("{month}", fx[theme].Months[MONTHS[d.getUTCMonth()]])
    .replace("{year}", d.getUTCFullYear() + fx.yearOffset[theme])
    .replace("{era}", fx[theme].Era);
}

test("the pf2e fixture reads as pf2e's World Clock writes a date", () => {
  assert.equal(pf2eDateAsString("2026-01-01T00:00:00.000Z", 0), "Oathday, 1st of Abadius, 4726 AR");
  assert.equal(pf2eDateAsString("2026-01-01T00:00:00.000Z", 86400 * 2), "Starday, 3rd of Abadius, 4726 AR");
  assert.equal(pf2eDateAsString("2026-01-01T00:00:00.000Z", 86400 * 21 + 3600), "Oathday, 22nd of Abadius, 4726 AR");
  assert.equal(pf2eDateAsString("2026-01-01T00:00:00.000Z", 86400 * 70), "Oathday, 12th of Pharast, 4726 AR");
});

test("on pf2e the label is the World Clock's own date", () => {
  const createdOn = "2026-01-01T00:00:00.000Z";
  const worldTime = 86400 * 14 + 7200;
  const label = readDate({
    systemId: "pf2e",
    worldTime,
    pf2e: () => ({ dateAsString: pf2eDateAsString(createdOn, worldTime), playersCanView: true }),
    calendar: () => ({ name: "Simplified Gregorian" }),
    isDefaultCalendar: () => true,
    localize: (k) => k,
  });
  assert.equal(label, "Oathday, 15th of Abadius, 4726 AR");
});

test("a pf2e clock the GM hid from players is not passed on, and does not fall back to core", () => {
  const label = readDate({
    systemId: "pf2e",
    worldTime: 0,
    pf2e: () => ({ dateAsString: "Oathday, 1st of Abadius, 4726 AR", playersCanView: false }),
    calendar: () => configured(),
    isDefaultCalendar: () => false,
    localize: (k) => k,
  });
  assert.equal(label, null);
});

function configured() {
  return {
    name: "Harvest Calendar",
    months: { values: [{ name: "CAL.Reaping", days: 30 }, { name: "CAL.Frost", days: 30 }] },
    days: { values: [{ name: "CAL.Firstday" }, { name: "CAL.Seconday" }] },
    timeToComponents: (t) => ({ year: 1492, month: 1, dayOfMonth: 13, dayOfWeek: t % 2 }),
  };
}
const names = { "CAL.Reaping": "Reaping", "CAL.Frost": "Frost", "CAL.Firstday": "Firstday", "CAL.Seconday": "Seconday" };

test("with no pf2e clock, a configured core calendar is formatted from its components", () => {
  const label = readDate({
    systemId: "dnd5e",
    worldTime: 3,
    pf2e: () => null,
    calendar: configured,
    isDefaultCalendar: (c) => c.name === "Simplified Gregorian",
    localize: (k) => names[k] ?? k,
  });
  assert.equal(label, "Seconday, 14 Frost 1492");
});

test("pf2e with no World Clock object falls through to a configured core calendar", () => {
  const label = readDate({ systemId: "pf2e", worldTime: 0, pf2e: () => null, calendar: configured, isDefaultCalendar: () => false, localize: (k) => names[k] ?? k });
  assert.equal(label, "Firstday, 14 Frost 1492");
});

test("core's default Simplified Gregorian is not a configured calendar: no date at all", () => {
  const cal = { ...configured(), name: "Simplified Gregorian" };
  const label = readDate({ systemId: "honey-heist", worldTime: 0, pf2e: () => null, calendar: () => cal, isDefaultCalendar: (c) => c.name === "Simplified Gregorian", localize: (k) => k });
  assert.equal(label, null);
});

test("no calendar, a calendar with no months, or one that throws: null", () => {
  const base = { systemId: "x", worldTime: 0, pf2e: () => null, isDefaultCalendar: () => false, localize: (k) => k };
  assert.equal(readDate({ ...base, calendar: () => null }), null);
  assert.equal(readDate({ ...base, calendar: () => ({ ...configured(), months: null }) }), null);
  assert.equal(readDate({ ...base, calendar: () => ({ ...configured(), timeToComponents: () => { throw new Error("x"); } }) }), null);
  assert.equal(coreDate({ worldTime: 0, calendar: undefined }), null);
});

function clockWorld({ holder = true, time = 100, label = "L" } = {}) {
  const w = { sent: [], t: 0, holder, time, label, timers: [] };
  w.clock = createClock({
    worldTime: () => w.time,
    date: () => w.label,
    send: (f) => w.sent.push(f),
    isHolder: () => w.holder,
    now: () => w.t,
    setTimeout: (fn, ms) => { const h = { fn, ms }; w.timers.push(h); return h; },
    clearTimeout: (h) => { w.timers = w.timers.filter((x) => x !== h); },
    log: { debug() {} },
  });
  return w;
}

test("the report is { world_time, date_label } as a clock event, null label allowed", () => {
  const w = clockWorld({ label: null, time: 12.7 });
  assert.equal(w.clock.report(), true);
  assert.deepEqual(w.sent, [{ type: "event", name: "clock", data: { world_time: 12, date_label: null } }]);
});

test("a browser that is not the holder reports nothing", () => {
  const w = clockWorld({ holder: false });
  assert.equal(w.clock.report(), false);
  w.clock.changed();
  assert.equal(w.sent.length, 0);
  assert.equal(w.timers.length, 0);
});

test("updateWorldTime reports at once, then at most once per 10 s with the last value", () => {
  const w = clockWorld();
  w.clock.changed();
  assert.equal(w.sent.length, 1);
  w.t = 3000;
  w.time = 200;
  w.clock.changed();
  w.time = 300;
  w.clock.changed();
  assert.equal(w.sent.length, 1);
  assert.equal(w.timers.length, 1);
  assert.equal(w.timers[0].ms, MIN_GAP_MS - 3000);
  w.t = MIN_GAP_MS;
  w.timers[0].fn();
  assert.equal(w.sent.length, 2);
  assert.equal(w.sent[1].data.world_time, 300);
  w.t = MIN_GAP_MS + MIN_GAP_MS;
  w.clock.changed();
  assert.equal(w.sent.length, 3);
});

test("reset drops a pending report", () => {
  const w = clockWorld();
  w.clock.changed();
  w.t = 1;
  w.clock.changed();
  assert.equal(w.timers.length, 1);
  w.clock.reset();
  assert.equal(w.timers.length, 0);
});

test("a time that is not a number sends nothing", () => {
  const w = clockWorld({ time: NaN });
  assert.equal(w.clock.report(), false);
});

test("the module never sets the world's time", () => {
  const src = readFileSync(new URL("../scripts/clock.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /advanceTime|settings\.set|worldTime\s*=[^=]/);
});
