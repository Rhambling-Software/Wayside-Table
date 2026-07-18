/**
 * Tests for the session-title-suggestions API client (#23).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method. Other `campaigns.js` exports
 * predate this file and aren't retroactively covered here.
 */

import { request } from "./client.js";
import {
  eraseMemberRecordings,
  fetchSessionTitleSuggestions,
  regenerateSessionTitleSuggestions,
  startLoreDraft,
  patchLoreDraft,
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

// ── Wiki LLM drafts — mode / current_sidebar_fields (#130) ─────────────────────

describe("campaigns API client — wiki draft mode and sidebar fields (#130)", () => {
  it("defaults startLoreDraft to mode rephrase when no options are given", () => {
    startLoreDraft("campaign-1", "entry-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/lore/entry-1/drafts",
      {
        method: "POST",
        body: JSON.stringify({
          directives: null,
          source_proposal_id: null,
          mode: "rephrase",
        }),
      }
    );
  });

  it("passes an explicit mode through to the POST body", () => {
    startLoreDraft("campaign-1", "entry-1", {
      mode: "generate_statblock",
      directives: "level 3 thief",
    });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/lore/entry-1/drafts",
      {
        method: "POST",
        body: JSON.stringify({
          directives: "level 3 thief",
          source_proposal_id: null,
          mode: "generate_statblock",
        }),
      }
    );
  });

  it("supports expand_backstory mode", () => {
    startLoreDraft("campaign-1", "entry-1", { mode: "expand_backstory" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/lore/entry-1/drafts",
      {
        method: "POST",
        body: JSON.stringify({
          directives: null,
          source_proposal_id: null,
          mode: "expand_backstory",
        }),
      }
    );
  });

  it("passes current_sidebar_fields through patchLoreDraft", () => {
    const sidebarFields = [{ label: "AC", value: "15", visibility: "gm" }];
    patchLoreDraft("campaign-1", "entry-1", "draft-1", {
      current_sidebar_fields: sidebarFields,
    });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/lore/entry-1/drafts/draft-1",
      {
        method: "PATCH",
        body: JSON.stringify({ current_sidebar_fields: sidebarFields }),
      }
    );
  });
});

// ── Erase member recordings (#118) ──────────────────────────────────────────

describe("campaigns API client — erase member recordings (#118)", () => {
  it("defaults regenerate_summaries to false", () => {
    eraseMemberRecordings("campaign-1", "user-2");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/members/user-2/erase-recordings",
      {
        method: "POST",
        body: JSON.stringify({ regenerate_summaries: false }),
      }
    );
  });

  it("passes regenerate_summaries through when set", () => {
    eraseMemberRecordings("campaign-1", "user-2", { regenerate_summaries: true });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/members/user-2/erase-recordings",
      {
        method: "POST",
        body: JSON.stringify({ regenerate_summaries: true }),
      }
    );
  });
});
