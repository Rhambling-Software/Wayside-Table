/**
 * What a shelf card is, in words (TB-024, lane 5, #731).
 *
 * Two facts, both drawn on every card's foot: **what it is** — "NPC",
 * "Place", "Rumours", "Creature" — and **where it came from** — the wiki, a
 * generator, a note written on the shelf, or a game's rules. The first comes
 * from the wiki entry's type, the generator's tool or the rule's kind; the
 * second from the card's own kind.
 */

import { cardText as legacyText } from "../../components/shelfText.js";

/** Where a card came from: the tag's words and its colour class. */
export const SOURCES = {
  lore: { label: "From the wiki", cls: "wiki" },
  generation: { label: "Generated", cls: "gen" },
  note: { label: "Note", cls: "note" },
  rule: { label: "From the rules", cls: "rules" },
};

export const sourceOf = (card) => SOURCES[card?.snapshot?.kind ?? card?.card_kind] ?? SOURCES.note;

/** A wiki entry's type, as the table says it. */
const ENTRY_KINDS = {
  npc: "NPC",
  player_character: "Character",
  settlement: "Place",
  country: "Place",
  geography: "Place",
  business: "Place",
  organization: "Group",
  deity: "Deity",
  historical_event: "Event",
  artifact: "Thing",
  creature: "Creature",
  concept: "Lore",
  document: "Handout",
};

/** A generator's tool, as the thing it made. */
const TOOL_KINDS = {
  instant_npc: "NPC",
  npc_voice: "Voice cues",
  rumor: "Rumours",
  random_table: "Random table",
  loot_parcel: "Loot",
  session_prep: "Prep",
  description: "Read-aloud",
  names: "Names",
  series_titles: "Titles",
  arc_suggester: "Arcs",
};

const capital = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, " ") : "");

/** "NPC", "Place", "Rumours", "Creature", "Note" … */
export function kindOf(card) {
  const s = card?.snapshot ?? {};
  switch (s.kind) {
    case "lore":
      return ENTRY_KINDS[s.entry_type] ?? "Lore";
    case "generation": {
      const o = s.output ?? {};
      // A read-aloud with only its flavour line is flavour (TB-096).
      if (s.tool_id === "description" && !o.paragraph && !o.one_liner && o.flavor) return "Flavour";
      return TOOL_KINDS[s.tool_id] ?? "Generated";
    }
    case "rule": {
      // The rules say a creature's level with its kind, as the drawing does
      // ("Creature 2"); level 0 and −1 are real levels, so only a missing one
      // is left off.
      const kind = capital(s.entry_kind) || "Rule";
      const level = s.level;
      return level === null || level === undefined || level === "" ? kind : `${kind} ${level}`;
    }
    default:
      return "Note";
  }
}

/** A card's title, or "Untitled" rather than an empty header (TB-087). */
export function titleOf(card) {
  return card?.snapshot?.title?.trim() || "";
}

/**
 * A card's title as drawn anywhere (D318): the second and later copies of a
 * rule are numbered ("Goblin 2"); copy 1, and any card without a number, is
 * its plain title. The stored title is never changed.
 */
export function displayTitle(card) {
  const title = titleOf(card) || "Untitled";
  const n = Number(card?.copy_number);
  return n > 1 ? `${title} ${n}` : title;
}

/**
 * A card's text, flattened: what Find searches and what the stage shows for
 * anything without a shape of its own. A note's and a rule's text is its
 * `summary`, as a wiki card's is.
 */
export function textOf(card) {
  const s = card?.snapshot ?? {};
  if (s.kind === "note" || s.kind === "rule") return s.summary || "";
  return legacyText(card);
}

/** The card's pronouns, from the wiki entry or the generated NPC (IS-235). */
export function pronounsOf(card) {
  const s = card?.snapshot ?? {};
  return (s.pronouns || s.output?.pronouns || "").trim() || null;
}

/** The stored stat block's values, when there are any (today's block; lane 11 redraws it). */
export function statsOf(card) {
  const values = card?.snapshot?.stats?.values;
  if (!values || typeof values !== "object") return [];
  return Object.entries(values).filter(([, v]) => v !== null && v !== undefined && v !== "");
}

/** Where a card sits on the board, in stored pixels; a never-placed one cascades (TB-019). */
export const DEFAULT_W = 240;
export const DEFAULT_H = 220;
export const MIN_W = 180;
export const MIN_H = 120;

/** A card with hit points and conditions on it (a wiki page's block, or a rules creature's own): it needs a taller, wider box. */
export const DEFAULT_HOT_W = 300;
export const DEFAULT_HOT_H = 360;

const hasHotFace = (card) => {
  const s = card?.snapshot;
  return s?.kind === "lore" && s.stats?.kind === "sheet" && Array.isArray(s.stats.block);
};

export function positionFor(card, index) {
  const p = card?.position || {};
  // A never-placed block card cascades on a wider, taller step so the hit
  // points and conditions of one are never under the next.
  const hot = hasHotFace(card);
  const x = typeof p.x === "number" ? p.x : hot ? 24 + (index % 3) * 324 : 24 + (index % 4) * 280;
  const y = typeof p.y === "number" ? p.y : hot ? 24 + Math.floor(index / 3) * 384 : 24 + Math.floor(index / 4) * 250;
  const w = typeof p.w === "number" ? p.w : hot ? DEFAULT_HOT_W : DEFAULT_W;
  const h = typeof p.h === "number" ? p.h : hot ? DEFAULT_HOT_H : DEFAULT_H;
  return { x, y, w, h };
}

/** Stored pixels to the rems the board draws in (D118): 16 stored px = 1rem. */
export const rem = (px) => `${px / 16}rem`;

/** How many CSS pixels one stored pixel is right now, for a pointer's deltas. */
export function boardScale() {
  if (typeof window === "undefined" || !window.getComputedStyle) return 1;
  const root = parseFloat(window.getComputedStyle(document.documentElement).fontSize);
  return Number.isFinite(root) && root > 0 ? root / 16 : 1;
}
