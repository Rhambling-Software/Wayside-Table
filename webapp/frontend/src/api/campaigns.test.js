/**
 * Tests for the session-title-suggestions API client (#23).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method. Other `campaigns.js` exports
 * predate this file and aren't retroactively covered here.
 */

import { request } from "./client.js";
import {
  fetchSessionTitleSuggestions,
  regenerateSessionTitleSuggestions,
} from "./campaigns.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
  requestList: vi.fn(),
  requestUpload: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("campaigns API client — session title suggestions (#23)", () => {
  it("fetches session title suggestions for a campaign", () => {
    fetchSessionTitleSuggestions("campaign-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/session-title-suggestions",
      {}
    );
  });

  it("passes an abort signal through to fetchSessionTitleSuggestions", () => {
    const signal = new AbortController().signal;
    fetchSessionTitleSuggestions("campaign-1", { signal });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/session-title-suggestions",
      { signal }
    );
  });

  it("triggers regeneration with a POST", () => {
    regenerateSessionTitleSuggestions("campaign-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/session-title-suggestions/generate",
      { method: "POST" }
    );
  });
});
