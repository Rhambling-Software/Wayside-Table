/* Wayside Table v4.4.0 mockups — sample campaign.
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

  gm: { name: "Dana", initial: "D", pron: "she/her" },

  /* Five players and their characters, plus the party's animal companion.
   *
   * `pron` belongs to the CHARACTER. `playerPron` belongs to the PERSON, and
   * they are deliberately not always the same — Priya plays a he/him rogue,
   * Marcus plays a she/her druid. That is the whole of #653: a character's
   * pronouns are a fact about the fiction, a player's are a fact about a
   * person, and a screen that shows one where it means the other gets a real
   * human wrong. Any surface naming someone must say which it is using.
   */
  party: [
    { char: "Ossian Vale", player: "Priya", pron: "he/him", playerPron: "she/her", cls: "Rogue 6", initial: "O", rsvp: "yes" },
    { char: "Wren Halloway", player: "Marcus", pron: "she/her", playerPron: "he/him", cls: "Druid 6", initial: "W", rsvp: "yes" },
    { char: "Bastian Crowe", player: "Tomás", pron: "he/him", playerPron: "he/him", cls: "Fighter 6", initial: "B", rsvp: "yes" },
    { char: "Nix Tallow", player: "Ines", pron: "they/them", playerPron: "they/them", cls: "Alchemist 6", initial: "N", rsvp: "maybe" },
    { char: "Sister Quill", player: "Ade", pron: "she/her", playerPron: "she/her", cls: "Cleric 6", initial: "Q", rsvp: "no" },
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

  /* ── The bell (#655) ───────────────────────────────────────────────────
   * What Dana would actually have waiting five days after Session 13, with
   * Session 14 not yet answered for. Newest first, which is the order the
   * panel shows them in.
   *
   * `kind` picks the icon and is the field IS-048's forward-compatibility
   * rule applies to: a kind this build does not know is dropped rather than
   * drawn wrong. `gone` is IS-162 — the thread was deleted, or its campaign
   * archived, so the reader may no longer see what it was about; the row
   * survives, its text does not.
   */
  notifications: [
    { kind: "question", unread: true, what: "Marcus asked the table: “Did anyone actually keep the brass split-key?”", where: "The Amberwake Accord", when: "20 minutes ago" },
    { kind: "reply", unread: true, what: "Ines replied to “What did the ledger say about the twelfth landing?”", where: "The Amberwake Accord", when: "2 hours ago" },
    { kind: "suggestions", unread: true, what: "3 wiki suggestions are waiting from Session 13", where: "The Amberwake Accord", when: "Yesterday" },
    { kind: "canon", unread: false, what: "Your answer about the Tidewatch Ledger is now canon on “The Tidewatch Ledger”", where: "The Amberwake Accord", when: "Yesterday" },
    { kind: "vote", unread: false, what: "A time vote opened for Tuesday’s session — 4 options", where: "Hollow & Ash", when: "2 days ago" },
    { kind: "rsvp", unread: false, what: "Ade is out for Session 14", where: "The Amberwake Accord", when: "3 days ago" },
    { kind: "transcript", unread: false, what: "Session 13’s summary is ready to review", where: "The Amberwake Accord", when: "6 days ago" },
    { kind: "question", unread: false, gone: true, what: "", where: "Hollow & Ash", when: "8 days ago" },
  ],
};

/* ── Wiki layer ────────────────────────────────────────────────────────────
 * Added for the wiki screens both mockups carry. Everything above this line
 * is untouched; this block only ADDS fields to window.QB. shared/wiki.js
 * renders all of it, so the wiki reads identically in both designs.
 *
 * INVENTED, like the rest of the file: every name, place, rules paraphrase,
 * letter and stat line below was written for this sample.
 *
 * Conventions:
 *   - An in-world date is {label, short, sort}. `sort` is days since
 *     1 Frostmonth, 0 AC (12 months of 30 days), so the two clocks can be
 *     sorted apart: when a thing happened in the world, and the session in
 *     which the party learned it (`learned`; null = not learned yet).
 *   - `vis` says who can see a thing: "all" (the default: everyone in the
 *     campaign), "party" (members of the Lowmoor Irregulars), "gm", or
 *     {only: ["Character name", ...]} (those characters' players and the GM).
 *   - Sessions are referred to by number. 0 means "before play began".
 *   - Article bodies are Markdown with [[wiki links]] and :::gm ... ::: blocks.
 */
