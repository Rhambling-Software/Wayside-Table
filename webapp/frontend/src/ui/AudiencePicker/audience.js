/**
 * Who can see something, in words (#593; the drawing's `audText`, `audPhrase`
 * and `audMenu`, `shared/talk.js`).
 *
 * One vocabulary for every visibility control in the product, so it lives in
 * the kit beside the picker rather than in a page: lane 7's threads use it
 * first, and lane 8's blocks and lane 11's sheet fields read the same words.
 *
 * **An audience here is what the server reads back** (`docs/API.md`,
 * "Discussions" → `Audience`):
 *
 *   { kind, user?, people: [{ user_id | character_id, name, played_by? }], by, gms: [{ user_id, name }] }
 *
 * `gms` is every GM, always included. The words never name one (T10(b),
 * D174): "Just you and the GM" with one GM, "Just you and the GMs" beyond
 * that — a campaign that adds a second GM never makes an old sentence wrong
 * by naming the wrong one, and a reader who is themself a GM still reads
 * "you" rather than their own name.
 *
 * `me` is the reader's user id, which is what turns a name into "you".
 */

export const AUDIENCE_ICONS = { table: "members", party: "party", mine: "lock", chosen: "people", gm: "gm" };

/* Narrower than the table: the GM tint (shell.css's "Who can see something"). */
const NARROW = new Set(["mine", "chosen", "gm"]);
export const isNarrow = (kind) => NARROW.has(kind);

/** "Tomás, Ines and you" — a list, the way a sentence says one. */
export function listWords(words) {
  const w = words.filter(Boolean);
  if (w.length < 2) return w.join("");
  return `${w.slice(0, -1).join(", ")} and ${w[w.length - 1]}`;
}

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** Whether the reader is one of the GMs. */
function isGM(gms, me) {
  return gms.some((g) => g.user_id === me);
}

/**
 * The GM(s) other than the reader, as one generic word — never a name
 * (T10(b), D174): "the GM" for one, "the GMs" beyond that, or nothing left
 * to say when the reader is the only GM. It is always the last word in a
 * list, after any named people and after "you", so "Tomás, Ines, you and the
 * GM" reads as the reader (a co-GM) plus the one GM it doesn't name.
 */
export function gmSuffix(gms = [], me = null) {
  const others = isGM(gms, me) ? gms.length - 1 : gms.length;
  if (others <= 0) return null;
  return others === 1 ? "the GM" : "the GMs";
}

/** A name, or "you" when it is the reader's. A character is its own name. */
const nameOf = (p, me) => (p.user_id && p.user_id === me ? "you" : p.name);

/* "you" last, as the drawing has it ("Tomás, Ines and you"), and never twice. */
function withYouLast(words) {
  const seen = new Set();
  const out = [];
  let you = false;
  for (const w of words) {
    if (w === "you") {
      you = true;
      continue;
    }
    if (seen.has(w)) continue;
    seen.add(w);
    out.push(w);
  }
  return you ? [...out, "you"] : out;
}

/**
 * The audience as a label: "Everyone at the table", "The party", "Just you and
 * the GM", "Tomás, Ines and you", "GMs only".
 */
export function audienceText(aud, { me = null } = {}) {
  if (!aud) return "";
  const gms = aud.gms ?? [];
  const suffix = gmSuffix(gms, me);
  switch (aud.kind) {
    case "table":
      return "Everyone at the table";
    case "party":
      return "The party";
    case "gm":
      return "GMs only";
    case "mine": {
      const who = aud.user;
      if (who && who.user_id === me) {
        return `Just ${listWords(suffix ? ["you", suffix] : ["you"])}`;
      }
      const words = [who?.name ?? "One player"];
      if (isGM(gms, me)) words.push("you");
      const ordered = withYouLast(words);
      if (suffix) ordered.push(suffix);
      return cap(listWords(ordered));
    }
    case "chosen": {
      const people = (aud.people ?? []).map((p) => nameOf(p, me));
      if (!people.length) return "Chosen people";
      const words = [...people];
      if (isGM(gms, me) && !words.includes("you")) words.push("you");
      const ordered = withYouLast(words);
      if (suffix) ordered.push(suffix);
      return cap(listWords(ordered));
    }
    default:
      return "";
  }
}

/**
 * The same, mid-sentence: "Seen by everyone who can read this thread: the
 * party". The generic ones lower-cased; names left alone.
 */
export function audiencePhrase(aud, opts) {
  const s = audienceText(aud, opts);
  if (!s) return s;
  const lower = aud.kind === "table" || aud.kind === "party" || /^(Just|You)\b/.test(s);
  return lower ? s[0].toLowerCase() + s.slice(1) : s;
}

/** The picker's foot: "The GM is always included." (T10(b), D174: never a name). */
export function alwaysIncluded(gms = []) {
  return gms.length === 1 ? "The GM is always included." : "The GMs are always included.";
}

/**
 * An audience as the page will send it (`AudienceIn`) — `{kind, people, by}`
 * with only ids in `people` — from the one the picker holds.
 */
export function toWire(aud) {
  if (!aud) return null;
  const out = { kind: aud.kind };
  if (aud.kind === "chosen") {
    out.people = (aud.people ?? []).map((p) =>
      p.character_id ? { character_id: p.character_id } : { user_id: p.user_id },
    );
    out.by = aud.by ?? "players";
  }
  return out;
}

/** Whether two audiences are the same choice (kind, and for `chosen`, who). */
export function sameAudience(a, b) {
  if (!a || !b || a.kind !== b.kind) return false;
  if (a.kind !== "chosen") return true;
  const key = (p) => (p.character_id ? `c:${p.character_id}` : `u:${p.user_id}`);
  const x = new Set((a.people ?? []).map(key));
  const y = new Set((b.people ?? []).map(key));
  return x.size === y.size && [...x].every((k) => y.has(k));
}
