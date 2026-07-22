import { generationPreviewText, npcGlance } from "./generationPreview.js";

describe("generationPreviewText", () => {
  it("renders a description's one-liner and paragraph", () => {
    const out = generationPreviewText({
      one_liner: "A tense standoff.",
      paragraph: "The guards eye the party warily.",
    });
    expect(out).toBe("A tense standoff.\n\nThe guards eye the party warily.");
  });

  it("renders rumors with their truth tag", () => {
    const out = generationPreviewText({
      rumors: [
        { text: "The baron is dead.", truth: "false" },
        { text: "A comet fell in the north.", truth: "true" },
      ],
    });
    expect(out).toBe("• The baron is dead. (false)\n• A comet fell in the north. (true)");
  });

  it("renders random-table entries as roll → result", () => {
    const out = generationPreviewText({
      entries: [
        { roll: "1", text: "A broken cart." },
        { roll: "2", text: "A lost child." },
      ],
    });
    expect(out).toBe("1. A broken cart.\n2. A lost child.");
  });

  it("renders a loot parcel's flavor and items", () => {
    const out = generationPreviewText({
      flavor: "Spoils of the wyrm.",
      items: [
        { name: "Gold ring", qty: 2, est_value: 50, currency: "gp" },
        { name: "Torch" },
      ],
    });
    expect(out).toBe("Spoils of the wyrm.\n• Gold ring ×2 — 50 gp\n• Torch");
  });

  it("renders NPC voice cues", () => {
    const out = generationPreviewText({ cues: ["Gravelly voice", "Taps cane twice"] });
    expect(out).toBe("• Gravelly voice\n• Taps cane twice");
  });

  it("renders a session prep sheet", () => {
    const out = generationPreviewText({
      strong_start: "Doors burst open.",
      scenes: ["The market", "The docks"],
      npcs: [{ name: "Mira", note: "wary" }],
    });
    expect(out).toContain("Doors burst open.");
    expect(out).toContain("Scenes:\n1. The market\n2. The docks");
    expect(out).toContain("NPCs:\n• Mira: wary");
  });

  it("renders an instant NPC's key fields", () => {
    const out = generationPreviewText({
      name: "Talia",
      occupation: "Innkeeper",
      want: "a quiet night",
      secret: "smuggler",
    });
    expect(out).toBe("Occupation: Innkeeper\nWants: a quiet night\nSecret: smuggler");
  });

  it("falls back to the first list for an unknown shape", () => {
    const out = generationPreviewText({ suggestions: ["The Fall of Kings", "Ashes"] });
    expect(out).toBe("• The Fall of Kings\n• Ashes");
  });

  it("returns an empty string for empty or nullish output", () => {
    expect(generationPreviewText(null)).toBe("");
    expect(generationPreviewText({})).toBe("");
  });
});

describe("npcGlance", () => {
  it("leads with the want and lists occupation + pronouns as facts", () => {
    const g = npcGlance({
      name: "Talia",
      pronouns: "she/her",
      occupation: "Innkeeper",
      want: "a quiet night",
      secret: "smuggler",
      voice_cue: "clipped, wary",
    });
    expect(g).toEqual({
      lead: "Wants a quiet night",
      facts: ["Innkeeper", "she/her"],
      cue: "clipped, wary",
      secret: "smuggler",
    });
  });

  it("falls back to occupation as the lead and drops it from the facts", () => {
    const g = npcGlance({ name: "Garrick", occupation: "Blacksmith", pronouns: "he/him" });
    expect(g.lead).toBe("Blacksmith");
    expect(g.facts).toEqual(["he/him"]);
  });

  it("returns null when there is nothing beyond a name", () => {
    expect(npcGlance({ name: "Nmeless" })).toBeNull();
  });

  it("returns null for non-NPC shapes and nullish input", () => {
    expect(npcGlance({ rumors: [{ text: "x", truth: "true" }] })).toBeNull();
    expect(npcGlance(null)).toBeNull();
  });
});
