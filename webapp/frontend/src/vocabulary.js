/**
 * vocabulary.js — one name per concept, in one place (#379).
 *
 * The same thing used to be called something different on almost every screen:
 * the GM prep workspace was "planning", "GM Workbench", "Session Prep" and
 * "Session Prep Sheet"; the wiki landing page was "Wiki" in the breadcrumb and
 * "Campaign Story" in its own heading; a suggested wiki entry was "AI
 * Proposals", "Entry Proposals", "Bot Proposals" or "lore proposals" depending
 * where you stood. Naming is not decoration here — a GM who cannot tell that
 * two screens are about the same thing will not use either.
 *
 * So the canonical labels live here and the screens import them. The next
 * rename is one file.
 *
 * What this file is *not*: it is not a translation layer over the API. Route
 * paths (`/planning`, `/wiki/proposals`), field names (`beat_notes`), and
 * `tool_id` values are contracts with the backend, with Discord embeds and with
 * people's bookmarks. They keep their names; only what a human reads changes.
 *
 * The redesign's own names (v4.5.0 brief §5) are below the originals. Most of
 * them belong to pages that do not exist yet; they are written down here first
 * so the lane that builds one has nowhere else to invent a name, and so the
 * shell (lane 1) and the old pages agree from the day the shell lands.
 */

// ── Destinations ──────────────────────────────────────────────────────────────

/** Every session a campaign has had or will have, at `/campaigns/:id/sessions`
 * (CAMP-2, lane 3). It was the campaign page itself until This week took that
 * address. */
export const SESSIONS = "Sessions";
/**
 * The GM's prep sheet, one per session, at `/sessions/:id/prep` (PREP-1, P1).
 * The old palette page is still at `/campaigns/:id/planning` until lane 6's
 * PR 4c makes that address Planning (D41).
 */
export const PREP = "Prep";
/** The campaign wiki. Never "lore", never "storyline". */
export const WIKI = "Wiki";
/** The wiki's front page. "Wiki" plus a position word, not a second name. */
export const WIKI_HOME = "Wiki home";
/** The wiki's front page in the Contents, where it is also the search (SH-2). */
export const WIKI_FRONT = "Front page & search";
/** Plot threads, player-visible or not. Never "loose ends" or "open loops". */
export const QUESTS = "Quests";
/** The party's own wiki page (WIKI-12, lane 8 PR P5): who is in it, what it
 * carries, XP and gold, reputation, downtime. */
export const PARTY = "The party";
export const THE_MAP = "The map";
/** The page of results behind the app bar's search, at `/campaigns/:id/search`
 * (SH-9, #1033): its step in the crumb and its word in the tab. */
export const SEARCH = "Search";
/** Approved session quotes. Formerly the "Quote Board". */
export const HIGHLIGHTS = "Highlights";
/** Imported rules and bestiary reference material (#553). Never "library". */
export const CONTENT_PACKS = "Content packs";
/** The wiki chapter the content packs feed (#553). */
export const RULES_AND_BESTIARY = "Rules & bestiary";
/** The wiki chapter of documents with a file, shown to the table (WIKI-14). */
export const HANDOUTS = "Handouts";
/**
 * The wiki's six browsing groups (lane 8 PR P1, WIKI-2, "lane 6b,
 * 2026-09-19"). The thirteen entry types keep their own names
 * (`entryTypes.js`) — these are what they sort into to be browsed.
 */
export const PEOPLE = "People";
export const PLACES = "Places";
export const THE_GROUPS = "Groups";
export const THINGS = "Things";
export const EVENTS = "Events";
export const LORE_GROUP = "Lore";
/** "Browse by group" (WIKI-1, WIKI-2). */
export const BROWSE_BY_GROUP = "Browse by group";

// ── The redesign's destinations (brief §5) ────────────────────────────────────
//
// The Contents is the one place most of these are read, so the shell imports
// them from here rather than writing them out. A lane that has not built its
// page yet does not list it at all — a door that leads nowhere is worse than no
// door (build plan §2) — but the name is settled either way.

