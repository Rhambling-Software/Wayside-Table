import { describe, expect, it } from "vitest";
import {
  acInsert,
  acItems,
  acMaps,
  acQuery,
  applyTool,
  blankCells,
  carryRange,
  draftFrom,
  draftKey,
  htmlToMarkdown,
  incompleteRows,
  markerFor,
  rowAudience,
  savePayload,
  withAudience,
} from "./editorText.js";

describe("markerFor — a block's opening line, from the picker", () => {
  it("writes GM, party and chosen blocks in the server's shape", () => {
    expect(markerFor({ kind: "gm" })).toBe(":::gm");
    expect(markerFor({ kind: "party" })).toBe(":::party");
    expect(
      markerFor({
        kind: "chosen",
        by: "characters",
        people: [
          { character_id: "c1", name: "Ossian Vale" },
          { character_id: "c2", name: "Wren Halloway" },
        ],
      }),
    ).toBe(":::for Ossian Vale, Wren Halloway");
  });

  it("writes each person as what they are: characters by name, then players as @Name", () => {
    // A player's own choice by characters still carries her as a player (the
    // picker adds her); written as a character she would be refused.
    expect(
      markerFor({
        kind: "chosen",
        by: "characters",
        people: [
          { user_id: "u-priya", name: "Priya Raghunathan" },
          { character_id: "c2", name: "Wren Halloway" },
        ],
      }),
    ).toBe(":::for Wren Halloway, @Priya Raghunathan");
  });

  it("names no block for everyone, or for nobody chosen", () => {
    expect(markerFor({ kind: "table" })).toBeNull();
    expect(markerFor({ kind: "chosen", people: [] })).toBeNull();
    expect(markerFor(null)).toBeNull();
  });
});

describe("applyTool — the toolbar", () => {
  it("wraps the selection, or a selected placeholder", () => {
    expect(applyTool("a word here", 2, 6, "bold")).toEqual({ value: "a **word** here", start: 4, end: 8 });
    expect(applyTool("", 0, 0, "link")).toEqual({ value: "[[Page title]]", start: 2, end: 12 });
  });

  it("starts the caret's line", () => {
    expect(applyTool("one\ntwo", 5, 5, "h2").value).toBe("one\n## two");
    expect(applyTool("item", 0, 0, "task").value).toBe("- [ ] item");
  });

  it("puts a block round the selection, on lines of its own", () => {
    const out = applyTool("Before. Secret. After.", 8, 15, "block", ":::gm");
    expect(out.value).toBe("Before. \n\n:::gm\nSecret.\n:::\n After.");
    expect(out.value.slice(out.start, out.end)).toBe("Secret.");
  });
});

describe("the [[ autocomplete", () => {
  const entries = [
    { id: "1", title: "Kettlebridge", aliases: [] },
    { id: "2", title: "Old Kettle Inn", aliases: [] },
    { id: "3", title: "Odile Marsh", aliases: [{ alias: "Surveyor Odile" }] },
  ];

  it("reads what is typed after an unclosed [[", () => {
    expect(acQuery("Making for [[Kettle", 19)).toBe("Kettle");
    expect(acQuery("Done [[Kettlebridge]] now", 25)).toBeNull();
  });

  it("offers names that start with it first, then ones that contain it", () => {
    expect(acItems("kettle", entries).map((e) => e.id)).toEqual(["1", "2"]);
    expect(acItems("surveyor", entries).map((e) => e.id)).toEqual(["3"]);
  });

  it("replaces the [[query with the link", () => {
    expect(acInsert("Making for [[Kettle", 19, "Kettlebridge")).toEqual({
      value: "Making for [[Kettlebridge]]",
      caret: 27,
    });
  });
});

