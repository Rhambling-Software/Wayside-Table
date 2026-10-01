import { describe, expect, it } from "vitest";
import { buildValuesPayload, formatStatValue, statFieldLabel } from "./statSchema.js";

const SCHEMA = {
  definition: {
    npc: { groups: [{ fields: [{ key: "armor_class", label: "Armor Class", type: "int" }, { key: "notes", type: "text" }] }] },
  },
};

describe("statSchema helpers", () => {
  it("statFieldLabel resolves the schema label, falling back to the raw key", () => {
    expect(statFieldLabel(SCHEMA, "npc", "armor_class")).toBe("Armor Class");
    expect(statFieldLabel(SCHEMA, "npc", "unmapped_key")).toBe("unmapped_key");
    expect(statFieldLabel(null, "npc", "armor_class")).toBe("armor_class");
  });

  it("formatStatValue renders lists, booleans, and scalars", () => {
    expect(formatStatValue(["a", "b"])).toBe("a, b");
    expect(formatStatValue(true)).toBe("Yes");
    expect(formatStatValue(false)).toBe("No");
    expect(formatStatValue(15)).toBe("15");
  });

  it("buildValuesPayload keeps known, non-empty fields only", () => {
    const section = SCHEMA.definition.npc;
    expect(buildValuesPayload(section, { armor_class: "15", notes: "", ghost: 1 })).toEqual({ armor_class: 15 });
  });
});