/** `/dashboard`. Formerly "Dashboard"; never "the dashboard" to a person. */
export const HOME = "Home";
/** The way out of a campaign, at the foot of the Contents. */
export const ALL_CAMPAIGNS = "All campaigns";
/** Home's attention list (#368). Kept from today. */
export const NEEDS_YOU = "Needs you";
/** Home's second half: the campaigns you are in. Never "Your Campaigns". */
export const YOUR_CAMPAIGNS = "Your campaigns";
/** Starting one, at `/campaigns/new` (D46). A page, not a panel. */
export const NEW_CAMPAIGN = "New campaign";
/** Joining someone else's, in place on Home (D46, HOME-3). */
export const JOIN_A_CAMPAIGN = "Join a campaign";
/** The navigation itself: a rail on a desktop, a sheet on a phone (D21). */
export const CONTENTS = "Contents";
/** A campaign's landing page (Design A). Lane 3 builds it. */
export const THIS_WEEK = "This week";
/** The narrative record (D47): the story in chapters, and the timeline. */
export const STORYLINE = "Storyline";
/** Storyline's chapters. */
export const THE_STORY = "The story";
/** Storyline's dated view of what happened when. */
export const THE_TIMELINE = "The timeline";
/** One session's summary (D47). What used to be a "journal entry". */
export const RECAP = "Recap";
/** The GM's own writing about a session. Never "the journal" (D47). */
export const SESSION_NOTES = "Session notes";
/** Campaign-wide GM work, as against per-session Prep (D41, PREP-4). */
export const PLANNING = "Planning";
/** The improv aids reached for mid-session (D44). Formerly "At the table". */
export const IMPROV = "Improv";
/** The prep sheet's outline of the session (D38). Folds in the old Beat Planner. */
export const BEATS = "Beats";
/** What the `session_prep` tool writes into the prep sheet (D39). */
export const THE_PLAN = "The plan";
/** The GM's board of cards (checkpoint A). Formerly the "Session Shelf". */
export const THE_SHELF = "The shelf";
/** The live mode, with a GM face and a player face (D34). */
export const TABLE_MODE = "Table mode";
/**
 * The end-of-session pass over the shelf's cards (TABLE-5), by the one name
 * it has wherever it is reached: Table mode's bar, the foot of the GM's phone
 * face, and a played session's page. Table mode was drawn calling it "End of
 * session…", which the owner's review could not match to the "Sweep the
 * shelf" the session page says (#1020, IS-476).
 */
export const SWEEP_THE_SHELF = "Sweep the shelf";
/** The forum (D59). Lane 7 builds it. */
export const DISCUSSIONS = "Discussions";
/** One conversation in Discussions (D59). */
export const THREAD = "Thread";
/** The discussion tab on an article or a session (D59). */
export const TALK = "Talk";
/** The safety registry (D2). Never "lines and veils" as a heading. */
export const TABLE_RULES = "Table rules & safety";
/** The campaign's people and who they play (CAMP-8). */
export const MEMBERS = "Members & characters";
/**
 * The campaign's cupboard: one Contents entry, nine sections behind it (D21).
 * The sections' own names live in `shell/settingsSections.js`, where the index
 * and the Contents both read them, and where each one carries the `built` flag
 * that keeps an unbuilt section out of the rail.
 */
export const SETTINGS = "Settings";
/** The signed-out front page (D62). `Sign in` is the page behind it. */
export const FRONT_DOOR = "The front page";
/** The way in. Never "Login" or "Log in" to a person. */
export const SIGN_IN = "Sign in";
/** The way out. */
export const SIGN_OUT = "Sign out";
/** Admin's settings for the public pages (D63). */
export const ABOUT_THIS_SERVER = "About this server";
/** Hosted prices, as an admin sees them (D49). */
export const PLANS_AND_ENTITLEMENTS = "Plans & entitlements";
/** Hosted prices, as an owner sees their own (D71). */
export const PLAN_AND_BILLING = "Plan & billing";

// ── The account (lane 1b) ─────────────────────────────────────────────────────

