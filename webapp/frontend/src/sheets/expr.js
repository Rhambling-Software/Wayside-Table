// The sheet expression language in the browser (lane 11, #737; build
// contract §3.4). One grammar, two implementations: this module and the
// server's `app/sheets/expr.py` must agree on every case under
// `webapp/backend/app/sheets/conformance/expr/` — `conformance.test.js` runs
// them all. No `eval`, no regular expressions turned into code, no
// dependency; evaluation is total (an expression that parsed never throws
// while being evaluated).
//
// Grammar (precedence low to high; binary operators left-associative;
// comparison non-associative):
//
//   expr    := or
//   or      := and ( "or" and )*
//   and     := not ( "and" not )*
//   not     := "not" not | cmp
//   cmp     := add ( ("=="|"!="|"<"|"<="|">"|">=") add )?
//   add     := mul ( ("+"|"-") mul )*
//   mul     := unary ( ("*"|"/"|"%") unary )*
//   unary   := ("-"|"+") unary | primary
//   primary := NUMBER | STRING | "true" | "false" | "null" | PATH | LOCAL
//            | IDENT "(" [ expr ( "," expr )* ] ")" | "(" expr ")"
//
// The places JavaScript differs from Python and this file compensates:
//   - `%` is floored with the formula `a - b*floor(a/b)`, never JS `%`.
//   - `round` is `sign(x)*floor(abs(x)+0.5)`, never `Math.round`.
//   - Offsets and the 2,000-character limit count code points (Python's
//     `len`), not UTF-16 units; the source is split into code points first.
//   - Strings compare by code point, not by UTF-16 unit.
//   - Integers print without an exponent at any size (BigInt digits).
//   - Objects are read by own property only, so `@constructor` is null.
//   - `-0` never leaves `normalise`.

export const MAX_LENGTH = 2000;
export const MAX_DEPTH = 64;

export const STAR = "[*]";
export const LOCAL_NAMES = ["row", "entry", "it"];
export const ALL_LOCALS = Object.freeze(new Set(LOCAL_NAMES));
const NO_LOCALS = Object.freeze(new Set());
const KEYWORDS = new Set(["and", "or", "not", "true", "false", "null"]);
const COMPARISONS = new Set(["==", "!=", "<", "<=", ">", ">="]);

// The compile-time error codes (contract §3.4). The first six can come out
// of this module; the rest are the definition validator's (server side).
export const ERROR_CODES = [
  "parse",
  "unknown_function",
  "arity",
  "dice_not_allowed",
  "bad_path",
  "not_a_rank",
  "unknown_table",
  "unknown_path",
  "cycle",
  "derivation_terms",
];

// name -> [fewest arguments, most arguments or null for "any number"]
export const FUNCTIONS = {
  floor: [1, 1],
  ceil: [1, 1],
  abs: [1, 1],
  round: [1, 1],
  min: [1, null],
  max: [1, null],
  clamp: [3, 3],
  if: [3, 3],
  lookup: [2, 3],
  step: [2, 2],
  rank: [1, 2],
  rank_name: [1, 2],
  sum: [1, 2],
  count: [1, 2],
  any: [2, 2],
  all: [2, 2],
  has: [2, 2],
  concat: [1, null],
  str: [1, 1],
  without_suffix: [2, 2],
  signed: [1, 1],
  first: [1, 1],
  last: [1, 1],
  join: [1, 2],
};
// The second argument of these is evaluated once per list element, with
// `it`, `row` and `entry` bound to that element.
const BINDING_FUNCTIONS = new Set(["sum", "count", "any", "all"]);

const ESCAPES = { "\\": "\\", '"': '"', "'": "'", n: "\n" };
const WHITESPACE = new Set([" ", "\t", "\r", "\n"]);

export class ExprError extends Error {
  constructor(code, message, at = 0, path = null) {
    super(message);
    this.name = "ExprError";
    this.code = code;
    this.at = at;
    this.path = path;
  }

  toJSON() {
    return { code: this.code, message: this.message, at: this.at, path: this.path };
  }
}

// ── Plain-data helpers ──────────────────────────────────────────────────────

const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);

/** A JSON object (Python's Mapping): not null, not an array. */
export function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** `obj.get(key)`: an own property, else null (never the prototype's). */
export function own(obj, key) {
  if (obj === null || typeof obj !== "object" || Array.isArray(obj)) return null;
  if (!hasOwn(obj, key)) return null;
  const v = obj[key];
  return v === undefined ? null : v;
}

/** `key in obj` for a Mapping. */
export function ownHas(obj, key) {
  return isObject(obj) && hasOwn(obj, key);
}

// ── Numbers, strings, truth ─────────────────────────────────────────────────

/** A number, not a boolean. */
export function isNumber(value) {
  return typeof value === "number";
}

/** The arithmetic coercion: number -> itself, true/false -> 1/0, everything
 * else (null, string, list, object) -> 0. */
export function toNumber(value) {
  if (value === true) return 1;
  if (typeof value === "number") return value;
  return 0;
}

/** An arithmetic result that is not finite (overflow) becomes null. */
export function finite(value) {
  return Number.isFinite(value) ? value : null;
}

function copysign(magnitude, sign) {
  return sign < 0 || Object.is(sign, -0) ? -magnitude : magnitude;
}

/** `sign(x) * floor(abs(x) + 0.5)` — never banker's rounding, never
 * `Math.round` (which rounds -0.5 to -0). */
export function roundHalfAway(x) {
  if (!Number.isFinite(x)) return x;
  return copysign(Math.floor(Math.abs(x) + 0.5), x);
}

/** `a - b * floor(a / b)`; `a % 0` is 0. */
export function flooredMod(a, b) {
  if (b === 0) return 0;
  const q = a / b;
  if (!Number.isFinite(q)) return null;
  return finite(a - b * Math.floor(q));
}

function round6(x) {
  return copysign(Math.floor(Math.abs(x) * 1e6 + 0.5), x) / 1e6;
}

/** Output normalisation: an integral number stays integral (never -0), any
 * other number is rounded half away from zero to 6 decimals, a non-finite
 * number becomes null; lists and objects are normalised element-wise. */
export function normalise(value) {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean" || typeof value === "string") return value;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return null;
    if (value === Math.floor(value)) return value === 0 ? 0 : value;
    const r = round6(value);
    if (r === Math.floor(r)) return r === 0 ? 0 : r;
    return r;
  }
  if (Array.isArray(value)) return value.map(normalise);
  if (typeof value === "object") {
    const out = {};
    for (const k of Object.keys(value)) out[k] = normalise(value[k]);
    return out;
  }
  return null;
}

