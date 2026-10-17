// Axe on the campaign, session and profile pages no journey reaches (#367).
//
// Read-only: Dana opens each page of the seeded campaign and scans it. Nothing
// is saved, so it leaves nothing behind for the next spec.

import { test, expect, campaign } from "./fixtures.js";
import { api, scanAll, seededCampaignId } from "./scan-pages.js";

test.describe("A11y campaign, session and profile pages (#367)", () => {
  test("Dana's pages for the seeded campaign pass axe", async ({ page, signInAs, axe }) => {
    test.setTimeout(240_000);
    await signInAs("dana");
    const id = await seededCampaignId(page);
    const sessions = await api(page, `/api/campaigns/${id}/sessions`);
    const upcoming = sessions.find((s) => s.title === campaign.next_session_title);
    expect(upcoming?.id, "the seed made the upcoming session").toBeTruthy();

    const paths = [
      `/campaigns/${id}/prep`,
      `/campaigns/${id}/analytics`,
      `/campaigns/${id}/characters/new`,
      `/campaigns/${id}/settings`,
      `/campaigns/${id}/settings/ownership`,
      `/campaigns/${id}/settings/packs`,
      `/campaigns/${id}/settings/archive`,
      `/campaigns/${id}/settings/wiki`,
      `/campaigns/${id}/settings/files`,
      `/campaigns/${id}/settings/calendar`,
      `/sessions/${upcoming.id}/edit`,
      "/profile/plan",
    ];
    await scanAll(page, axe, paths);
  });
});
