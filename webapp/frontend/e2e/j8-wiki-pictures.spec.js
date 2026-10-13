// J8 — a wiki page shows pictures from this app's own uploads only (#1138, D297).
//
// A page's text is any member's. A picture in it from an outside address would
// be fetched by every reader's browser as the page opens, which tells that
// server who read the page and when. So an uploaded picture still shows, and a
// picture from an outside address is a link and nothing else: the browser is
// never sent to the outside server.
//
// It happens in J7's campaign (The Blackfen Warrant), on a page it makes
// itself under a name unique to the run, so no other journey's pages change.
// Written without a stack to run against (the suite needs `make journeys-up`):
// read it as a spec to be run before it is trusted.

import { test, expect, fiction, openAs } from "./fixtures.js";

const SHEETS = fiction.sheets;

// 1x1 transparent PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==",
  "base64",
);

test.describe("J8 pictures in a wiki page", () => {
  test.describe.configure({ mode: "serial", timeout: 120_000 });

  test("an uploaded picture shows; an outside one is a link and is never fetched", async ({ browser }, testInfo) => {
    const dana = await openAs(browser, testInfo, "dana");
    try {
      const page = dana.page;
      const outside = [];
      page.on("request", (request) => {
        if (new URL(request.url()).hostname === "example.invalid") outside.push(request.url());
      });

      const mine = await (await page.request.get("/api/campaigns")).json();
      const campaignId = mine.find((c) => c.name === SHEETS.campaign.name)?.id;
      expect(campaignId, "the seed made J7's campaign, and it is Dana's").toBeTruthy();

      const title = `The heron stairs (${testInfo.project.name} ${Date.now().toString(36)})`;
      const made = await page.request.post(`/api/campaigns/${campaignId}/lore`, {
        data: { entry_type: "geography", title, body: "Stairs." },
      });
      expect(made.ok(), await made.text()).toBe(true);
      const entry = await made.json();

      const upload = await page.request.post(`/api/campaigns/${campaignId}/lore/${entry.id}/attachments`, {
        multipart: { file: { name: "heron.png", mimeType: "image/png", buffer: PNG } },
      });
      expect(upload.ok(), await upload.text()).toBe(true);
      const attachment = await upload.json();

      const text =
        `Stairs.\n\n![the heron](/api/campaigns/${campaignId}/files/${attachment.id})\n\n` +
        "![x](https://example.invalid/p.png)";
      const saved = await page.request.patch(`/api/campaigns/${campaignId}/lore/${entry.id}`, { data: { text } });
      expect(saved.ok(), await saved.text()).toBe(true);

      await page.goto(`/campaigns/${campaignId}/wiki/${entry.id}`);
      await expect(page.getByRole("heading", { name: title })).toBeVisible();

      // The uploaded picture is still drawn.
      const article = page.locator(".wtx");
      await expect(article.getByRole("img", { name: "the heron" })).toBeVisible();

      // The outside one is a link named by its alt text, and nothing else.
      const link = article.getByRole("link", { name: "x", exact: true });
      await expect(link).toHaveAttribute("href", "https://example.invalid/p.png");
      await expect(article.locator('img[src*="example.invalid"]')).toHaveCount(0);

      // The browser never went to the outside server.
      await page.waitForLoadState("networkidle");
      expect(outside, "no request to example.invalid").toEqual([]);
    } finally {
      await dana.context.close();
    }
  });
});
