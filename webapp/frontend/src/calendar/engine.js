// The in-world calendar engine (#126, design C2/C4/C5/C6), in the browser.
//
// The same arithmetic as `webapp/backend/app/services/world_calendar.py`, and
// `cases.json` in this directory is run through both. Change one, change the
// other. Pure functions over a calendar definition (the JSON form described in
// `webapp/backend/app/schemas/world_calendar.py`); no dependencies.
//
// A date is { y, m, d, precision: "day"|"month"|"year", about }. `m` indexes the
// definition's `months` list (festival and leap days have an index of their
// own). Month precision ignores `d`; year precision ignores `m` and `d`. Year 1
// is the first year of the era, the year before it is -1 (no year 0), and the
// sort number of a day is its distance in days from the first day of year 1.
// Leap rules are evaluated on the astronomical year (1 -> 1, -1 -> 0).

export const MAX_YEAR = 100000;

export const MOON_PHASES = [
  "new",
  "waxing crescent",
  "first quarter",
  "waxing gibbous",
  "full",
  "waning gibbous",
  "last quarter",
  "waning crescent",
];

export class CalendarError extends Error {
  constructor(message) {
    super(message);
    this.name = "CalendarError";
  }
}

const isInt = (v) => typeof v === "number" && Number.isInteger(v);
const kindOf = (e) => e.kind || "month";

export function gcd(a, b) {
  while (b) [a, b] = [b, a % b];
  return a;
}

// Floor division and its remainder (never negative), as Python's divmod.
function divmod(n, d) {
  const q = Math.floor(n / d);
  return [q, n - q * d];
}

const mod = (a, n) => divmod(a, n)[1];

const astro = (y) => (y > 0 ? y : y + 1);
const yearOf = (a) => (a >= 1 ? a : a - 1);

const rulesOf = (entry) =>
  (entry.rules || []).map((r) => [r.every, r.offset || 0, Boolean(r.skip)]);

const tableCache = new Map();

// { period, prefix } where prefix[i] counts the leap years among a in [0, i).
function leapTable(rules) {
  const key = JSON.stringify(rules);
  let t = tableCache.get(key);
  if (t) return t;
  let period = 1;
  for (const [every] of rules) period = (period * every) / gcd(period, every);
  const prefix = [0];
  for (let a = 0; a < period; a += 1) {
    let present = false;
    for (const [every, offset, skip] of rules) {
      if (mod(a - offset, every) === 0) present = !skip;
    }
    prefix.push(prefix[prefix.length - 1] + (present ? 1 : 0));
  }
  t = { period, prefix };
  tableCache.set(key, t);
  return t;
}

function leapBefore(rules, n) {
  const { period, prefix } = leapTable(rules);
  const [q, r] = divmod(n, period);
  return q * prefix[period] + prefix[r];
}

const leapPresent = (rules, a) => leapBefore(rules, a + 1) - leapBefore(rules, a) === 1;

function isPresent(entry, y) {
  if (kindOf(entry) !== "leap") return true;
  return leapPresent(rulesOf(entry), astro(y));
}

/** The [index, entry] pairs present in year `y`, in order. */
export function entriesInYear(defn, y) {
  const out = [];
  defn.months.forEach((e, i) => {
    if (isPresent(e, y)) out.push([i, e]);
  });
  return out;
}

export function daysInYear(defn, y) {
  return entriesInYear(defn, y).reduce((sum, [, e]) => sum + e.days, 0);
}

const baseDays = (defn) =>
  defn.months.reduce((sum, e) => (kindOf(e) === "leap" ? sum : sum + e.days), 0);

function daysBeforeA(defn, a) {
  let total = (a - 1) * baseDays(defn);
  for (const e of defn.months) {
    if (kindOf(e) === "leap") {
      const rules = rulesOf(e);
      total += (leapBefore(rules, a) - leapBefore(rules, 1)) * e.days;
    }
  }
  return total;
}

function norm(date) {
  return {
    y: date.y,
    m: date.m === undefined ? 0 : date.m,
    d: date.d === undefined ? 1 : date.d,
    precision: date.precision || "day",
    about: Boolean(date.about),
  };
}