/** How a number becomes text (`str`, `concat`, lookup keys): integral ->
 * digits with no point; otherwise rounded to 6 decimals with trailing zeros
 * dropped. Never exponent notation. */
export function formatNumber(x) {
  const n = normalise(typeof x === "number" ? x : toNumber(x));
  if (n === null) return "";
  if (Number.isInteger(n)) {
    // Past 2^53 String() prints the shortest round-trip digits (and past
    // 1e21 an exponent); BigInt prints the exact integer the double holds,
    // which is what Python's str(int(x)) prints.
    return Number.isSafeInteger(n) ? String(n) : BigInt(n).toString();
  }
  return n.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
}

/** The string coercion: null -> "", booleans -> "true"/"false", numbers per
 * `formatNumber`, lists and objects -> "". */
export function toText(value) {
  if (value === null || value === undefined) return "";
  if (value === true) return "true";
  if (value === false) return "false";
  if (typeof value === "string") return value;
  if (typeof value === "number") return formatNumber(value);
  return "";
}

/** false, null, 0 and "" are false; everything else (including empty lists
 * and objects) is true. */
export function truthy(value) {
  if (value === null || value === undefined || value === false) return false;
  if (typeof value === "string") return value !== "";
  if (typeof value === "number") return value !== 0;
  return true;
}

function kindOf(value) {
  if (value === null || value === undefined) return "null";
  if (typeof value === "boolean") return "bool";
  if (typeof value === "number") return "num";
  if (typeof value === "string") return "str";
  if (Array.isArray(value)) return "list";
  return "obj";
}

/** Compare two strings by Unicode code point (Python's order), not by UTF-16
 * unit: an astral character sorts after U+E000–U+FFFF. */
export function compareCodePoints(a, b) {
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    const x = a.codePointAt(i);
    const y = b.codePointAt(j);
    if (x !== y) return x < y ? -1 : 1;
    i += x > 0xffff ? 2 : 1;
    j += y > 0xffff ? 2 : 1;
  }
  if (i < a.length) return 1;
  if (j < b.length) return -1;
  return 0;
}

/** Comparison: any null side -> false (`!=` too); different types -> false;
 * numbers numerically; strings by code point; booleans support only
 * `==`/`!=`; lists and objects never compare. */
export function compare(op, a, b) {
  const ka = kindOf(a);
  const kb = kindOf(b);
  if (ka === "null" || kb === "null" || ka !== kb) return false;
  if (ka === "bool") {
    if (op === "==") return a === b;
    if (op === "!=") return a !== b;
    return false;
  }
  let c;
  if (ka === "num") {
    if (op === "==") return a === b;
    if (op === "!=") return a !== b;
    if (op === "<") return a < b;
    if (op === "<=") return a <= b;
    if (op === ">") return a > b;
    return a >= b;
  }
  if (ka === "str") c = compareCodePoints(a, b);
  else return false;
  if (op === "==") return c === 0;
  if (op === "!=") return c !== 0;
  if (op === "<") return c < 0;
  if (op === "<=") return c <= 0;
  if (op === ">") return c > 0;
  return c >= 0;
}

/** A table key: numbers via `formatNumber` (so 2 and 2.0 are "2"), strings
 * as they are, booleans "true"/"false", anything else none. */
export function lookupKey(value) {
  if (value === null || value === undefined || typeof value === "object") return null;
  return toText(value);
}

const ASCII_DIGITS = /^[0-9]+$/;

function nav(value, seg) {
  if (isObject(value)) return own(value, seg);
  if (Array.isArray(value) && ASCII_DIGITS.test(seg)) {
    const i = Number(seg);
    return i < value.length ? (value[i] === undefined ? null : value[i]) : null;
  }
  return null;
}

/** The locals for one list element: `it` is the element; for an entries row
 * (an object with both `fields` and `entry`) `row` is its sheet-owned
 * `fields` and `entry` its effective entry fields; for any other object
 * `row` is the object and `entry` null. */
export function bindElement(element) {
  if (isObject(element)) {
    if (hasOwn(element, "fields") && hasOwn(element, "entry")) {
      return { it: element, row: own(element, "fields"), entry: own(element, "entry") };
    }
    return { it: element, row: element, entry: null };
  }
  return { it: element === undefined ? null : element, row: null, entry: null };
}

/** A list argument: a list as it is, null as empty, anything else as a
 * one-element list. */
export function asList(value) {
  if (Array.isArray(value)) return value;
  if (value === null || value === undefined) return [];
  return [value];
}

// ── Repeat templates ────────────────────────────────────────────────────────

/** What `$`, `$label` and `$<param>` mean inside one key of a `repeat`
 * group. Substituted at compile time. */
