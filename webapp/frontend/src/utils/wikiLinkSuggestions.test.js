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
    const body = "zara vale reached SILVER COURT.";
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
    expect(single).toContain("[[Captain Zara|Zara Vale]]");

    const all = applySuggestionsToBody(body, suggestions);
    expect(all).toBe("[[Captain Zara|Zara Vale]] traveled to [[Silver Court]].");
  });

  it("writes [[Title]] for the title as written, [[Title|words]] for any other words", () => {
    const link = (words, title) => {
      const body = `Then ${words} spoke.`;
      const start = body.indexOf(words);
      return applySuggestionToBody(body, { start, end: start + words.length, entry_title: title });
    };
    expect(link("Silver Court", "Silver Court")).toBe("Then [[Silver Court]] spoke.");
    expect(link("silver court", "Silver Court")).toBe("Then [[Silver Court|silver court]] spoke.");
    expect(link("the Court", "Silver Court")).toBe("Then [[Silver Court|the Court]] spoke.");
  });

  describe("what is not prose is left as written (#1721)", () => {
    const linked = (body) => applySuggestionsToBody(body, buildLinkSuggestions({ body, entries }));

    it("the line that opens a block, whoever it names", () => {
      // A link there names nobody, and the page would not save.
      expect(linked(":::for Zara Vale\nSilver Court owes her.\n:::")).toBe(
        ":::for Zara Vale\n[[Silver Court]] owes her.\n:::",
      );
      expect(linked("> :::for Zara Vale\n> Hello.\n> :::")).toBe("> :::for Zara Vale\n> Hello.\n> :::");
    });

    it("code, fenced or in a line, and the text after it is read again", () => {
      const body = "```\nSilver Court\n~~~\nSilver Court\n```\nSilver Court, `Silver Court`.";
      expect(linked(body)).toBe("```\nSilver Court\n~~~\nSilver Court\n```\n[[Silver Court]], `Silver Court`.");
      expect(linked("~~~\nSilver Court")).toBe("~~~\nSilver Court");
      expect(linked("> ```\n> Silver Court\n\nSilver Court")).toBe("> ```\n> Silver Court\n\n[[Silver Court]]");
    });

    it("a web address, a footnote's mark and a heading", () => {
      const body = "## Silver Court\nSee https://example.com/Silver-Court/Court and [^Court] at Silver Court.";
      expect(linked(body)).toBe(
        "## Silver Court\nSee https://example.com/Silver-Court/Court and [^Court] at [[Silver Court]].",
      );
    });
  });

  it("knows the letters of every language, at a name's edges too (#1721)", () => {
    const accented = [
      { id: "a1", title: "Élan", entry_type: "npc", aliases: [] },
      { id: "a2", title: "Ren", entry_type: "npc", aliases: [] },
    ];
    const found = (body) => buildLinkSuggestions({ body, entries: accented }).map((s) => s.matched_text);
    expect(found("Élan met élan.")).toEqual(["Élan", "élan"]);
    // "Ren" is not a word of its own inside "Renée" or "Renë".
    expect(found("Renë and Ren.")).toEqual(["Ren"]);
  });
});
