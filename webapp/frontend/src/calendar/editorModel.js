// The calendar editor's working shape (#126).
//
// A definition is one ordered list of entries (months, festival days, leap
// days). The editor shows it as months in order, with each festival or leap day
// *placed after a month* ("Midwinter, after Hammer"), because that is how a GM
// thinks of it. This module converts between the two, and says what is wrong
// with a draft before the server has to.

import { CalendarError, gcd, toSort } from "./engine.js";
import { firstDayOf, kindOf, newEntryId } from "./view.js";

const clone = (v) => JSON.parse(JSON.stringify(v));

/** The editor's form of a definition: { months, extras, week, moons, era, format, name }. */
export function toModel(definition) {
  const d = clone(definition);
  const months = [];
  const extras = [];
  let after = null;
  const idAt = (i) => d.months[i]?.id ?? null;
  for (const entry of d.months) {
    if (kindOf(entry) === "month") {
      months.push(entry);
      after = entry.id;
    } else {
      const { reads_as: readsAs, ...rest } = entry;
      extras.push({ ...rest, after, reads_as_id: readsAs ? idAt(readsAs.month_index) : null, reads_as_day: readsAs?.day ?? 1 });
    }
  }
  return {
    name: d.name || "",
    months,
    extras,
    week: { length: 7, names: null, offset: 0, ...(d.week || {}) },
    // A moon's anchor day names its entry by id, so it stays on that day when
    // months are added or moved (the definition itself holds an index).
    moons: (d.moons || []).map((m) => ({
      name: m.name,
      cycle_days: m.cycle_days,
      y: m.full_on.y,
      entry_id: idAt(m.full_on.m),
      d: m.full_on.d,
    })),
    era: { label: "", before_label: "", ...(d.era || {}) },
    format: { order: "dmy", ...(d.format || {}) },
  };
}

/** The definition a model stands for. */
export function fromModel(model) {
  const out = [];
  const place = (after) => {
    for (const x of model.extras) {
      if ((x.after ?? null) === after) out.push(x);
    }
  };
  place(null);
  for (const m of model.months) {
    out.push(m);
    place(m.id);
  }
  // An extra placed after a month that has gone sits at the start.
  const known = new Set(model.months.map((m) => m.id));
  for (const x of model.extras) if (x.after && !known.has(x.after)) out.push(x);

  const index = new Map(out.map((e, i) => [e.id, i]));
  const months = out.map((e) => {
    if (kindOf(e) === "month") {
      const { id, name, days } = e;
      return { id, name, days };
    }
    const entry = { id: e.id, name: e.name, days: 1, kind: e.kind, outside_week: Boolean(e.outside_week) };
    if (e.kind === "leap") {
      entry.rules = (e.rules || []).map((r) => ({ every: r.every, offset: r.offset || 0, skip: Boolean(r.skip) }));
      if (e.reads_as_id && index.has(e.reads_as_id)) {
        entry.reads_as = { month_index: index.get(e.reads_as_id), day: e.reads_as_day || 1 };
      }
    }
    return entry;
  });

  const week = { length: model.week.length, names: model.week.names, offset: model.week.offset || 0 };
  return {
    name: model.name,
    months,
    week,
    moons: model.moons.map((m) => ({
      name: m.name,
      cycle_days: m.cycle_days,
      full_on: { y: m.y, m: index.has(m.entry_id) ? index.get(m.entry_id) : 0, d: m.d, precision: "day", about: false },
    })),
    era: { label: model.era.label, before_label: model.era.before_label },
    format: { order: model.format.order },
  };
}

/** Whether two definitions are the same document. */
export const sameDefinition = (a, b) => JSON.stringify(fromModel(toModel(a))) === JSON.stringify(fromModel(toModel(b)));

/** A fresh month for the end of the list. */
export function newMonth(model) {
  const taken = [...model.months, ...model.extras].map((e) => e.id);
  const names = new Set([...model.months, ...model.extras].map((e) => e.name.toLowerCase()));
  let n = model.months.length + 1;
  while (names.has(`month ${n}`)) n += 1;
  return { id: newEntryId(taken), name: `Month ${n}`, days: 30 };
}

/** A fresh festival day, placed after the last month. */
export function newFestival(model, kind = "festival") {
  const taken = [...model.months, ...model.extras].map((e) => e.id);
  const names = new Set([...model.months, ...model.extras].map((e) => e.name.toLowerCase()));
  const base = kind === "leap" ? "Leap day" : "Festival day";
  let name = base;
  let n = 1;
  while (names.has(name.toLowerCase())) {
    n += 1;
    name = `${base} ${n}`;
  }
  const last = model.months[model.months.length - 1];
  const entry = { id: newEntryId(taken), name, days: 1, kind, outside_week: true, after: last ? last.id : null };
  if (kind === "leap") {
    entry.rules = [{ every: 4, offset: 0, skip: false }];
    entry.reads_as_id = null;
    entry.reads_as_day = 1;
  }
  return entry;
}

