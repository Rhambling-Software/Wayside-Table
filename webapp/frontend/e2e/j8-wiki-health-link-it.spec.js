// J8 — Wiki health's "Link it" makes the link (D301, #1157).
//
// A GM opens Wiki health, presses Link it on an unlinked mention, and the
// mentioning page then shows a link to the page it mentioned. Undo puts the
// page back. Nothing here is seeded: the two pages are made by the test with
// names of their own (the projects share one database), and removed at the end
// so the next project starts from the same wiki.
//
// NOT RUN when written (#1157): the machine it was written on has no browser
// stack. Read it as a draft until a CI run has passed it.

import { test, expect, openAs, campaign } from "./fixtures.js";

async function api(page, method, url, data) {
  const response = await page.request.fetch(url, { method, data });
  expect(
    response.ok(),
    `${method} ${url} answered ${response.status()}: ${await response.text()}`,
  ).toBe(true);
  return response.status() === 204 ? null : response.json();
}

/** Press as this project's person would: Enter at the keyboard, a tap on the phone. */
async function activate(project, target) {
  if (project === "keyboard") await target.press("Enter");
  else if (project === "phone") await target.tap();
  else await target.click();
}

test.describe("J8 — Link it on Wiki health (#1157)", () => {
  test.describe.configure({ mode: "serial" });

  let dana;
  let campaignId;
  let target;
  let mentioner;
  let targetTitle;
  let mentionerTitle;

  test.beforeAll(async ({ browser }, testInfo) => {
    const tag = `${testInfo.project.name} ${Date.now().toString(36)}`;
    targetTitle = `Kettlebridge ${tag}`;
    mentionerTitle = `Ledger ${tag}`;
    dana = await openAs(browser, testInfo, "dana");
    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === campaign.name)?.id;
    expect(campaignId, "the seed made The Amberwake Accord, and Dana runs it").toBeTruthy();
    const lore = `/api/campaigns/${campaignId}/lore`;
    target = await api(dana.page, "POST", lore, {
      entry_type: "settlement",
      title: targetTitle,
      body: "A river town.",
    });
    mentioner = await api(dana.page, "POST", lore, {
      entry_type: "document",
      title: mentionerTitle,
      body: `We rode to ${targetTitle} at dusk.`,
    });
  });

  test.afterAll(async () => {
    for (const page of [mentioner, target]) {
      if (page?.id) {
        await dana.page.request.fetch(`/api/campaigns/${campaignId}/lore/${page.id}`, { method: "DELETE" });
      }
    }
    await dana.context?.close();
  });

  test("Link it links the mention in one press, and Undo puts the page back", async ({ browser }, testInfo) => {
    expect(browser).toBeTruthy();
    const project = testInfo.project.name;
    const { page } = dana;
    await page.goto(`/campaigns/${campaignId}/wiki/health`);

    const section = page.getByRole("heading", { name: /Unlinked mentions/ }).locator("xpath=ancestor::section");
    const linkIt = section.getByRole("button", { name: `Link it: ${targetTitle} in ${mentionerTitle}` });
    await expect(linkIt).toBeVisible();
    await activate(project, linkIt);

    // One quiet line, with the mentioning page's name still a link, and an Undo.
    const line = section.getByRole("status").filter({ hasText: "Linked in" });
    await expect(line).toContainText(mentionerTitle);
    await expect(line.getByRole("link", { name: mentionerTitle })).toBeVisible();
    await expect(section.getByRole("button", { name: `Undo: linked in ${mentionerTitle}` })).toBeVisible();

    // The mentioning page now links to the target.
    await page.goto(`/campaigns/${campaignId}/wiki/${mentioner.id}`);
    await expect(page.getByRole("main").getByRole("link", { name: targetTitle })).toBeVisible();

    // And the loose end is gone from the report.
    await page.goto(`/campaigns/${campaignId}/wiki/health`);
    await expect(page.getByRole("button", { name: `Link it: ${targetTitle} in ${mentionerTitle}` })).toHaveCount(0);
  });

  test("Undo from the line puts the page back", async ({ browser }, testInfo) => {
    expect(browser).toBeTruthy();
    const project = testInfo.project.name;
    const { page } = dana;
    // The first test linked it; make a new mention to undo.
    const second = await api(page, "POST", `/api/campaigns/${campaignId}/lore`, {
      entry_type: "document",
      title: `${mentionerTitle} two`,
      body: `Again to ${targetTitle}.`,
    });
    try {
      await page.goto(`/campaigns/${campaignId}/wiki/health`);
      const section = page.getByRole("heading", { name: /Unlinked mentions/ }).locator("xpath=ancestor::section");
      await activate(project, section.getByRole("button", { name: `Link it: ${targetTitle} in ${second.title}` }));
      await activate(project, section.getByRole("button", { name: `Undo: linked in ${second.title}` }));
      await expect(section.getByText("Put back.")).toBeVisible();
      const now = await api(page, "GET", `/api/campaigns/${campaignId}/lore/${second.id}`);
      expect(now.text ?? now.body).toBe(`Again to ${targetTitle}.`);
    } finally {
      await page.request.fetch(`/api/campaigns/${campaignId}/lore/${second.id}`, { method: "DELETE" });
    }
  });
});
