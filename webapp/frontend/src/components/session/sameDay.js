/**
 * Two sessions of one campaign on the same day (D299, #1156): which Upcoming
 * rows have a neighbour on their own day, and who it is. Quiet by design: the
 * list marks each of them, and there is no banner.
 *
 * "The same day" is the reader's own (D17), like every time on the page.
 * Cancelled and played sessions do not count, and a session with no time (an
 * open vote) has no day to share.
 */

import { sessionLabel } from "../../vocabulary.js";

const dayKey = (iso) => new Date(iso).toLocaleDateString("en-CA");

/**
 * `Map<sessionId, string[]>`: the labels ("Session 16") of the other sessions
 * on each session's day. Only sessions that have one appear in it.
 */
export function alsoThatDay(sessions) {
  const byDay = new Map();
  for (const s of sessions) {
    if (!s.confirmed_time || s.status === "cancelled" || s.status === "completed") continue;
    const key = dayKey(s.confirmed_time);
    byDay.set(key, [...(byDay.get(key) ?? []), s]);
  }
  const out = new Map();
  for (const group of byDay.values()) {
    if (group.length < 2) continue;
    for (const s of group) {
      out.set(
        s.id,
        group.filter((o) => o.id !== s.id).map(sessionLabel),
      );
    }
  }
  return out;
}