describe("htmlToMarkdown — pasting from a document", () => {
  it("brings headings, bold, lists and links across, and nothing that runs", () => {
    const md = htmlToMarkdown(
      `<h1>The Assay Office</h1><p>Run by <b>Odile</b>, <i>mostly</i>.</p><ul><li>Ledgers</li><li>Seals</li></ul>` +
        `<p><a href="https://example.org">A map</a> <a href="javascript:alert(1)">bad</a></p><script>alert(1)</script>`,
    );
    expect(md).toBe(
      "## The Assay Office\n\nRun by **Odile**, *mostly*.\n\n- Ledgers\n- Seals\n\n[A map](https://example.org) bad",
    );
  });

  it("keeps a sentence with inline marks in one paragraph (#1724)", () => {
    expect(htmlToMarkdown('We met <b>Odile</b> at <a href="https://example.org">the inn</a> <span>today</span>.')).toBe(
      "We met **Odile** at [the inn](https://example.org) today.",
    );
    // Beside blocks too, and inside a wrapper around them.
    expect(htmlToMarkdown("One <i>line</i><p>Two</p>three <b>four</b>")).toBe("One *line*\n\nTwo\n\nthree **four**");
    expect(htmlToMarkdown('<b style="font-weight:normal"><p>One</p><p>Two</p></b><br>')).toBe("One\n\nTwo");
    expect(htmlToMarkdown('<b style="font-weight:normal"><span>One</span> <span style="font-weight:700">two</span></b>')).toBe("One **two**");
    expect(htmlToMarkdown("<div>Say <em>it</em><style>p{}</style></div><div>twice</div>")).toBe("Say *it*\n\ntwice");
  });

  it("leaves a plain-text paste to the text box", () => {
    expect(htmlToMarkdown("")).toBeNull();
    expect(htmlToMarkdown(null)).toBeNull();
  });
});

describe("draftKey — the device copy is per person", () => {
  it("never shares a key between two people on one computer", () => {
    expect(draftKey("c1", "u-dana", "e1")).not.toBe(draftKey("c1", "u-priya", "e1"));
    expect(draftKey("c1", "u-dana", "e1", 2)).toBe("qb:wiki-draft:c1:u-dana:e1#2");
  });
});

describe("savePayload — what one Save sends", () => {
  const entry = {
    entry_type: "npc",
    title: "Odile Marsh",
    pronouns: "she/her",
    text: "Odile surveys the coast.",
    sidebar_fields: [{ id: "f1", label: "Owes", value: "Forty crowns", audience: { kind: "party", party_id: "p-2" } }],
    timeline_events: [],
    audience: { kind: "table" },
    version_id: "v1",
  };

  it("is nothing when nothing changed", () => {
    expect(savePayload({ entry, draft: draftFrom(entry), isGm: true })).toBeNull();
  });

  it("is the reader's own text, edited, and only what changed", () => {
    const draft = { ...draftFrom(entry), text: "Odile surveys the coast and the marsh." };
    expect(savePayload({ entry, draft, isGm: false })).toEqual({
      base_version_id: "v1",
      text: "Odile surveys the coast and the marsh.",
    });
  });

  it("never sends a player's kind or page audience, whatever the draft holds", () => {
    const draft = { ...draftFrom(entry), entryType: "deity", audience: { kind: "gm" }, audienceChanged: true };
    expect(savePayload({ entry, draft, isGm: false })).toBeNull();
    expect(savePayload({ entry, draft, isGm: true })).toEqual({
      base_version_id: "v1",
      entry_type: "deity",
      audience: { kind: "gm" },
    });
  });

  it("sends a section alone", () => {
    const section = { index: 2, text: "## Wants\n\nThe ledger.\n", version_id: "v1" };
    const draft = { ...draftFrom(entry), text: "## Wants\n\nThe ledger, and a map.\n" };
    expect(savePayload({ entry, draft, isGm: false, section })).toEqual({
      base_version_id: "v1",
      section: 2,
      text: "## Wants\n\nThe ledger, and a map.\n",
    });
  });

  it("asks for the links to change on a rename, when she said so", () => {
    const draft = { ...draftFrom(entry), title: "Surveyor Odile Marsh" };
    expect(savePayload({ entry, draft, isGm: true, rewriteLinks: true })).toEqual({
      base_version_id: "v1",
      title: "Surveyor Odile Marsh",
      rewrite_links: true,
      rename_kind: "alias",
      keep_old_title: true,
    });
  });

  it("sends what the old name becomes, and keep_old_title to match", () => {
    const draft = { ...draftFrom(entry), title: "Surveyor Odile Marsh" };
    expect(savePayload({ entry, draft, isGm: true, renameKind: "former" })).toMatchObject({
      rename_kind: "former",
      keep_old_title: true,
    });
    expect(savePayload({ entry, draft, isGm: true, renameKind: "none" })).toMatchObject({
      rename_kind: "none",
      keep_old_title: false,
    });
  });

  it("keeps a changed row's picked audience on the wire, and the picker's names beside it off it", () => {
    const picked = { kind: "chosen", by: "characters", people: [{ character_id: "c1", name: "Ossian Vale" }] };
    const draft = { ...draftFrom(entry), sidebarFields: [withAudience(entry.sidebar_fields[0], picked)] };
    expect(savePayload({ entry, draft, isGm: true }).sidebar_fields).toEqual([
      {
        id: "f1",
        label: "Owes",
        value: "Forty crowns",
        audience: { kind: "chosen", people: [{ character_id: "c1" }], by: "characters" },
      },
    ]);
  });
});

