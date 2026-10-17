import { describe, expect, it } from "vitest";
import { bringIntoText, hostOf, outsideAddresses, outsidePictures } from "./outsidePictures.js";

describe("outsidePictures", () => {
  it("finds a picture written as Markdown, with the address's own position", () => {
    const text = "Before\n\n![a wren](https://example.com/wren.png)\n";
    const [p] = outsidePictures(text);
    expect(p.url).toBe("https://example.com/wren.png");
    expect(text.slice(p.start, p.end)).toBe(p.url);
    expect(p.bare).toBe(false);
  });

  it("finds a bare picture address alone on its line, and not one inside a sentence", () => {
    const found = outsidePictures("https://example.com/map.JPG\nSee https://example.com/other.png for more\n");
    expect(found.map((p) => p.url)).toEqual(["https://example.com/map.JPG"]);
    expect(found[0].bare).toBe(true);
  });

  it("leaves our own pictures, http addresses, code and fences alone", () => {
    const text = [
      "![ours](/api/campaigns/c1/files/f1)",
      "![old](http://example.com/a.png)",
      "`![x](https://example.com/b.png)`",
      "```",
      "![y](https://example.com/c.png)",
      "```",
    ].join("\n");
    expect(outsidePictures(text)).toEqual([]);
  });

  it("lists each address once, in order", () => {
    const text = "![a](https://a.example/1.png) ![b](https://b.example/2.png)\n\n![c](https://a.example/1.png)";
    expect(outsideAddresses(text)).toEqual(["https://a.example/1.png", "https://b.example/2.png"]);
  });

  it("names the host", () => {
    expect(hostOf("https://img.example.org/x.png")).toBe("img.example.org");
    expect(hostOf("not an address")).toBe("not an address");
  });
});

describe("bringIntoText", () => {
  it("swaps the address and keeps the alt text", () => {
    const text = "![a wren](https://example.com/wren.png) and ![again](https://example.com/wren.png)";
    expect(bringIntoText(text, "https://example.com/wren.png", "/api/campaigns/c1/files/f9")).toBe(
      "![a wren](/api/campaigns/c1/files/f9) and ![again](/api/campaigns/c1/files/f9)",
    );
  });

  it("turns a bare address into a picture", () => {
    expect(bringIntoText("Intro\nhttps://example.com/map.png\nEnd", "https://example.com/map.png", "/api/x/f1")).toBe(
      "Intro\n![](/api/x/f1)\nEnd",
    );
  });

  it("changes nothing for an address that is not there", () => {
    expect(bringIntoText("plain", "https://example.com/z.png", "/api/x/f1")).toBe("plain");
  });
});
