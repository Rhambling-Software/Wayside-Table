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

/* ── SESS-3 (#730, the third page PR): Session 13, played ──────────────────── */

/** "Now", for the Read tab: Thu 10 Sep, noon CDT — three days after Session 13. */
export const LATER = Date.parse("2026-09-10T17:00:00Z");

/**
 * Session 13, "The Drowned Halls": played Mon 7 Sep at 8:00 PM CDT, ran 3h
 * 42m, summarised at 12:40 AM that night and approved by Dana on 8 September.
 * Its recording is kept (no audio state): the drawing's "Ready".
 */
export const playedSession = (o = {}) =>
  voteSession({
    id: "s-13",
    number: 13,
    title: "The Drowned Halls",
    description: "Back into the Halls for whatever the tide left behind.",
    scheduling_mode: "direct",
    status: "completed",
    confirmed_time: "2026-09-08T01:00:00Z", // Mon 7 Sep, 8:00 PM CDT
    time_slots: [],
    recorded_seconds: 3 * 3600 + 42 * 60,
    summary:
      "The party woke to find the marked passage flooded and the chalk arrows gone.\n\nUnder a stone at the tideline, Bastian found the ledger, with a wren on its board.",
    transcript_updated_at: "2026-09-08T05:40:00Z", // Tue 8 Sep, 12:40 AM CDT
    content_approved_at: "2026-09-08T15:00:00Z", // Tue 8 Sep, 10:00 AM CDT
    content_approved_by_id: "u-dana",
    audio_processing_status: null,
    audio_processing_error: null,
    audio_permanent_deletion_at: null,
    transcript_trashed_at: null,
    transcript_permanent_deletion_at: null,
    audio_deleted_at: null,
    audio_retention_days: null,
    processing_wait: null,
    pre_timeline_fix: false,
    summary_note: null,
    my_feedback: null,
    post_session_tasks: null,
    lore_generation_status: null,
    ...o,
  });

/** `GET …/attendance`: everyone but Ade (Sister Quill) was there. */
export const ATTENDANCE = MEMBERS.map((m) => ({
  user_id: m.user_id,
  display_name: m.display_name,
  attended: m.user_id !== "u-ade",
}));

/** Nobody has marked anybody: attendance was never taken. */
export const NO_ATTENDANCE = MEMBERS.map((m) => ({
  user_id: m.user_id,
  display_name: m.display_name,
  attended: false,
}));

const EVENT = (t, kind, actors, summary, o = {}) => ({
  timestamp: t,
  range_label: `${t}-${t}`,
  kind,
  actors,
  summary,
  beat_id: `b-${t}`,
  ...o,
});

/** Twelve moments and one table note, as the drawing's log has them. */
export const EVENTS = [
  EVENT("00:04:10", "other", ["Ossian Vale"], "Woke to find the marked passage flooded and the chalk arrows gone."),
  EVENT("00:11:02", "reveal", ["Dana"], "The tide had turned overnight; the lower gallery is under four feet of water."),
  EVENT("00:19:40", "other", ["Wren Halloway"], "Read the water and found it deeper, colder and faster than it looked."),
  EVENT("00:26:15", "decision", ["the party"], "Agreed nobody would enter the water."),
  EVENT("00:38:12", "other", ["Ossian Vale"], "Roped to Wren, tried the ledge and fell in."),
  EVENT("00:45:30", "other", [], "Someone asked whether the ledge had ever held anyone."),
  EVENT("00:52:00", "travel", ["Bastian Crowe"], "Found a dry stair down to the lower gallery."),
  EVENT("00:58:20", "table_admin", ["Dana"], "Moved the tokens onto the stair."),
  EVENT("01:03:44", "reveal", ["Bastian Crowe"], "Found a camp abandoned in a hurry."),
  EVENT("01:09:05", "reveal", ["Nix Tallow"], "Knew the torn scrap's half-mark for the assay office's split-key."),
  EVENT("01:20:00", "decision", ["the party"], "Chose to follow the stair rather than the water."),
  EVENT("02:41:07", "reveal", ["Bastian Crowe"], "Found the ledger under a stone at the tideline."),
  EVENT("02:49:30", "social", ["Sister Quill"], "Would not say where she had been."),
];

/** The same log as a GM gets it: one moment they struck. */
export const GM_EVENTS = EVENTS.map((e) =>
  e.timestamp === "02:49:30" ? { ...e, gm_action: "struck" } : { ...e, gm_action: null },
);