(function (QB) {
  'use strict';
  const MONTHS = ['Frostmonth', 'Thawmonth', 'Seedmonth', 'Rainmonth', 'Brightmonth', 'Highsun',
    'Haymonth', 'Harvestmonth', 'Mistmonth', 'Emberfall', 'Stormmonth', 'Deepwinter'];
  const D = (d, m, y, approx) => ({
    label: `${approx ? 'about ' : ''}${d} ${m}, ${y} AC`,
    short: `${d} ${m}`,
    sort: y * 360 + MONTHS.indexOf(m) * 30 + d,
    approx: !!approx,
  });
  const Y = (y, approx) => ({ label: `${approx ? 'about ' : ''}${y} AC`, short: `${y} AC`, sort: y * 360, approx: !!approx });
  const RULES_SRC = 'Pathfinder 2e Core (imported pack)';

  /* ── The in-world calendar: the second clock ────────────────────────── */
  QB.calendar = {
    name: 'The Accord reckoning',
    era: 'AC',
    eraLong: 'years of the Accord',
    months: MONTHS,
    daysPerMonth: 30,
    epoch: { what: 'The Accord signed', date: D(1, 'Frostmonth', 0), learned: 6 },
    today: D(30, 'Rainmonth', 812),
    /* In-world start and end of each session. Cancelled sessions passed no
     * in-world time, so they carry null. Session 14 is planned, not played. */
    sessions: {
      1: { start: D(2, 'Seedmonth', 812), end: D(3, 'Seedmonth', 812) },
      2: { start: D(6, 'Seedmonth', 812), end: D(7, 'Seedmonth', 812) },
      3: { start: D(11, 'Seedmonth', 812), end: D(11, 'Seedmonth', 812) },
      4: { start: D(14, 'Seedmonth', 812), end: D(15, 'Seedmonth', 812) },
      5: null,
      6: { start: D(24, 'Seedmonth', 812), end: D(25, 'Seedmonth', 812) },
      7: { start: D(2, 'Rainmonth', 812), end: D(4, 'Rainmonth', 812) },
      8: { start: D(9, 'Rainmonth', 812), end: D(10, 'Rainmonth', 812) },
      9: null,
      10: { start: D(18, 'Rainmonth', 812), end: D(19, 'Rainmonth', 812) },
      11: { start: D(22, 'Rainmonth', 812), end: D(23, 'Rainmonth', 812) },
      12: { start: D(25, 'Rainmonth', 812), end: D(26, 'Rainmonth', 812) },
      13: { start: D(28, 'Rainmonth', 812), end: D(29, 'Rainmonth', 812) },
      14: { start: D(30, 'Rainmonth', 812), end: D(30, 'Rainmonth', 812), planned: true },
    },
  };

  /* Campaign-level timeline items that belong to no single article. Article
   * timelines (below) are merged in when the whole campaign is shown. */
  QB.timeline = [
    { date: D(1, 'Frostmonth', 0), learned: 6, text: 'The Amberwake Accord is signed in the Amberwake square, ending the Salt War.', article: 'accord-signing' },
    { date: Y(790, true), learned: null, vis: 'gm', text: 'The Tidewatch Company begins charting the tide-gates in secret, against the Accord.', article: 'tidewatch-company' },
    { date: D(2, 'Seedmonth', 812), learned: 1, text: 'Five strangers meet over one ledger in Amberwake.', article: 'amberwake' },
    { date: D(18, 'Rainmonth', 812), learned: 10, text: "Nobody's Bridge goes into the river. Garrow dies.", article: 'nobodys-bridge' },
  ];

  /* ── Rules entries (from an imported pack; paraphrased, one line each) ─ */
  QB.rules = [
    { id: 'rule-concealed', title: 'Concealed', kind: 'Condition', tags: ['condition', 'fog', 'senses'], source: RULES_SRC,
      summary: 'Fog, smoke or dim light around you: anyone targeting you must pass a DC 5 flat check first.' },
    { id: 'rule-slowed', title: 'Slowed', kind: 'Condition', tags: ['condition', 'cold', 'water'], source: RULES_SRC,
      summary: 'You start each turn with fewer actions: as many fewer as the condition’s value.' },
    { id: 'rule-encumbered', title: 'Encumbered', kind: 'Condition', tags: ['condition', 'bulk'], source: RULES_SRC,
      summary: 'Carrying more than you should: you are clumsy 1 and lose 10 feet from every Speed.' },
    { id: 'rule-swim', title: 'Swim', kind: 'Skill action', aliases: ['Swimming'], tags: ['athletics', 'water', 'tide', 'current'], source: RULES_SRC,
      summary: 'One action, an Athletics check to move through water; a strong current or a turning tide raises the DC.' },
    { id: 'rule-hold-breath', title: 'Hold Breath', kind: 'Rule', aliases: ['Drowning'], tags: ['water', 'tide', 'underwater', 'drowning'], source: RULES_SRC,
      summary: 'Underwater you last a number of rounds set by your Constitution, then you start to suffocate.' },
    { id: 'rule-recall-knowledge', title: 'Recall Knowledge', kind: 'Skill action', tags: ['lore', 'secret'], source: RULES_SRC,
      summary: 'One action: roll a fitting skill to remember something useful about a creature, place or thing.' },
    { id: 'rule-rapier', title: 'Rapier', kind: 'Weapon', tags: ['weapon', 'finesse', 'deadly'], source: RULES_SRC,
      summary: 'A light martial blade: 1d6 piercing, finesse, can disarm, and bites harder on a critical hit.' },
    { id: 'rule-marsh-viper', title: 'Marsh viper', kind: 'Creature 2', tags: ['creature', 'animal', 'poison', 'water'], source: RULES_SRC,
      summary: 'A patient ambush snake of reed-beds and shallow water, with a venom that slows.' },
  ];

  /* ── Articles: the showcase set, fully written ──────────────────────── */
  const ODILE_BODY = `Odile Marsh is a surveyor for the [[Tidewatch Company]], working the coast road between [[Amberwake]] and [[Fogshore]]. She is polite, thorough, and writes down more than she is asked to: names, cargo, the state of your boots.

## First meeting

The party met her in Session 2, when she came to [[Lowmoor]] to take [[Bastian Crowe|Bastian]]'s statement about the charter behind the bar. She asked twice whether anyone had been to [[Kettlebridge#The Assay Office]].

## On the coast road

In Session 13 she was glimpsed on the coast road with two armed clerks, walking north. She kept to the edge of the fog, where anyone more than a few yards off would find her [[Concealed]].

- Carries a brass survey rod and a satchel of blank warrants
- Signs her name with a small wren, *never* the full key
- ~~Works alone~~ Has travelled with two clerks since Session 8

> "Nobody is in trouble. I only need to write down where you have been."

She once called a superior, [[Halvard Crane]], "the man who reads what I write". She was in no hurry to leave [[The Drowned Halls|the Halls]] behind her.

## Secrets

The party suspects she knew about the ledger before they did.

:::gm
**Her real orders.** Odile has been sent to recover the ledger before it reaches Kettlebridge, quietly and without a warrant, and to note down everyone who has handled it. She does not know what the twelve landings are for, only that the Provost wants them unmarked.
:::

:::gm
**If the party refuses.** She will not fight. She files a warrant naming all five of them for theft of Company papers, backdated three weeks, and lets the surveyors on the coast road do the rest. If Bastian is there, she offers him his old job back instead.
:::`;

  const ODILE_STATS = {
    name: 'Odile Marsh',
    type: 'npc',
    system: {
      details: { level: { value: 4 }, publicNotes: 'Tidewatch surveyor, third grade.' },
      attributes: { ac: { value: 20 }, hp: { value: 58, max: 58 }, speed: { value: 25, otherSpeeds: [] } },
      perception: { mod: 11, senses: [] },
      saves: { fortitude: { value: 9 }, reflex: { value: 12 }, will: { value: 13 } },
      abilities: { str: { mod: 0 }, dex: { mod: 3 }, con: { mod: 1 }, int: { mod: 3 }, wis: { mod: 4 }, cha: { mod: 2 } },
      skills: {
        diplomacy: { base: 11 }, society: { base: 13 }, stealth: { base: 10 }, survival: { base: 12 },
        athletics: { base: 8 }, 'tidewatch-lore': { base: 13, label: 'Tidewatch Lore' },
      },
      traits: { rarity: 'unique', size: { value: 'med' }, value: ['human', 'humanoid'] },
      languages: { value: ['common'], details: 'Littoral cant' },
    },
    items: [
      { type: 'melee', name: 'Survey rod', system: { bonus: { value: 12 }, damageRolls: [{ damage: '1d8+4', damageType: 'bludgeoning' }], traits: { value: ['shove', 'two-hand-d10'] } } },
      { type: 'melee', name: 'Hand crossbow', system: { bonus: { value: 13 }, range: 60, damageRolls: [{ damage: '1d6+2', damageType: 'piercing' }], traits: { value: ['range-increment-60', 'reload-1'] } } },
      { type: 'action', name: 'Take Your Name', system: { actionType: { value: 'action' }, actions: { value: 1 }, traits: { value: ['auditory', 'concentrate'] },
        description: { value: 'Odile says a creature’s name aloud and writes it down. Until it leaves her sight she gains a +2 circumstance bonus to Perception and Society checks against it, and it cannot Hide from her in fog.' } } },
      { type: 'action', name: 'Warrant Already Written', system: { actionType: { value: 'action' }, actions: { value: 2 }, traits: { value: ['manipulate'] },
        description: { value: 'Odile holds up a signed warrant naming a creature whose name she has taken. Company allies within 30 feet who can see it gain a +1 status bonus to attack rolls against that creature for 1 minute.' } } },
      { type: 'action', name: 'Fog-Wise', system: { actionType: { value: 'reaction' }, actions: { value: null }, traits: { value: [] },
        description: { value: 'Trigger A creature she can see becomes concealed. Effect Odile Steps to keep it in view; for her, the flat check to target it drops to DC 3.' } } },
      { type: 'action', name: 'Behind the Clerk', system: { actionType: { value: 'free' }, actions: { value: null }, traits: { value: [] },
        description: { value: 'Trigger A ranged Strike targets Odile while she is adjacent to an ally. Effect She ducks and gains standard cover against that Strike.' } } },
      { type: 'equipment', name: 'Brass survey rod', system: { quantity: 1 } },
      { type: 'equipment', name: 'Satchel of blank warrants', system: { quantity: 1 } },
      { type: 'equipment', name: 'Hand crossbow with 10 bolts', system: { quantity: 1 } },
    ],
  };

  const ADDER_STATS = {
    name: 'Blackfen adder',
    type: 'npc',
    system: {
      details: { level: { value: 3 } },
      attributes: { ac: { value: 19 }, hp: { value: 45, max: 45 }, speed: { value: 20, otherSpeeds: [{ type: 'swim', value: 20 }] } },
      perception: { mod: 12, senses: ['low-light vision', 'scent (imprecise) 30 feet'] },
      saves: { fortitude: { value: 9 }, reflex: { value: 11 }, will: { value: 7 } },
      abilities: { str: { mod: 3 }, dex: { mod: 4 }, con: { mod: 2 }, int: { mod: -4 }, wis: { mod: 2 }, cha: { mod: -2 } },
      skills: { acrobatics: { base: 9 }, athletics: { base: 8 }, stealth: { base: 11 } },
      traits: { rarity: 'common', size: { value: 'sm' }, value: ['animal', 'amphibious'] },
      languages: { value: [] },
    },
    items: [
      { type: 'melee', name: 'Fangs', system: { bonus: { value: 12 }, damageRolls: [{ damage: '1d8+4', damageType: 'piercing' }], attackEffects: ['blackfen venom'], traits: { value: ['finesse'] } } },
      { type: 'action', name: 'Blackfen Venom', system: { actionType: { value: 'passive' }, actions: { value: null }, traits: { value: ['poison'] },
        description: { value: 'Saving Throw DC 19 Fortitude. Maximum Duration 4 rounds. Stage 1 1d6 poison and clumsy 1 (1 round). Stage 2 1d6 poison and slowed 1 (1 round).' } } },
      { type: 'action', name: 'Sink Away', system: { actionType: { value: 'reaction' }, actions: { value: null }, traits: { value: ['move'] },
        description: { value: 'Trigger A creature moves adjacent to the adder while it is in water. Effect It Swims up to half its Speed and goes under.' } } },
    ],
  };

  const articles = [
    {
      id: 'odile-marsh', title: 'Odile Marsh', type: 'NPC', group: 'People',
      summary: 'Tidewatch surveyor. Polite, thorough, and writes down more than she is asked to.',
      aliases: ['Odile', 'Surveyor Odile'],
      status: [{ label: 'Alive', tone: 'good' }, { label: 'Wary of the party', tone: 'warn' }, { label: 'Last seen · Session 13, the coast road' }],
      fields: [
        { k: 'Status', v: 'Alive' },
        { k: 'Attitude to party', v: 'Wary' },
        { k: 'Last seen', v: 'Session 13 · the coast road' },
        { k: 'Works for', v: '[[Tidewatch Company]] · [[Survey Office]]' },
        { k: 'Pronouns', v: 'she/her' },
        { k: 'Reports to', v: '[[Mercy Adlam]], Provost of Tides', vis: 'gm' },
        { k: 'Knows of the ledger', v: 'Since 7 Rainmonth, three weeks before the party found it', vis: 'gm' },
      ],
      body: ODILE_BODY,
      appearances: [
        { s: 2, note: 'Came to Lowmoor to take Bastian’s statement.' },
        { s: 8, note: 'Sat in on the manifest inquiry with two clerks.' },
        { s: 13, note: 'Glimpsed on the coast road, walking north.' },
      ],
      relationships: [
        { rel: 'Member of', target: 'tidewatch-company', from: 0 },
        { rel: 'Works in', target: 'survey-office', from: 0 },
        { rel: 'Reports to', target: 'mercy-adlam', from: 0, vis: 'gm' },
        { rel: 'Took a statement from', target: 'bastian-crowe', from: 2 },
        { rel: 'Answers to', target: 'Halvard Crane', from: 8, note: 'as far as the party knows' },
      ],
      timeline: [
        { date: D(6, 'Seedmonth', 812), learned: 2, text: 'Takes Bastian’s statement at Lowmoor about the Company charter.' },
        { date: D(7, 'Rainmonth', 812), learned: null, vis: 'gm', text: 'Sent by the Provost to recover the ledger, quietly and without a warrant.' },
        { date: D(29, 'Rainmonth', 812), learned: 13, text: 'Seen on the coast road with two armed clerks.' },
      ],
      statblock: ODILE_STATS,
      statSource: { source: 'foundry-export', label: 'Imported from Foundry', importedAt: '3 Sep', linked: false },
    },
    {
      id: 'tidewatch-company', title: 'Tidewatch Company', type: 'Organisation', group: 'Groups',
      summary: 'A chartered shipping concern out of Amberwake. Holds the coastal survey rights and, apparently, a ledger of landings nobody has heard of.',
      aliases: ['the Tidewatch', 'the Company'],
      status: [{ label: 'Active' }, { label: 'Party standing · Disliked', tone: 'warn' }],
      fields: [
        { k: 'Type', v: 'Chartered company' },
        { k: 'Founded', v: '14 Seedmonth, 611 AC, by charter' },
        { k: 'Seat', v: 'The counting-house, [[Amberwake]]' },
        { k: 'Mark', v: 'A wren and a key, in gilt' },
        { k: 'Head', v: '[[Mercy Adlam]], Provost of Tides', vis: 'gm' },
      ],
      body: `The **Tidewatch Company** is a chartered shipping concern out of [[Amberwake]]. Its charter, the one that hung behind the bar at [[Lowmoor]], grants it the coastal survey rights from the sea wall to [[Fogshore]]. In practice that means its surveyors can stop anyone on the coast road and write down who they are.

## What the party knows

- It keeps survey stations along the coast, each with a bell and a clerk
- Its mark, the wren-and-key, is pressed into the back board of [[The Tidewatch Ledger|the ledger]]
- [[Bastian Crowe]] poured drinks at its Lowmoor house for six years, and left its service in Session 8
- Its rival in everything weighed and measured is the [[Kettlebridge Assay Office]]
- A clerk called [[Petronella Vay]] signs the Company's wage notes

## Standing with the party

| Session | Standing | Why |
|---|:---:|---|
| 2 | Liked | Bastian vouched for the others |
| 8 | Ignored | The manifest inquiry closed without thanks |
| 13 | Disliked | Word of the ledger reached the counting-house |

:::gm
**The Company's true purpose.** Surveying is the cover. The Tidewatch was chartered to keep watch over the tide-gates: old ways under the coast that open on a turning tide and put you out somewhere else entirely. The twelve landings in the ledger are where the gates come out. The Accord's signatories agreed the gates would never be charted. The Company charted them anyway, and the ledger is the only copy.
:::`,
      appearances: [{ s: 2, note: 'The charter behind the bar.' }, { s: 8, note: 'The manifest inquiry.' }, { s: 13, note: 'Its mark on the ledger.' }],
      members: [
        { target: 'odile-marsh', role: 'Surveyor', rank: 'Third grade', from: 0 },
        { target: 'Halvard Crane', role: 'Chief surveyor', rank: 'First grade', from: 0 },
        { target: 'Petronella Vay', role: 'Wages clerk', rank: 'Clerk', from: 0 },
        { target: 'bastian-crowe', role: 'Barman, Lowmoor house', rank: 'Hired hand', from: 0, to: 8, reason: 'left', note: 'Walked out after the manifest inquiry' },
        { target: 'mercy-adlam', role: 'Provost of Tides', rank: 'Head of the Company', from: 0, vis: 'gm' },
      ],
      subgroups: ['survey-office'],
      rival: 'kettlebridge-assay-office',
      relationships: [
        { rel: 'Parent of', target: 'survey-office', from: 0 },
        { rel: 'Rival of', target: 'kettlebridge-assay-office', from: 0 },
        { rel: 'Pays', target: 'sallow-reach-ferrymen', from: 0, vis: 'gm', note: 'for silence about the landings' },
      ],
      timeline: [
        { date: D(14, 'Seedmonth', 611), learned: 2, text: 'Chartered in Amberwake, with the coastal survey rights.' },
        { date: D(10, 'Rainmonth', 812), learned: 8, text: 'Bastian Crowe leaves the Company’s service.' },
        { date: D(28, 'Rainmonth', 812), learned: 13, text: 'The party finds a ledger bearing the Company’s mark.' },
      ],
    },
    {
      id: 'kettlebridge', title: 'Kettlebridge', type: 'Place', group: 'Places',
      summary: 'An assay town on the Amber road, three days inland. Smells of hot metal and wet stone.',
      aliases: ['Kettle Bridge'],
      fields: [
        { k: 'Region', v: 'The Amber road, inland' },
        { k: 'Known for', v: 'The [[Kettlebridge Assay Office|Assay Office]]' },
        { k: 'Map', v: 'No map yet; its marker opens this page' },
        { k: 'Visited', v: 'Session 11' },
      ],
      body: `An assay town on the Amber road, three days inland from [[Amberwake]]. It smells of hot metal and wet stone, and everything that passes through it is weighed.

## The Assay Office

The [[Kettlebridge Assay Office|Assay Office]] weighs, tests and stamps metal and papers for the whole coast. Its mark is a **split-key**: one half is stamped on the thing weighed, and the other half stays in the office's book. [[Nix Tallow|Nix]] recognised the half-mark on the scrap from the abandoned camp as theirs.

## The town

- The toll at the bridge is paid in weight, not coin
- The party stayed two nights at the Brass Kettle in Session 11
- [ ] Ask the Office who weighed the ledger's paper
- [x] Pay the assay fee (120 sp)`,
      appearances: [{ s: 4, note: 'Mentioned: the rigged scale was Kettlebridge-made.' }, { s: 11, note: 'The Assayer’s Thumb.' }],
      relationships: [{ rel: 'Home of', target: 'kettlebridge-assay-office', from: 0 }],
      timeline: [{ date: D(22, 'Rainmonth', 812), learned: 11, text: 'The Assay Office weighs the party’s find and asks where it came from.' }],
    },
    {
      id: 'drowned-halls', title: 'The Drowned Halls', type: 'Place', group: 'Places',
      summary: 'A tidal undercroft beneath the old sea wall. The lower gallery floods on a turning tide.',
      aliases: ['Drowned Halls', 'the Halls'],
      status: [{ label: 'Explored in part' }],
      fields: [
        { k: 'Region', v: 'Under the sea wall, [[Amberwake]]' },
        { k: 'Danger', v: 'Floods on the turn of the tide' },
        { k: 'Visited', v: 'Sessions 12–13' },
        { k: 'Holds', v: 'A tide-gate in the lower gallery', vis: 'gm' },
      ],
      body: `A tidal undercroft beneath the old [[sea wall]] at [[Amberwake]]. The lower gallery floods on a turning tide.

## What we found

1. The landing where we came in, and chalk arrows now under water
2. A flooded passage running north under a ledge; Wren told everyone to stay out of it (a [[Swim]] check was not worth it)
3. A dry stair down to the lower gallery
4. An abandoned camp: a cold fire, a bedroll, and a torn scrap with half a [[split-key]] mark
5. A chamber of edible mushrooms, found by [[Pike]]
6. A way up, following green growth, onto open shore at [[Fogshore]]

> Nobody said the obvious thing out loud: one night underground, ninety miles of coast.

:::gm
**Why they came out ninety miles south.** The lower gallery holds a tide-gate. On a turning tide it opens, and anyone who walks through it comes out at the far landing, here the tideline at Fogshore. The party walked through it in the dark without knowing. The abandoned camp belonged to a Company surveyor who went through the other way and has not come back.
:::`,
      appearances: [{ s: 12, note: 'Found the way in from the sea wall.' }, { s: 13, note: 'The Drowned Halls.' }],
      relationships: [{ rel: 'Lies beneath', target: 'sea-wall', from: 0 }],
      timeline: [
        { date: D(26, 'Rainmonth', 812, true), learned: 13, text: 'Someone leaves a camp in the lower gallery in a hurry.' },
        { date: D(28, 'Rainmonth', 812), learned: 13, text: 'The party wakes to find the marked passage flooded.' },
      ],
      map: 'halls',
    },
    {
      id: 'split-key', title: 'The split-key', type: 'Item', group: 'Things',
      summary: 'A brass key milled in two halves. The Kettlebridge assay office stamps its mark on anything it has weighed.',
      aliases: ['split-key', 'split key', 'the brass split-key'],
      fields: [
        { k: 'Holder', v: '[[Nix Tallow]]' },
        { k: 'Found', v: 'Session 13, the abandoned camp, by [[Bastian Crowe]]' },
        { k: 'Maker', v: 'The [[Kettlebridge Assay Office]]' },
        { k: 'Other half', v: 'In the Assay Office book, with a copy in the Tidewatch vault', vis: 'gm' },
      ],
      body: `A brass key milled in two halves that only turn together. Bastian found one half in the abandoned camp in [[The Drowned Halls]], beside a torn scrap showing the same half-mark. [[Nix Tallow|Nix]] identified the mark as the [[Kettlebridge#The Assay Office|Kettlebridge assay office]]'s.

- Only one half is here; the teeth where the halves meet are worn
- The bow is stamped with a number: 4-11

:::gm
The number is a folio in the Assay Office's book. Folio 4-11 records the weighing of the ledger's paper, for the Tidewatch Company, eleven years ago.
:::`,
      custody: [
        { s: 13, who: 'Bastian Crowe', what: 'Found in the abandoned camp' },
        { s: 13, who: 'Nix Tallow', what: 'Given to Nix by Bastian, to read the mark' },
      ],
      appearances: [{ s: 13, note: 'Found in the abandoned camp.' }],
      timeline: [{ date: D(28, 'Rainmonth', 812), learned: 13, text: 'Found by Bastian in the abandoned camp and handed to Nix.' }],
    },
    {
      id: 'drowned-tide-ring', title: 'Ring of the Drowned Tide', playerTitle: 'A tarnished silver ring', unidentified: true,
      type: 'Item', group: 'Things',
      summary: 'A tarnished silver ring from the tideline at Sallow Reach. The stone is sea-worn, and nobody has named it.',
      aliases: ['tarnished silver ring', 'the ring', 'silver ring'],
      status: [{ label: 'Unidentified', tone: 'warn' }],
      fields: [
        { k: 'Holder', v: '[[Wren Halloway]]' },
        { k: 'Found', v: 'Session 12, the tideline at [[Sallow Reach]]' },
        { k: 'Identified', v: 'Not yet' },
        { k: 'True name', v: 'Ring of the Drowned Tide', vis: 'gm' },
        { k: 'What it does', v: 'Opens a tide-gate for its wearer, once per turning tide', vis: 'gm' },
      ],
      body: `A plain silver band, black with tarnish, set with a sea-worn stone that looks grey until it is wet. [[Wren Halloway|Wren]] took it from the tideline at [[Sallow Reach]] in Session 12 and has worn it since.

- Cold to the touch, even after a day on a finger
- Nix could not name the metal of the setting

:::gm
**Ring of the Drowned Tide.** A Tidewatch officer's ring. Worn by someone standing in a tide-gate on a turning tide, it opens the gate, which is why the party came through the Halls at all: Wren was wearing it. The Company will want it back more than the ledger.
:::`,
      custody: [{ s: 12, who: 'Wren Halloway', what: 'Taken from the tideline at Sallow Reach' }],
      appearances: [{ s: 12, note: 'Found at the tideline.' }],
      timeline: [
        { date: D(26, 'Rainmonth', 812), learned: 12, text: 'Wren takes a tarnished silver ring from the tideline at Sallow Reach.' },
        { date: Y(801), learned: null, vis: 'gm', text: 'The Ring of the Drowned Tide is lost off Sallow Reach with its Tidewatch officer.' },
      ],
    },
    {
      id: 'rapier-plus-one', title: '+1 striking rapier', type: 'Item', group: 'Things', rule: 'rule-rapier',
      summary: 'Ossian’s blade, runed at Kettlebridge. Based on the rules entry Rapier.',
      aliases: ['Ossian’s rapier'],
      fields: [{ k: 'Holder', v: '[[Ossian Vale]]' }, { k: 'Based on', v: 'Rules entry [[Rapier]]' }, { k: 'Runes', v: '+1 potency, striking' }],
      body: `Ossian's rapier, which he has carried since before the party met. The runes were etched at [[Kettlebridge]] in Session 11, on credit the party has since paid off.`,
      custody: [
        { s: 1, who: 'Ossian Vale', what: 'Carried from the start, a plain rapier' },
        { s: 11, who: 'Ossian Vale', what: 'Runed +1 striking at Kettlebridge' },
      ],
      appearances: [{ s: 11, note: 'Runed at Kettlebridge.' }],
    },
    {
      id: 'garrow', title: 'Garrow', type: 'Hireling', group: 'People',
      summary: 'A porter the party hired for the manifest work. Died at Nobody’s Bridge.',
      status: [{ label: 'Dead', tone: 'live' }, { label: 'Died · Session 10' }],
      fields: [
        { k: 'Role', v: 'Porter and lamp-carrier' },
        { k: 'Hired', v: 'Session 8, Amberwake, 4 sp a day' },
        { k: 'Died', v: 'Session 10, [[Nobody’s Bridge]]' },
      ],
      body: `Garrow carried the lamps and most of the rope for three sessions and complained about neither. He was on the timber bridge when it went into the river at [[Nobody's Bridge]], and the party could not reach him.

The party paid for his burial at [[Kettlebridge]] and sent his last pay to a sister in [[Lowmoor]].

:::gm
The bridge was cut. Garrow saw who did it on the far bank and was trying to shout a name when the timbers went.
:::`,
      appearances: [{ s: 8, note: 'Hired in Amberwake.' }, { s: 10, note: 'Died at Nobody’s Bridge.' }],
      relationships: [{ rel: 'Hired by', target: 'party:lowmoor-irregulars', from: 8, to: 10 }],
    },
    {
      id: 'mercy-adlam', title: 'Mercy Adlam', type: 'NPC', group: 'People', vis: 'gm',
      summary: 'Provost of Tides and head of the Tidewatch Company. The party has never heard her name.',
      aliases: ['the Provost', 'Provost of Tides'],
      fields: [{ k: 'Role', v: 'Provost of Tides' }, { k: 'Attitude to party', v: 'Unaware of them, for now' }],
      body: `Runs the Tidewatch from a room with no windows above the counting-house. Sent [[Odile Marsh]] after the ledger.`,
      relationships: [{ rel: 'Heads', target: 'tidewatch-company', from: 0 }],
    },

    /* ── Lighter articles: summaries, so lists aren't thin ──────────────── */
    { id: 'amberwake', title: 'Amberwake', type: 'Place', group: 'Places', map: 'amberwake',
      summary: 'The harbour city where the Accord was signed, and where the Tidewatch keeps its counting-house.',
      body: `The harbour city at the north end of the coast. The Accord was signed in its square, and the [[Tidewatch Company]] keeps its counting-house on the hill above the harbour.`,
      appearances: [{ s: 1 }, { s: 3 }, { s: 4 }, { s: 6 }, { s: 8 }] },
    { id: 'lowmoor', title: 'Lowmoor', type: 'Place', group: 'Places',
      summary: 'A crossroads village on the marsh edge: Bastian’s old bar, and the party’s room above it.',
      appearances: [{ s: 2, note: 'Bastian’s old bar.' }] },
    { id: 'sallow-reach', title: 'Sallow Reach', type: 'Place', group: 'Places',
      summary: 'A ferry landing where the Sallow meets the sea. The ferrymen do not take coin.',
      appearances: [{ s: 12 }] },
    { id: 'fogshore', title: 'Fogshore', type: 'Place', group: 'Places', status: [{ label: 'The party is here', tone: 'good' }],
      summary: 'A fishing village under near-constant fog, ninety miles south of the sea wall. Where the party is now.',
      appearances: [{ s: 13, note: 'Came out onto the shore here.' }] },
    { id: 'sea-wall', title: 'The sea wall', type: 'Place', group: 'Places', aliases: ['sea wall', 'the old sea wall'],
      summary: 'The old sea wall at Amberwake. Something under it floods twice a day.',
      appearances: [{ s: 12 }, { s: 13 }] },
    { id: 'coast-road', title: 'The coast road', type: 'Place', group: 'Places',
      summary: 'Fog to the knee, a bell somewhere ahead, and Tidewatch surveyors taking notes.' },
    { id: 'nobodys-bridge', title: 'Nobody’s Bridge', type: 'Event', group: 'Events', aliases: ["Nobody's Bridge"],
      summary: 'The timber bridge on the Amber road that went into the river with the party on it. Garrow died.',
      appearances: [{ s: 10 }],
      timeline: [{ date: D(18, 'Rainmonth', 812), learned: 10, text: 'The bridge goes into the river mid-crossing.' }] },
    { id: 'accord-signing', title: 'The Accord signed', type: 'Event', group: 'Events', aliases: ['the Accord', 'Accord'],
      summary: '1 Frostmonth, 0 AC: the Amberwake Accord ends the Salt War. Every date on the coast counts from it.',
      body: `The Amberwake Accord ended [[The Salt War]] and fixed the calendar: every date on the coast is counted in years of the Accord. The party heard it read aloud in full in Session 6.`,
      appearances: [{ s: 6, note: 'Read aloud in full.' }] },
    { id: 'survey-office', title: 'Survey Office', type: 'Organisation', group: 'Groups', parent: 'tidewatch-company',
      summary: 'The Tidewatch branch that walks the coast road with rods, bells and warrants.',
      relationships: [{ rel: 'Part of', target: 'tidewatch-company', from: 0 }] },
    { id: 'kettlebridge-assay-office', title: 'Kettlebridge Assay Office', type: 'Organisation', group: 'Groups',
      aliases: ['Assay Office', 'the assay office'],
      summary: 'Weighs, tests and stamps anything of value on the coast. Its mark is a split-key.',
      relationships: [{ rel: 'Rival of', target: 'tidewatch-company', from: 0 }],
      appearances: [{ s: 4 }, { s: 11 }] },
    { id: 'sallow-reach-ferrymen', title: 'Sallow Reach ferrymen', type: 'Organisation', group: 'Groups',
      aliases: ['the ferrymen'],
      summary: 'The ferry families at Sallow Reach. They will carry you for free if you carry something for them.',
      appearances: [{ s: 12 }] },
    { id: 'tamsin-reed', title: 'Tamsin Reed', type: 'NPC', group: 'People', aliases: ['the ferryman'],
      summary: 'The ferryman at Sallow Reach. Would not take coin; asked the party to carry a crate instead.',
      status: [{ label: 'Alive', tone: 'good' }, { label: 'Friendly' }],
      body: `Runs the first boat at [[Sallow Reach]]. Her nephew [[Sim Ashgrove]] rows the second.`,
      appearances: [{ s: 12, note: 'Carried the party for a crate.' }] },
    { id: 'pike', title: 'Pike', type: 'Companion', group: 'People',
      summary: 'A marsh hound, mostly loyal. Joined in Session 7 and has not left.',
      appearances: [{ s: 7, note: 'Arrived. Stayed.' }, { s: 13, note: 'Found the mushrooms.' }] },
    { id: 'blackfen-antidote', title: 'Blackfen antidote', type: 'Item', group: 'Things',
      summary: 'Two doses left. Tastes of liquorice and regret.' },
    { id: 'blackfen-adder', title: 'Blackfen adder', type: 'Creature', group: 'Lore', rule: 'rule-marsh-viper',
      summary: 'A small amphibious snake of the Sallow marsh. Poison, then patience.',
      statblock: ADDER_STATS,
      statSource: { source: 'rules-entry', rule: 'rule-marsh-viper', label: 'Based on rules entry Marsh viper — Make it mine', note: 'Copied from the rules entry, raised a level, and given blackfen venom.' },
      appearances: [{ s: 7, note: 'Two of them, in the reeds.' }] },
    { id: 'ossian-vale', title: 'Ossian Vale', type: 'PC', group: 'People', summary: 'Rogue 6, played by Priya. Roped himself to Wren; fell in anyway.',
      body: `A rogue from the Lowmoor ferries, now with the party for thirteen sessions. He roped himself to [[Wren Halloway]] at [[The Drowned Halls]] and fell in anyway.

:::for Ossian Vale
**The debt.** Ossian owes forty crowns to a clerk at the [[Survey Office]], signed for in Session 9. He has told nobody, including Wren.
:::` },
    { id: 'wren-halloway', title: 'Wren Halloway', type: 'PC', group: 'People', aliases: ['Wren'], summary: 'Druid 6, played by Marcus. Reads water, and Pike.' },
    { id: 'bastian-crowe', title: 'Bastian Crowe', type: 'PC', group: 'People', aliases: ['Bastian'], summary: 'Fighter 6, played by Tomás. Poured drinks for the Tidewatch for six years.' },
    { id: 'nix-tallow', title: 'Nix Tallow', type: 'PC', group: 'People', aliases: ['Nix'], summary: 'Alchemist 6, played by Ines. Not saying it’s a conspiracy; saying it’s a filing system.' },
    { id: 'sister-quill', title: 'Sister Quill', type: 'PC', group: 'People', aliases: ['Quill'], summary: 'Cleric 6, played by Ade. Missed Session 13, and has been somewhere worth asking about.' },
    { id: 'hesper-doyle', title: 'Hesper Doyle', type: 'PC', group: 'People', status: [{ label: 'Former member' }],
      summary: 'Wizard, played by Jun. With the party for Sessions 1–6, then moved to the Tuesday group.' },

    /* ── Quests (quest articles) ─────────────────────────────────────────── */
    {
      id: 'tidewatch-ledger', title: 'The Tidewatch Ledger', type: 'Quest', group: 'Quests',
      summary: 'A water-stained ledger from the tideline: a coastal map, twelve unmarked landings, and the Company’s mark.',
      aliases: ['the ledger', 'Tidewatch ledger'],
      quest: {
        status: 'active', arc: 'drowned-road', started: 13,
        giver: null, giverNote: 'Nobody. Found under a stone at the tideline.',
        reward: 'Unknown',
        objectives: [
          { text: 'Find where it came from', done: true, s: 13, note: 'The abandoned camp in the Drowned Halls' },
          { text: 'Have the split-key mark read at Kettlebridge' },
          { text: 'Learn what the twelve landings are' },
          { text: 'Find the tide-gate beneath the sea wall', vis: 'gm' },
          { text: 'Decide whether to return it to Odile Marsh', vis: 'gm' },
        ],
        markers: ['m-landing-found', 'm-landing-1', 'm-landing-2', 'm-landing-3', 'm-landing-4', 'm-landing-5', 'm-landing-6',
          'm-landing-7', 'm-landing-8', 'm-landing-9', 'm-landing-10', 'm-landing-11', 'h-camp'],
      },
      body: `Under a stone at the tideline, [[Bastian Crowe|Bastian]] turned up a water-stained ledger. Inside is a coastal map with a dozen unmarked landings. On the back board, in faded gilt, is the wren-and-key of the [[Tidewatch Company]].

## What we know

- The half-mark on the torn scrap matches the [[Kettlebridge#The Assay Office|Assay Office]]'s [[split-key]]
- One landing is the tideline where the ledger lay; the rest are unmarked (see [[The twelve landings]])
- [[Odile Marsh]] was on the coast road the same morning

## Reward

Nobody has offered one. Yet.

:::gm
**Reward.** The Company will pay 400 gp for the ledger's quiet return, through Odile. The Accord's surviving signatories would pay far more to see it burned, and more again to have it read aloud in the Amberwake square.
:::`,
      appearances: [{ s: 13, note: 'Found at the tideline.' }],
      timeline: [
        { date: D(1, 'Frostmonth', 0), learned: 6, text: 'The Accord is signed. The coast below the tideline is not to be charted.' },
        { date: Y(790, true), learned: null, vis: 'gm', text: 'The Company begins charting the tide-gates in secret; the ledger is started.' },
        { date: D(26, 'Rainmonth', 812, true), learned: 13, text: 'Someone abandons a camp in the Halls in a hurry.' },
        { date: D(28, 'Rainmonth', 812), learned: 13, text: 'Bastian finds the ledger under a stone at the tideline.' },
      ],
    },
    {
      id: 'ferrymans-crate', title: 'The Ferryman’s Crate', type: 'Quest', group: 'Quests', aliases: ["The Ferryman's Crate"],
      summary: 'Free passage at Sallow Reach, in exchange for carrying one crate south and not opening it.',
      quest: {
        status: 'active', arc: 'drowned-road', started: 12, giver: 'tamsin-reed', reward: 'Free passage at Sallow Reach, both ways',
        objectives: [
          { text: 'Carry the crate to the bell-house at Fogshore' },
          { text: 'Do not open it', done: true, s: 12, note: 'So far' },
          { text: 'The crate holds Company survey rods bound for the far landing', vis: 'gm' },
        ],
        markers: ['m-sallow-reach', 'm-fogshore'],
      },
      body: `[[Tamsin Reed]] would not take coin. She asked for the crate to be carried to the [[Fogshore bell-house]] instead.`,
      appearances: [{ s: 12 }],
    },
    {
      id: 'bell-rumour', title: 'A Bell on the Coast Road', type: 'Quest', group: 'Quests', vis: 'party',
      summary: 'Someone rings a bell on the coast road at night. Wren heard it through the fog, twice.',
      quest: { status: 'rumoured', arc: 'drowned-road', started: 13, postedBy: 'Wren Halloway', awaiting: true, giver: null, reward: 'Unknown',
        objectives: [{ text: 'Find out who rings the bell, and for whom' }] },
    },
    { id: 'warehouse', title: 'What the Warehouse Held', type: 'Quest', group: 'Quests',
      summary: 'Empty crates, a full manifest, and the first sight of the wren-and-key.',
      quest: { status: 'completed', arc: 'five-strangers', started: 3, ended: 3, giver: null, giverNote: 'A dockside rumour', reward: '60 sp, and a manifest nobody else wanted',
        objectives: [{ text: 'Get into the quiet warehouse', done: true, s: 3 }, { text: 'Find out what was shipped', done: true, s: 3 }] } },
    { id: 'rigged-scale', title: 'The Rigged Scale', type: 'Quest', group: 'Quests',
      summary: 'Nix proved the public scale in Amberwake was rigged, and was nearly arrested for it.',
      quest: { status: 'completed', arc: 'five-strangers', started: 4, ended: 4, giver: 'kettlebridge-assay-office', reward: 'The Assay Office’s good word',
        objectives: [{ text: 'Prove the scale is rigged', done: true, s: 4 }, { text: 'Stay out of the lock-up', done: true, s: 4 }] } },
    { id: 'hear-the-accord', title: 'Hear the Accord Read', type: 'Quest', group: 'Quests',
      summary: 'Sit through the Accord, read aloud in full, and find out what it forbids.',
      quest: { status: 'completed', arc: 'five-strangers', started: 6, ended: 6, giver: null, reward: 'The Accord, in full (a handout)',
        objectives: [{ text: 'Be in the square for the reading', done: true, s: 6 }] } },
    { id: 'pikes-owner', title: 'Find Pike’s Owner', type: 'Quest', group: 'Quests',
      summary: 'Pike had a collar. The party asked around, briefly.',
      quest: { status: 'abandoned', arc: 'long-manifest', started: 7, ended: 7, giver: null, reward: 'None', note: 'Pike made the decision for everyone.',
        objectives: [{ text: 'Ask at Sallow Reach about the collar' }] } },
    { id: 'file-manifest', title: 'File the Manifest', type: 'Quest', group: 'Quests',
      summary: 'Six hours of paperwork for the Tidewatch, and one genuinely frightening clerk.',
      quest: { status: 'completed', arc: 'long-manifest', started: 8, ended: 8, giver: 'tidewatch-company', reward: '300 sp in wages',
        objectives: [{ text: 'Reconcile the manifest', done: true, s: 8 }, { text: 'Get it signed', done: true, s: 8 }] } },
    { id: 'across-the-bridge', title: 'Across Nobody’s Bridge', type: 'Quest', group: 'Quests',
      summary: 'Get the cargo, and Garrow, over the river. Neither made it.',
      quest: { status: 'failed', arc: 'long-manifest', started: 10, ended: 10, giver: null, reward: 'None',
        objectives: [{ text: 'Cross with the cargo', s: 10 }, { text: 'Keep Garrow alive', s: 10 }] } },
    { id: 'who-weighed', title: 'Who Weighed the Find', type: 'Quest', group: 'Quests',
      summary: 'Kettlebridge weighed what the party found and wanted to know where it came from.',
      quest: { status: 'completed', arc: 'long-manifest', started: 11, ended: 11, giver: 'kettlebridge-assay-office', reward: 'A reading of the find, and a question back',
        objectives: [{ text: 'Have the find weighed', done: true, s: 11 }] } },

    /* ── Handouts (document articles, revealed by a reveal record) ─────── */
    { id: 'tidewatch-charter', title: 'Tidewatch charter', type: 'Handout', group: 'Lore',
      summary: 'The Company’s charter, framed behind the bar at Lowmoor. Nobody had read it.',
      handout: { kind: 'image', motif: 'charter', reveal: { s: 2, to: 'everyone' } } },
    { id: 'amberwake-accord', title: 'The Amberwake Accord', type: 'Handout', group: 'Lore',
      summary: 'The document the campaign is named for, read aloud in full.',
      handout: { kind: 'pdf', motif: 'accord', pages: 4, reveal: { s: 6, to: 'everyone' } } },
    { id: 'quill-letter', title: 'Letter from Sister Quill', type: 'Handout', group: 'Lore',
      summary: 'A note left for Wren before Session 13.',
      handout: { kind: 'text', motif: 'letter', reveal: { s: 12, to: ['Wren Halloway'] } },
      body: `Wren. I am not coming into the Halls; don't ask the others to wait. There is a bell on the coast road that nobody admits to ringing, and I mean to find out who pays the ringer. Burn this. Q.` },
    { id: 'ossian-marker', title: 'A marker, returned', type: 'Handout', group: 'Lore',
      summary: 'Ossian’s own IOU to the Survey Office, slipped back under his door with a second signature on it.',
      handout: { kind: 'text', motif: 'letter', reveal: { s: 13, to: ['Ossian Vale'] } },
      body: `Forty crowns, to the Survey Office, signed O. Vale. Below it, in a clerk's hand: *Settled. You will be asked for something else instead.* The second signature is a wren.` },
    { id: 'ledger-map', title: 'The ledger’s map', type: 'Handout', group: 'Lore', aliases: ["The ledger's map"],
      summary: 'Twelve landings, none of them named.',
      handout: { kind: 'image', motif: 'map', reveal: { s: 13, to: ['Bastian Crowe'] } } },
    { id: 'surveyors-warrant', title: 'Surveyor’s warrant', type: 'Handout', group: 'Lore', aliases: ["Surveyor's warrant"],
      summary: 'Signed, sealed, and dated three weeks from now.',
      handout: { kind: 'image', motif: 'warrant', reveal: { s: 14, to: 'everyone' } } },
    { id: 'wanted-poster', title: 'Wanted: five strangers', type: 'Handout', group: 'Lore',
      summary: 'For the coast road, if the party turns Odile down.',
      handout: { kind: 'image', motif: 'poster', reveal: null, prep: 'Prepared for Session 14' } },
  ];

  /* The sample holds a representative slice of the wiki; QB.wiki.counts above
   * describes the whole of it (63 pages), so lists can say "showing 40 of 63". */
  QB.wiki.articles = articles;
  QB.wiki.groups = ['People', 'Places', 'Groups', 'Things', 'Events', 'Lore', 'Quests'];
  QB.quests = articles.filter((a) => a.quest).map((a) => a.id);
  QB.handouts = articles.filter((a) => a.handout).map((a) => a.id);

  /* Story arcs, shown as chapters of the quest log. */
  QB.arcs = [
    { id: 'five-strangers', title: 'Five Strangers', from: 1, to: 6, status: 'concluded', line: 'How they met, a rigged scale, and the Accord read aloud.' },
    { id: 'long-manifest', title: 'The Long Manifest', from: 7, to: 11, status: 'concluded', line: 'Paperwork, a bridge, and a find that Kettlebridge wanted to weigh.' },
    { id: 'drowned-road', title: 'The Drowned Road', from: 12, to: null, status: 'active', line: 'A ferry, a flooded undercroft, and a ledger nobody was meant to find.' },
  ];

  /* ── Parties: a campaign can hold several ───────────────────────────── */
  QB.memberReasons = { joined: 'Joined', left: 'Left', retired: 'Retired', died: 'Died', captured: 'Captured', swapped: 'Swapped character' };
  QB.parties = [
    {
      id: 'lowmoor-irregulars', name: 'The Lowmoor Irregulars', main: true,
      base: { label: 'A room above the Lowmoor bar', article: 'lowmoor', note: 'Two beds, one window, and a trapdoor to the cellar. Rented from the landlord Bastian used to pour for.' },
      fund: {
        balance: 1250, unit: 'sp',
        moves: [
          { s: 8, amt: 300, what: 'Wages for the manifest work' },
          { s: 10, amt: -180, what: 'Garrow’s burial, and his last pay sent to his sister' },
          { s: 11, amt: -120, what: 'Assay fee at Kettlebridge' },
          { s: 13, amt: 1250, what: 'Strongbox in the abandoned camp' },
        ],
      },
      xp: { level: 6, xp: 480, next: 1000, from: 13, note: 'Levelled to 6 after Session 12. 480 XP from Session 13.' },
      allies: [{ target: 'kettlebridge-assay-office' }, { target: 'sallow-reach-ferrymen' }, { target: 'tamsin-reed' }],
      enemies: [{ target: 'tidewatch-company', note: 'Disliked, and getting worse' }, { target: 'mercy-adlam', vis: 'gm', note: 'Knows their names; they do not know hers' }],
      quests: ['tidewatch-ledger', 'ferrymans-crate'],
      members: [
        { name: 'Ossian Vale', article: 'ossian-vale', kind: 'pc', player: 'Priya', cls: 'Rogue 6', spans: [{ from: 1, in: 'joined', where: 'Amberwake' }] },
        { name: 'Wren Halloway', article: 'wren-halloway', kind: 'pc', player: 'Marcus', cls: 'Druid 6', spans: [{ from: 1, in: 'joined', where: 'Amberwake' }] },
        { name: 'Sister Quill', article: 'sister-quill', kind: 'pc', player: 'Ade', cls: 'Cleric 6', spans: [{ from: 1, in: 'joined', where: 'Amberwake' }], absent: [13] },
        { name: 'Nix Tallow', article: 'nix-tallow', kind: 'pc', player: 'Ines', cls: 'Alchemist 6', spans: [{ from: 1, in: 'joined', where: 'Amberwake' }] },
        { name: 'Bastian Crowe', article: 'bastian-crowe', kind: 'pc', player: 'Tomás', cls: 'Fighter 6', spans: [{ from: 2, in: 'joined', where: 'Lowmoor' }] },
        { name: 'Pike', article: 'pike', kind: 'companion', cls: 'Marsh hound', of: 'Wren Halloway', spans: [{ from: 7, in: 'joined', where: 'Sallow marsh' }] },
        { name: 'Hesper Doyle', article: 'hesper-doyle', kind: 'pc', player: 'Jun', cls: 'Wizard 3', spans: [{ from: 1, to: 6, in: 'joined', out: 'left', where: 'Amberwake', note: 'Moved to the Tuesday group' }] },
        { name: 'Garrow', article: 'garrow', kind: 'hireling', cls: 'Porter', spans: [{ from: 8, to: 10, in: 'joined', out: 'died', where: 'Amberwake', note: 'Nobody’s Bridge' }] },
      ],
    },
    {
      id: 'tuesday-watch', name: 'The Tuesday Watch',
      note: 'A second table in the same world. It meets on alternate Tuesdays and shares the campaign’s session count.',
      base: { label: 'The Brass Kettle, Kettlebridge', article: 'kettlebridge' },
      fund: { balance: 85, unit: 'sp', moves: [] },
      xp: { level: 4, xp: 210, next: 1000 },
      allies: [], enemies: [], quests: [],
      members: [
        { name: 'Hesper Doyle', article: 'hesper-doyle', kind: 'pc', player: 'Jun', cls: 'Wizard 4', spans: [{ from: 7, in: 'joined', note: 'Came over from the Lowmoor Irregulars' }] },
        { name: 'Tobiah Fenn', kind: 'pc', player: 'Sol', cls: 'Investigator 4', spans: [{ from: 10, in: 'swapped', note: 'Replaced Marta Greave' }] },
        { name: 'Marta Greave', kind: 'pc', player: 'Sol', cls: 'Champion 3', spans: [{ from: 7, to: 9, in: 'joined', out: 'swapped', note: 'Sol swapped to Tobiah Fenn' }] },
      ],
    },
  ];

  /* ── Items: ledger lines, and notable items that are articles ───────── */
  QB.items = {
    'lowmoor-irregulars': {
      ledger: [
        { name: 'Blackfen antidote', article: 'blackfen-antidote', qty: 2, holder: 'Party pool', s: 13 },
        { name: 'Arrows', qty: 50, holder: 'Ossian Vale' },
        { name: 'Rope (50 ft)', qty: 1, holder: 'Ossian Vale' },
        { name: 'Trail rations', qty: '9 days', holder: 'Party pool' },
        { name: 'Minor healing potion', qty: 3, holder: 'Sister Quill' },
        { name: 'Alchemist’s chalk', qty: 6, holder: 'Nix Tallow' },
        { name: 'Survey lantern', qty: 1, holder: 'Bastian Crowe', s: 13, note: 'From the abandoned camp' },
      ],
      /* Holder and history come from each article's `custody`. */
      notable: [{ article: 'split-key' }, { article: 'drowned-tide-ring' }, { article: 'rapier-plus-one' }],
    },
    'tuesday-watch': { ledger: [{ name: 'Lantern oil', qty: 4, holder: 'Party pool' }], notable: [] },
  };

  /* ── Reputation, on the Pathfinder 2e preset scale (best to worst) ──── */
  QB.reputation = {
    preset: 'Pathfinder 2e',
    scale: ['Revered', 'Admired', 'Liked', 'Ignored', 'Disliked', 'Hated', 'Hunted'],
    start: 'Ignored',
    party: 'lowmoor-irregulars',
    tracks: [
      { org: 'tidewatch-company', history: [
        { s: 2, level: 'Liked', why: 'Bastian vouched for the others' },
        { s: 8, level: 'Ignored', why: 'The manifest inquiry closed without thanks' },
        { s: 13, level: 'Disliked', why: 'Word of the ledger reached the counting-house' },
      ] },
      { org: 'kettlebridge-assay-office', history: [{ s: 11, level: 'Liked', why: 'Paid the fee and told the truth about the find' }] },
      { org: 'sallow-reach-ferrymen', history: [{ s: 12, level: 'Admired', why: 'Carried the crate without asking what was in it' }] },
    ],
  };

  /* ── Maps: 2 atlases, 4 maps. Coordinates are in each map's viewBox. ─── */
  const landings = [
    ['Gull Stair', 104, 16], ['Oyster Step', 100, 50], ['Salt Gap', 104, 76], ['Heron Steps', 100, 100],
    ['Ninefathom', 110, 134], ['Cold Quay', 106, 158], ['Bellrock', 104, 196], ['Widow’s Shelf', 116, 220],
    ['Brine Hollow', 120, 236], ['Lantern Cut', 122, 282], ['Scald Point', 128, 294],
  ].map(([label, x, y], i) => ({
    id: `m-landing-${i + 1}`, map: 'coast', x, y, kind: 'quest', quest: 'tidewatch-ledger', vis: 'gm', label,
    line: `Landing ${i + 1} of the twelve in the ledger. The party has not found it.`,
  }));

  QB.maps = {
    atlases: [
      { id: 'amber-coast', name: 'The Amber Coast', root: 'coast' },
      { id: 'glass-archipelago', name: 'The Glass Archipelago', root: 'glass', vis: 'gm', note: 'Unexplored' },
    ],
    list: [
      { id: 'coast', atlas: 'amber-coast', level: 1, name: 'The Amber Coast', scale: 'Region', parent: null, w: 400, h: 300, bar: { label: '30 miles', px: 75 },
        shapes: [
          { k: 'land', d: 'M0 0H400V300H0Z' },
          { k: 'sea', d: 'M0 0H112C98 30 126 52 112 84C98 116 132 140 116 176C102 210 146 232 128 300H0Z' },
          { k: 'marsh', d: 'M168 178C186 160 232 162 244 180S238 214 210 216 162 206 160 194Z' },
          { k: 'river', d: 'M398 44C340 62 300 84 262 100S196 140 156 160 124 174 116 176' },
          { k: 'road', d: 'M140 58C190 64 232 88 262 100S312 114 334 122' },
          { k: 'road', d: 'M140 58C132 100 126 140 130 176S156 238 172 268' },
          { k: 'wall', d: 'M102 30L116 54' },
          { k: 'hills', d: 'M300 190l8-10 8 10M318 204l8-10 8 10M340 186l8-10 8 10M286 222l8-10 8 10M352 212l8-10 8 10' },
          { k: 'text', x: 46, y: 150, t: 'Amber Sea' },
          { k: 'text', x: 236, y: 80, t: 'the Amber road', small: true },
          { k: 'text', x: 318, y: 240, t: 'The Downs', small: true },
        ] },
      { id: 'amberwake', atlas: 'amber-coast', level: 2, name: 'Amberwake', scale: 'City', parent: 'coast', w: 400, h: 300, bar: { label: '200 yards', px: 60 },
        shapes: [
          { k: 'land', d: 'M0 0H400V300H0Z' },
          { k: 'sea', d: 'M0 0H92C82 60 96 118 124 150C152 180 204 186 214 226C220 262 196 290 186 300H0Z' },
          { k: 'wall', d: 'M88 14C82 64 94 118 122 148' },
          { k: 'wall', d: 'M124 150C156 168 176 196 168 232' },
          { k: 'road', d: 'M130 60H350M170 40V140M236 36V290M300 70V270M200 206H360M150 110H340' },
          { k: 'block', d: 'M180 70h44v32h-44zM246 70h44v32h-44zM312 80h34v24h-34zM180 118h44v18h-44zM246 118h44v30h-44zM312 118h34v40h-34zM246 216h44v40h-44zM312 216h34v36h-34zM190 150h36v44h-36z' },
          { k: 'text', x: 56, y: 230, t: 'Amber Sea' },
        ] },
      { id: 'halls', atlas: 'amber-coast', level: 3, name: 'The Drowned Halls', scale: 'Local', parent: 'amberwake', w: 400, h: 300, bar: { label: '100 feet', px: 60 },
        shapes: [
          { k: 'rock', d: 'M0 0H400V300H0Z' },
          { k: 'floor', d: 'M56 60C96 52 128 70 150 84S204 140 222 166M222 166C254 156 282 148 306 146M222 166C204 198 182 226 160 244M160 244C204 246 240 226 270 212S324 240 346 254' },
          { k: 'water', d: 'M126 70C146 58 172 66 178 82S168 108 146 104 112 84 126 70Z' },
          { k: 'water', d: 'M196 152C212 144 238 148 244 160S236 184 216 182 186 162 196 152Z' },
          { k: 'text', x: 70, y: 200, t: 'under the sea wall', small: true },
        ] },
      { id: 'glass', atlas: 'glass-archipelago', level: 1, name: 'The Glass Archipelago', scale: 'Region', parent: null, vis: 'gm', w: 400, h: 300, bar: { label: '50 miles', px: 80 },
        shapes: [
          { k: 'sea', d: 'M0 0H400V300H0Z' },
          { k: 'land', d: 'M80 90C110 70 150 80 160 105S140 150 105 145 55 110 80 90Z' },
          { k: 'land', d: 'M220 60C245 50 270 65 270 85S240 115 220 105 195 70 220 60Z' },
          { k: 'land', d: 'M260 190C290 175 330 190 335 215S300 255 270 245 230 205 260 190Z' },
          { k: 'land', d: 'M130 220C145 212 165 220 165 235S145 255 130 247 115 227 130 220Z' },
          { k: 'land', d: 'M186 140C196 134 212 138 214 150S204 166 192 162 176 146 186 140Z' },
          { k: 'text', x: 200, y: 36, t: 'Unexplored' },
        ] },
    ],
    /* kind: place | event | quest | holding | note | portal. `zoom` opens a
     * child map; `links` are travel links (portals), each with a marker at
     * both ends; `article` opens a wiki page; `vis` as everywhere else. */
    markers: [
      { id: 'm-amberwake', map: 'coast', x: 140, y: 58, kind: 'place', town: true, label: 'Amberwake', article: 'amberwake', zoom: 'amberwake' },
      { id: 'm-sea-wall', map: 'coast', x: 106, y: 40, kind: 'place', label: 'The sea wall', article: 'sea-wall' },
      { id: 'm-lowmoor', map: 'coast', x: 214, y: 74, kind: 'place', town: true, label: 'Lowmoor', article: 'lowmoor' },
      { id: 'm-kettlebridge', map: 'coast', x: 334, y: 122, kind: 'place', town: true, label: 'Kettlebridge', article: 'kettlebridge' },
      { id: 'm-sallow-reach', map: 'coast', x: 132, y: 176, kind: 'place', town: true, label: 'Sallow Reach', article: 'sallow-reach' },
      { id: 'm-sallow-marsh', map: 'coast', x: 206, y: 192, kind: 'place', label: 'Sallow marsh', line: 'Reed-beds and blackfen water. Pike found the party here in Session 7.' },
      { id: 'm-fogshore', map: 'coast', x: 176, y: 272, kind: 'place', town: true, label: 'Fogshore', article: 'fogshore' },
      { id: 'm-nobodys-bridge', map: 'coast', x: 262, y: 100, kind: 'event', s: 10, label: 'Nobody’s Bridge', article: 'nobodys-bridge' },
      { id: 'm-station-gull', map: 'coast', x: 124, y: 114, kind: 'holding', org: 'tidewatch-company', label: 'Gullwatch survey station', line: 'A Tidewatch survey station: a bell, a clerk, and a logbook of everyone who passes.' },
      { id: 'm-station-reed', map: 'coast', x: 148, y: 212, kind: 'holding', org: 'tidewatch-company', label: 'Reedwatch survey station', line: 'A Tidewatch survey station on the coast road. Two surveyors, usually.' },
      { id: 'm-station-fog', map: 'coast', x: 200, y: 252, kind: 'holding', org: 'tidewatch-company', label: 'Fogwatch survey station', line: 'The southernmost Tidewatch station. Its bell can be heard from the shore.' },
      { id: 'm-landing-found', map: 'coast', x: 116, y: 262, kind: 'quest', quest: 'tidewatch-ledger', label: 'Tideline stone', line: 'Where Bastian found the ledger: one of its twelve landings, and the only one you have found.' },
      ...landings,
      { id: 'm-fogshore-shore', map: 'coast', x: 138, y: 250, kind: 'portal', label: 'Where you came out', line: 'The tideline at Fogshore, where the party came up out of the Halls.',
        links: [{ map: 'halls', marker: 'h-exit', note: 'Went back down into the Drowned Halls.' }] },
      { id: 'n-ossian-rope', map: 'coast', x: 120, y: 32, kind: 'note', by: 'Ossian Vale', label: 'Buried the spare rope here', vis: { only: ['Ossian Vale'] } },
      { id: 'n-wren-fishing', map: 'coast', x: 112, y: 186, kind: 'note', by: 'Wren Halloway', label: 'Good fishing', vis: 'party' },
      { id: 'n-bastian-patrol', map: 'coast', x: 156, y: 232, kind: 'note', by: 'Bastian Crowe', label: 'Tidewatch patrol seen', vis: 'all' },

      { id: 'm2-seawall', map: 'amberwake', x: 94, y: 88, kind: 'place', label: 'The sea wall', article: 'sea-wall', zoom: 'halls' },
      { id: 'm2-harbour', map: 'amberwake', x: 150, y: 206, kind: 'place', label: 'The harbour', line: 'Deep water inside the mole. The Company’s ships tie up on the north side.' },
      { id: 'm2-counting', map: 'amberwake', x: 224, y: 112, kind: 'holding', org: 'tidewatch-company', label: 'Tidewatch counting-house', article: 'tidewatch-company' },
      { id: 'm2-vault', map: 'amberwake', x: 262, y: 142, kind: 'holding', org: 'tidewatch-company', vis: 'gm', label: 'Tidewatch vault', line: 'Under the counting-house: the Company’s copies, and an empty shelf where the ledger should be.' },
      { id: 'm2-scales', map: 'amberwake', x: 306, y: 186, kind: 'place', label: 'The assay scales', line: 'The public scales, where Nix proved the weights were rigged in Session 4.' },
      { id: 'm2-square', map: 'amberwake', x: 212, y: 250, kind: 'event', s: 6, label: 'Accord square', article: 'accord-signing', line: 'Where the Accord was signed, and read aloud again in Session 6.' },

      { id: 'h-landing', map: 'halls', x: 56, y: 60, kind: 'place', label: 'The landing', line: 'Where the party came in from the sea wall. The chalk arrows are under water now.' },
      { id: 'h-flooded', map: 'halls', x: 150, y: 84, kind: 'place', label: 'Flooded passage', line: 'Four feet of black water running north under a ledge. Ossian fell in.' },
      { id: 'h-gallery', map: 'halls', x: 222, y: 166, kind: 'place', label: 'Lower gallery', line: 'A dry stair down. Floods on a turning tide.' },
      { id: 'h-camp', map: 'halls', x: 306, y: 146, kind: 'event', s: 13, label: 'Abandoned camp', article: 'split-key', line: 'A cold fire, a bedroll still laid out, and a torn scrap with half a split-key mark.' },
      { id: 'h-mushrooms', map: 'halls', x: 160, y: 244, kind: 'place', label: 'Mushroom chamber', line: 'Pike found it. The edible kind, not the interesting kind.' },
      { id: 'h-exit', map: 'halls', x: 346, y: 254, kind: 'portal', label: 'Exit to the tideline', line: 'Green growth, then fog so bright it hurt.',
        links: [{ map: 'coast', marker: 'm-fogshore-shore', note: 'Came out onto the shore at Fogshore, ninety miles south of where you went in.' }] },
      { id: 'h-tidegate', map: 'halls', x: 272, y: 212, kind: 'portal', vis: 'gm', label: 'Tide-gate', article: 'drowned-halls', line: 'Opens on a turning tide. The party walked through it without knowing.',
        links: [
          { map: 'coast', marker: 'm-fogshore-shore', note: 'Travelled through the Tide-gate to Fogshore.' },
          { map: 'glass', marker: 'g-far-gate', vis: 'gm', note: 'Travelled through the Tide-gate, the other way: the Glass Archipelago.' },
        ] },

      { id: 'g-far-gate', map: 'glass', x: 200, y: 152, kind: 'portal', vis: 'gm', label: 'The far gate', line: 'The other end of the Halls’ gate. Nobody in the party has been here.',
        links: [{ map: 'halls', marker: 'h-tidegate', note: 'Travelled back through the Tide-gate.' }] },
      { id: 'g-isle', map: 'glass', x: 112, y: 108, kind: 'place', vis: 'gm', label: 'Unnamed isle', line: 'Unexplored.' },
    ],
    /* The party's route by session. Points name a marker, or give x/y. */
    trail: [
      { map: 'coast', points: [
        { s: 1, at: 'm-amberwake' }, { s: 2, at: 'm-lowmoor' }, { s: 3, at: 'm-amberwake' }, { s: 4, at: 'm-amberwake' },
        { s: 6, at: 'm-amberwake' }, { s: 7, at: 'm-sallow-marsh', days: 2 }, { s: 8, at: 'm-amberwake', days: 2 }, { s: 10, at: 'm-nobodys-bridge', days: 3 },
        { s: 11, at: 'm-kettlebridge', days: 12 }, { s: 12, at: 'm-sallow-reach', days: 5 }, { s: 13, at: 'm-sea-wall', days: 3 },
        { s: 13, at: 'm-fogshore-shore', via: 'underground', end: true },
      ] },
      { map: 'halls', points: [
        { s: 13, x: 56, y: 60 }, { x: 150, y: 84 }, { x: 222, y: 166 }, { x: 306, y: 146 }, { x: 222, y: 166 },
        { x: 160, y: 244 }, { x: 272, y: 212 }, { x: 346, y: 254 },
      ] },
    ],
    here: { map: 'coast', x: 158, y: 266, label: 'The party is here', line: 'Fogshore, the morning after Session 13.' },
    filters: [['place', 'Places'], ['event', 'Events'], ['quest', 'Quests'], ['holding', 'Tidewatch holdings'], ['note', 'Player notes'], ['trail', 'Trail']],
  };

  /* ── Wiki health (GM) ─────────────────────────────────────────────────── */
  QB.wiki.health = {
    wanted: [
      { title: 'Halvard Crane', from: ['odile-marsh', 'tidewatch-company'], mentions: 3 },
      { title: 'Petronella Vay', from: ['tidewatch-company'], mentions: 1 },
      { title: 'The twelve landings', from: ['tidewatch-ledger'], mentions: 2 },
      { title: 'Sim Ashgrove', from: ['tamsin-reed'], mentions: 1 },
      { title: 'The Salt War', from: ['accord-signing'], mentions: 1 },
      { title: 'Fogshore bell-house', from: ['ferrymans-crate'], mentions: 2 },
    ],
    unlinked: { count: 11, examples: [
      { text: 'Odile', where: 'Session 12 recap', target: 'odile-marsh' },
      { text: 'the counting-house', where: 'Amberwake', target: 'tidewatch-company' },
      { text: 'Kettlebridge', where: 'The Rigged Scale', target: 'kettlebridge' },
      { text: 'Pike', where: 'Session 7 recap', target: 'pike' },
    ] },
    orphans: ['blackfen-antidote', 'coast-road', 'hesper-doyle', 'rapier-plus-one'],
    duplicates: [{ a: 'odile-marsh', b: 'Surveyor Marsh', source: 'Proposed from the Session 13 recording', why: 'Same surname, same job, same road.' }],
    stale: [
      { id: 'lowmoor', last: 2, note: 'Not touched since Session 2, and the party lives there.' },
      { id: 'sister-quill', last: 6, note: 'Still says she is "new to the group".' },
      { id: 'amberwake', last: 8, note: 'Nothing from Sessions 12 and 13, which started under its sea wall.' },
    ],
  };

  /* ── Recently revealed and updated, for a front page ─────────────────── */
  QB.wiki.changes = [
    { id: 'surveyors-warrant', what: 'revealed', s: 14, when: 'Just now, at the table', who: 'Dana' },
    { id: 'split-key', what: 'updated', s: 13, when: '2 days ago', who: 'Ines', note: 'Custody: given to Nix' },
    { id: 'ledger-map', what: 'revealed', s: 13, when: '2 days ago', who: 'Dana', note: 'To Bastian only' },
    { id: 'tidewatch-ledger', what: 'created', s: 13, when: '2 days ago', who: 'Tomás' },
    { id: 'drowned-halls', what: 'updated', s: 13, when: '2 days ago', who: 'Marcus' },
    { id: 'bell-rumour', what: 'proposed', s: 13, when: 'Yesterday', who: 'Marcus', note: 'Rumour posted by Wren, waiting for the GM' },
    { id: 'mercy-adlam', what: 'created', s: 13, when: '3 days ago', who: 'Dana' },
    { id: 'odile-marsh', what: 'updated', s: 13, when: '3 days ago', who: 'Dana', vis: 'gm', note: 'GM notes: what she does if refused' },
    { id: 'tidewatch-company', what: 'updated', s: 13, when: '3 days ago', who: 'Tomás' },
    { id: 'quill-letter', what: 'revealed', s: 12, when: '2 weeks ago', who: 'Dana', note: 'To Wren only' },
  ];

  /* ── Editor states ─────────────────────────────────────────────────────── */
  QB.wiki.editor = {
    article: 'odile-marsh',
    source: ODILE_BODY,
    autocomplete: {
      line: 'Making for [[Kettle',
      query: 'Kettle',
      expect: [{ title: 'Kettlebridge', type: 'Place' }, { title: 'Kettlebridge Assay Office', type: 'Organisation' }, { create: 'Kettle' }],
    },
    conflict: {
      who: 'Marcus', minutes: 3, section: 'On the coast road',
      message: 'Marcus saved this article 3 minutes after you opened it.',
      yours: 'In Session 13 she was glimpsed on the coast road with two armed clerks, walking north.',
      theirs: 'In Session 13 she was glimpsed on the coast road with two armed clerks, walking north. Pike would not go near her, and Wren thinks she saw the ledger in Bastian’s pack.',
    },
    section: { heading: 'Secrets' },
  };

  QB.wiki.searchExample = {
    query: 'tide',
    expect: ['tidewatch-company', 'tidewatch-ledger', 'drowned-halls', 'drowned-tide-ring', 'rule-swim', 'rule-hold-breath'],
  };
})(window.QB);
