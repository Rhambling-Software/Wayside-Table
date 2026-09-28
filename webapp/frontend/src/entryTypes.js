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

/**
 * The entry-type keys, in the same order as the maps above. Several screens
 * previously kept their own copy of this list to build a `<select>` or filter
 * a sidebar; deriving it from `ENTRY_TYPE_LABELS` means it cannot drift from
 * the labels.
 */
export const ENTRY_TYPES = Object.keys(ENTRY_TYPE_LABELS);