export class RepeatBinding {
  constructor(key, label = null, params = null) {
    this.key = key;
    this.label = label !== null && label !== undefined ? label : key;
    this.params = isObject(params) ? params : {};
  }

  lookup(name) {
    if (name === "") return this.key;
    if (name === "label") return this.label;
    if (hasOwn(this.params, name)) return toText(this.params[name]);
    return null;
  }
}

/** Text (labels, hints, selectors) inside a repeat template: `$`, `$label`
 * and `$<param>` are replaced; an unknown `$name` is left. */
export function substituteText(text, binding) {
  if (!binding || !text.includes("$")) return text;
  return text.replace(/\$([A-Za-z_][A-Za-z0-9_]*)?/g, (whole, name) => {
    const found = binding.lookup(name || "");
    return found === null ? whole : found;
  });
}

// ── Lexer ───────────────────────────────────────────────────────────────────

const isDigit = (c) => c !== undefined && c >= "0" && c <= "9";
const isIdentStart = (c) =>
  c !== undefined && ((c >= "A" && c <= "Z") || (c >= "a" && c <= "z") || c === "_");
const isIdentChar = (c) => isIdentStart(c) || isDigit(c);

function scanIdent(chars, i) {
  let j = i;
  while (j < chars.length && isIdentChar(chars[j])) j += 1;
  return j;
}

function scanDigits(chars, i) {
  let j = i;
  while (j < chars.length && isDigit(chars[j])) j += 1;
  return j;
}

// `[0-9]+(\.[0-9]+)?` at i (chars[i] is a digit); the end offset.
function scanNumber(chars, i) {
  let j = scanDigits(chars, i);
  if (chars[j] === "." && isDigit(chars[j + 1])) j = scanDigits(chars, j + 1);
  return j;
}

// `d[0-9]+((kh|kl|dh|dl)[0-9]+)?` at i: the end offset or -1.
function scanDice(chars, i) {
  if (chars[i] !== "d" || !isDigit(chars[i + 1])) return -1;
  let j = scanDigits(chars, i + 1);
  const two = (chars[j] || "") + (chars[j + 1] || "");
  if ((two === "kh" || two === "kl" || two === "dh" || two === "dl") && isDigit(chars[j + 2])) {
    j = scanDigits(chars, j + 2);
  }
  return j;
}

function isDiceIdent(word) {
  const chars = Array.from(word);
  return scanDice(chars, 0) === chars.length;
}

// One path segment at `start`: `$ident` | `$` | ident | digits, in that
// order (the first alternative that matches). [text, end] or null.
function scanSeg(chars, start, binding) {
  const c = chars[start];
  let text;
  let end;
  if (c === "$") {
    end = isIdentStart(chars[start + 1]) ? scanIdent(chars, start + 1) : start + 1;
    text = chars.slice(start, end).join("");
    if (!binding) {
      throw new ExprError("bad_path", `'${text}' only means something inside a repeat group`, start);
    }
    const found = binding.lookup(text.slice(1));
    if (found === null) {
      throw new ExprError("bad_path", `the repeat group has no parameter '${text}'`, start);
    }
    return [found, end];
  }
  if (isIdentStart(c)) end = scanIdent(chars, start);
  else if (isDigit(c)) end = scanDigits(chars, start);
  else return null;
  return [chars.slice(start, end).join(""), end];
}

function describe(tok) {
  if (tok.kind === "EOF") return "the end";
  if (tok.kind === "STR") return "a string";
  if (tok.kind === "PATH" || tok.kind === "LOCAL") return "a path";
  if (tok.kind === "NUM") return `'${formatNumber(tok.value)}'`;
  return `'${tok.value}'`;
}

/** Tokenize the whole source (an array of code points) before parsing, so
 * a lexical error wins over an earlier grammar error. */
function tokenize(chars, binding) {
  const tokens = [];
  const n = chars.length;
  let i = 0;
  while (i < n) {
    const c = chars[i];
    if (WHITESPACE.has(c)) {
      i += 1;
      continue;
    }
    if (isDigit(c)) {
      const j = scanNumber(chars, i);
      if (scanDice(chars, j) >= 0) {
        throw new ExprError("dice_not_allowed", "dice are rolled only by generators", i);
      }
      tokens.push({ kind: "NUM", value: Number(chars.slice(i, j).join("")), at: i, end: j });
      i = j;
      continue;
    }
    if (c === '"' || c === "'") {
      let j = i + 1;
      let buf = "";
      for (;;) {
        if (j >= n) throw new ExprError("parse", "the string is never closed", i);
        const ch = chars[j];
        if (ch === c) {
          j += 1;
          break;
        }
        if (ch === "\\") {
          if (j + 1 >= n) throw new ExprError("parse", "the string is never closed", i);
          const esc = chars[j + 1];
          if (!hasOwn(ESCAPES, esc)) throw new ExprError("parse", `unknown escape '\\${esc}'`, j);
          buf += ESCAPES[esc];
          j += 2;
          continue;
        }
        buf += ch;
        j += 1;
      }
      tokens.push({ kind: "STR", value: buf, at: i, end: j });
      i = j;
      continue;
    }
    if (c === "@") {
      const first = scanSeg(chars, i + 1, binding);
      if (first === null) throw new ExprError("parse", "expected a name after '@'", i + 1);
      const segs = [first[0]];
      let j = first[1];
      while (j < n) {
        if (chars[j] === ".") {
          const next = scanSeg(chars, j + 1, binding);
          if (next === null) throw new ExprError("parse", "expected a name after '.'", j + 1);
          segs.push(next[0]);
          j = next[1];
        } else if (chars[j] === "[" && chars[j + 1] === "*" && chars[j + 2] === "]") {
          segs.push(STAR);
          j += 3;
        } else if (chars[j] === "[") {
          throw new ExprError("parse", "only '[*]' may follow a path", j);
        } else {
          break;
        }
      }
      tokens.push({ kind: "PATH", value: segs, at: i, end: j });
      i = j;
      continue;
    }
    if (isIdentStart(c)) {
      let j = scanIdent(chars, i);
      const name = chars.slice(i, j).join("");
      if (LOCAL_NAMES.includes(name)) {
        const segs = [];
        while (j < n && chars[j] === ".") {
          const next = scanSeg(chars, j + 1, binding);
          if (next === null) throw new ExprError("parse", "expected a name after '.'", j + 1);
          segs.push(next[0]);
          j = next[1];
        }
        tokens.push({ kind: "LOCAL", value: [name, segs], at: i, end: j });
      } else {
        tokens.push({ kind: "IDENT", value: name, at: i, end: j });
      }
      i = j;
      continue;
    }
    const two = c + (chars[i + 1] || "");
    if (two === "==" || two === "!=" || two === "<=" || two === ">=") {
      tokens.push({ kind: "OP", value: two, at: i, end: i + 2 });
      i += 2;
      continue;
    }
    if ("+-*/%(),<>".includes(c)) {
      tokens.push({ kind: "OP", value: c, at: i, end: i + 1 });
      i += 1;
      continue;
    }
    throw new ExprError("parse", `unexpected character '${c}'`, i);
  }
  tokens.push({ kind: "EOF", value: null, at: n, end: n });
  return tokens;
}

