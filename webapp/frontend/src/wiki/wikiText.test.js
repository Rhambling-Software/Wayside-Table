import { describe, expect, it } from "vitest";
import { MARKER, asideLabel, parseInline, parseWikiDoc } from "./wikiText.js";

describe("parseWikiDoc — block structure", () => {
  it("splits paragraphs on blank lines", () => {
    const { blocks } = parseWikiDoc("First.\n\nSecond.");
    expect(blocks).toEqual([
      { type: "paragraph", text: "First." },
      { type: "paragraph", text: "Second." },
    ]);
  });

  it("joins wrapped lines of one paragraph with a space", () => {
    const { blocks } = parseWikiDoc("One\ntwo\nthree.");
    expect(blocks).toEqual([{ type: "paragraph", text: "One two three." }]);
  });

  it("parses headings from level 1 to 6", () => {
    const { blocks } = parseWikiDoc("# One\n\n###### Six");
    expect(blocks).toEqual([
      { type: "heading", level: 1, text: "One" },
      { type: "heading", level: 6, text: "Six" },
    ]);
  });

  it("drops a closing run of #s, but not one that belongs to the last word", () => {
    const { blocks } = parseWikiDoc("## Six ##\n\n## Notes on C#");
    expect(blocks.map((b) => b.text)).toEqual(["Six", "Notes on C#"]);
  });

  it("leaves a run of more than six #s as a paragraph, as CommonMark does", () => {
    const { blocks } = parseWikiDoc("####### Too deep");
    expect(blocks).toEqual([{ type: "paragraph", text: "####### Too deep" }]);
  });

  it("parses a thematic break distinctly from a list item", () => {
    const { blocks } = parseWikiDoc("---\n\n- one");
    expect(blocks[0]).toEqual({ type: "hr" });
    expect(blocks[1].type).toBe("list");
  });

  it("parses a fenced code block, ignoring a language tag", () => {
    const { blocks } = parseWikiDoc("```js\nconst x = 1;\n```");
    expect(blocks).toEqual([{ type: "code", code: "const x = 1;", lang: "js" }]);
  });

  it("closes a fence only on a matching or longer run of the same character", () => {
    const { blocks } = parseWikiDoc("~~~~\n```\nstill code\n~~~~");
    expect(blocks).toEqual([{ type: "code", code: "```\nstill code", lang: null }]);
  });

  it("leaves an unclosed fence running to the end", () => {
    const { blocks } = parseWikiDoc("```\nunterminated");
    expect(blocks).toEqual([{ type: "code", code: "unterminated", lang: null }]);
  });

  it("parses a blockquote recursively", () => {
    const { blocks } = parseWikiDoc("> One.\n> Two.");
    expect(blocks).toEqual([
      { type: "blockquote", children: [{ type: "paragraph", text: "One. Two." }] },
    ]);
  });

  it("parses a table with alignment", () => {
    const { blocks } = parseWikiDoc("| A | B |\n|:--|--:|\n| 1 | 2 |");
    expect(blocks).toEqual([
      {
        type: "table",
        head: ["A", "B"],
        align: ["left", "right"],
        rows: [["1", "2"]],
      },
    ]);
  });

  it("parses an ordered list and a task list separately", () => {
    const { blocks } = parseWikiDoc("1. First\n2. Second");
    expect(blocks).toEqual([
      { type: "list", ordered: true, task: false, items: [{ text: "First" }, { text: "Second" }] },
    ]);
  });

  it("reads a task list's checkmarks", () => {
    const { blocks } = parseWikiDoc("- [ ] Not done\n- [x] Done");
    expect(blocks).toEqual([
      {
        type: "list",
        ordered: false,
        task: true,
        items: [
          { text: "Not done", done: false },
          { text: "Done", done: true },
        ],
      },
    ]);
  });

  it("appends an indented continuation line to the previous item", () => {
    const { blocks } = parseWikiDoc("- One\n  more of one");
    expect(blocks).toEqual([{ type: "list", ordered: false, task: false, items: [{ text: "One more of one" }] }]);
  });
});

