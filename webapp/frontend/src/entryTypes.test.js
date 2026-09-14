import {
  ENTRY_TYPE_LABELS,
  ENTRY_TYPE_PLURAL_LABELS,
  ENTRY_TYPE_COLOURS,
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
});
