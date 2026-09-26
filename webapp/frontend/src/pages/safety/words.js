/**
 * The words Table rules & safety says about people and days (lane 7, #733).
 *
 * **No GM is ever named (T10(b), D174).** Every GM can read a flag or a
 * suggestion, so naming one is wrong the moment a campaign has a second — and
 * on this page in particular, naming the GM beside a promise of anonymity
 * ("not even Dana can see who sent it") reads oddly personal for a page that
 * is otherwise about nobody in particular. It is always "the GM" with one,
 * "the GMs" with more than one.
 *
 * **A day, never a time (T3(a)).** A submission is stored with the day it was
 * sent and nothing finer, and the queue says exactly that: "Tuesday", "8
 * September".
 */

/** A member's first name, the way the drawing says "Dana". */
export const firstName = (name) => (name ?? "").trim().split(/\s+/)[0] || null;

/** The campaign's GMs' first names, in the member list's order — a count in
 * disguise now (T10(b)): nothing here reads a name into the page any more,
 * but `names.length` still says how many there are. */
export function gmNamesOf(members, { except = null } = {}) {
  return (members ?? [])
    .filter((m) => m.role === "gm" && m.user_id !== except)
    .map((m) => firstName(m.display_name))
    .filter(Boolean);
}

/** "the GM", "the GMs" — never a name (T10(b), D174) — or null when nobody runs it. */
export function gmsAnd(names) {
  if (!names?.length) return null;
  return names.length === 1 ? "the GM" : "the GMs";
}

/** Same word, for "Not even … can see who sent it" — no "or" needed once
 * nothing is named. */
export function gmsOr(names) {
  return gmsAnd(names);
}

/** The dialog's title: "Flag something to the GM". */
export function flagTitle(names) {
  return `Flag something to ${gmsAnd(names) ?? "the GMs"}`;
}

/** The promise under the suggest card's heading, and the one in the dialog. */
export function nobodyCanSee(names) {
  const who = gmsOr(names);
  return who
    ? `No name is stored with it, ever. Not even ${who} can see who sent it.`
    : "No name is stored with it, ever. Nobody can see who sent it.";
}

/**
 * Who changes the lists, for the lead: "only the GM changes it" to a player,
 * "you change it" to the sole GM — and "you and the GM change it" to one of
 * two.
 */
export function whoChangesIt({ gm, names }) {
  const n = names?.length ?? 0;
  if (gm) {
    if (n === 0) return "you change it";
    return n === 1 ? "you and the GM change it" : "you and the GMs change it";
  }
  if (n === 0) return "only a GM can change it";
  return n === 1 ? "only the GM changes it" : "only the GMs change it";
}

const DAY = 86_400_000;

/** "2026-09-22" as that calendar day at local midnight, with no zone shift. */
function localDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

/**
 * The day something was sent: "today", "yesterday", a weekday within the
 * week ("Tuesday"), otherwise the date ("8 September", with the year when it
 * is not this one). `now` is a parameter so a test can fix the clock.
 */
export function sentOn(iso, now = new Date()) {
  const day = localDay(iso);
  if (!day) return null;
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const ago = Math.round((today - day) / DAY);
  if (ago === 0) return "today";
  if (ago === 1) return "yesterday";
  // The reader's own order ("8 September" or "September 8"), as every other
  // date in the app is.
  if (ago > 1 && ago < 7) return day.toLocaleDateString(undefined, { weekday: "long" });
  return day.toLocaleDateString(undefined, {
    day: "numeric",
    month: "long",
    ...(day.getFullYear() === today.getFullYear() ? {} : { year: "numeric" }),
  });
}