describe("parseWikiDoc — the ::: asides", () => {
  it("parses a closed :::gm block", () => {
    const { blocks } = parseWikiDoc(":::gm\nSecret.\n:::\n\nAfter.");
    expect(blocks).toEqual([
      { type: "aside", kind: "gm", children: [{ type: "paragraph", text: "Secret." }] },
      { type: "paragraph", text: "After." },
    ]);
  });

  it("parses :::for with names", () => {
    const { blocks } = parseWikiDoc(":::for Ossian Vale, Nix Tallow\nJust for them.\n:::");
    expect(blocks).toEqual([
      {
        type: "aside",
        kind: "for",
        who: ["Ossian Vale", "Nix Tallow"],
        children: [{ type: "paragraph", text: "Just for them." }],
      },
    ]);
  });

  it("parses :::party with and without a name", () => {
    expect(parseWikiDoc(":::party\nHi.\n:::").blocks[0]).toMatchObject({ kind: "party", party: null });
    expect(parseWikiDoc(":::party The Tuesday Watch\nHi.\n:::").blocks[0]).toMatchObject({
      kind: "party",
      party: "The Tuesday Watch",
    });
  });

  it("leaves an unclosed block running to the end of the text", () => {
    const { blocks } = parseWikiDoc(":::gm\nNever closed.");
    expect(blocks).toEqual([
      { type: "aside", kind: "gm", children: [{ type: "paragraph", text: "Never closed." }] },
    ]);
  });

  it("treats an unresolvable header as unknown, which reads as a GM block", () => {
    const { blocks } = parseWikiDoc(":::mystery\nWhat is this.\n:::");
    expect(blocks[0].kind).toBe("unknown");
    expect(asideLabel(blocks[0])).toMatch(/GMs only/);
  });

  it("never treats a line that only starts with ::: mid-sentence as a marker", () => {
    // `:::` only ever opens a block at the very start of a line, so this line
    // needs no escaping at all — it is prose, not a marker, either way.
    const { blocks } = parseWikiDoc("She wrote ::: at the top of the page.");
    expect(blocks).toEqual([{ type: "paragraph", text: "She wrote ::: at the top of the page." }]);
  });

  it("reads a line that starts with \\::: as the literal text, backslash removed", () => {
    const { blocks } = parseWikiDoc("\\:::gm looks like a marker but starts with a backslash.");
    expect(blocks).toEqual([
      { type: "paragraph", text: ":::gm looks like a marker but starts with a backslash." },
    ]);
  });
});

describe("parseWikiDoc — footnotes", () => {
  it("pulls a footnote's definition out of the flow", () => {
    const { blocks, footnotes } = parseWikiDoc("Seen there.[^1]\n\n[^1]: session:abc@0:42:10");
    expect(blocks).toEqual([{ type: "paragraph", text: "Seen there.[^1]" }]);
    expect(footnotes).toEqual([{ label: "1", raw: "session:abc@0:42:10" }]);
  });

  it("numbers footnotes by order of first inline reference, not definition order", () => {
    const { footnotes } = parseWikiDoc(
      "One[^b] then two[^a].\n\n[^a]: https://a.example\n[^b]: https://b.example",
    );
    expect(footnotes.map((f) => f.label)).toEqual(["b", "a"]);
  });

  it("keeps a definition never referenced inline, at the end", () => {
    const { footnotes } = parseWikiDoc("Ref.[^x]\n\n[^x]: https://x.example\n[^unused]: https://u.example");
    expect(footnotes.map((f) => f.label)).toEqual(["x", "unused"]);
  });
});

describe("asideLabel", () => {
  it("labels gm, for, and party asides", () => {
    expect(asideLabel({ kind: "gm" })).toBe("GMs only · players can’t see this");
    expect(asideLabel({ kind: "for", who: ["Ossian Vale"] })).toBe("For Ossian Vale and the GM");
    expect(asideLabel({ kind: "for", who: ["@Priya"] })).toBe("For Priya and the GM");
    expect(asideLabel({ kind: "party", party: null })).toBe("The party and the GM");
    expect(asideLabel({ kind: "party", party: "The Tuesday Watch" })).toBe("The Tuesday Watch and the GM");
  });
});

describe("parseInline", () => {
  it("parses plain text as one token", () => {
    expect(parseInline("Hello.")).toEqual([{ type: "text", value: "Hello." }]);
  });

  it("parses bold, italic and strikethrough", () => {
    expect(parseInline("**bold**")).toEqual([{ type: "strong", children: [{ type: "text", value: "bold" }] }]);
    expect(parseInline("*em*")).toEqual([{ type: "em", children: [{ type: "text", value: "em" }] }]);
    expect(parseInline("_em_")).toEqual([{ type: "em", children: [{ type: "text", value: "em" }] }]);
    expect(parseInline("~~gone~~")).toEqual([{ type: "del", children: [{ type: "text", value: "gone" }] }]);
  });

  it("parses an inline code span without touching its contents", () => {
    expect(parseInline("`**not bold**`")).toEqual([{ type: "code", value: "**not bold**" }]);
  });

  it("parses a plain link, one with display text, and one with a section", () => {
    expect(parseInline("[[Odile Marsh]]")).toEqual([
      { type: "link", embed: false, title: "Odile Marsh", section: null, display: null },
    ]);
    expect(parseInline("[[Odile Marsh|the surveyor]]")).toEqual([
      { type: "link", embed: false, title: "Odile Marsh", section: null, display: "the surveyor" },
    ]);
    expect(parseInline("[[Odile Marsh#Wants]]")).toEqual([
      { type: "link", embed: false, title: "Odile Marsh", section: "Wants", display: null },
    ]);
  });

  it("marks an embed with a leading !", () => {
    expect(parseInline("![[Blackfen adder]]")).toEqual([
      { type: "link", embed: true, title: "Blackfen adder", section: null, display: null },
    ]);
  });

  it("parses a footnote reference", () => {
    expect(parseInline("Seen there.[^3]")).toEqual([
      { type: "text", value: "Seen there." },
      { type: "footnoteRef", label: "3" },
    ]);
  });

  it("mixes a link with surrounding emphasis", () => {
    expect(parseInline("go to **[[Kettlebridge]]** now")).toEqual([
      { type: "text", value: "go to " },
      { type: "strong", children: [{ type: "link", embed: false, title: "Kettlebridge", section: null, display: null }] },
      { type: "text", value: " now" },
    ]);
  });
});

