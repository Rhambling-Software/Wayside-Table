/**
 * Reading a session's roster (#730, lane 4) — lifted out of This week (CAMP-1)
 * when the session page needed the same answers. Two surfaces counting the
 * same table have to count it the same way, so there is one implementation.
 *
 * A roster row is `{ user_id, display_name, pronouns, role, character_name,
 * character_pronouns, status }`, the shape `GET /campaigns/{id}/this-week`
 * returns and the session page builds from the member list and the answers.
 * `status` is `yes`, `maybe`, `no`, or null for somebody who has not answered.
 */

/** What a roster row's `status` is called, and which dot it wears. */
export const ANSWER = {
  yes: { word: "In", dot: "yes" },
  maybe: { word: "Maybe", dot: "maybe" },
  no: { word: "Out", dot: "no" },
  none: { word: "No answer", dot: "none" },
};

export const answerOf = (row) => ANSWER[row.status ?? "none"];

/**
 * The tally, and the counter above a roster. Both are the roster read one way
 * — no endpoint carries either, because two copies of a fact can disagree.
 */
export function tallyOf(roster) {
  const count = (s) => roster.filter((r) => r.status === s).length;
  const answered = roster.filter((r) => r.status != null).length;
  return { yes: count("yes"), maybe: count("maybe"), no: count("no"), answered, of: roster.length };
}

/** The rows that are players: the GM who set the time is not who the question is for (#812). */
export const playersOf = (roster) => (roster ?? []).filter((r) => r.role !== "gm");

/** Said when no player has answered, whether or not the GM has (#1175, #1202). */
export const NO_PLAYERS_ANSWERED = "No players have answered yet";

/**
 * The counter over "Are you in?" — the one line both This week and the session
 * page print, so they cannot count differently. Players only: "4 of 5 players
 * have answered", "No players have answered yet" when only the GM has, and ""
 * (print nothing) when there are no players. No full stop; the caller adds it.
 */
export function answeredLine(roster) {
  const t = tallyOf(playersOf(roster));
  if (!t.of) return "";
  if (!t.answered) return NO_PLAYERS_ANSWERED;
  return `${t.answered} of ${t.of} players have answered`;
}

/** The GM's row first — they run the table — then everybody else, as given. */
export const rosterOrder = (roster) => [
  ...roster.filter((r) => r.role === "gm"),
  ...roster.filter((r) => r.role !== "gm"),
];

/**
 * RSVPs are only open where answering means anything: a confirmed session, or
 * a tentative one still being decided (D50). A vote-mode session's *vote* is
 * its RSVP, and the server refuses both — asking the same person the same
 * question twice with two places to store the answer is how they disagree.
 */
export const rsvpOpen = (session) =>
  session?.status === "confirmed" ||
  (session?.status === "proposed" && session?.scheduling_mode === "tentative");

/** The name to print for a member: their character, or themselves. */
export const nameOf = (row) => row.character_name || row.display_name;

/** …and the pronouns that go with whichever noun that was (IS-231). */
export const pronounsOf = (row) => (row.character_name ? row.character_pronouns : row.pronouns);