/** Throws a CalendarError unless the date exists in this calendar. */
export function validateDate(defn, date) {
  const dt = norm(date);
  const y = dt.y;
  if (!isInt(y) || y === 0 || Math.abs(y) > MAX_YEAR) {
    throw new CalendarError("the year must be a whole number other than 0");
  }
  if (!["day", "month", "year"].includes(dt.precision)) {
    throw new CalendarError(`unknown precision '${dt.precision}'`);
  }
  if (dt.precision === "year") return;
  const m = dt.m;
  if (!isInt(m) || m < 0 || m >= defn.months.length) {
    throw new CalendarError(`there is no month number ${m}`);
  }
  const entry = defn.months[m];
  if (!isPresent(entry, y)) {
    throw new CalendarError(`${entry.name} does not occur in year ${y}`);
  }
  if (dt.precision === "month") return;
  if (!isInt(dt.d) || dt.d < 1 || dt.d > entry.days) {
    throw new CalendarError(`${entry.name} has ${entry.days} days; there is no day ${dt.d}`);
  }
}

/** The sort number of a date; month and year precision give the first day. */
export function toSort(defn, date) {
  validateDate(defn, date);
  const dt = norm(date);
  let n = daysBeforeA(defn, astro(dt.y));
  if (dt.precision === "year") return n;
  for (const [i, e] of entriesInYear(defn, dt.y)) {
    if (i === dt.m) break;
    n += e.days;
  }
  if (dt.precision === "day") n += dt.d - 1;
  return n;
}

/** The day-precision date for a sort number. */
export function fromSort(defn, n) {
  if (!isInt(n)) throw new CalendarError("a sort number is a whole number");
  let avg = baseDays(defn);
  for (const e of defn.months) {
    if (kindOf(e) === "leap") {
      const { period, prefix } = leapTable(rulesOf(e));
      avg += (e.days * prefix[period]) / period;
    }
  }
  let a = Math.floor(n / avg) + 1;
  if (Math.abs(a) > MAX_YEAR + 2) {
    throw new CalendarError("that day is outside the supported range of years");
  }
  while (daysBeforeA(defn, a) > n) a -= 1;
  while (daysBeforeA(defn, a + 1) <= n) a += 1;
  const y = yearOf(a);
  if (Math.abs(y) > MAX_YEAR) {
    throw new CalendarError("that day is outside the supported range of years");
  }
  let rem = n - daysBeforeA(defn, a);
  for (const [i, e] of entriesInYear(defn, y)) {
    if (rem < e.days) return { y, m: i, d: rem + 1, precision: "day", about: false };
    rem -= e.days;
  }
  throw new CalendarError("internal error: the day fell off the year");
}

/** The day `n` days after `date` (negative for before); `about` is kept. */
export function addDays(defn, date, n) {
  if (!isInt(n)) throw new CalendarError("the number of days must be a whole number");
  const out = fromSort(defn, toSort(defn, date) + n);
  out.about = Boolean(date.about);
  return out;
}

/**
 * The [start, end] days a session covered (Q184 a).
 *
 * unit "days": days count the start day, so `amount` days end on
 * start + (amount - 1); `amount` is a whole number, 1 or more; pastMidnight has
 * no effect. unit "hours": `amount` > 0, and the end is
 * start + floor(amount / 24) + (pastMidnight ? 1 : 0) days. Start must be a
 * day-precision date.
 */
export function sessionRange(defn, start, amount, unit, pastMidnight = false) {
  if (norm(start).precision !== "day") {
    throw new CalendarError("a session starts on an exact day");
  }
  validateDate(defn, start);
  let extra;
  if (unit === "days") {
    if (!isInt(amount) || amount < 1) {
      throw new CalendarError("days covered must be a whole number, 1 or more");
    }
    extra = amount - 1;
  } else if (unit === "hours") {
    if (typeof amount !== "number" || !(amount > 0)) {
      throw new CalendarError("hours covered must be more than 0");
    }
    extra = Math.floor(amount / 24) + (pastMidnight ? 1 : 0);
  } else {
    throw new CalendarError("the unit is 'hours' or 'days'");
  }
  const s = norm(start);
  s.about = false;
  return [s, addDays(defn, s, extra)];
}

