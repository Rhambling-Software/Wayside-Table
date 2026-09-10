/* Quest Board v4.4.0 mockups — sample campaign.
 *
 * INVENTED. No real person, campaign, session or transcript appears here. The
 * shape is drawn from what a real campaign accumulates after a few months —
 * a dozen sessions of history, a wiki that has grown unevenly, an NPC nobody
 * remembers, a plot thread half-followed — because a mockup filled with three
 * tidy rows tests nothing. Both mockups render this same object, so any
 * difference an evaluator sees is a difference of design.
 */
window.QB = {
  campaign: {
    name: "The Amberwake Accord",
    system: "Pathfinder 2e",
    tz: "America/Chicago",
    tzLabel: "CDT",
    blurb:
      "A chartered company, a drowned road, and five people who should not have opened that ledger.",
    members: 6,
  },

  gm: { name: "Dana", initial: "D" },

  /* Five players and their characters, plus the party's animal companion. */
  party: [
    { char: "Ossian Vale", player: "Priya", pron: "he/him", cls: "Rogue 6", initial: "O", rsvp: "yes" },
    { char: "Wren Halloway", player: "Marcus", pron: "she/her", cls: "Druid 6", initial: "W", rsvp: "yes" },
    { char: "Bastian Crowe", player: "Tomás", pron: "he/him", cls: "Fighter 6", initial: "B", rsvp: "yes" },
    { char: "Nix Tallow", player: "Ines", pron: "they/them", cls: "Alchemist 6", initial: "N", rsvp: "maybe" },
    { char: "Sister Quill", player: "Ade", pron: "she/her", cls: "Cleric 6", initial: "Q", rsvp: "no" },
  ],
  companion: { name: "Pike", what: "a marsh hound, mostly loyal" },

  /* The session that matters. Biweekly Mondays, 8pm Central. */
  next: {
    n: 14,
    title: null,
    state: "confirmed",
    when: "Mon 22 Sep, 8:00 PM",
    whenAlt: "Tue 23 Sep, 1:00 AM UTC",
    inDays: 5,
    needs: "1 still deciding",
    yes: 3, maybe: 1, no: 1, pending: 0,
  },

  /* The session just played — what the recap screens show. */
  last: {
    n: 13,
    title: "The Drowned Halls",
    when: "Mon 8 Sep, 8:00 PM",
    ran: "3h 42m",
    present: ["Ossian Vale", "Wren Halloway", "Bastian Crowe", "Nix Tallow"],
    absent: ["Sister Quill"],
    xp: 480,
    loot: "1,250 sp · a brass split-key · two doses of blackfen antidote",
  },

  /* Recap prose. Written as the pipeline writes it: past tense, in order, no
   * table talk. Reading width matters more than length here. */
  recap: [
    "The party woke on the wrong side of the Drowned Halls. The tide had turned in the night and the passage they had marked on Tuesday was under four feet of black water, with the chalk arrows they had left now somewhere below it. Nobody had kept watch.",
    "Wren read the water and found it colder and faster than it looked, running north under a ledge rather than pooling, and told the others to stay out of it. Ossian roped himself to her and tried the ledge anyway, lost the wet stone, and was hauled back shivering and slowed. They left the far landing unexplored.",
    "Below, Bastian found a camp abandoned in a hurry — a cold fire, a bedroll still laid out, and a scrap of paper torn on something sharp, showing half of a split-key mark. Nix recognised it from the Kettlebridge assay office. Pike found the mushrooms before anyone found the exit, and Wren confirmed they were the edible kind before Ossian had eaten too many of them.",
    "They came out into fog so bright it hurt, on a shore none of them recognised. Nix, listening rather than looking, picked out movement to the south-east that turned out to be nothing but a heron. Under a stone at the tideline, Bastian turned up a water-stained ledger: a coastal map with a dozen unmarked landings, and on the back board, pressed in faded gilt, the wren-and-key of the Tidewatch Company.",
    "Sister Quill was not with them, which is the only reason nobody said the obvious thing out loud: the landing they had entered from is ninety miles behind them, and they were underground for one night.",
  ],

  /* The verified event log the recap is built from. Deliberately more granular
   * than the prose — that contrast is the feature. */
  events: [
    { t: "00:04", kind: "other", who: "Ossian Vale", what: "Woke to find the marked passage flooded and the chalk arrows gone." },
    { t: "00:11", kind: "reveal", who: "Dana", what: "The tide had turned overnight; the Halls' lower gallery is under four feet of water." },
    { t: "00:19", kind: "other", who: "Wren Halloway", what: "Read the water and found it deeper, colder and faster than it looked." },
    { t: "00:26", kind: "decision", who: "the party", what: "Agreed nobody would enter the water." },
    { t: "00:38", kind: "other", who: "Ossian Vale", what: "Roped to Wren, tried to climb the ledge and fell in; was pulled back cold and slowed." },
    { t: "00:52", kind: "travel", who: "Bastian Crowe", what: "Found a dry stair down to the lower gallery." },
    { t: "01:03", kind: "reveal", who: "Bastian Crowe", what: "Found a camp abandoned in a hurry: cold fire, bedroll still laid out." },
    { t: "01:09", kind: "reveal", who: "Nix Tallow", what: "Identified the torn scrap's half-mark as the Kettlebridge assay office's split-key." },
    { t: "01:17", kind: "social", who: "Sister Quill", what: "Absent this session; her share of the watch was never set." },
    { t: "01:24", kind: "other", who: "Pike", what: "Went down a side passage and found a chamber of mushrooms." },
    { t: "01:31", kind: "other", who: "Wren Halloway", what: "Confirmed the mushrooms were the edible kind, not the interesting kind." },
    { t: "01:38", kind: "other", who: "Ossian Vale", what: "Ate rather more of them than was sensible and became encumbered." },
    { t: "01:52", kind: "travel", who: "the party", what: "Followed green growth upward and came out of the Halls onto open shore." },
    { t: "02:04", kind: "reveal", who: "Dana", what: "Outside is bright, thick fog: no landmarks, no horizon, sound carrying oddly." },
    { t: "02:15", kind: "other", who: "Nix Tallow", what: "Listened rather than looked and placed movement to the south-east." },
    { t: "02:21", kind: "other", who: "the party", what: "The movement proved to be a heron, not a pursuer." },
    { t: "02:34", kind: "reveal", who: "Bastian Crowe", what: "Turned up a water-stained ledger under a stone at the tideline." },
    { t: "02:41", kind: "reveal", who: "Dana", what: "The ledger holds a coastal map marked with a dozen unnamed landings." },
    { t: "02:49", kind: "reveal", who: "Nix Tallow", what: "The back board carries the Tidewatch Company's wren-and-key in faded gilt." },
    { t: "02:58", kind: "decision", who: "Ossian Vale", what: "Argued for making for a landing the ledger does not mark." },
    { t: "03:07", kind: "reveal", who: "Bastian Crowe", what: "Recognised the mark from a Tidewatch charter he had seen behind the bar at Lowmoor." },
    { t: "03:16", kind: "social", who: "Wren Halloway", what: "Pointed out they had been underground one night and the shore is ninety miles on." },
    { t: "03:29", kind: "decision", who: "the party", what: "Chose to walk the coast south rather than signal for a boat." },
    { t: "03:38", kind: "other", who: "Bastian Crowe", what: "Took a first pass at reading the ledger's coastal shorthand." },
  ],

  /* Quotes the group flagged. Invented, as everything here is. */
  quotes: [
    { who: "Nix Tallow", line: "I'm not saying it's a conspiracy. I'm saying it's a filing system." },
    { who: "Ossian Vale", line: "The rope was my idea. The falling was collaborative." },
    { who: "Bastian Crowe", line: "I poured drinks for that company for six years. I know their letterhead." },
  ],

  /* What the GM is preparing for next time. */
  prep: {
    want: "Get them to Kettlebridge without making the coast walk a slog. One real complication on the road, one person who recognises the ledger.",
    beats: [
      "The coast road is patrolled by Tidewatch surveyors — polite, armed, taking notes.",
      "A ferryman at Sallow Reach will carry them for free if they carry a crate.",
      "Sister Quill catches them up, and has been somewhere worth asking about.",
    ],
    generated: [
      { tool: "Names", out: "Halvard Crane · Odile Marsh · Petronella Vay · Sim Ashgrove" },
      { tool: "Read-aloud", out: "The fog gives up the road a yard at a time. Somewhere ahead a bell is being rung, slowly, by someone in no hurry." },
      { tool: "Random table", out: "d6 — what the surveyors want: 1 your names · 2 your cargo · 3 nothing, and that is worse …" },
    ],
  },

  /* The wiki, grown unevenly, which is what makes search matter. */
  wiki: {
    counts: { all: 63, npc: 14, place: 12, org: 8, item: 9, doc: 7, event: 6, pc: 7 },
    recent: [
      { title: "Tidewatch Company", type: "Organisation", line: "A chartered shipping concern out of Amberwake. Holds the coastal survey rights and, apparently, a ledger of landings nobody has heard of." },
      { title: "The split-key", type: "Item", line: "A brass key milled in two halves. The Kettlebridge assay office stamps its mark on anything it has weighed." },
      { title: "Kettlebridge", type: "Place", line: "An assay town on the Amber road, three days inland. Smells of hot metal and wet stone." },
      { title: "Odile Marsh", type: "NPC", line: "Tidewatch surveyor. Polite, thorough, and writes down more than she is asked to." },
      { title: "The Drowned Halls", type: "Place", line: "A tidal undercroft beneath the old sea wall. The lower gallery floods on a turning tide." },
      { title: "Blackfen antidote", type: "Item", line: "Two doses left. Tastes of liquorice and regret." },
    ],
  },

  /* Thirteen played sessions, most recent first. Two cancellations, because
   * real campaigns have them. */
  sessions: [
    { n: 14, title: null, when: "Mon 22 Sep", state: "confirmed" },
    { n: 13, title: "The Drowned Halls", when: "Mon 8 Sep", state: "played", line: "Flooded passage, an abandoned camp, and a ledger with a wren on it." },
    { n: 12, title: "Low Tide at Sallow Reach", when: "Mon 25 Aug", state: "played", line: "A ferryman who would not take coin, and the first mention of the Accord." },
    { n: 11, title: "The Assayer's Thumb", when: "Mon 11 Aug", state: "played", line: "Kettlebridge weighed their find and asked where it came from." },
    { n: 10, title: "Nobody's Bridge", when: "Mon 28 Jul", state: "played", line: "The timber bridge went into the river while they were standing on it." },
    { n: 9, title: "A Civil Matter", when: "Mon 14 Jul", state: "cancelled" },
    { n: 8, title: "The Long Manifest", when: "Mon 30 Jun", state: "played", line: "Six hours of paperwork, one genuinely frightening clerk." },
    { n: 7, title: "Marsh Hound", when: "Mon 16 Jun", state: "played", line: "Pike arrives. Pike stays." },
    { n: 6, title: "The Amberwake Accord", when: "Mon 2 Jun", state: "played", line: "The document the campaign is named for, read aloud in full." },
    { n: 5, title: "Salt and Sealing Wax", when: "Mon 19 May", state: "cancelled" },
    { n: 4, title: "Two Weights, One Scale", when: "Mon 5 May", state: "played", line: "Nix proves the scale is rigged and nearly gets arrested for it." },
    { n: 3, title: "The Quiet Warehouse", when: "Mon 21 Apr", state: "played", line: "Empty crates, full manifest." },
    { n: 2, title: "Lowmoor", when: "Mon 7 Apr", state: "played", line: "Bastian's old bar, and the charter on the wall nobody had read." },
    { n: 1, title: "Five Strangers, One Ledger", when: "Mon 24 Mar", state: "played", line: "How they met, and what they took." },
  ],

  /* Cards on the GM's shelf for the session in progress. */
  shelf: [
    { title: "Odile Marsh", type: "NPC", line: "Tidewatch surveyor. Polite, thorough, writes everything down.", revealed: false },
    { title: "The coast road", type: "Place", line: "Fog to the knee. A bell somewhere ahead.", revealed: true },
    { title: "Surveyor's warrant", type: "Handout", line: "Signed, sealed, and dated three weeks from now.", revealed: true },
    { title: "Blackfen adder", type: "Creature", line: "AC 19 · HP 45 · Perception +12 · poison, then patience.", revealed: false },
    { title: "The ledger's map", type: "Handout", line: "Twelve landings, none of them named.", revealed: false },
  ],

  /* "Needs you" — the cross-campaign attention list on home. */
  needs: [
    { what: "Answer for Session 14", who: "The Amberwake Accord", when: "Mon 22 Sep", cta: "Are you in?" },
    { what: "3 wiki suggestions waiting", who: "The Amberwake Accord", when: "from Session 13", cta: "Review" },
    { what: "Vote on a time", who: "Hollow & Ash (Tuesdays)", when: "4 options", cta: "Vote" },
  ],

  /* A second campaign, so the home screen is not a single-item list. */
  other: { name: "Hollow & Ash", system: "Dungeons & Dragons 5e", next: "voting on a time", members: 4 },
};
