/**
 * Tests for the app bar's campaign search client (#667, SH-9).
 *
 * `request` itself is covered by client.test.js — here we only check that the
 * path and the query string are built right. The path in particular is worth a
 * test of its own: `/search` is a *different*, still-live endpoint (the old
 * campaign page's session-memory search, which returns a bare array), so a
 * one-character slip here would reach a real endpoint and get a shape this
 * module's caller cannot read.
 */

import { request } from "./client.js";
import { searchCampaign, searchPagePath } from "./search.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
  requestList: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("search API client", () => {
  it("asks search-all, not search", () => {
    searchCampaign("campaign-1", "tide");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/search-all?q=tide",
      { signal: undefined, cache: false }
    );
  });

  it("narrows the kinds when asked", () => {
    searchCampaign("campaign-1", "tide", { kinds: ["session", "wiki"] });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/search-all?q=tide&kinds=session%2Cwiki",
      { signal: undefined, cache: false }
    );
  });

  it("sends D16's transcript switch only when it is on", () => {
    searchCampaign("campaign-1", "tide", { transcripts: true });
    expect(request.mock.calls[0][0]).toContain("transcripts=1");

    searchCampaign("campaign-1", "tide", { transcripts: false });
    expect(request.mock.calls[1][0]).not.toContain("transcripts");
  });

  it("passes the abort signal through, and never caches", () => {
    const { signal } = new AbortController();
    searchCampaign("campaign-1", "tide", { signal });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/search-all?q=tide",
      { signal, cache: false }
    );
  });
});

describe("the results page's request and address (#1033)", () => {
  it("asks for every match only when told to", () => {
    searchCampaign("campaign-1", "tide", { full: true });
    expect(request.mock.calls[0][0]).toBe("/api/campaigns/campaign-1/search-all?q=tide&full=1");

    searchCampaign("campaign-1", "tide");
    expect(request.mock.calls[1][0]).not.toContain("full");
  });

  it("sends a limit only when given one", () => {
    searchCampaign("campaign-1", "tide", { limit: 40 });
    expect(request.mock.calls[0][0]).toBe("/api/campaigns/campaign-1/search-all?q=tide&limit=40");
  });

  it("builds the page's address, with the kinds and the switch when they are set", () => {
    expect(searchPagePath("c1", " tide ")).toBe("/campaigns/c1/search?q=tide");
    expect(searchPagePath("c1", "black water", { kinds: ["wiki"] })).toBe(
      "/campaigns/c1/search?q=black+water&kind=wiki",
    );
    expect(searchPagePath("c1", "tide", { kinds: ["wiki", "rule"], transcripts: true })).toBe(
      "/campaigns/c1/search?q=tide&kind=wiki%2Crule&transcripts=1",
    );
  });
});
