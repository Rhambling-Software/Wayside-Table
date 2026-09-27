/**
 * entryGroups.js — the six groups the wiki's thirteen entry types sort into
 * (lane 8 PR P1, WIKI-2; "lane 6b, 2026-09-19" in the survey).
 *
 * The types stay — a page is still an NPC or a Settlement, and that decides
 * its fields (`entryTypes.js`) — but for browsing they sort into #593's six
 * groups, and a group with more than one type can be narrowed to one
 * (`Group.jsx`'s type chips). Quests (`IS-025`) becomes a seventh group once
 * lane 8 PR 4 gives it a `quest` type; nothing here names it yet, so a group
 * with no types in `ENTRY_TYPES` simply has nothing to browse.
 *
 * `WK-132`: "each group has a colour; the type is its label" — the redesign
 * moves the coloured badge from being per-type (thirteen colours) to being
 * per-group (six), while the type name is still what the badge reads.
 */

import { ENTRY_TYPES } from "../entryTypes.js";

/** The six groups, in the order the Contents and Browse by group draw them. */
export const WIKI_GROUPS = ["People", "Places", "Groups", "Things", "Events", "Lore"];

/** Which group each of the thirteen built types sorts into. */
export const GROUP_OF_TYPE = {
  player_character: "People",
  npc: "People",
  deity: "People",
  settlement: "Places",
  country: "Places",
  geography: "Places",
  organization: "Groups",
  business: "Groups",
  artifact: "Things",
  historical_event: "Events",
  creature: "Lore",
  concept: "Lore",
  document: "Lore",
};

/** The group's own lead line, under its heading on the group page. */
export const GROUP_LEAD = {
  People: "Everyone the party has met, travelled with, or only heard of.",
  Places: "Towns and roads, and the places under them.",
  Groups: "Companies, offices and families, and how the party stands with each.",
  Things: "What the party carries, has found, or is looking for.",
  Events: "What happened, by both clocks: when it happened, and when you learned it.",
  Lore: "Handouts, creatures, and what the party has read.",
};

/** "New {singular}" on a group page, GM only. */
export const GROUP_SINGULAR = {
  People: "person",
  Places: "place",
  Groups: "group",
  Things: "thing",
  Events: "event",
  Lore: "page",
};

/** The kit icon each group draws (`ui/Icon/paths.js`). */
export const GROUP_ICON = {
  People: "people",
  Places: "places",
  Groups: "groups",
  Things: "things",
  Events: "events",
  Lore: "lore",
};

/** Tailwind badge classes per group — the colour WK-132 moved from the type
 * to the group; the type name is still the badge's own label. Six distinct
 * hues, none reused from `entryTypes.js`'s per-type set so a page migrated
 * from the old badge to the new one visibly changes rather than coincidentally
 * matching. */
export const GROUP_COLOURS = {
  People: "text-cyan-800 dark:text-cyan-400 bg-cyan-50 dark:bg-cyan-950 border-cyan-200 dark:border-cyan-800",
  Places: "text-emerald-800 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950 border-emerald-200 dark:border-emerald-800",
  Groups: "text-violet-800 dark:text-violet-400 bg-violet-50 dark:bg-violet-950 border-violet-200 dark:border-violet-800",
  Things: "text-amber-800 dark:text-amber-400 bg-amber-50 dark:bg-amber-950 border-amber-200 dark:border-amber-800",
  Events: "text-rose-800 dark:text-rose-400 bg-rose-50 dark:bg-rose-950 border-rose-200 dark:border-rose-800",
  Lore: "text-slate-700 dark:text-slate-400 bg-slate-100 dark:bg-slate-900 border-slate-300 dark:border-slate-700",
};

/** The group a type sorts into, or `null` for one this file does not know
 * (a future type added ahead of its group's entry here). */
export function groupOfType(entryType) {
  return GROUP_OF_TYPE[entryType] ?? null;
}

/** Every built type that sorts into `group`, in `ENTRY_TYPES`' own order —
 * the order a group page's type chips are offered in. */
export function typesInGroup(group) {
  return ENTRY_TYPES.filter((t) => GROUP_OF_TYPE[t] === group);
}

/** Whether `group` is one of the six this file knows how to browse. */
export function isWikiGroup(group) {
  return WIKI_GROUPS.includes(group);
}
