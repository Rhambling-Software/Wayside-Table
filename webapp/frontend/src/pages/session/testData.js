/**
 * The session page's test fiction (#730) — the prototype's own: Dana Whitlock
 * runs The Amberwake Accord; Priya Raghunathan plays Ossian Vale, and Marcus,
 * Tomás, Ines and Ade play too. Session 14 has no title yet.
 *
 * Every test file that uses this pins the *reader's* zone to Chicago, which is
 * also the table's; a traveller is drawn by moving the **table's** zone
 * (`campaign_timezone`), never the reader's (#730's first comment).
 *
 * Mon 21 Sep 2026, 8:00 PM CDT is 2026-09-22T01:00Z.
 */

export const MON = "2026-09-22T01:00:00Z"; // Mon 21 Sep, 8:00 PM CDT
export const TUE = "2026-09-23T01:00:00Z"; // Tue 22 Sep, 8:00 PM CDT
export const WED = "2026-09-24T00:30:00Z"; // Wed 23 Sep, 7:30 PM CDT
export const SAT = "2026-09-26T19:00:00Z"; // Sat 26 Sep, 2:00 PM CDT
export const SUN = "2026-09-27T19:00:00Z"; // Sun 27 Sep, 2:00 PM CDT

export const MEMBERS = [
  { user_id: "u-dana", display_name: "Dana Whitlock", pronouns: "she/her", role: "gm", character_name: null, character_pronouns: null },
  { user_id: "u-priya", display_name: "Priya Raghunathan", pronouns: "she/her", role: "player", character_name: "Ossian Vale", character_pronouns: "he/him" },
  { user_id: "u-marcus", display_name: "Marcus", pronouns: "he/him", role: "player", character_name: "Wren Halloway", character_pronouns: "she/her" },
  { user_id: "u-tomas", display_name: "Tomás", pronouns: "he/him", role: "player", character_name: "Bastian Crowe", character_pronouns: "he/him" },
  { user_id: "u-ines", display_name: "Ines", pronouns: "she/her", role: "player", character_name: "Nix Tallow", character_pronouns: "they/them" },
  { user_id: "u-ade", display_name: "Ade", pronouns: "he/him", role: "player", character_name: "Sister Quill", character_pronouns: "she/her" },
];

export const SLOTS = [
  { id: "t-mon", proposed_time: MON, created_at: "2026-09-10T00:00:00Z" },
  { id: "t-tue", proposed_time: TUE, created_at: "2026-09-10T00:00:00Z" },
  { id: "t-wed", proposed_time: WED, created_at: "2026-09-10T00:00:00Z" },
  { id: "t-sat", proposed_time: SAT, created_at: "2026-09-10T00:00:00Z" },
];

/** A vote as the drawing has it: Monday on 7, Ade silent everywhere. */
const TABLE = {
  "t-mon": { "u-priya": "yes", "u-marcus": "yes", "u-tomas": "yes", "u-ines": "maybe" },
  "t-tue": { "u-priya": "yes", "u-marcus": "no", "u-tomas": "yes", "u-ines": "yes" },
  "t-wed": { "u-priya": "maybe", "u-marcus": "yes", "u-tomas": "no", "u-ines": "yes" },
  "t-sat": { "u-priya": "no", "u-marcus": "no", "u-tomas": "maybe", "u-ines": "yes" },
};

export function votesFrom(table = TABLE) {
  return Object.entries(table).flatMap(([slot, byUser]) =>
    Object.entries(byUser).map(([user, availability]) => ({
      id: `v-${slot}-${user}`,
      time_slot_id: slot,
      user_id: user,
      availability,
      updated_at: "2026-09-12T00:00:00Z",
    })),
  );
}

export const VOTES = votesFrom();

export const voteSession = (o = {}) => ({
  id: "s-14",
  campaign_id: "c-1",
  number: 14,
  title: null,
  description: "Kettlebridge, and whoever keeps the assay office’s books. Bring the ledger.",
  scheduling_mode: "vote",
  status: "proposed",
  confirmed_time: null,
  end_time: null,
  series_id: null,
  time_slots: SLOTS,
  updated_at: "2026-09-12T00:00:00Z",
  campaign_timezone: "America/Chicago",
  my_role: "player",
  ...o,
});

export const pencilledSession = (o = {}) =>
  voteSession({
    scheduling_mode: "tentative",
    time_slots: [{ id: "t-pen", proposed_time: MON, created_at: "2026-09-10T00:00:00Z" }],
    ...o,
  });

export const NOTES = {
  mine: { content: "", updated_at: null, updated_by: null },
  table: { content: "", updated_at: null, updated_by: null },
};

/* ── SESS-2 and SESS-5 (#730, the second page PR) ─────────────────────────── */

/** "Now", for a confirmed session's "in five days": Wed 16 Sep, noon CDT. */
export const NOW = Date.parse("2026-09-16T17:00:00Z");

/** Monday's session, confirmed from the vote the drawing has (Monday on 7). */
export const confirmedSession = (o = {}) =>
  voteSession({ status: "confirmed", confirmed_time: MON, end_time: null, ...o });

/** Being played: Monday at 8, started. */
export const liveSession = (o = {}) => confirmedSession({ status: "in_progress", ...o });

/** Session 9, "A Civil Matter", called off by Dana (D101). */
export const cancelledSession = (o = {}) =>
  voteSession({
    id: "s-9",
    number: 9,
    title: "A Civil Matter",
    description: null,
    scheduling_mode: "direct",
    status: "cancelled",
    confirmed_time: "2026-07-14T01:00:00Z", // Mon 13 Jul, 8:00 PM CDT
    time_slots: [{ id: "t-9", proposed_time: "2026-07-14T01:00:00Z" }],
    cancel_reason:
      "Called off the morning of — three of us were out and Dana was losing her voice.",
    cancelled_at: "2026-07-13T14:00:00Z",
    cancelled_by: { id: "u-dana", name: "Dana Whitlock" },
    ...o,
  });

/** `GET …/rsvps`, the roster whole (#730): the members, and each answer. */
export function rsvpsFrom(byUser, respondedAt = "2026-09-15T00:00:00Z") {
  return MEMBERS.map((m) => ({
    ...m,
    status: byUser[m.user_id] ?? null,
    responded_at: byUser[m.user_id] ? respondedAt : null,
  }));
}

/** Three players in, one maybe, and Ade (Sister Quill) silent; Dana in. */
export const RSVPS = rsvpsFrom({
  "u-dana": "yes",
  "u-priya": "yes",
  "u-marcus": "yes",
  "u-tomas": "yes",
  "u-ines": "maybe",
});

/** The cold open (#388): last session's recap, what is still open, the shelf. */
export const COLD = {
  previously_on: {
    session_id: "s-13",
    number: 13,
    title: "The Drowned Halls",
    confirmed_time: "2026-09-08T01:00:00Z",
    summary: "The road north.\n\nThe flooded halls.\n\nThe ledger, under a stone.",
    truncated: false,
    closing_paragraphs: [
      "The flooded halls gave up one thing worth keeping.",
      "The ledger, under a stone at the tideline, with a wren on its board.",
    ],
  },
  open_loops: [
    { id: "q-1", title: "The Tidewatch ledger", status: "active", player_visible: true, new_last_time: false },
    { id: "q-2", title: "Where Sister Quill has been", status: "active", player_visible: true, new_last_time: true },
  ],
  carried_count: 3,
};
