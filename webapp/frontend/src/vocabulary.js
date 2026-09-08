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
 */

// ── Destinations ──────────────────────────────────────────────────────────────

/** The campaign page — which is the session list. */
export const SESSIONS = "Sessions";
/** The GM prep workspace, at `/campaigns/:id/planning`. */
export const PREP = "Prep";
/** The campaign wiki. Never "lore", never "storyline". */
export const WIKI = "Wiki";
/** The wiki's front page. "Wiki" plus a position word, not a second name. */
export const WIKI_HOME = "Wiki home";
/** Plot threads, player-visible or not. Never "loose ends" or "open loops". */
export const QUESTS = "Quests";
/** Approved session quotes. Formerly the "Quote Board". */
export const HIGHLIGHTS = "Highlights";
/** Imported rules and bestiary reference material (#553). Never "library". */
export const CONTENT_PACKS = "Content packs";

// ── Things the app produces ───────────────────────────────────────────────────

/**
 * Wiki entries and relationships the backend proposed from a session summary.
 * Not "Bot Proposals": the Celery worker writes them, not the Discord bot, so
 * that name sent GMs looking in the wrong place for the thing that was broken.
 */
export const SUGGESTED_WIKI_UPDATES = "Suggested wiki updates";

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
  description: "Read-Aloud Description",
  rumor: "Rumor Mill",
  random_table: "Random Table",
  loot_parcel: "Loot Parcel",
  session_prep: "Session Prep",
  instant_npc: "Instant NPC",
  npc_voice: "NPC Voice Cues",
  series_titles: "Series Titles",
  arc_suggester: "Arc Suggester",

  arcs: "Arc Board",
  beats: "Beat Planner",
  threads: QUESTS,
};

/**
 * The label for a tool id, falling back to the id itself. A tool added to the
 * backend before this map knows about it should read oddly, not disappear.
 */
export const toolLabel = (toolId) => TOOL_LABELS[toolId] ?? toolId;
