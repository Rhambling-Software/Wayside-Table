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
  player_character: "text-cyan-400 bg-cyan-950 border-cyan-800",
  npc:              "text-sky-400 bg-sky-950 border-sky-800",
  settlement:       "text-emerald-400 bg-emerald-950 border-emerald-800",
  country:          "text-teal-400 bg-teal-950 border-teal-800",
  geography:        "text-green-400 bg-green-950 border-green-800",
  organization:     "text-violet-400 bg-violet-950 border-violet-800",
  deity:            "text-yellow-400 bg-yellow-950 border-yellow-800",
  business:         "text-orange-400 bg-orange-950 border-orange-800",
  historical_event: "text-rose-400 bg-rose-950 border-rose-800",
  artifact:         "text-amber-400 bg-amber-950 border-amber-800",
  creature:         "text-red-400 bg-red-950 border-red-800",
  concept:          "text-gray-400 bg-gray-900 border-gray-700",
  document:         "text-slate-400 bg-slate-900 border-slate-700",
};

/**
 * The entry-type keys, in the same order as the maps above. Several screens
 * previously kept their own copy of this list to build a `<select>` or filter
 * a sidebar; deriving it from `ENTRY_TYPE_LABELS` means it cannot drift from
 * the labels.
 */
export const ENTRY_TYPES = Object.keys(ENTRY_TYPE_LABELS);

/**
 * The label for an entry type, falling back to the type itself. A type added
 * to the backend before this map knows about it should read oddly, not throw.
 */
export const entryTypeLabel = (type) => ENTRY_TYPE_LABELS[type] ?? type;