// ── AST ─────────────────────────────────────────────────────────────────────
// Nodes are plain objects: {t: "lit"|"path"|"local"|"unary"|"not"|"logic"|
// "binary"|"call", at, paren, …}.

export function renderPath(segs) {
  let out = "@";
  segs.forEach((seg, i) => {
    if (seg === STAR) out += STAR;
    else out += (i ? "." : "") + seg;
  });
  return out;
}

function pathNode(segs, at) {
  const star = segs.indexOf(STAR);
  const head = star < 0 ? segs : segs.slice(0, star);
  return { t: "path", segs, star, key: head.join("."), at, paren: false };
}

function children(node) {
  switch (node.t) {
    case "unary":
    case "not":
      return [node.operand];
    case "logic":
    case "binary":
      return [node.left, node.right];
    case "call":
      return node.args;
    default:
      return [];
  }
}

/** Every node of an AST, pre-order, left to right. */
export function walk(root) {
  const out = [];
  const stack = [root];
  while (stack.length) {
    const node = stack.pop();
    out.push(node);
    const kids = children(node);
    for (let k = kids.length - 1; k >= 0; k -= 1) stack.push(kids[k]);
  }
  return out;
}

// ── What an evaluation may cost ─────────────────────────────────────────────
// The same two limits as `app/sheets/expr.py`, which says why (#1707).

export const MAX_WORK = 200_000;
export const MAX_TEXT = 20_000;

/** Past MAX_WORK or MAX_TEXT, by an environment's own `workLeft`. What
 * evaluates (a sheet, `evaluateInContext`) catches it. */
class TooMuchWork extends Error {}

function spend(env, steps) {
  env.workLeft -= steps;
  if (env.workLeft < 0) throw new TooMuchWork();
}

function made(env, text) {
  if (text.length >= 100) {
    const characters = Array.from(text).length; // as Python counts them
    if (characters > MAX_TEXT) throw new TooMuchWork();
    spend(env, Math.floor(characters / 100));
  }
  return text;
}

// ── Evaluation ──────────────────────────────────────────────────────────────
// `env` implements get(key), rankScale(key), has(kind, slug), and carries
// `tables`, `scales`, `ext`. `loc` is the bound locals ({it,row,entry}) or
// null.

function evalPath(node, env) {
  const segs = node.segs;
  const head = segs[0];
  if (head === "tables") {
    const table = own(env.tables, segs[1]);
    if (!isObject(table)) return null;
    return own(table, segs.slice(2).join("."));
  }
  if (head === "ext") return own(env.ext, segs.slice(1).join("."));
  const base = env.get(node.key);
  if (node.star < 0) return base === undefined ? null : base;
  if (!Array.isArray(base)) return null;
  let cur = base.map((x) => (x === undefined ? null : x));
  for (let k = node.star + 1; k < segs.length; k += 1) {
    const seg = segs[k];
    spend(env, cur.length);
    if (seg === STAR) {
      const flat = [];
      for (const x of cur) if (Array.isArray(x)) flat.push(...x);
      cur = flat;
    } else {
      cur = cur.map((x) => nav(x, seg));
    }
  }
  return cur;
}

function evalLocal(node, loc) {
  let value = loc ? own(loc, node.name) : null;
  for (const seg of node.segs) value = nav(value, seg);
  return value;
}

export function binaryOp(op, a, b) {
  if (COMPARISONS.has(op)) return compare(op, a, b);
  if (op === "+" && typeof a === "string" && typeof b === "string") return a + b;
  const x = toNumber(a);
  const y = toNumber(b);
  if (op === "+") return finite(x + y);
  if (op === "-") return finite(x - y);
  if (op === "*") return finite(x * y);
  if (op === "/") return y === 0 ? 0 : finite(x / y);
  return flooredMod(x, y);
}

