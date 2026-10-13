/**
 * A confirmed session, read one way (SESS-2, #730): the lead, the at-risk
 * sentence and the "just confirmed" count. Pure, so the head, the banner and
 * the tests all count the same roster the same way.
 *
 * **Who is counted is the players.** The GM set the time; the question is for
 * the table — the rule #812 settled for pencilled in, and the reason the
 * drawing's lead adds up to five at a table of six.
 */

import { tallyOf } from "../../components/session/roster.js";
import { countWord, countWordCap, daysAway, weekdayOf } from "./sessionText.js";

export const playersOf = (roster) => (roster ?? []).filter((r) => r.role !== "gm");

/**
 * "Three in, one maybe, one out." — only the answers there are. With no
 * player answer yet it says so ("No players" when the reader has answered
 * themselves, as a GM does), and with no players at all it says nothing.
 */
export function tallyWords(roster, me) {
  const players = playersOf(roster);
  const t = tallyOf(players);
  const parts = [
    t.yes && `${countWord(t.yes)} in`,
    t.maybe && `${countWord(t.maybe)} maybe`,
    t.no && `${countWord(t.no)} out`,
  ].filter(Boolean);
  if (!parts.length) {
    if (!players.length) return "";
    const mine = (roster ?? []).find((r) => r.user_id === me);
    return mine?.status ? "No players have answered yet." : "Nobody has answered yet.";
  }
  const s = parts.join(", ");
  return `${s.charAt(0).toUpperCase()}${s.slice(1)}.`;
}

/**
 * "Monday, in five days. Three in, one maybe, one out." — the reader's
 * Monday (D17), counted in the reader's own days. The roster half waits for
 * the roster.
 */
export function confirmedLead(session, roster, now, me) {
  const at = session.confirmed_time;
  const words = roster ? tallyWords(roster, me) : "";
  if (!at) return roster ? words || null : null;
  const away = daysAway(at, now);
  const when = away ? `${weekdayOf(at)}, ${away}.` : `${weekdayOf(at)}.`;
  return words ? `${when} ${words}` : when;
}

/** "At risk — below the four you set" (the GM) / "…this campaign needs". */
export function atRiskTitle(detail, isGm) {
  const q = countWord(detail.quorum_min_players);
  return isGm ? `At risk — below the ${q} you set` : `At risk — below the ${q} this campaign needs`;
}

/** "Three have said yes. Nothing has been cancelled and nobody has to do anything." */
export function atRiskBody(roster) {
  const yes = tallyOf(playersOf(roster)).yes;
  const said =
    yes === 0 ? "Nobody has said yes yet." : yes === 1 ? "One has said yes." : `${countWordCap(yes)} have said yes.`;
  return `${said} Nothing has been cancelled and nobody has to do anything.`;
}

/** How long "just confirmed" lasts: three days, then it is simply confirmed. */
export const JUST_CONFIRMED_FOR = 3 * 24 * 60 * 60 * 1000;

/**
 * How many answers were carried over from pencilled in (D50), for the "Just
 * confirmed" banner — or 0 when there is no such banner to show.
 *
 * **Derived, because the server keeps no stamp of the confirmation.** A
 * session confirmed from pencilled in keeps `scheduling_mode: "tentative"`;
 * confirming it writes the session, so `updated_at` is (at most) when it was
 * confirmed; and an answer given before that was given while it was
 * pencilled in. "Recently" is three days. A later edit to the title moves
 * `updated_at` on and can count an answer given after confirming — a
 * departure recorded on #730 rather than a field invented here.
 */
export function carriedOver(session, roster, now) {
  if (session.status !== "confirmed" || session.scheduling_mode !== "tentative") return 0;
  const since = Date.parse(session.updated_at);
  if (!Number.isFinite(since) || now - since > JUST_CONFIRMED_FOR) return 0;
  return playersOf(roster).filter(
    (r) => r.status && r.responded_at && Date.parse(r.responded_at) <= since,
  ).length;
}

/** "The three answers you had while it was pencilled in carry over." */
export function carriedWords(n) {
  return n === 1
    ? "The one answer you had while it was pencilled in carries over. Everyone else is asked now."
    : `The ${countWord(n)} answers you had while it was pencilled in carry over. Everyone else is asked now.`;
}