export const HIGHLIGHTS = [
  { id: "h-1", kind: "quote", speaker: "Nix Tallow", text: "I'm not saying it's a conspiracy. I'm saying it's a filing system.", timestamp_ref: "01:10:02", approved: true },
  { id: "h-2", kind: "quote", speaker: "Ossian Vale", text: "The rope was my idea. The falling was collaborative.", timestamp_ref: "00:38:40", approved: true },
  { id: "h-3", kind: "moment", speaker: null, text: "The whole table went quiet when the ledger fell open on the coastal map.", timestamp_ref: "02:41:07", approved: true },
];

/** What was shown at the table: newest first, as the server sends it. */
export const REVEALS = [
  { id: "r-2", session_id: "s-13", shelf_card_id: "c-2", title: "The Tidewatch wren-and-key", player_text: "A wren, and a key, pressed into the board.", targets: ["players"], revealed_at: "2026-09-08T02:49:00Z", revoked_at: null },
  { id: "r-1", session_id: "s-13", shelf_card_id: "c-1", title: "The ledger's coastal map", player_text: "A dozen unmarked landings along the coast.", targets: ["players"], revealed_at: "2026-09-08T02:41:00Z", revoked_at: null },
];

export const LOOT = [
  { id: "l-1", name: "Brass split-key", qty: 1, est_value: null, currency: null, holder_user_id: "u-ines" },
  { id: "l-2", name: "Blackfen antidote", qty: 2, est_value: "90", currency: "sp", holder_user_id: null },
];
export const XP = [
  { id: "x-1", amount: 480, scope: "party", member_user_id: null, note: null },
  { id: "x-2", amount: 40, scope: "member", member_user_id: "u-priya", note: "for the ledge" },
];
export const GOLD = [
  { id: "g-1", amount: "1250.00", currency: "sp", description: "The abandoned camp", member_user_id: null },
  { id: "g-2", amount: "0.00", currency: "sp", description: "A ferryman who would not take coin", member_user_id: null },
  { id: "g-3", amount: "-12.00", currency: "sp", description: "Rope, lost in the gallery", member_user_id: null },
];

/* ── The GM's Review tab (SESS-4) ─────────────────────────────────────────── */

const TX_OPENING = [
  "[00:38:12] Priya: Okay, I rope myself to Wren and I go for the ledge.",
  "[00:38:19] Marcus: Wren braces. Absolutely not, but braces.",
  "[00:38:24] Dana: Roll me athletics. With disadvantage — it is wet.",
  "[00:38:31-00:38:36] Speaker A: Is that the thing from the map? The heron?",
  "[00:38:40] Priya: Seven. That is a seven.",
];