const isOutside = (e) => kindOf(e) !== "month" && Boolean(e.outside_week);

function outsideBeforeA(defn, a) {
  let total = 0;
  for (const e of defn.months) {
    if (!isOutside(e)) continue;
    if (e.kind === "festival") total += (a - 1) * e.days;
    else {
      const rules = rulesOf(e);
      total += (leapBefore(rules, a) - leapBefore(rules, 1)) * e.days;
    }
  }
  return total;
}

/**
 * [index, name or null] of the weekday, or null for an outside-week day.
 * Festival and leap entries with `outside_week` have no weekday and the week
 * count skips them; every other day counts. `week.offset` is the weekday index
 * of the first in-week day at or after day zero. Month and year precision use
 * their first day.
 */
export function weekday(defn, date) {
  validateDate(defn, date);
  const dt = norm(date);
  const present = entriesInYear(defn, dt.y);
  const target = dt.precision === "year" ? present[0][0] : dt.m;
  if (isOutside(defn.months[target])) return null;
  const a = astro(dt.y);
  let pos = daysBeforeA(defn, a) - outsideBeforeA(defn, a);
  for (const [i, e] of present) {
    if (i === target) break;
    if (!isOutside(e)) pos += e.days;
  }
  if (dt.precision === "day") pos += dt.d - 1;
  const week = defn.week || { length: 7, names: null, offset: 0 };
  const idx = mod(pos + (week.offset || 0), week.length);
  return [idx, week.names ? week.names[idx] : null];
}

/** Each moon's { name, phase, fraction } on `date`; 0 is new, 0.5 full. */
export function moonPhases(defn, date) {
  const n = toSort(defn, date);
  return (defn.moons || []).map((moon) => {
    const anchor = toSort(defn, moon.full_on);
    const t = (n - anchor) / moon.cycle_days;
    let f = t - Math.floor(t) + 0.5;
    if (f >= 1) f -= 1;
    const idx = mod(Math.floor(f * 8 + 0.5), 8);
    return { name: moon.name, phase: MOON_PHASES[idx], fraction: f };
  });
}

function yearText(defn, y) {
  const era = defn.era || {};
  return y > 0
    ? `${y} ${era.label || ""}`.trim()
    : `${-y} ${era.before_label || ""}`.trim();
}

// ["day", month name, day, month index] or ["named", name, null, index].
function reading(defn, dt) {
  const entry = defn.months[dt.m];
  const kind = kindOf(entry);
  if (kind === "month") return ["day", entry.name, dt.d, dt.m];
  const ra = entry.reads_as;
  if (kind === "leap" && ra) {
    return ["day", defn.months[ra.month_index].name, ra.day, ra.month_index];
  }
  return ["named", entry.name, null, dt.m];
}

const orderOf = (defn) => (defn.format && defn.format.order) || "dmy";

function dayText(defn, kind, name, day) {
  if (kind === "named") return name;
  return orderOf(defn) === "mdy" ? `${name} ${day}` : `${day} ${name}`;
}

/**
 * How a date reads: "15 Mirtul, 1492 DR", "Mirtul 1492 DR" (month), "1492 DR"
 * (year), "Midsummer, 1492 DR" (a festival or leap day by its own name),
 * "200 before DR", and "about 800 DR" when approximate.
 */
export function formatDate(defn, date) {
  validateDate(defn, date);
  const dt = norm(date);
  const year = yearText(defn, dt.y);
  let text;
  if (dt.precision === "year") {
    text = year;
  } else {
    const [kind, name, day] = reading(defn, dt);
    if (dt.precision === "month") {
      text = kind === "named" ? `${name}, ${year}` : `${name} ${year}`;
    } else {
      text = `${dayText(defn, kind, name, day)}, ${year}`;
    }
  }
  return dt.about ? `about ${text}` : text;
}

/**
 * How a session's range reads: "3–5 Mirtul, 1492 DR" (en dash), across months
 * "30 Mirtul – 2 Kythorn, 1492 DR", across years both in full, one date when
 * start and end are the same day.
 */