/** Evaluate an AST node. Never throws on data. */
export function ev(node, env, loc) {
  switch (node.t) {
    case "lit":
      return node.value;
    case "path":
      return evalPath(node, env);
    case "local":
      return evalLocal(node, loc);
    case "unary": {
      const x = toNumber(ev(node.operand, env, loc));
      return finite(node.op === "-" ? -x : x);
    }
    case "not":
      return !truthy(ev(node.operand, env, loc));
    case "logic": {
      // Walk a left-deep chain iteratively, as the Python side does.
      const spine = [];
      let cur = node;
      while (cur.t === "logic") {
        spine.push(cur);
        cur = cur.left;
      }
      spend(env, spine.length);
      let acc = truthy(ev(cur, env, loc));
      for (let k = spine.length - 1; k >= 0; k -= 1) {
        const link = spine[k];
        if (link.op === "and") acc = acc && truthy(ev(link.right, env, loc));
        else acc = acc || truthy(ev(link.right, env, loc));
      }
      return acc;
    }
    case "binary": {
      const spine = [];
      let cur = node;
      while (cur.t === "binary") {
        spine.push(cur);
        cur = cur.left;
      }
      spend(env, spine.length);
      let acc = ev(cur, env, loc);
      for (let k = spine.length - 1; k >= 0; k -= 1) {
        const link = spine[k];
        acc = binaryOp(link.op, acc, ev(link.right, env, loc));
        if (typeof acc === "string") made(env, acc);
      }
      return acc;
    }
    case "call":
      spend(env, 1);
      return CALLS[node.name](node, env, loc);
    default:
      return null;
  }
}

// ── Functions ───────────────────────────────────────────────────────────────

/** min/max arguments: list arguments are flattened one level, nulls are
 * ignored, everything else coerced to a number. */
function numbersOf(values) {
  const out = [];
  for (const v of values) {
    const items = Array.isArray(v) ? v : [v];
    for (const item of items) {
      if (item !== null && item !== undefined) out.push(toNumber(item));
    }
  }
  return out;
}

// Python's min()/max(): the first of equal values wins.
function least(nums) {
  if (!nums.length) return null;
  let best = nums[0];
  for (let k = 1; k < nums.length; k += 1) if (nums[k] < best) best = nums[k];
  return best;
}

function greatest(nums) {
  if (!nums.length) return null;
  let best = nums[0];
  for (let k = 1; k < nums.length; k += 1) if (nums[k] > best) best = nums[k];
  return best;
}

const evArgs = (call, env, loc) => call.args.map((a) => ev(a, env, loc));

function tableOf(env, call) {
  const table = own(env.tables, call.args[0].value);
  return isObject(table) ? table : null;
}

const NUMERIC_KEY = /^-?[0-9]+(?:\.[0-9]+)?$/;

