/**
 * How the prep sheet says things (PREP-1): a time, the roster, a pin's span,
 * how long a run has before it clears. Pure, so the page and its tests say
 * each one the same way.
 *
 * Every time is the reader's own (D17), and the times on the sheet itself —
 * when it was saved, when the plan was drafted, when an item went in — are a
 * weekday and a 24-hour clock with the zone ("Drafted Wed 08:31 CDT"):
 * a sheet is written over a few evenings, and the day is what tells them apart.
 */

import { playersOf } from "../session/confirmed.js";
import { nameOf, tallyOf } from "../../components/session/roster.js";
import { slotDay, slotTime } from "../session/sessionText.js";

const CLOCK = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" });
const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: "short" });

/** "08:31 CDT". */
export const clock = (iso) => (iso ? CLOCK.format(new Date(iso)) : "");

/** "Wed 08:31 CDT". */
export const dayClock = (iso) => (iso ? `${WEEKDAY.format(new Date(iso))} ${clock(iso)}` : "");

/** "Mon, 29 Sep, 7:00 PM CDT" — or what the session is waiting on. */
export function whenLine(session) {
  const at = session?.confirmed_time;
  if (at) return `${slotDay(at)}, ${slotTime(at)}`;
  if (session?.status === "cancelled") return "Called off";
  return "No time yet";
}

/**
 * "3 coming · Nix maybe · Sister Quill is out" (the drawing's tally): the
 * players, as This week's roster reads them. A maybe and an out are named
 * while there are one or two of them — the GM preps for who is there — and
 * counted past that. Nothing at all before anybody has answered.
 */
export function tallyLine(roster) {
  const players = playersOf(roster);
  const t = tallyOf(players);
  const named = (status, one, many) => {
    const rows = players.filter((r) => r.status === status);
    if (!rows.length) return [];
    if (rows.length > 2) return [many(rows.length)];
    return rows.map((r) => one(nameOf(r)));
  };
  const parts = [
    ...(t.yes ? [`${t.yes} coming`] : []),
    ...named("maybe", (n) => `${n} maybe`, (n) => `${n} maybe`),
    ...named("no", (n) => `${n} is out`, (n) => `${n} out`),
  ];
  return parts.length ? parts.join(" · ") : null;
}

/** "Session 14", or the words for a session with no number. */
export const numbered = (ref, fallback = "an earlier session") =>
  ref?.number != null ? `Session ${ref.number}` : (ref?.title ?? fallback);

/** The session after this one, by number: "Session 15". */
export const nextOf = (session) =>
  session?.number != null ? `Session ${session.number + 1}` : "the next session";

/** "Sessions 11 to 14", or "Session 14" for a span of one. */
export function spanWords(start, end) {
  if (start?.number != null && end?.number != null && start.number !== end.number) {
    return `Sessions ${start.number} to ${end.number}`;
  }
  return numbered(end ?? start, "this session");
}

/**
 * A carried block's source line (IS-333, IS-335): "Carried from Session 11",
 * and on a sheet it was carried across, "· pinned until Session 11".
 */
export function carriedFrom(pin) {
  const from = `Carried from ${numbered(pin.start)}`;
  return pin.end ? `${from} · pinned until ${numbered(pin.end)}` : from;
}

/**
 * What an item's pin is doing, for its source line, or null when it has none:
 * "Pinned · carries to Session 15 and on" (IS-333), or where it stopped.
 */
export function pinLine(pin, session) {
  if (!pin) return null;
  if (pin.pinned) return `Pinned · carries to ${nextOf(session)} and on`;
  if (pin.end) return `Was pinned until ${numbered(pin.end)}`;
  return null;
}

/**
 * "Unpinned Pike" · "Pike stays on Sessions 11 to 14 and won’t be carried to
 * Session 15." — what Unpin did, in the banner that offers its undo.
 */
export function unpinWords(title, start, session) {
  const name = title || "It";
  return {
    title: `Unpinned ${title || "it"}`,
    body: `${name} stays on ${spanWords(start, session)} and won’t be carried to ${nextOf(session)}.`,
  };
}

/** "clears in 29 days" — or null for a run nothing clears. */
export function clearsIn(clearsAt, now) {
  if (!clearsAt) return null;
  const days = Math.ceil((Date.parse(clearsAt) - now) / 86_400_000);
  if (days <= 0) return "clears today";
  if (days === 1) return "clears tomorrow";
  return `clears in ${days} days`;
}

/** "Session 14 · The coast road" for the heading, or the number alone. */
export function sheetName(session) {
  const n = numbered(session, "this session");
  return session?.title && session?.number != null ? `${n} · ${session.title}` : n;
}

/** The first run of words of a text, for a banner that names a block. */
export function shortName(text, max = 48) {
  const t = String(text ?? "").trim();
  if (t.length <= max) return t;
  return `${t.slice(0, max).replace(/\s+\S*$/, "")}…`;
}

/** Time for the section blocks: "Tue 21:14". */
export const madeAt = dayClock;

/**
 * A tool, as the sheet names what it made ("Read-aloud", "Instant NPC"). The
 * drawing's words, which are the margin's drawer names (D44), not the old
 * palette's ("Read-Aloud Description").
 */
const TOOL_NAMES = {
  names: "Names",
  description: "Read-aloud",
  rumor: "Rumors",
  random_table: "Random table",
  loot_parcel: "Loot",
  instant_npc: "Instant NPC",
  npc_voice: "Voice cues",
  arc_suggester: "Story arcs",
  session_prep: "The plan",
  series_titles: "Titles",
  next_beat: "Next beat",
};

export const toolName = (toolId) => TOOL_NAMES[toolId] ?? "Generated";

/** "1 card", "5 cards". */
export const cards = (n) => `${n} ${n === 1 ? "card" : "cards"}`;
