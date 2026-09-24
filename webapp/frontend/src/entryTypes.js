/**
 * entryTypes.js — one entry-type taxonomy (#396, #534).
 *
 * The wiki's 13 entry types (`LoreType` on the backend) were copy-pasted,
 * character-identical, into five pages' `TYPE_LABELS`/`LORE_TYPE_LABELS`
 * maps, a sixth plural variant in `LorePicker`, a `{value, label}` option
 * list in `WorkbenchResultActions`, and a matching colour map duplicated
 * three times. Adding a fourteenth type meant remembering every copy; missing
 * one left a type unlabelled or uncoloured on just one screen.
 *
 * So the taxonomy lives here once and the screens import it. The next entry
 * type — or the next rename of an existing one — is one file.
 *
 * Insertion order is user-visible: several screens build `<option>` lists and
 * sidebar groupings by iterating these maps, so it is preserved exactly as it
 * was in the maps this file replaces.
 */

/** Singular display label per entry type, e.g. for a type badge or `<option>`. */
export const ENTRY_TYPE_LABELS = {
  player_character: "Player Character",
  npc:              "NPC",
  settlement:       "Settlement",
  country:          "Country",
  geography:        "Geography",
  organization:     "Organization",
  deity:            "Deity",
  business:         "Business",
  historical_event: "Historical Event",
  artifact:         "Artifact",
  creature:         "Creature",
  concept:          "Concept",
  document:         "Document",
};

/** Plural display label per entry type, for group headings (e.g. LorePicker's results list). */
export const ENTRY_TYPE_PLURAL_LABELS = {
  player_character: "Player Characters",
  npc: "NPCs",
  settlement: "Settlements",
  country: "Countries",
  geography: "Geography",
  organization: "Organizations",
  deity: "Deities",
  business: "Businesses",
  historical_event: "Historical Events",
  artifact: "Artifacts",
  creature: "Creatures",
  concept: "Concepts",
  document: "Documents",
};

/** Tailwind text/background/border classes per entry type, for badges. */
export const ENTRY_TYPE_COLOURS = {
  player_character: "text-cyan-800 dark:text-cyan-400 bg-cyan-50 dark:bg-cyan-950 border-cyan-200 dark:border-cyan-800",
  npc:              "text-sky-800 dark:text-sky-400 bg-sky-50 dark:bg-sky-950 border-sky-200 dark:border-sky-800",
  settlement:       "text-emerald-800 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950 border-emerald-200 dark:border-emerald-800",
  country:          "text-teal-800 dark:text-teal-400 bg-teal-50 dark:bg-teal-950 border-teal-200 dark:border-teal-800",
  geography:        "text-green-800 dark:text-green-400 bg-green-50 dark:bg-green-950 border-green-200 dark:border-green-800",
  organization:     "text-violet-800 dark:text-violet-400 bg-violet-50 dark:bg-violet-950 border-violet-200 dark:border-violet-800",
  deity:            "text-yellow-800 dark:text-yellow-400 bg-yellow-50 dark:bg-yellow-950 border-yellow-200 dark:border-yellow-800",
  business:         "text-orange-800 dark:text-orange-400 bg-orange-50 dark:bg-orange-950 border-orange-200 dark:border-orange-800",
  historical_event: "text-rose-800 dark:text-rose-400 bg-rose-50 dark:bg-rose-950 border-rose-200 dark:border-rose-800",
  artifact:         "text-amber-800 dark:text-amber-400 bg-amber-50 dark:bg-amber-950 border-amber-200 dark:border-amber-800",
  creature:         "text-red-800 dark:text-red-400 bg-red-50 dark:bg-red-950 border-red-200 dark:border-red-800",
  concept:          "text-gray-700 dark:text-gray-400 bg-gray-100 dark:bg-gray-900 border-gray-300 dark:border-gray-700",
  document:         "text-slate-700 dark:text-slate-400 bg-slate-100 dark:bg-slate-900 border-slate-300 dark:border-slate-700",
};

/**
 * The entry-type keys, in the same order as the maps above. Several screens
 * previously kept their own copy of this list to build a `<select>` or filter
 * a sidebar; deriving it from `ENTRY_TYPE_LABELS` means it cannot drift from
 * the labels.
 */
export const ENTRY_TYPES = Object.keys(ENTRY_TYPE_LABELS);
