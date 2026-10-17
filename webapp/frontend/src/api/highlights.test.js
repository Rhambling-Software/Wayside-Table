/**
 * Tests for the session highlights / campaign quote board API client (#116).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body.
 */

import { request } from "./client.js";
import {
  createHighlight,
  deleteHighlight,
  fetchCampaignQuotes,
  fetchSessionHighlights,
  updateHighlight,
} from "./highlights.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("highlights API client", () => {
  // ── Session-scoped highlights ────────────────────────────────────────

  it("fetches a session's highlights", () => {
    fetchSessionHighlights("session-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/highlights", {});
  });

  it("creates a highlight with the given body", () => {
    const data = { kind: "quote", speaker: "Rogue", text: "I roll to disbelieve." };
    createHighlight("session-1", data);
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/highlights", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates a highlight", () => {
    const data = { text: "Edited quote." };
    updateHighlight("session-1", "highlight-1", data);
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/highlights/highlight-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("deletes a highlight", () => {
    deleteHighlight("session-1", "highlight-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/highlights/highlight-1", {
      method: "DELETE",
    });
  });

  // ── Campaign quote board ─────────────────────────────────────────────

  it("fetches a campaign's quote board without a speaker filter", () => {
    fetchCampaignQuotes("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/highlights", {});
  });

  it("fetches a campaign's quote board filtered by speaker", () => {
    fetchCampaignQuotes("campaign-1", { speaker: "Rogue" });
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/highlights?speaker=Rogue", {});
  });

  it("URL-encodes a speaker with special characters", () => {
    fetchCampaignQuotes("campaign-1", { speaker: "Bård & Co" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/highlights?speaker=B%C3%A5rd%20%26%20Co",
      {}
    );
  });

  it("ignores an empty-string speaker (treated as no filter)", () => {
    fetchCampaignQuotes("campaign-1", { speaker: "" });
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/highlights", {});
  });

  it("asks for the lines of the night only", () => {
    fetchCampaignQuotes("campaign-1", { speaker: "Rogue", bestOnly: true });
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/highlights?speaker=Rogue&best_only=true", {});
    fetchCampaignQuotes("campaign-1", { bestOnly: true });
    expect(request).toHaveBeenLastCalledWith("/api/campaigns/campaign-1/highlights?best_only=true", {});
  });
});
