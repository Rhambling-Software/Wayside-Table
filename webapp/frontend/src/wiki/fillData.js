/**
 * What the Fill it in dice can roll, for the editor (#1328, D36).
 *
 * The editor shows a die only on a fact the engine can roll, and none where
 * nothing is rollable. Nothing in the API says which facts those are yet, so
 * this is a copy of the engine's own answer (`app/fill/engine.py` `rollable`:
 * a suggested fact that is not a known value and is either a link fact or has
 * a table in `FACT_VALUES`), per game system and page type. When the engine's
 * tables or the suggested facts change, regenerate it. A fact listed here that
 * the engine cannot roll comes back as a 4xx and is shown as one, never as a
 * crash.
 */

export const ROLLABLE = {
  "generic": {
    "player_character": [
      "Home",
      "Allegiances"
    ],
    "npc": [
      "Role",
      "Home",
      "Allegiances",
      "Status"
    ],
    "settlement": [
      "Size",
      "Population",
      "Ruler",
      "Allegiance",
      "Notable places",
      "Known for"
    ],
    "country": [
      "Capital",
      "Ruler",
      "Government",
      "Population",
      "Languages",
      "Religion",
      "Currency",
      "Allies",
      "Rivals"
    ],
    "geography": [
      "Kind",
      "Climate",
      "Dangers",
      "Inhabitants",
      "Notable places"
    ],
    "organization": [
      "Leader",
      "Headquarters",
      "Founded",
      "Goals",
      "Allies",
      "Rivals",
      "Symbol"
    ],
    "deity": [
      "Domains",
      "Symbol",
      "Worshippers",
      "Holy days",
      "Allies",
      "Rivals"
    ],
    "business": [
      "Owner",
      "Trade",
      "Prices",
      "Hours",
      "Staff"
    ],
    "historical_event": [
      "Date",
      "Place",
      "Involved",
      "Outcome",
      "Aftermath"
    ],
    "artifact": [
      "Kind",
      "Powers",
      "Made by",
      "Origin"
    ],
    "creature": [
      "Type",
      "Size",
      "Habitat",
      "Diet",
      "Danger",
      "Behaviour"
    ],
    "concept": [
      "Kind",
      "Known to",
      "Origin"
    ],
    "document": [
      "Author",
      "Written",
      "Language",
      "Where kept",
      "Kind"
    ]
  },
  "pf2e": {
    "player_character": [
      "Home",
      "Allegiances"
    ],
    "npc": [
      "Role",
      "Home",
      "Allegiances",
      "Status"
    ],
    "settlement": [
      "Size",
      "Population",
      "Ruler",
      "Allegiance",
      "Notable places",
      "Known for"
    ],
    "country": [
      "Capital",
      "Ruler",
      "Government",
      "Population",
      "Languages",
      "Religion",
      "Currency",
      "Allies",
      "Rivals"
    ],
    "geography": [
      "Kind",
      "Climate",
      "Dangers",
      "Inhabitants",
      "Notable places"
    ],
    "organization": [
      "Leader",
      "Headquarters",
      "Founded",
      "Goals",
      "Allies",
      "Rivals",
      "Symbol"
    ],
    "deity": [
      "Symbol",
      "Worshippers"
    ],
    "business": [
      "Owner",
      "Trade",
      "Prices",
      "Hours",
      "Staff"
    ],
    "historical_event": [
      "Date",
      "Place",
      "Involved",
      "Outcome",
      "Aftermath"
    ],
    "artifact": [
      "Made by"
    ],
    "creature": [
      "Habitat",
      "Diet"
    ],
    "concept": [
      "Kind",
      "Known to",
      "Origin"
    ],
    "document": [
      "Author",
      "Written",
      "Language",
      "Where kept",
      "Kind"
    ]
  },
  "dnd5e": {
    "player_character": [
      "Home",
      "Allegiances"
    ],
    "npc": [
      "Role",
      "Home",
      "Allegiances",
      "Status"
    ],
    "settlement": [
      "Size",
      "Population",
      "Ruler",
      "Allegiance",
      "Notable places",
      "Known for"
    ],
    "country": [
      "Capital",
      "Ruler",
      "Government",
      "Population",
      "Languages",
      "Religion",
      "Currency",
      "Allies",
      "Rivals"
    ],
    "geography": [
      "Kind",
      "Climate",
      "Dangers",
      "Inhabitants",
      "Notable places"
    ],
    "organization": [
      "Leader",
      "Headquarters",
      "Founded",
      "Goals",
      "Allies",
      "Rivals",
      "Symbol"
    ],
    "deity": [
      "Symbol",
      "Worshippers",
      "Holy days"
    ],
    "business": [
      "Owner",
      "Trade",
      "Prices",
      "Hours",
      "Staff"
    ],
    "historical_event": [
      "Date",
      "Place",
      "Involved",
      "Outcome",
      "Aftermath"
    ],
    "artifact": [
      "Made by",
      "Origin"
    ],
    "creature": [
      "Habitat"
    ],
    "concept": [
      "Kind",
      "Known to",
      "Origin"
    ],
    "document": [
      "Author",
      "Written",
      "Language",
      "Where kept",
      "Kind"
    ]
  }
};