/** The account group in the Contents sheet and the identity disc's menu. */
export const YOU = "You";
/** The account page. */
export const PROFILE = "Profile";
/** The bell's panel, and the settings behind it. */
export const NOTIFICATIONS = "Notifications";
/** The end-user guides (#390). */
export const HELP = "Help";

// ── The doors that are nowhere but the footer (lane 2) ────────────────────────
//
// Three pages with no place in the Contents — that is for the campaign you are
// reading — and no place in the account menu either. They are reached from the
// footer of every page, signed in or out, which is the reason the footer exists
// at all (`ui/Footer`). The names are here so the footer, the pages and the
// front door cannot each call them something slightly different.

/** The accessibility statement (PUB-10, D4): the target, and the known gaps. */
export const ACCESSIBILITY = "Accessibility";
/** What this server keeps, for how long, and who can see it (PUB-12, D63). */
export const PRIVACY = "Privacy";
/** Where a rightsholder writes about content used here (PUB-6, D64). */
export const LICENCES_AND_NOTICES = "Licenses & notices";

// ── The sheet (lane 11; `character-sheets-spec.md`) ───────────────────────────

/** A character's numbers, as a document of its own (D73). */
export const THE_SHEET = "The sheet";
/** From a page to its sheet, and back (D202: a sheet belongs to its page). */
export const OPEN_THE_SHEET = "Open the sheet";
export const OPEN_THE_PAGE = "Open the page";
/** The sheet's export menu (IS-428): Quest Board JSON, and paper. */
export const EXPORT_THE_SHEET = "Export the sheet…";
export const QUEST_BOARD_JSON = "Quest Board JSON";
export const PRINT_THE_SHEET = "Print the sheet";
/** The sheet while it loads, and when it will not (IS-404). */
export const LOADING_THE_SHEET = "Loading the sheet…";
export const SHEET_WOULD_NOT_LOAD = "The sheet wouldn’t load";
/** A creature's numbers, on its wiki page (D74). */
export const THE_BLOCK = "The block";
/** The seams into other lanes (lane 11 PR 14; IS-430, IS-432, IS-433). */
export const SHEET_DEFINITIONS = "Sheet definitions";
export const ADD_TO_A_SHEET = "Add to a sheet";
export const SAVE_WITH_A_BLOCK = "Save as a page, with a block";
/** What tells the app a system's sheet — data in a content pack (D76). */
export const DEFINITION = "A definition";
/** What a system with no definition gets (D76). */
export const GENERIC_SHEET = "The generic sheet";
/** Growing a character, one level at a time (D78). */
export const LEVEL_UP = "Level up";
/** The preview shown before a level applies (D78). */
export const WHAT_CHANGES = "What changes";
/** Level up (lane 11 PR 16; IS-418, IS-437, IS-461, IS-462). */
export const levelIsWaiting = (n) => `Level ${n} is waiting`;
export const reachLevel = (n) => `Reach level ${n}`;
export const NOT_YET = "Not yet";
/**
 * A milestone campaign's GM hands the next level to the player (D255, #1007):
 * the button, and what the header says once it is said. The name is the
 * player's; with nobody to name it is "their player".
 */
export const letLevelUp = (who) => `Let ${who || "their player"} level up`;
export const levelIsWaitingFor = (n, who) => `Level ${n} is waiting for ${who || "their player"}`;
/** Settings → General (D204, IS-461): how the campaign's characters level. */
export const LEVELS_BY_XP = "Levels by XP";
export const LEVELS_BY_MILESTONE = "Levels by milestone";

/** Editing a sheet (lane 11 PR 10; IS-406 to IS-408, IS-425). */
export const EDIT_THE_SHEET = "Edit the sheet";
export const DONE_EDITING = "Done editing";
export const ADD_A_ROW = "Add a row";
export const REMOVE_A_ROW = "Remove this row";
export const LOCKED_BY_THE_GM = "locked by the GM";
/** A level a player can’t type on a sheet that wasn’t filled in by hand (D415). */
export const SET_BY_THE_GM = "set by the GM or Level up";
export const VERSIONS = "Versions";
export const PUT_BACK = "Put back";
export const MAKE_A_SHEET = "Make a sheet";
export const SEE_WHAT_CHANGED = "See what changed";

