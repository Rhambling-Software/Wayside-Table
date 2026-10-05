/**
 * Tests for the session-title-suggestions API client (#23).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method. Other `campaigns.js` exports
 * predate this file and aren't retroactively covered here.
 */

import { request } from "./client.js";
import {
  changesCampaignList,
  eraseMemberRecordings,
  exportCampaign,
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
  // Recaps and summaries are left as written (D94, #797) — there is nothing
  // left to configure, so this is a bare POST with no body.
  it("sends no body", () => {
    eraseMemberRecordings("campaign-1", "user-2");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/members/user-2/erase-recordings",
      { method: "POST" }
    );
  });
});

// ── Which writes change the campaign list (B11) ─────────────────────────────
//
// The shell reads the list again after these writes and no others. A write it
// misses leaves the Contents wrong until the next page; one it matches for
// nothing is a request after every wiki edit.

describe("changesCampaignList", () => {
  it.each([
    "/api/campaigns",
    "/api/campaigns/import",
    "/api/campaigns/join",
    "/api/campaigns/c1",
    "/api/campaigns/c1?confirm_name=The%20Amberwake%20Accord",
    "/api/campaigns/c1/archive",
    "/api/campaigns/c1/restore",
    "/api/campaigns/c1/undelete",
    "/api/campaigns/c1/members/me",
    "/api/campaigns/c1/members/u1/role",
    "/api/campaigns/c1/ownership/accept",
  ])("hears %s", (path) => {
    expect(changesCampaignList(path)).toBe(true);
  });

  it.each([
    "/api/campaigns/c1/lore",
    "/api/campaigns/c1/lore/e1",
    "/api/campaigns/c1/members/u2",
    "/api/campaigns/c1/ownership/offer",
    "/api/campaigns/c1/milestones",
    "/api/campaigns/c1/discord-test",
    "/api/sessions/s1",
    "/api/campaignsx",
  ])("ignores %s", (path) => {
    expect(changesCampaignList(path)).toBe(false);
  });
});

// ── The export is a download the browser makes (#991 part 2) ─────────────────

describe("campaigns API client — exportCampaign", () => {
  let clicked;
  let click;

  beforeEach(() => {
    clicked = [];
    click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
      clicked.push({ href: this.getAttribute("href"), download: this.getAttribute("download") });
    });
  });

  afterEach(() => {
    click.mockRestore();
  });

  it("asks for the campaign, then follows a link to the export", async () => {
    request.mockResolvedValue({ id: "campaign-1" });
    await exportCampaign("campaign-1", "The Amberwake Accord");

    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1", {
      cache: false,
      errorMessage: "Export failed",
    });
    // A plain link: the browser downloads it, named and sized by the server.
    expect(clicked).toEqual([{ href: "/api/campaigns/campaign-1/export", download: "" }]);
    expect(document.querySelector("a[download]")).toBeNull();
  });

  it("never fetches the export itself, so none of it is held in the page", async () => {
    request.mockResolvedValue({ id: "campaign-1" });
    await exportCampaign("campaign-1", "The Amberwake Accord");
    for (const [path, options] of request.mock.calls) {
      expect(path).not.toMatch(/\/export$/);
      expect(options?.responseType).toBeUndefined();
    }
  });

  it("rejects, and follows no link, when the campaign cannot be reached", async () => {
    request.mockRejectedValue(new Error("Export failed"));
    await expect(exportCampaign("campaign-1", "The Amberwake Accord")).rejects.toThrow("Export failed");
    expect(clicked).toEqual([]);
  });
});

// ── An import's job (#1054) ─────────────────────────────────────────────────

describe("campaigns API client — an import's job (#1054)", () => {
  it("asks after a job by its id, never from the cache", async () => {
    const { fetchImportJob, fetchLatestImportJob } = await import("./campaigns.js");
    fetchImportJob("job-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/import/jobs/job-1", { cache: false });
    fetchLatestImportJob();
    expect(request).toHaveBeenCalledWith("/api/campaigns/import/jobs/latest", { cache: false });
  });

  it("does not take asking after a job for a change to the campaign list", () => {
    expect(changesCampaignList("/api/campaigns/import/jobs/job-1")).toBe(false);
    expect(changesCampaignList("/api/campaigns/import/jobs/latest")).toBe(false);
  });
});