describe("parseInline — web links and pictures (lane 8 PR P3)", () => {
  it("parses a web link and a picture", () => {
    expect(parseInline("See [the charter](https://example.org/charter).")).toEqual([
      { type: "text", value: "See " },
      { type: "weblink", href: "https://example.org/charter", value: "the charter" },
      { type: "text", value: "." },
    ]);
    expect(parseInline("![A wren](/api/campaigns/c-1/files/f-1)")).toEqual([
      { type: "image", alt: "A wren", src: "/api/campaigns/c-1/files/f-1" },
    ]);
  });

  it("leaves an address that is not safe to follow as text", () => {
    expect(parseInline("[x](javascript:alert(1))")).toEqual([{ type: "text", value: "[x](javascript:alert(1))" }]);
    expect(parseInline("![x](data:image/png;base64,AAAA)")).toEqual([
      { type: "text", value: "![x](data:image/png;base64,AAAA)" },
    ]);
  });

  it("makes a picture from an outside address a link to it, never an image (#1138, D297)", () => {
    expect(parseInline("![A wren](https://example.invalid/p.png)")).toEqual([
      { type: "outsideImage", alt: "A wren", src: "https://example.invalid/p.png", href: "https://example.invalid/p.png" },
    ]);
    expect(parseInline("![](HTTP://example.invalid/p.png)")[0]).toMatchObject({
      type: "outsideImage",
      href: "HTTP://example.invalid/p.png",
    });
    expect(parseInline("![x](//example.invalid/p.png)")[0]).toMatchObject({
      type: "outsideImage",
      href: "https://example.invalid/p.png",
    });
  });

  it("draws no picture for a path of ours that is not a picture route", () => {
    for (const src of [
      "/api/auth/logout",
      "/api/anything",
      "/media/x.png",
      "/api/campaigns/c-1/files/../../auth/logout",
      "/api/campaigns/c-1/files/f-1/extra",
      "javascript:alert(1)",
    ]) {
      const toks = parseInline(`![x](${src})`);
      expect(toks.map((t) => t.type)).toEqual(["text"]);
    }
  });

  it("never mistakes a wiki link for a web link", () => {
    expect(parseInline("[[Kettlebridge]]")).toEqual([
      { type: "link", embed: false, title: "Kettlebridge", section: null, display: null },
    ]);
  });
});

describe("blocks inside a quotation (#1714)", () => {
  // The server hides exactly these (`tests/wiki/test_wiki_text.py`).
  it.each(["> ", ">", " >\t"])("draws a GM block written after %j as one", (mark) => {
    const { blocks } = parseWikiDoc([":::gm", "x", ":::"].map((l) => mark + l).join("\n"));
    expect(blocks[0].children[0]).toMatchObject({ type: "aside", kind: "gm" });
    expect(MARKER.test(`${mark}:::gm`)).toBe(true);
  });

  it("draws no block where the server would not see one", () => {
    // A no-break space before the marker is not a space to the server.
    const { blocks } = parseWikiDoc("\u00a0> :::gm\n\u00a0> x\n\u00a0> :::");
    expect(JSON.stringify(blocks)).not.toContain("aside");
  });

  it("does not end an outer block at a quoted closer", () => {
    const { blocks } = parseWikiDoc(":::gm\na\n> :::\nb\n:::");
    expect(blocks).toHaveLength(1);
  });
});

describe("parseInline — private-use characters in the text (#1135)", () => {
  it("keeps a typed private-use character and never throws", () => {
    const joined = parseInline("abc")
      .map((t) => t.value)
      .join("");
    expect(joined).toBe("abc");
  });

  it("does not mistake one for the placeholder of a real link", () => {
    const toks = parseInline(" [[Odile]]");
    expect(toks.filter((t) => t.type === "link")).toHaveLength(1);
    expect(toks.filter((t) => t.type === "text").map((t) => t.value).join("")).toBe(" ");
  });
});
