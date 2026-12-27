// Axe on the wiki pages no journey reaches (#367). Read-only: the editor is
// opened and scanned, never saved.

import { test, expect, canon } from "./fixtures.js";
import { api, scanAll, seededCampaignId } from "./scan-pages.js";

test.describe("A11y wiki pages (#367)", () => {
  test("Dana's wiki pages pass axe", async ({ page, signInAs, axe }) => {
    test.setTimeout(240_000);
    await signInAs("dana");
    const id = await seededCampaignId(page);
    const entries = await api(page, `/api/campaigns/${id}/lore`);
    const entry = entries.find((e) => e.title === canon.wiki.title);
    expect(entry?.id, `the seed made ${canon.wiki.title}'s page`).toBeTruthy();

    const { versions } = await api(page, `/api/campaigns/${id}/lore/${entry.id}/history`);
    const oldest = versions.at(-1).id;

    const wiki = `/campaigns/${id}/wiki`;
    const paths = [
      `${wiki}/health`,
      `${wiki}/recent`,
      `${wiki}/deleted`,
      `${wiki}/map`,
      `${wiki}/rules`,
      `${wiki}/new`,
      `${wiki}/name/${encodeURIComponent(entry.title)}`,
      `${wiki}/${entry.id}/edit`,
      `${wiki}/${entry.id}/history`,
      `${wiki}/${entry.id}/history/compare?from=${oldest}&to=now`,
      ...(oldest === "now" ? [] : [`${wiki}/${entry.id}/history/${oldest}`]),
      `${wiki}/${entry.id}/talk`,
    ];
    await scanAll(page, axe, paths);
  });
});
