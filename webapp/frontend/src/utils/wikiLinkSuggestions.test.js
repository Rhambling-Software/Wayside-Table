import { describe, expect, it } from "vitest";
import {
  applySuggestionToBody,
  applySuggestionsToBody,
  buildLinkSuggestions,
} from "./wikiLinkSuggestions.js";

const entries = [
  {
    id: "e1",
    title: "Captain Zara",
    entry_type: "npc",
    proposed_by_bot: false,
    aliases: [{ alias: "Zara Vale" }],
  },
  {
    id: "e2",
    title: "Silver Court",
    entry_type: "organization",
    proposed_by_bot: false,
    aliases: [{ alias: "The Court" }],
  },
  {
    id: "e3",
    title: "Court",
    entry_type: "organization",
    proposed_by_bot: false,
    aliases: [],
  },
  {
    id: "e4",
    title: "Ashford",
    entry_type: "settlement",
    proposed_by_bot: false,
    aliases: [{ alias: "Captain Zara" }],
  },
];

describe("wikiLinkSuggestions", () => {
  it("suggests title and alias matches with canonical destination titles", () => {
    const body = "Captain Zara met Zara Vale in Silver Court.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions.map((s) => [s.matched_text, s.entry_title, s.source])).toEqual([
      ["Zara Vale", "Captain Zara", "alias"],
      ["Silver Court", "Silver Court", "title"],
    ]);
  });

  it("matches case-insensitively", () => {
    const body = "captain zara reached SILVER COURT.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions.map((s) => s.entry_title)).toEqual([
      "Captain Zara",
      "Silver Court",
    ]);
  });

  it("ignores matches already inside wiki or markdown links", () => {
    const body = "[[Silver Court]] and [Captain Zara](https://example.com) are linked.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions).toHaveLength(0);
  });

  it("respects word boundaries", () => {
    const body = "The courtyard was quiet.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions).toHaveLength(0);
  });

  it("prefers longest overlapping match", () => {
    const body = "The Silver Court convened.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions).toHaveLength(1);
    expect(suggestions[0].matched_text).toBe("Silver Court");
  });

  it("excludes ambiguous aliases and self entry", () => {
    const body = "Captain Zara saw Ashford.";
    const suggestions = buildLinkSuggestions({ body, entries, currentEntryId: "e1" });
    expect(suggestions.map((s) => s.entry_title)).toEqual(["Ashford"]);
  });

  it("skips bot-proposed entries", () => {
    const body = "The Ember Archive opened.";
    const suggestions = buildLinkSuggestions({
      body,
      entries: [
        ...entries,
        {
          id: "e5",
          title: "Ember Archive",
          entry_type: "organization",
          proposed_by_bot: true,
          aliases: [],
        },
      ],
    });
    expect(suggestions).toHaveLength(0);
  });

  it("skips alias collisions with another approved entry title", () => {
    const body = "Captain Zara arrived.";
    const suggestions = buildLinkSuggestions({ body, entries });
    expect(suggestions.map((s) => s.entry_title)).not.toContain("Ashford");
    expect(suggestions).toHaveLength(0);
  });

  it("applies one suggestion and all suggestions", () => {
    const body = "Zara Vale traveled to Silver Court.";
    const suggestions = buildLinkSuggestions({ body, entries });
    const single = applySuggestionToBody(body, suggestions[0]);
    expect(single).toContain("[[Captain Zara]]");

    const all = applySuggestionsToBody(body, suggestions);
    expect(all).toBe("[[Captain Zara]] traveled to [[Silver Court]].");
  });
});
