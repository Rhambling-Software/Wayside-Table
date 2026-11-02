import { describe, expect, it } from "vitest";
import { kindWord, plainSummary } from "./rulesBrowse.jsx";

// From the #1242 render check: cantrips read "Spell 7", and a row's summary
// showed its markdown.
describe("a rules row's words", () => {
  it("calls a PF2e cantrip a cantrip, at the rank it heightens to", () => {
    expect(kindWord({ kind: "spell", level: 7, traits: ["bard", "cantrip", "composition"] })).toBe("Cantrip 7");
    expect(kindWord({ kind: "spell", level: 3, traits: ["fire"] })).toBe("Spell 3");
    expect(kindWord({ kind: "creature", level: 2 })).toBe("Creature 2");
    expect(kindWord({ kind: "skill_action" })).toBe("Skill action");
  });

  it("draws a summary as plain words", () => {
    expect(plainSummary("**Area** 1 cubic foot")).toBe("Area 1 cubic foot");
    expect(plainSummary("## Activate\n\n---\n\n*Trigger* an ally moves")).toBe("Activate Trigger an ally moves");
    expect(plainSummary("See [Slowed](rule:slowed) and `DC 20`.")).toBe("See Slowed and DC 20.");
    expect(plainSummary("Deals 2d6 * 2 damage")).toBe("Deals 2d6 * 2 damage");
  });
});