function rankOrdinal(call, env, loc) {
  const arg = call.args[0];
  let scaleName;
  if (call.args.length === 2) scaleName = call.args[1].value;
  else scaleName = arg.t === "path" ? env.rankScale(arg.key) : null;
  const scale = typeof scaleName === "string" ? own(env.scales, scaleName) : null;
  if (!isObject(scale)) return [null, null];
  const value = ev(arg, env, loc);
  const names = asArray(own(scale, "names"));
  if (typeof value === "string") {
    const i = names.indexOf(value);
    return [scale, i >= 0 ? i : null];
  }
  // A non-finite number is not a rank.
  if (isNumber(value) && Number.isFinite(value) && value === Math.floor(value) && value >= 0) {
    return [scale, value];
  }
  return [scale, null];
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function perElement(call, env, loc) {
  const items = asList(ev(call.args[0], env, loc));
  spend(env, items.length);
  if (call.args.length < 2) return items.map((item) => [item, item]);
  const body = call.args[1];
  return items.map((item) => {
    const scope = { ...(loc || {}), ...bindElement(item) };
    return [item, ev(body, env, scope)];
  });
}

const CALLS = {
  floor(call, env, loc) {
    const x = toNumber(ev(call.args[0], env, loc));
    return Number.isFinite(x) ? Math.floor(x) : null;
  },
  ceil(call, env, loc) {
    const x = toNumber(ev(call.args[0], env, loc));
    return Number.isFinite(x) ? Math.ceil(x) : null;
  },
  abs(call, env, loc) {
    return finite(Math.abs(toNumber(ev(call.args[0], env, loc))));
  },
  round(call, env, loc) {
    return finite(roundHalfAway(toNumber(ev(call.args[0], env, loc))));
  },
  min(call, env, loc) {
    return least(numbersOf(evArgs(call, env, loc)));
  },
  max(call, env, loc) {
    return greatest(numbersOf(evArgs(call, env, loc)));
  },
  clamp(call, env, loc) {
    const [x, lo, hi] = evArgs(call, env, loc);
    const low = greatest(numbersOf([x, lo]));
    return least(numbersOf([low, hi]));
  },
  if(call, env, loc) {
    const [cond, then, other] = call.args;
    return truthy(ev(cond, env, loc)) ? ev(then, env, loc) : ev(other, env, loc);
  },
  lookup(call, env, loc) {
    const table = tableOf(env, call);
    const key = lookupKey(ev(call.args[1], env, loc));
    if (table !== null && key !== null && hasOwn(table, key)) return own(table, key);
    return call.args.length === 3 ? ev(call.args[2], env, loc) : null;
  },
  step(call, env, loc) {
    const table = tableOf(env, call);
    const raw = ev(call.args[1], env, loc);
    if (table === null || raw === null || raw === undefined) return null;
    const key = toNumber(raw);
    let best = null;
    let found = null;
    for (const k of Object.keys(table)) {
      if (!NUMERIC_KEY.test(k)) continue;
      const kv = Number(k);
      if (kv <= key && (best === null || kv > best)) {
        best = kv;
        found = own(table, k);
      }
    }
    return found;
  },
  rank(call, env, loc) {
    const [scale, ordinal] = rankOrdinal(call, env, loc);
    if (scale === null || ordinal === null) return null;
    const bonus = asArray(own(scale, "bonus"));
    return ordinal < bonus.length ? (bonus[ordinal] ?? null) : null;
  },
  rank_name(call, env, loc) {
    const [scale, ordinal] = rankOrdinal(call, env, loc);
    if (scale === null || ordinal === null) return null;
    const names = asArray(own(scale, "names"));
    return ordinal < names.length ? (names[ordinal] ?? null) : null;
  },
  sum(call, env, loc) {
    let total = 0;
    for (const [, v] of perElement(call, env, loc)) total += toNumber(v);
    return finite(total);
  },
  count(call, env, loc) {
    const pairs = perElement(call, env, loc);
    if (call.args.length < 2) return pairs.length;
    return pairs.filter(([, v]) => truthy(v)).length;
  },
  any(call, env, loc) {
    return perElement(call, env, loc).some(([, v]) => truthy(v));
  },
  all(call, env, loc) {
    return perElement(call, env, loc).every(([, v]) => truthy(v));
  },
  has(call, env, loc) {
    const kind = ev(call.args[0], env, loc);
    const slug = ev(call.args[1], env, loc);
    if (typeof kind !== "string" || typeof slug !== "string") return false;
    return Boolean(env.has(kind, slug));
  },
  concat(call, env, loc) {
    return made(env, call.args.map((a) => toText(ev(a, env, loc))).join(""));
  },
  str(call, env, loc) {
    return toText(ev(call.args[0], env, loc));
  },
  // The text without a closing word it already ends in (case aside), so a
  // label that adds one ("Sailing" + " Lore") does not say it twice.
  without_suffix(call, env, loc) {
    const text = toText(ev(call.args[0], env, loc));
    const suffix = toText(ev(call.args[1], env, loc));
    if (suffix && text.toLowerCase().endsWith(suffix.toLowerCase()) && text.length > suffix.length) {
      return text.slice(0, text.length - suffix.length).trimEnd();
    }
    return text;
  },
  // The first/last element of a list (null is an empty list, a non-list a
  // one-element list); null when there is none.
  first(call, env, loc) {
    const items = asList(ev(call.args[0], env, loc));
    return items.length ? (items[0] ?? null) : null;
  },
  last(call, env, loc) {
    const items = asList(ev(call.args[0], env, loc));
    return items.length ? (items[items.length - 1] ?? null) : null;
  },
  // The text of every non-null element joined by `sep` (default ", ").
  join(call, env, loc) {
    const items = asList(ev(call.args[0], env, loc));
    const sep = call.args.length === 2 ? toText(ev(call.args[1], env, loc)) : ", ";
    spend(env, items.length);
    return made(
      env,
      items
        .filter((item) => item !== null && item !== undefined)
        .map(toText)
        .join(sep),
    );
  },
  signed(call, env, loc) {
    const value = ev(call.args[0], env, loc);
    if (value === null || value === undefined) return "";
    const x = toNumber(value);
    if (!Number.isFinite(x)) return "";
    const text = formatNumber(x);
    return text.startsWith("-") ? text : `+${text}`;
  },
};

// ── Parser ──────────────────────────────────────────────────────────────────

class Parser {
  constructor(tokens, bound) {
    this.tokens = tokens;
    this.i = 0;
    this.bound = [bound];
    this.depth = 0;
  }

  peek() {
    return this.tokens[this.i];
  }

  take() {
    const tok = this.tokens[this.i];
    this.i += 1;
    return tok;
  }

  enter(at) {
    this.depth += 1;
    if (this.depth > MAX_DEPTH) throw new ExprError("parse", `nested more than ${MAX_DEPTH} deep`, at);
  }

  leave() {
    this.depth -= 1;
  }

  static isOp(tok, ...ops) {
    return tok.kind === "OP" && ops.includes(tok.value);
  }

  static isWord(tok, word) {
    return tok.kind === "IDENT" && tok.value === word;
  }

  parse() {
    const node = this.parseOr();
    const tok = this.peek();
    if (tok.kind !== "EOF") throw new ExprError("parse", `unexpected ${describe(tok)}`, tok.at);
    return node;
  }

  parseOr() {
    let left = this.parseAnd();
    while (Parser.isWord(this.peek(), "or")) {
      const tok = this.take();
      left = { t: "logic", op: "or", left, right: this.parseAnd(), at: tok.at, paren: false };
    }
    return left;
  }

  parseAnd() {
    let left = this.parseNot();
    while (Parser.isWord(this.peek(), "and")) {
      const tok = this.take();
      left = { t: "logic", op: "and", left, right: this.parseNot(), at: tok.at, paren: false };
    }
    return left;
  }

  parseNot() {
    if (Parser.isWord(this.peek(), "not")) {
      const tok = this.take();
      this.enter(tok.at);
      const operand = this.parseNot();
      this.leave();
      return { t: "not", operand, at: tok.at, paren: false };
    }
    return this.parseCmp();
  }

  parseCmp() {
    const left = this.parseAdd();
    const tok = this.peek();
    if (tok.kind === "OP" && COMPARISONS.has(tok.value)) {
      this.take();
      const node = { t: "binary", op: tok.value, left, right: this.parseAdd(), at: tok.at, paren: false };
      const next = this.peek();
      if (next.kind === "OP" && COMPARISONS.has(next.value)) {
        throw new ExprError("parse", "comparisons cannot be chained", next.at);
      }
      return node;
    }
    return left;
  }

  parseAdd() {
    let left = this.parseMul();
    while (Parser.isOp(this.peek(), "+", "-")) {
      const tok = this.take();
      left = { t: "binary", op: tok.value, left, right: this.parseMul(), at: tok.at, paren: false };
    }
    return left;
  }

  parseMul() {
    let left = this.parseUnary();
    while (Parser.isOp(this.peek(), "*", "/", "%")) {
      const tok = this.take();
      left = { t: "binary", op: tok.value, left, right: this.parseUnary(), at: tok.at, paren: false };
    }
    return left;
  }

  parseUnary() {
    const tok = this.peek();
    if (Parser.isOp(tok, "-", "+")) {
      this.take();
      this.enter(tok.at);
      const operand = this.parseUnary();
      this.leave();
      return { t: "unary", op: tok.value, operand, at: tok.at, paren: false };
    }
    return this.parsePrimary();
  }

  parsePrimary() {
    const tok = this.take();
    const kind = tok.kind;
    if (kind === "NUM" || kind === "STR") return { t: "lit", value: tok.value, at: tok.at, paren: false };
    if (kind === "PATH") return checkPath(pathNode(tok.value, tok.at));
    if (kind === "LOCAL") {
      const [name, segs] = tok.value;
      if (!this.bound[this.bound.length - 1].has(name)) {
        throw new ExprError(
          "bad_path",
          `'${name}' only means something inside a list function, a filter or a row`,
          tok.at,
        );
      }
      return { t: "local", name, segs, at: tok.at, paren: false };
    }
    if (kind === "IDENT") {
      const word = tok.value;
      if (word === "true") return { t: "lit", value: true, at: tok.at, paren: false };
      if (word === "false") return { t: "lit", value: false, at: tok.at, paren: false };
      if (word === "null") return { t: "lit", value: null, at: tok.at, paren: false };
      if (KEYWORDS.has(word)) throw new ExprError("parse", `unexpected '${word}'`, tok.at);
      if (Parser.isOp(this.peek(), "(")) return this.parseCall(tok);
      if (isDiceIdent(word)) {
        throw new ExprError("dice_not_allowed", "dice are rolled only by generators", tok.at);
      }
      throw new ExprError("parse", `unknown name '${word}' (paths start with @)`, tok.at);
    }
    if (kind === "OP" && tok.value === "(") {
      this.enter(tok.at);
      const node = this.parseOr();
      const close = this.take();
      if (!Parser.isOp(close, ")")) {
        throw new ExprError("parse", `expected ')' but found ${describe(close)}`, close.at);
      }
      this.leave();
      node.paren = true;
      return node;
    }
    if (kind === "EOF") throw new ExprError("parse", "expected a value", tok.at);
    throw new ExprError("parse", `expected a value but found ${describe(tok)}`, tok.at);
  }

  parseCall(nameTok) {
    const name = nameTok.value;
    if (!hasOwn(FUNCTIONS, name)) {
      throw new ExprError("unknown_function", `there is no function '${name}'`, nameTok.at);
    }
    this.take(); // "("
    this.enter(nameTok.at);
    const args = [];
    if (!Parser.isOp(this.peek(), ")")) {
      for (;;) {
        const binds = BINDING_FUNCTIONS.has(name) && args.length === 1;
        if (binds) this.bound.push(ALL_LOCALS);
        args.push(this.parseOr());
        if (binds) this.bound.pop();
        if (Parser.isOp(this.peek(), ",")) {
          this.take();
          continue;
        }
        break;
      }
    }
    const close = this.take();
    if (!Parser.isOp(close, ")")) {
      throw new ExprError("parse", `expected ',' or ')' but found ${describe(close)}`, close.at);
    }
    this.leave();
    const [low, high] = FUNCTIONS[name];
    if (args.length < low || (high !== null && args.length > high)) {
      let want;
      if (low === high) want = String(low);
      else if (high === null) want = `${low} or more`;
      else want = `${low} to ${high}`;
      throw new ExprError("arity", `${name}() takes ${want} arguments, not ${args.length}`, nameTok.at);
    }
    if (name === "rank" || name === "rank_name") {
      const arg = args[0];
      if (args.length === 1 && !(arg.t === "path" && arg.star < 0)) {
        throw new ExprError("not_a_rank", `${name}() takes a rank field's path`, arg.at);
      }
      if (args.length === 2 && !(args[1].t === "lit" && typeof args[1].value === "string")) {
        throw new ExprError("not_a_rank", `${name}()'s second argument names a scale`, args[1].at);
      }
    }
    if (name === "lookup" || name === "step") {
      const arg = args[0];
      if (!(arg.t === "lit" && typeof arg.value === "string")) {
        throw new ExprError("unknown_table", `${name}() names its table as a string`, arg.at);
      }
    }
    return { t: "call", name, args, at: nameTok.at, paren: false };
  }
}

function checkPath(node) {
  const segs = node.segs;
  const head = segs[0];
  if (head === "tables" && (segs.length < 3 || node.star >= 0)) {
    throw new ExprError("bad_path", "a table path is @tables.<table>.<key>", node.at);
  }
  if (head === "ext" && (segs.length < 2 || node.star >= 0)) {
    throw new ExprError("bad_path", "an ext path is @ext.<name>", node.at);
  }
  if (head === "conditions" && (segs.length !== 3 || segs[2] !== "value")) {
    throw new ExprError("bad_path", "a condition path is @conditions.<slug>.value", node.at);
  }
  if (head === "entries" && (node.star === 1 || segs.length < 2)) {
    throw new ExprError("bad_path", "an entries path is @entries.<field>[*]…", node.at);
  }
  return node;
}

// ── Compiled expressions ────────────────────────────────────────────────────

/** A parsed expression. `evaluate` never throws on data. */
export class Expr {
  constructor(src, ast, bound) {
    this.src = src;
    this.ast = ast;
    this.bound = bound;
  }

  evaluate(env, loc = null) {
    return ev(this.ast, env, loc);
  }

  walk() {
    return walk(this.ast);
  }

  paths() {
    return this.walk().filter((n) => n.t === "path");
  }

  calls(...names) {
    return this.walk().filter((n) => n.t === "call" && (!names.length || names.includes(n.name)));
  }

  /** The top-level `+`/`-` terms as [sign, node]: the terms a derivation
   * names. A parenthesised sum is one term. */
  terms() {
    const out = [];
    let node = this.ast;
    while (node.t === "binary" && (node.op === "+" || node.op === "-") && !node.paren) {
      out.push([node.op === "+" ? 1 : -1, node.right]);
      node = node.left;
    }
    out.push([1, node]);
    return out.reverse();
  }
}

/** Parse `src`; throws `ExprError` (parse, unknown_function, arity,
 * dice_not_allowed, bad_path, and the structural halves of not_a_rank and
 * unknown_table). A number or boolean compiles as its literal. */
export function compileExpr(src, { repeat = null, bound = NO_LOCALS } = {}) {
  let text = src;
  if (typeof text === "boolean") text = text ? "true" : "false";
  else if (typeof text === "number") text = formatNumber(text);
  if (typeof text !== "string") throw new ExprError("parse", "an expression is a string", 0);
  const chars = Array.from(text);
  if (chars.length > MAX_LENGTH) {
    throw new ExprError("parse", `longer than ${MAX_LENGTH} characters`, MAX_LENGTH);
  }
  const boundSet = bound instanceof Set ? bound : new Set(bound);
  const tokens = tokenize(chars, repeat);
  const ast = new Parser(tokens, boundSet).parse();
  return new Expr(text, ast, boundSet);
}

/** The name checks that need a definition (or a fixture context): tables
 * named by `lookup`/`step`/`@tables` exist, `rank(@p)` names a rank field,
 * `rank(x, "scale")` a scale. Pre-order. */
export function checkNames(expr, { tables, rankFields, scales }) {
  const out = [];
  for (const node of expr.walk()) {
    if (node.t === "path" && node.segs[0] === "tables" && !ownHas(tables, node.segs[1])) {
      out.push(new ExprError("unknown_table", `there is no table '${node.segs[1]}'`, node.at));
    } else if (node.t === "call") {
      if ((node.name === "lookup" || node.name === "step") && !ownHas(tables, node.args[0].value)) {
        out.push(
          new ExprError("unknown_table", `there is no table '${node.args[0].value}'`, node.args[0].at),
        );
      } else if (node.name === "rank" || node.name === "rank_name") {
        if (node.args.length === 2) {
          if (!ownHas(scales, node.args[1].value)) {
            out.push(
              new ExprError("not_a_rank", `there is no scale '${node.args[1].value}'`, node.args[1].at),
            );
          }
        } else if (!ownHas(rankFields, node.args[0].key)) {
          const text = renderPath(node.args[0].segs);
          out.push(new ExprError("not_a_rank", `${text} is not a rank field`, node.args[0].at, text));
        }
      }
    }
  }
  return out;
}

// ── A context for expression-level evaluation (the conformance fixtures) ───

/** The environment of an expression-level fixture: `data` is a flat map of
 * path -> value; `tables`, `scales`, `ext` as in a definition; `fields`
 * declares rank fields (`{path: {type: "rank", scale}}`); `has` lists
 * `{kind, slug}` pairs for `has()`. */
export class ContextEnv {
  constructor(context) {
    const ctx = isObject(context) ? context : {};
    const obj = (v) => (isObject(v) ? v : {});
    this.data = obj(ctx.data);
    this.tables = obj(ctx.tables);
    this.scales = obj(ctx.scales);
    this.ext = obj(ctx.ext);
    this.fields = obj(ctx.fields);
    this.hasPairs = new Set(
      asArray(ctx.has)
        .filter(isObject)
        .map((h) => JSON.stringify([own(h, "kind"), own(h, "slug")])),
    );
    this.workLeft = MAX_WORK;
  }

  get(path) {
    return own(this.data, path);
  }

  rankScale(path) {
    const spec = own(this.fields, path);
    return isObject(spec) && spec.type === "rank" ? own(spec, "scale") : null;
  }

  has(kind, slug) {
    return this.hasPairs.has(JSON.stringify([kind, slug]));
  }

  rankFields() {
    const out = {};
    for (const [p, f] of Object.entries(this.fields)) {
      if (isObject(f) && f.type === "rank") out[p] = own(f, "scale");
    }
    return out;
  }
}

/** Compile and evaluate one expression the way an expression fixture does;
 * throws the first `ExprError` (compile errors, then name checks in
 * pre-order). The result is normalised; null past the limits on work and text. */
export function evaluateInContext(src, context = null) {
  const ctx = isObject(context) ? context : {};
  const env = new ContextEnv(ctx);
  const repeat = ctx.repeat;
  const binding = isObject(repeat)
    ? new RepeatBinding(own(repeat, "key"), own(repeat, "label"), own(repeat, "params"))
    : null;
  const locals = isObject(ctx.locals) ? ctx.locals : null;
  const bound = new Set(Object.keys(locals || {}).filter((k) => ALL_LOCALS.has(k)));
  const expr = compileExpr(src, { repeat: binding, bound });
  const problems = checkNames(expr, { tables: env.tables, rankFields: env.rankFields(), scales: env.scales });
  if (problems.length) throw problems[0];
  try {
    return normalise(expr.evaluate(env, locals ? { ...locals } : null));
  } catch (e) {
    if (e instanceof TooMuchWork) return null;
    throw e;
  }
}
