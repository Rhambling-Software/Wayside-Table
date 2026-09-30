// Showing dice the server rolled (lane 11, #737; D85). The browser never
// rolls: generators (4d6 drop lowest, an HP roll at level up) are rolled by
// `app/sheets/dice.py` on the server and the sheet keeps the record. This
// module reads that record — and a generator's dice notation — for display:
// the lane-0 `Dice` component takes `{dice: [{sides, value, dropped}], total}`.
//
// A kept roll record, as `dice.roll()` returns it:
//
//   { expr: "4d6kh3", resolved: "4d6kh3", total: 13,
//     terms: [ { op: "+", kind: "dice", notation: "4d6kh3", total: 13,
//                dice: [{value: 5, dropped: false}, {value: 1, dropped: true}, …] },
//              { op: "+", kind: "number", value: 2 } ] }
//
// Every reader here is total: a record that is not that shape gives `null`,
// never a throw, so a malformed stored roll cannot break the sheet page.

// The dice grammar (dice.py): after @paths are numbers,
//   expr := term ( ("+" | "-" | "*") term )*
//   term := INT? "d" INT ( ("kh" | "kl" | "dh" | "dl") INT )?  |  "-"? INT
export const MAX_DICE = 100;
export const MAX_SIDES = 1000;

const NOTATION = /^([0-9]*)d([0-9]+)(?:(kh|kl|dh|dl)([0-9]+))?$/;
const TOKEN = /\s*(?:([0-9]*d[0-9]+(?:(?:kh|kl|dh|dl)[0-9]+)?)|([0-9]+)|([-+*]))/y;
const PATH = /@[A-Za-z0-9_$.]+(?:\[\*\][A-Za-z0-9_$.]*)*/g;

/** One dice term's notation (`"4d6kh3"`, `"d20"`) -> `{count, sides, keep,
 * keepN}`, or null. `keep` is `"kh" | "kl" | "dh" | "dl" | null`. */
export function parseNotation(notation) {
  if (typeof notation !== "string") return null;
  const m = NOTATION.exec(notation);
  if (!m) return null;
  return {
    count: m[1] ? Number(m[1]) : 1,
    sides: Number(m[2]),
    keep: m[3] || null,
    keepN: m[4] !== undefined ? Number(m[4]) : null,
  };
}

function isInt(value) {
  return typeof value === "number" && Number.isInteger(value);
}

/**
 * A kept roll record -> what the sheet shows, or null when it is not one.
 *
 * Returns `{expr, resolved, total, groups, dice}`: `groups` is one entry per
 * term in order (`{op, kind: "dice", notation, count, sides, keep, keepN,
 * dice: [{sides, value, dropped}], total}` or `{op, kind: "number", value}`),
 * and `dice` is every die of every group, flat, ready for `<Dice>`.
 */
export function readRoll(record) {
  if (record === null || typeof record !== "object" || Array.isArray(record)) return null;
  if (!Array.isArray(record.terms) || !isInt(record.total)) return null;
  const groups = [];
  const dice = [];
  for (const term of record.terms) {
    if (term === null || typeof term !== "object") return null;
    const op = term.op === "-" || term.op === "*" ? term.op : "+";
    if (term.kind === "number") {
      if (!isInt(term.value)) return null;
      groups.push({ op, kind: "number", value: term.value });
      continue;
    }
    if (term.kind !== "dice" || !Array.isArray(term.dice)) return null;
    const parsed = parseNotation(term.notation);
    if (!parsed) return null;
    const own = [];
    for (const die of term.dice) {
      if (die === null || typeof die !== "object" || !isInt(die.value)) return null;
      own.push({ sides: parsed.sides, value: die.value, dropped: die.dropped === true });
    }
    const kept = own.filter((d) => !d.dropped).reduce((sum, d) => sum + d.value, 0);
    groups.push({
      op,
      kind: "dice",
      notation: term.notation,
      ...parsed,
      dice: own,
      total: isInt(term.total) ? term.total : kept,
    });
    dice.push(...own);
  }
  return {
    expr: typeof record.expr === "string" ? record.expr : "",
    resolved: typeof record.resolved === "string" ? record.resolved : "",
    total: record.total,
    groups,
    dice,
  };
}

/** The props for the lane-0 `<Dice>` component, or null. */
export function diceProps(record) {
  const roll = readRoll(record);
  return roll ? { dice: roll.dice, total: roll.total } : null;
}

