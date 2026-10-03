import { searchPagePath } from "./searchPage.js";

describe("the results page's address (#1033)", () => {
  it("is the campaign's search page, with the query trimmed", () => {
    expect(searchPagePath("c1", " tide ")).toBe("/campaigns/c1/search?q=tide");
  });

  it("names one kind, or several with commas", () => {
    expect(searchPagePath("c1", "black water", { kinds: ["wiki"] })).toBe(
      "/campaigns/c1/search?q=black+water&kind=wiki",
    );
    expect(searchPagePath("c1", "tide", { kinds: ["wiki", "rule"] })).toBe(
      "/campaigns/c1/search?q=tide&kind=wiki%2Crule",
    );
  });

  it("carries the GM's transcript switch only when it is on", () => {
    expect(searchPagePath("c1", "tide", { transcripts: true })).toBe("/campaigns/c1/search?q=tide&transcripts=1");
    expect(searchPagePath("c1", "tide", { kinds: [], transcripts: false })).toBe("/campaigns/c1/search?q=tide");
  });

  it("escapes what was typed", () => {
    expect(searchPagePath("c1", "a&b=c")).toBe("/campaigns/c1/search?q=a%26b%3Dc");
  });
});
