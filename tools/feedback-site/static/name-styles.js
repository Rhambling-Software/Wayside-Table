/* The names page's styles: one list, read by the page (names.html) and the
   readout (admin.html), so a label is written once (#1257). The server's
   NAME_STYLES must hold every id here, offered and retired alike, and
   tests/test_names.py checks the two agree.

   Retired: the five styles split up on 3 Nov at the owner's request. The page
   no longer offers them, but marks and notes already given on them stay
   valid, are re-sent untouched, and are counted in the readout. */
window.QB_NAME_STYLES = [
  { id: "hearth", label: "Human: Hearthland" },
  { id: "sun", label: "Human: Sunreach" },
  { id: "north", label: "Human: Northmarch" },
  { id: "elf", label: "Elvish" },
  { id: "dwarf", label: "Dwarvish" },
  { id: "halfling", label: "Halfling" },
  { id: "gnome", label: "Gnomish" },
  { id: "orc", label: "Orcish" },
  { id: "goblin", label: "Goblin" },
  { id: "kobold", label: "Kobold" },
  { id: "leshy", label: "Leshy" },
  { id: "catfolk", label: "Catfolk" },
  { id: "ratfolk", label: "Ratfolk" },
  { id: "kitsune", label: "Kitsune" },
  { id: "tengu", label: "Tengu" },
  { id: "dragonborn", label: "Dragonborn" },
  { id: "tiefling", label: "Tiefling" },
  { id: "village", label: "Hamlets & villages" },
  { id: "towns", label: "Towns" },
  { id: "city", label: "Cities" },
  { id: "tavern", label: "Taverns" },
  { id: "lodging", label: "Inns & lodgings" },
  { id: "forest", label: "Forests & woods" },
  { id: "mountain", label: "Mountains & hills" },
  { id: "cave", label: "Caves & the deep" },
  { id: "water", label: "Rivers, lakes & falls" },
  { id: "coast", label: "Coasts & seas" },
  { id: "wild", label: "Marshes, moors & plains" },
  { id: "realm", label: "Countries & realms" },
  { id: "street", label: "Streets, districts & landmarks" },
  { id: "temple", label: "Temples & shrines" },
  { id: "house", label: "Noble houses" },
  { id: "guild", label: "Guilds" },
  { id: "company", label: "Companies" },
  { id: "order", label: "Orders & secret societies" },
  { id: "deity", label: "Deities & saints" },
  { id: "boat", label: "Small boats" },
  { id: "merchant", label: "Merchant ships" },
  { id: "warship", label: "Warships" },
  { id: "animal", label: "Horses & animals" },
  { id: "book", label: "Books, scrolls & documents" },
  { id: "item", label: "Magic items & named weapons" },
  { id: "battle", label: "Battles & historical events" },
  { id: "festival", label: "Festivals & holidays" }
];
window.QB_NAME_RETIRED = [
  { id: "town", label: "Settlements" },
  { id: "inn", label: "Taverns & inns" },
  { id: "geo", label: "Landscape" },
  { id: "org", label: "Organisations" },
  { id: "ship", label: "Ships" }
];