/** The trades the company template offers (`TRADES` in `app/fill/fill_data.json`); the id is what the API takes. */
export const TRADES = [
  { id: "tavern", label: "Tavern & eatery" },
  { id: "inn", label: "Inn & lodging" },
  { id: "brewery", label: "Brewery & distillery" },
  { id: "provisions", label: "Provisions (baker, butcher, grocer, general store)" },
  { id: "smithy", label: "Smithy" },
  { id: "carpenter", label: "Carpenter & builder" },
  { id: "textiles", label: "Textiles & tailoring" },
  { id: "tannery", label: "Tannery & leatherwork" },
  { id: "jeweller", label: "Jeweller & goldsmith" },
  { id: "mill", label: "Mill" },
  { id: "quarry", label: "Quarry, mine & materials" },
  { id: "farm", label: "Farm & estate" },
  { id: "fishing", label: "Fishing & fishmonger" },
  { id: "healer", label: "Barber-surgeon & healer" },
  { id: "apothecary", label: "Apothecary & alchemist" },
  { id: "stables", label: "Stables & farrier" },
  { id: "carter", label: "Carter & shipper" },
  { id: "bank", label: "Bank & moneylender" },
  { id: "books", label: "Books, maps & scribes" },
  { id: "theatre", label: "Theater & entertainers" },
  { id: "mercenary", label: "Mercenary company" },
  { id: "pawnbroker", label: "Pawnbroker & curios" },
  { id: "magic", label: "Magic & enchantments", magic: true },
];

/** The game systems that sell magic (`SYSTEMS_THAT_SELL_MAGIC`, `app/fill/policy.py`, D349): where the magic trade is offered. */
export const SYSTEMS_THAT_SELL_MAGIC = ["pf2e", "dnd5e"];

/** The facts whose roll is a page of its own (the engine's `LINK_TARGETS`). */
export const LINK_FACTS = [
  "Home",
  "Allegiances",
  "Allegiance",
  "Ruler",
  "Leader",
  "Notable places",
  "Capital",
  "Religion",
  "Allies",
  "Rivals",
  "Inhabitants",
  "Headquarters",
  "Owner",
  "Staff",
  "Place",
  "Involved",
  "Made by",
  "Author",
  "Known to"
];

const LINKS = new Set(LINK_FACTS.map((l) => l.toLowerCase()));
export const isLinkFact = (label) => LINKS.has(String(label ?? "").trim().toLowerCase());

/** Whether the fact `label` on a page of `type` in `system` has a die. */
export function isRollable(system, type, label) {
  const list = (ROLLABLE[system] ?? ROLLABLE.generic)[type] ?? [];
  const want = String(label ?? "").trim().toLowerCase();
  return list.some((l) => l.toLowerCase() === want);
}

/** Whether any fact on a page of `type` in `system` has a die at all. */
export function anyRollable(system, type, { valuesOnly = false } = {}) {
  return ((ROLLABLE[system] ?? ROLLABLE.generic)[type] ?? []).some((label) => !valuesOnly || !isLinkFact(label));
}
