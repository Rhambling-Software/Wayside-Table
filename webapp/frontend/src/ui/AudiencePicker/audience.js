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
 * `gms` is every GM, always included. The words name them (T10(a)): "Just you
 * and Dana" with one GM, "Just you, Dana and Tomás" with two, and "the GMs"
 * beyond that, so a player writing to "just you and Dana" is never wrong about
 * who reads it when Tomás co-runs the game.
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

/**
 * The GMs as words: each by name, "you" for the reader, and "the GMs" once
 * there are more than two (T10(a)) — or "you and the other GMs" when the
 * reader is one of them.
 */
export function gmWords(gms = [], me = null) {
  if (gms.length > 2) {
    return gms.some((g) => g.user_id === me) ? ["you", "the other GMs"] : ["the GMs"];
  }
  return gms.map((g) => (g.user_id === me ? "you" : g.name));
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
 * Dana", "Tomás, Ines and you", "GMs only".
 */
export function audienceText(aud, { me = null } = {}) {
  if (!aud) return "";
  const gms = aud.gms ?? [];
  switch (aud.kind) {
    case "table":
      return "Everyone at the table";
    case "party":
      return "The party";
    case "gm":
      return "GMs only";
    case "mine": {
      const who = aud.user;
      if (who && who.user_id === me) return `Just ${listWords(["you", ...gmWords(gms, me)])}`;
      return cap(listWords(withYouLast([who?.name ?? "One player", ...gmWords(gms, me)])));
    }
    case "chosen": {
      const people = (aud.people ?? []).map((p) => nameOf(p, me));
      if (!people.length) return "Chosen people";
      return cap(listWords(withYouLast([...people, ...gmWords(gms, me)])));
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

/** The picker's foot: "Dana, as GM, is always included." (T10(a)). */
export function alwaysIncluded(gms = []) {
  if (gms.length === 0) return "The GM is always included.";
  if (gms.length === 1) return `${gms[0].name}, as GM, is always included.`;
  if (gms.length === 2) return `${gms[0].name} and ${gms[1].name}, as GMs, are always included.`;
  return "Every GM is always included.";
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
