/**
 * The words Table rules & safety says about people and days (lane 7, #733).
 *
 * **Every GM is named (T10(a)).** The drawing names one GM — "Not even Dana
 * can see who sent it", "Flag something to Dana" — and a campaign may have
 * two. Someone deciding whether to send something is deciding who will read
 * it, so a sentence that leaves a co-GM out is wrong in the way that matters.
 * One GM is named, two are both named, and beyond two it is "the GMs".
 *
 * **A day, never a time (T3(a)).** A submission is stored with the day it was
 * sent and nothing finer, and the queue says exactly that: "Tuesday", "8
 * September".
 */

/** A member's first name, the way the drawing says "Dana". */
export const firstName = (name) => (name ?? "").trim().split(/\s+/)[0] || null;

/** The campaign's GMs' first names, in the member list's order. */
export function gmNamesOf(members, { except = null } = {}) {
  return (members ?? [])
    .filter((m) => m.role === "gm" && m.user_id !== except)
    .map((m) => firstName(m.display_name))
    .filter(Boolean);
}

/** "Dana", "Dana and Tomás", "the GMs" — or null when nobody runs it. */
export function gmsAnd(names) {
  if (!names?.length) return null;
  if (names.length === 1) return names[0];
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return "the GMs";
}

/** "Dana", "Dana or Tomás", "the GMs": for "Not even … can see who sent it". */
export function gmsOr(names) {
  if (!names?.length) return null;
  if (names.length === 2) return `${names[0]} or ${names[1]}`;
  return gmsAnd(names);
}

/** The dialog's title: "Flag something to Dana". */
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
 * Who changes the lists, for the lead: "only Dana changes it" to a player,
 * "you change it" to the GM — and "you and Tomás change it" to one of two.
 */
export function whoChangesIt({ gm, names }) {
  if (gm) {
    const others = gmsAnd(names);
    if (!others) return "you change it";
    return others === "the GMs" ? "you and the other GMs change it" : `you and ${others} change it`;
  }
  const who = gmsAnd(names);
  if (!who) return "only a GM can change it";
  return names.length === 1 ? `only ${who} changes it` : `only ${who} change it`;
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