/** A new moon, full on the first day of year 1 until the GM picks another. */
export function newMoon(model) {
  const definition = fromModel(model);
  const first = firstDayOf(definition, 1);
  return {
    name: `Moon ${model.moons.length + 1}`,
    cycle_days: 30,
    y: first.y,
    entry_id: definition.months[first.m].id,
    d: first.d,
  };
}

/** A moon's anchor as a date in the draft's own numbering. */
export function moonDate(model, moon) {
  const definition = fromModel(model);
  const m = definition.months.findIndex((e) => e.id === moon.entry_id);
  return { y: moon.y, m: m < 0 ? 0 : m, d: moon.d, precision: "day", about: false };
}

/** A moon with its anchor moved to a picked date. */
export function withMoonDate(model, moon, date) {
  const definition = fromModel(model);
  return { ...moon, y: date.y, entry_id: definition.months[date.m].id, d: date.d };
}

/** The server's cap (`MAX_LEAP_PERIOD`). The engine builds a table this long, so it is checked first. */
export const MAX_LEAP_PERIOD = 10000;

/** After how many years a leap day's rules start over; stops counting once past the cap. */
function repeatsAfter(rules) {
  let period = 1;
  for (const { every } of rules) {
    period = (period * every) / gcd(period, every);
    if (period > MAX_LEAP_PERIOD) break;
  }
  return period;
}

/**
 * What stops this draft being saved, in words, before the server is asked.
 * Each is { id, text }; the editor shows them beside the part they are about.
 */
export function problems(model) {
  const found = [];
  const names = new Map();
  const all = [...model.months, ...model.extras];
  for (const e of all) {
    const key = (e.name || "").trim().toLowerCase();
    if (!key) found.push({ id: e.id, box: "name", text: "Every month and day needs a name." });
    else if (names.has(key)) found.push({ id: e.id, box: "name", text: `2 entries are called ${e.name.trim()}.` });
    names.set(key, true);
    if (kindOf(e) === "month" && !(Number.isInteger(e.days) && e.days >= 1 && e.days <= 1000)) {
      found.push({ id: e.id, box: "number", text: `${e.name || "A month"} needs a whole number of days.` });
    }
  }
  if (model.months.length === 0 && !model.extras.some((e) => e.kind === "festival")) {
    found.push({ id: "months", text: "A year needs at least 1 month." });
  }
  for (const x of model.extras) {
    if (x.kind === "leap") {
      if (!x.rules || x.rules.length === 0 || x.rules.some((r) => !Number.isInteger(r.every) || r.every < 1)) {
        found.push({ id: x.id, box: "number", text: `${x.name || "A leap day"} needs a whole number of years.` });
      } else if (repeatsAfter(x.rules) > MAX_LEAP_PERIOD) {
        found.push({
          id: x.id,
          box: "number",
          text: `The years of ${x.name || "this leap day"} take more than ${MAX_LEAP_PERIOD.toLocaleString("en")} years to repeat. Choose smaller numbers, or numbers that divide each other.`,
        });
      }
    }
  }
  if (model.week.names && model.week.names.some((n) => !String(n).trim())) {
    found.push({ id: "week", box: "name", text: "Every day of the week needs a name, or none." });
  }
  const moonNames = new Set();
  model.moons.forEach((m, i) => {
    const key = (m.name || "").trim().toLowerCase();
    if (!key) found.push({ id: `moon-${i}`, box: "name", text: "Every moon needs a name." });
    else if (moonNames.has(key)) found.push({ id: `moon-${i}`, box: "name", text: `2 moons are called ${m.name.trim()}.` });
    moonNames.add(key);
    if (!(Number(m.cycle_days) > 0)) found.push({ id: `moon-${i}`, box: "number", text: `${m.name || "A moon"} needs a cycle longer than 0 days.` });
  });
  if (found.length === 0) {
    const defn = fromModel(model);
    model.moons.forEach((m, i) => {
      try {
        toSort(defn, moonDate(model, m));
      } catch (err) {
        if (!(err instanceof CalendarError)) throw err;
        found.push({ id: `moon-${i}`, text: `${m.name || "A moon"}’s full moon falls on a day this calendar doesn’t have.` });
      }
    });
  }
  return found;
}