/** Sixty lines: the drawing's five, then the rest of the scene. */
export const TRANSCRIPT = [
  ...TX_OPENING,
  ...Array.from({ length: 55 }, (_, i) => {
    const s = 45 + i * 7;
    const stamp = `00:${String(38 + Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    return `[${stamp}] Tomás: Bastian keeps an eye on the water, line ${i + 1}.`;
  }),
].join("\n");

/**
 * Session 13 as Dana reviews it: summarised, the recording `ready` (so
 * approving bins it, for seven days), a channel to post to, three draft
 * highlights, three wiki updates waiting, and the table's answers in.
 */
export const reviewSession = (o = {}) =>
  playedSession({
    my_role: "gm",
    content_approved_at: null,
    content_approved_by_id: null,
    audio_processing_status: "ready",
    transcript: TRANSCRIPT,
    transcript_feedback_counts: { accurate: 3, issues: 1, wrong: 0 },
    audio_bin_days: 7,
    posts_to_discord: true,
    wiki_suggestion_count: 3,
    lore_generation_status: "ready",
    lore_generation_progress_at: "2026-09-08T06:00:00Z",
    post_session_tasks: {
      campaign_storyline: { status: "succeeded", error: null, at: "2026-09-08T05:50:00Z" },
      title_suggestions: { status: "queued", error: null, at: "2026-09-08T05:41:00Z" },
      recap_email: { status: "succeeded", error: null, at: "2026-09-08T05:45:00Z", sent: 4 },
    },
    updated_at: "2026-09-10T15:00:00Z",
    ...o,
  });

/** Three changes Dana saved this morning (Thu 10 Sep, 9:30 AM CDT), on the latest run. */
export const PENDING = {
  base_run_id: "run-2",
  stale: false,
  updated_at: "2026-09-10T14:30:00Z",
  corrections: ["b-00:38:12", "b-01:09:05", "b-02:49:30"].map((beat_id, i) => ({
    beat_id,
    action: i === 2 ? "strike" : "rewrite",
    summary: i === 2 ? null : "Corrected.",
    kind: null,
    created_by: { id: "u-dana", name: "Dana Whitlock" },
    created_at: "2026-09-10T14:00:00Z",
    updated_at: i === 2 ? "2026-09-10T14:30:00Z" : "2026-09-10T14:10:00Z",
  })),
};
export const NO_PENDING = { base_run_id: null, stale: false, corrections: [], updated_at: null };

/** Every version the summary has held, newest (showing) first. */
export const VERSIONS = [
  {
    id: "v-3",
    source: "rewrite",
    created_at: "2026-09-10T15:00:00Z", // Thu 10 Sep, 10:00 AM CDT
    created_by: { id: "u-dana", name: "Dana Whitlock" },
    restored_from_id: null,
    showing: true,
    preview: "The party woke to find the marked passage flooded…",
    correction_count: 2,
    run_id: "run-2",
  },
  {
    id: "v-2",
    source: "gm_edit",
    created_at: "2026-09-09T20:00:00Z", // Wed 9 Sep, 3:00 PM CDT
    created_by: { id: "u-dana", name: "Dana Whitlock" },
    restored_from_id: null,
    showing: false,
    preview: "The party woke to find the passage flooded…",
    correction_count: null,
    run_id: null,
  },
  {
    id: "v-1",
    source: "pipeline",
    created_at: "2026-09-08T05:40:00Z", // Tue 8 Sep, 12:40 AM CDT
    created_by: null,
    restored_from_id: null,
    showing: false,
    preview: "The party woke…",
    correction_count: null,
    run_id: "run-1",
  },
];

/** Who the recording heard: Ines talked for forty-one minutes and came out as twelve lines. */
export const SPEAKERS = [
  ["Dana", 4860, 702],
  ["Priya", 2280, 341],
  ["Marcus", 1860, 288],
  ["Tomás", 1740, 251],
  ["Ines", 2460, 12],
  ["Speaker A", 90, 9],
].map(([speaker_label, spoken_seconds, segment_count], i) => ({
  track_owner_id: `t-${i}`,
  speaker_label,
  segment_count,
  spoken_seconds,
  first_seconds: i * 10,
  last_seconds: 13000,
}));

/**
 * The run behind the summary (`…/summarisation-runs/latest`): the log's
 * events, and one more the check threw out — Sister Quill, who was not there.
 */
export const RUN = {
  id: "run-2",
  beats: [
    ...EVENTS.map((e) => ({ id: e.beat_id, verified: true, problems: [], evidence: [] })),
    {
      id: "b-quill",
      verified: false,
      t_start: 4145,
      t_end: 4150,
      range_label: "01:09:05-01:09:10",
      actors: ["Sister Quill"],
      kind: "other",
      summary: "Sister Quill named the assay office's clerk.",
      problems: ["Sister Quill was not at the table; nobody said this."],
      evidence: [{ seconds: 4152, timestamp: "01:09:12", speaker: "Dana", text: "The clerk." }],
    },
  ],
};

/** Worked out from the recording: five heard or seen, and one voice nobody matched. */
export const PROPOSALS = {
  proposals: [
    { user_id: "u-dana", display_name: "Dana Whitlock", source: "spoke" },
    { user_id: "u-priya", display_name: "Priya Raghunathan", source: "spoke" },
    { user_id: "u-marcus", display_name: "Marcus", source: "spoke" },
    { user_id: "u-tomas", display_name: "Tomás", source: "spoke" },
    { user_id: "u-ines", display_name: "Ines", source: "in_channel_silent" },
  ],
  unmatched_speakers: ["Speaker A"],
};
export const NO_PROPOSALS = { proposals: [], unmatched_speakers: [] };

const CHAR = (id, name, pronouns, is_active = true) => ({ id, name, pronouns, is_active });
/** Who played whom: only Marcus has a second character, so only he has a choice. */
export const PINS = [
  { user_id: "u-priya", character_id: "c-ossian", pinned: false, characters: [CHAR("c-ossian", "Ossian Vale", "he/him")] },
  {
    user_id: "u-marcus",
    character_id: "c-wren",
    pinned: false,
    characters: [CHAR("c-wren", "Wren Halloway", "she/her"), CHAR("c-corvin", "Corvin Ash", "he/him", false)],
  },
  { user_id: "u-tomas", character_id: "c-bastian", pinned: false, characters: [CHAR("c-bastian", "Bastian Crowe", "he/him")] },
  { user_id: "u-ines", character_id: "c-nix", pinned: false, characters: [CHAR("c-nix", "Nix Tallow", "they/them")] },
  { user_id: "u-ade", character_id: "c-quill", pinned: false, characters: [CHAR("c-quill", "Sister Quill", "she/her")] },
];

/** Six cards left on the night's shelf. */
export const SHELF = Array.from({ length: 6 }, (_, i) => ({ id: `card-${i}`, session_id: "s-13" }));

/** Session 13's highlights before approval: drafts, every one. */
export const DRAFT_HIGHLIGHTS = HIGHLIGHTS.map((h) => ({ ...h, approved: false }));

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