describe("rowAudience and incompleteRows", () => {
  const roster = {
    gms: [{ user_id: "u-dana", name: "Dana Whitlock" }],
    players: [{ user_id: "u-priya", name: "Priya Raghunathan" }],
    characters: [{ character_id: "c1", name: "Ossian Vale" }],
  };

  it("names the people in a stored audience, and reads an old visibility word", () => {
    expect(rowAudience({ audience: { kind: "chosen", people: [{ character_id: "c1" }] } }, roster).people).toEqual([
      { character_id: "c1", name: "Ossian Vale" },
    ]);
    expect(rowAudience({ visibility: "gm" }, roster).kind).toBe("gm");
    expect(rowAudience({}, roster).kind).toBe("table");
  });

  it("finds a row the server would refuse, and ignores an empty one", () => {
    expect(incompleteRows([{ label: "Owes", value: "" }], [])).toEqual(["fact"]);
    expect(incompleteRows([{ label: "", value: "" }], [{ title: "", details: "" }])).toEqual([]);
  });
});

describe("acMaps (#1277)", () => {
  const maps = [
    { id: "m-1", name: "Fogshore" },
    { id: "m-2", name: "The Amber Coast" },
  ];
  it("after Map:, offers every map whose name holds the rest, and only maps", () => {
    expect(acMaps("Map: amber", maps)).toEqual({ only: true, maps: [{ title: "Map: The Amber Coast", map: maps[1] }] });
    expect(acMaps("map:", maps).maps).toHaveLength(2);
  });
  it("otherwise offers maps whose name starts with what is typed", () => {
    expect(acMaps("fog", maps)).toEqual({ only: false, maps: [{ title: "Map: Fogshore", map: maps[0] }] });
    expect(acMaps("coast", maps).maps).toEqual([]);
    expect(acMaps("", maps).maps).toEqual([]);
  });
});

describe("carryRange: where a place is after the text was edited (#1716)", () => {
  const before = "One two three.";
  it.each([
    ["nothing changed", before, 4, 7, [4, 7]],
    ["an edit before it", "Now, one two three.".replace("Now, one", "Now One"), 4, 7, [8, 11]],
    ["an edit after it", "One two three. Four.", 4, 7, [4, 7]],
    ["an edit inside the selected words", "One tw-o three.", 4, 7, [4, 4]],
    ["the selected words replaced", "One five three.", 4, 7, [4, 4]],
    ["words typed at the caret itself", "One big two three.", 4, 4, [4, 4]],
    ["everything cleared", "", 4, 7, [0, 0]],
  ])("%s", (_, after, start, end, [s, e]) => {
    expect(carryRange(before, after, start, end)).toEqual({ start: s, end: e });
  });
});

describe("blankCells — which box a refused save needs filled (#1723)", () => {
  it("names the first blank box of each unfinished row, and why", () => {
    const facts = [
      { id: "f1", label: "", value: "The Tidewatch Company" },
      { id: "f2", label: "Owes", value: " " },
      { id: "f3", label: "Home", value: "Kettlebridge" },
      { id: "f4", label: "", value: "" },
    ];
    const events = [
      { id: "e1", title: "", details: "Something happened." },
      { id: "e2", title: "The flood", named_age: { label: "", sort: 1 } },
      { id: "e3", title: "The thaw", named_age: { label: "The Long Quiet", sort: null } },
      { id: "e4", title: "The fair", named_age: { label: "The Long Quiet", sort: 0 } },
    ];
    expect(blankCells(facts, events)).toEqual([
      { noun: "fact", row: "f1", col: "label", words: "This fact needs a name." },
      { noun: "fact", row: "f2", col: "value", words: "This fact needs a value." },
      { noun: "event", row: "e1", col: "title", words: "This event needs a line saying what happened." },
      { noun: "event", row: "e2", col: "age", words: "This age needs a name." },
      { noun: "event", row: "e3", col: "after", words: "Pick what this age comes after." },
    ]);
  });
});