/** Update to version n (#958, D83, IS-423): offered to the GM, never forced. */
export const updateToVersion = (n) => `Update to version ${n}`;
export const savedAgainstVersion = (n, system) => `Saved against version ${n} of the ${system} sheet`;
export const UPDATE_STAYS_READABLE = "Nothing is lost: the sheet reads as it is until you update it.";
export const NOTHING_TO_CHANGE = "Nothing on this sheet needs to change.";
export const updatedToVersion = (n) => `Updated to version ${n}`;

/** The hot half and the loaded content (lane 11 PR 11; IS-409 to IS-414, IS-459, IS-460). */
export const ADD_FROM_THE_LOADED_CONTENT = "Add from the loaded content";
export const ADD_TO_THE_SHEET = "Add to the sheet";
export const NO_LONGER_LOADED = "no longer in the loaded content";
export const REST = "Rest…";
export const CAST = "Cast";
export const REFOCUS = "Refocus";
export const ADD_A_CONDITION = "Add a condition";
export const EXPENDED = "expended";

/** Start a character (lane 11 PR 15; IS-403, IS-416, IS-417; Q7). */
export const START_A_CHARACTER = "Start a character";
export const NEW_CHARACTER = "New character";
export const CARRY_ON_WITH = "Continue with";
export const CHOOSE_FROM_THE_LOADED_CONTENT = "Choose from the loaded content";
export const FINISH_THE_CHARACTER = "Finish the character";
export const THROW_IT_AWAY = "Discard this character";
export const WRITE_THE_PAGE = "Write the page";

/** The block, the reveal, and the table (lane 11 PR 12; IS-419 to IS-422, D206, D207). */
export const SHOW_THE_TABLE = "Show to the table…";
export const SHOW_IT = "Show it";
export const TAKE_IT_BACK = "Take it back";
export const EDIT_THE_BLOCK = "Edit the block";
export const PUT_ON_THE_SHELF = "Put on the shelf";
export const MAKE_A_BLOCK = "Make a block…";
export const MAKE_THE_BLOCK = "Make the block";
export const GM_ONLY_UNTIL_SHOWN = "GMs only until shown";
export const THE_PARTY_MAY_SEE = "the party may see";
export const PLAYER_SIDE = "Player side";
export const GM_SIDE = "GM side";

/** Converting a sheet saved for another game (#958; IS-424, D5). */
export const convertTitle = (from) => `This sheet is for ${from}`;
export const convertBody = (to) =>
  `The campaign plays ${to}. Convert this sheet into a ${to} draft, written by the campaign’s AI from what’s here for you to check, or keep it as it is.`;
export const convertInto = (to) => `Convert into ${to}, as a draft`;
export const convertIntoMenu = (to) => `Convert into ${to}…`;
export const KEEP_IT_AS_IT_IS = "Keep it as it is";
export const ASKING_THE_AI = "Asking the AI to convert the sheet…";
export const convertHeading = (name, to) => `Convert ${name} into ${to}`;
export const CONVERT_THE_SHEET = "Convert the sheet";
export const convertConsequence = (from, to) =>
  `Converting replaces this page’s ${from} sheet with a ${to} one. The ${from} sheet stays in its history, but you can’t put it back onto the new one.`;
export const stayHidden = (labels) => `Players who couldn’t see what these came from won’t see them either: ${labels.join(", ")}.`;
export const CONVERTED = "Converted";
export const LEFT_AS_LOCKED = "Kept as the GM locked it";
export const NOT_CONVERTED = "Not converted";
export const LEFT_OUT = "Leave out";
export const KEPT_AS_TEXT = "kept as text";
export const NOTHING_TO_CONVERT = "Nothing from the old sheet fit, so there’s nothing to convert.";

// ── Things the app produces ───────────────────────────────────────────────────

