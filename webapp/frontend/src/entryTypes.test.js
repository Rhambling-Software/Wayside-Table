import {
  ENTRY_TYPES,
  ENTRY_TYPE_LABELS,
  ENTRY_TYPE_PLURAL_LABELS,
  ENTRY_TYPE_COLOURS,
  entryTypeLabel,
} from "./entryTypes.js";

describe("entryTypes", () => {
  it("keeps the singular, plural and colour maps on exactly the same key set, in the same order", () => {
    // The whole point of one taxonomy file (#396/#534): adding, removing or
    // reordering an entry type in one map without doing the same to the
    // others should fail a test, not ship as a screen that's missing a label
    // or a colour for one type.
    const labelKeys = Object.keys(ENTRY_TYPE_LABELS);
    const pluralKeys = Object.keys(ENTRY_TYPE_PLURAL_LABELS);
    const colourKeys = Object.keys(ENTRY_TYPE_COLOURS);

    expect(pluralKeys).toEqual(labelKeys);
    expect(colourKeys).toEqual(labelKeys);
    expect(ENTRY_TYPES).toEqual(labelKeys);
  });

  it("has no duplicate or blank keys or values in any map", () => {
    for (const map of [ENTRY_TYPE_LABELS, ENTRY_TYPE_PLURAL_LABELS, ENTRY_TYPE_COLOURS]) {
      const keys = Object.keys(map);
      expect(new Set(keys).size).toBe(keys.length);
      for (const [key, value] of Object.entries(map)) {
        expect(key.trim()).not.toBe("");
        expect(String(value).trim()).not.toBe("");
      }
    }
  });

  describe("entryTypeLabel", () => {
    it("returns the singular label for a known type", () => {
      expect(entryTypeLabel("npc")).toBe("NPC");
      expect(entryTypeLabel("player_character")).toBe("Player Character");
    });

    it("falls back to the raw type for one it doesn't know, rather than throwing", () => {
      expect(entryTypeLabel("some_future_type")).toBe("some_future_type");
    });
  });
});