/** A one-line reading of a roll for an accessible name or a history line:
 * "4d6kh3: 5, 4, 3, 1 dropped = 12". Dropped dice are named as dropped. */
export function describeRoll(record) {
  const roll = readRoll(record);
  if (!roll) return "";
  const parts = roll.groups.map((g, i) => {
    const lead = i === 0 ? (g.op === "-" ? "- " : "") : ` ${g.op} `;
    if (g.kind === "number") return `${lead}${g.value}`;
    const faces = g.dice.map((d) => (d.dropped ? `${d.value} dropped` : String(d.value))).join(", ");
    return `${lead}${g.notation} (${faces})`;
  });
  return `${parts.join("")} = ${roll.total}`;
}

/**
 * Parse a generator's dice expression for display — what will be rolled,
 * not a roll. Each `@path` becomes `resolve(path)` rounded half away from
 * zero (a non-number is 0), as the server substitutes before rolling; with
 * no `resolve` every path is 1, which is how the server's `validate` checks
 * a generator (so `1d@class.hit_die` is well-formed).
 *
 * Returns `{ok: true, terms: [{op, kind: "dice", notation, count, sides,
 * keep, keepN} | {op, kind: "number", value}]}` or `{ok: false, message,
 * at}` — the same acceptance as `dice.py`'s `parse` (so a generator the
 * server would refuse is refused here too).
 */
export function parseDice(expr, resolve = null) {
  if (typeof expr !== "string") return { ok: false, message: "empty dice expression", at: 0 };
  const text = expr.replace(PATH, (m) => {
    let value = resolve ? resolve(m.slice(1)) : 1;
    if (value === true) value = 1;
    if (typeof value !== "number" || !Number.isFinite(value)) value = 0;
    const r = Math.sign(value) * Math.floor(Math.abs(value) + 0.5);
    // Python's str(int(x)): digits at any size, never an exponent.
    return r === 0 ? "0" : BigInt(r).toString();
  });
  const tokens = [];
  let i = 0;
  while (i < text.length) {
    if (/\s/.test(text[i])) {
      i += 1;
      continue;
    }
    TOKEN.lastIndex = i;
    const m = TOKEN.exec(text);
    if (!m || TOKEN.lastIndex === i) return { ok: false, message: `unexpected '${text[i]}'`, at: i };
    const value = m[1] ?? m[2] ?? m[3];
    const kind = m[1] !== undefined ? "dice" : m[2] !== undefined ? "int" : "op";
    tokens.push([kind, value, TOKEN.lastIndex - value.length]);
    i = TOKEN.lastIndex;
  }
  if (!tokens.length) return { ok: false, message: "empty dice expression", at: 0 };
  const terms = [];
  let k = 0;
  let op = "+";
  for (;;) {
    let negative = false;
    if (k < tokens.length && tokens[k][0] === "op" && tokens[k][1] === "-") {
      negative = true;
      k += 1;
    }
    if (k >= tokens.length) return { ok: false, message: "expected a number or dice", at: text.length };
    const [kind, value, at] = tokens[k];
    if (kind === "int") {
      terms.push({ op, kind: "number", value: negative ? -Number(value) : Number(value) });
    } else if (kind === "dice" && !negative) {
      const parsed = parseNotation(value);
      if (parsed.count < 1 || parsed.count > MAX_DICE) {
        return { ok: false, message: `between 1 and ${MAX_DICE} dice`, at };
      }
      if (parsed.sides < 1 || parsed.sides > MAX_SIDES) {
        return { ok: false, message: `a die has between 1 and ${MAX_SIDES} sides`, at };
      }
      if (parsed.keepN !== null && parsed.keepN > parsed.count) {
        return { ok: false, message: `cannot keep or drop ${parsed.keepN} of ${parsed.count} dice`, at };
      }
      terms.push({ op, kind: "dice", notation: value, ...parsed });
    } else {
      return { ok: false, message: "expected a number or dice", at };
    }
    k += 1;
    if (k >= tokens.length) return { ok: true, terms };
    const [nextKind, nextValue, nextAt] = tokens[k];
    if (nextKind !== "op") return { ok: false, message: `expected +, - or * before '${nextValue}'`, at: nextAt };
    op = nextValue;
    k += 1;
  }
}