/**
 * Wiki entries and relationships the backend proposed from a session summary.
 * Not "Bot Proposals": the Celery worker writes them, not the Discord bot, so
 * that name sent GMs looking in the wrong place for the thing that was broken.
 */
export const SUGGESTED_WIKI_UPDATES = "Suggested wiki updates";
/** The GM's list of the wiki's loose ends (WIKI-16, lane 8 PR P4). */
export const WIKI_HEALTH = "Wiki health";

/**
 * Human names for `tool_id`, which is a backend identifier and was being shown
 * to GMs raw ("session_prep", "npc_voice", "loot_parcel") in the generation
 * history and its filter.
 *
 * The first ten are the backend's generation tools (see
 * `generation_service.py`); the last three are panels that only exist in the
 * Prep palette. They share one map so a tool cannot end up named one thing in
 * the palette and another in Generation History.
 */
export const TOOL_LABELS = {
  names: "Names",
  description: "Read-aloud description",
  rumor: "Rumor mill",
  random_table: "Random table",
  loot_parcel: "Loot parcel",
  // D39: what the tool writes is the prep sheet's generated section, and that
  // section is what it is called. "Session Prep" was the tool, the tab and the
  // page all at once.
  session_prep: THE_PLAN,
  instant_npc: "Instant NPC",
  npc_voice: "NPC voice cues",
  series_titles: "Series titles",
  arc_suggester: "Arc suggester",

  arcs: "Arc board",
  // D38: the stand-alone planner is folded into the prep sheet as Beats.
  beats: BEATS,
  threads: QUESTS,
};

/**
 * The label for a tool id, falling back to the id itself. A tool added to the
 * backend before this map knows about it should read oddly, not disappear.
 */
export const toolLabel = (toolId) => TOOL_LABELS[toolId] ?? toolId;

// ── A session's short name (#760, D86) ────────────────────────────────────────

/**
 * "Session 14": how a session is named where the drawing is tight — the
 * breadcrumb, the Contents, the live bar, the bell, Home's lines and This
 * week's label. The number is given when the session is created and never
 * changes, so it is safe to cite; a title can be edited at any time.
 *
 * The title stays the page heading and stays in lists, beside the number
 * rather than replaced by it. This is only the short name.
 *
 * Takes anything with a `number` and a `title` — a session, or a payload row
 * that names one. Falls back to the title only when `number` is missing, which
 * after #760 means an old cached response, and to "Session" when there is
 * neither.
 */
export function sessionLabel(session) {
  if (session?.number != null) return `Session ${session.number}`;
  return session?.title || "Session";
}

// ── The session page (lane 4, #730) ───────────────────────────────────────────
//
// What a session's state is called, in the chip that is always a word as well
// as a colour (the lane 3 drawing: the chip names the mode, so `SE-014`'s mode
// badge goes). "Finding a time" is a vote; "Penciled in" is D50's tentative.
export const FINDING_A_TIME = "Finding a time";
export const PENCILLED_IN = "Penciled in";
// A time that was simply set is "Confirmed" from the start; one being played
// is the one status that matters while it is happening, and today's badge gave
// it no colour at all (SE-013); one called off is a fact, not a workspace (D9).
export const CONFIRMED = "Confirmed";
export const BEING_PLAYED_NOW = "Being played now";
export const CANCELLED = "Canceled";
// Once it has been played: the one status that no longer changes (SESS-3).
export const PLAYED = "Played";

// After the session, its two tabs (D27): what everybody reads, and the GM's
// machinery beside it rather than on top of it. Lane 7 adds Talk (D59).
export const READ = "Read";
export const REVIEW = "Review";