export function formatRange(defn, start, end) {
  validateDate(defn, start);
  validateDate(defn, end);
  const s = norm(start);
  const e = norm(end);
  if (s.y === e.y && s.m === e.m && s.d === e.d && s.precision === e.precision) {
    return formatDate(defn, start);
  }
  if (s.precision !== "day" || e.precision !== "day" || s.y !== e.y) {
    return `${formatDate(defn, start)} – ${formatDate(defn, end)}`;
  }
  const year = yearText(defn, s.y);
  const [k1, n1, d1, mi1] = reading(defn, s);
  const [k2, n2, d2, mi2] = reading(defn, e);
  if (k1 === "day" && k2 === "day" && mi1 === mi2) {
    return orderOf(defn) === "mdy"
      ? `${n1} ${d1}–${d2}, ${year}`
      : `${d1}–${d2} ${n1}, ${year}`;
  }
  return `${dayText(defn, k1, n1, d1)} – ${dayText(defn, k2, n2, d2)}, ${year}`;
}

const identOf = (e, i) => e.id || `#${i}`;

// Old entry position -> new position, matched by entry id (null = gone).
function deriveRemap(oldDefn, newDefn) {
  const where = new Map(newDefn.months.map((e, i) => [identOf(e, i), i]));
  return new Map(
    oldDefn.months.map((e, i) => [i, where.has(identOf(e, i)) ? where.get(identOf(e, i)) : null]),
  );
}

/**
 * The dates with `m` rewritten for the entries' new positions, matched by
 * entry id, so inserting, removing or reordering entries keeps every date on
 * the day it names. Throws for a date on an entry the new definition no longer
 * has. Year-precision dates do not depend on `m`. The input is not modified.
 */
export function remapDates(oldDefn, newDefn, dates) {
  const mapping = deriveRemap(oldDefn, newDefn);
  return dates.map((date) => {
    const out = { ...date };
    if (norm(date).precision !== "year") {
      const m = norm(date).m;
      if (!mapping.has(m)) throw new CalendarError(`there is no month number ${m}`);
      if (mapping.get(m) === null) {
        throw new CalendarError("the month or day it falls on was removed");
      }
      out.m = mapping.get(m);
    }
    return out;
  });
}

/**
 * What changing the calendar would do to the stored dates (C6): { invalid,
 * reasons, moved }. `invalid` are the dates that no longer exist (the save is
 * refused), `moved` counts valid dates whose sort number changes. Entries are
 * matched by id (see remapDates), so a date follows its entry.
 */
export function checkChange(oldDefn, newDefn, datesInUse) {
  const mapping = deriveRemap(oldDefn, newDefn);
  const invalid = [];
  const reasons = [];
  let moved = 0;
  for (const date of datesInUse) {
    const dt = norm(date);
    let oldSort = null;
    try {
      oldSort = toSort(oldDefn, dt);
    } catch (err) {
      if (!(err instanceof CalendarError)) throw err;
    }
    const newDt = { ...dt };
    if (dt.precision !== "year" && mapping.has(dt.m)) {
      if (mapping.get(dt.m) === null) {
        invalid.push(date);
        reasons.push("the month or day it falls on was removed");
        continue;
      }
      newDt.m = mapping.get(dt.m);
    }
    let newSort;
    try {
      newSort = toSort(newDefn, newDt);
    } catch (err) {
      if (!(err instanceof CalendarError)) throw err;
      invalid.push(date);
      reasons.push(err.message);
      continue;
    }
    if (oldSort !== null && oldSort !== newSort) moved += 1;
  }
  return { invalid, reasons, moved };
}

/**
 * The sort position for a named age between two neighbours (Q187 b): the
 * midpoint. null means no neighbour on that side: sortB - 1 before the first
 * item, sortA + 1 after the last, 0 with none. Refuses sortA > sortB; equal
 * neighbours return that position (no room: the caller renumbers).
 */
export function namedAgeBetween(sortA, sortB) {
  if (sortA == null && sortB == null) return 0;
  if (sortA == null) return sortB - 1;
  if (sortB == null) return sortA + 1;
  if (sortA > sortB) {
    throw new CalendarError("the age goes after the earlier item, before the later one");
  }
  return (sortA + sortB) / 2;
}