// The session page's headings, which are also the Contents' sub-list under
// Sessions while you are on one — the page declares them to the frame, so the
// two are the same words by construction.
export const TIMES_TO_VOTE_ON = "Times to vote on";
export const WHO_IS_IN = "Who is in";
export const WHEN = "When";
export const COULD_YOU_MAKE_IT = "Could you make it?";
export const NOTES = "Notes";
export const ARE_YOU_IN = "Are you in?";
export const PREVIOUSLY_ON = "Previously on";
/** The GM's recording section (D10, D35). Lane 5 redraws what is in it. */
export const RECORDING = "Recording";
/** Why a cancelled session was called off (D101). */
export const WHY = "Why";
/**
 * What made a version of a shared session note (D97), for the notes history:
 * the keys are the API's `source` (`app.models.session_note`). `quick_note` is
 * Table mode's quick note (IS-381, D112), where a GM's run of stamped lines
 * shares one version rather than writing one per line.
 */
export const NOTE_VERSION_WORDS = {
  edit: "An edit",
  put_back: "Put back",
  legacy: "From before Quest Board kept versions",
  migrated: "Brought together from the old notes",
  moved: "Moved from a canceled session",
  quick_note: "Quick notes at the table",
};
/** A version's word, or "An edit" for a source this page does not know yet. */
export const noteVersionWord = (source) => NOTE_VERSION_WORDS[source] ?? NOTE_VERSION_WORDS.edit;
/** Where Table mode's quick note keeps a GM's lines (D112, amending D54). */
export const quickNoteWhere = (session) => `Kept in the GMs’ notes for ${sessionLabel(session)}.`;
/** A cancelled session's table note, and where it can go (D9, CA-149). */
export const THE_NOTES_FROM_IT = "The notes from it";
// After the session (SESS-3): the Read tab's headings.
export const WHAT_HAPPENED = "What happened";
/** What the GM revealed during play, findable the next morning (IS-017). */
export const SHOWN_AT_THE_TABLE = "Shown at the table";
/** What the session brought in, itemised and read-only (SE-133). */
export const LOOT_AND_XP = "Loot & XP";
/** Who actually came — attendance, not who said they would (SE-145). */
export const WHO_WAS_THERE = "Who was there";
/** What the players said when asked for one star and one wish (IS-214), for the GM. */
export const STARS_AND_WISHES = "Stars and wishes";
/**
 * "Does this look right?" (D96): the table's three answers about a summary,
 * in the words the page says them. The keys are the API's.
 */
export const FEEDBACK_WORDS = { accurate: "Accurate", issues: "Some issues", wrong: "Wrong" };
// The GM's Review tab (SESS-4): what is still to do after the session (D28),
// the recording behind it, the summary written from it, and — drawn by the
// old page until the next page PR — the events it was built from.
export const STILL_TO_DO = "Still to do";
export const THE_RECORDING = "The recording";
export const THE_SUMMARY = "The summary";
export const THE_EVENTS = "The events it was built from";
/**
 * The word on each row of the checklist, always beside its note: SE-102's
 * six, the recap email's own "Sent" (SE-101), and the one the drawing had no
 * row for — a summary waiting for the GM to approve it.
 */
export const CHECK_WORDS = {
  done: "Done",
  sent: "Sent",
  none: "No record",
  queued: "Queued",
  running: "Running…",
  skipped: "Skipped",
  failed: "Failed",
  waiting: "Waiting for you",
};

// D52: the GM's rarer actions, in one menu.
export const MANAGE = "Manage";

// The three answers, to "are you in?", "could you make it?" and to a time in a
// vote alike: one set of words, whichever question.
export const ANSWER_WORDS = { yes: "Yes", maybe: "Maybe", no: "No" };

// ── The browser tab (#796, WCAG 2.4.2 Page Titled) ────────────────────────────

/** The name every title ends in. */
export const BRAND = "Quest Board";

/**
 * A document title from its segments, most specific first, brand last.
 *
 * `pageTitle("Sign in")` → "Sign in · Quest Board". `pageTitle()` — no
 * segments, the front door's own tab — is the brand alone. Falsy segments
 * (a campaign name that has not loaded yet) are dropped rather than printed
 * as an empty slot, which is what keeps a loading page's title sensible
 * instead of reading "undefined" or "· Quest Board".
 */
export function pageTitle(...segments) {
  const parts = segments.flat().filter(Boolean);
  return parts.length ? `${parts.join(" · ")} · ${BRAND}` : BRAND;
}
