// Shared by the a11y-*.spec.js files (#367): visit a list of routes and run the
// WCAG 2.2 AA axe scan on each. Not a spec itself, so Playwright does not run it.

import { expect, campaign } from "./fixtures.js";

/** A GET to the API as whoever `page` is signed in as. */
export async function api(page, url) {
  const response = await page.request.get(url);
  expect(response.ok(), `GET ${url} answered ${response.status()}`).toBe(true);
  return response.json();
}

/** The seeded campaign's id, read as `page`'s signed-in person. */
export async function seededCampaignId(page) {
  const mine = await api(page, "/api/campaigns");
  const id = mine.find((c) => c.name === campaign.name)?.id;
  expect(id, `the seed made ${campaign.name}`).toBeTruthy();
  return id;
}

/**
 * Open `path`, wait for the page to have drawn something and settled, then scan
 * it. The scan is the point; the wait is only so it does not run against a
 * spinner.
 */
export async function scan(page, axe, path) {
  await page.goto(path);
  await expect(page.getByRole("main").first(), `${path} drew its main`).toBeVisible();
  await expect(
    page.getByRole("heading", { level: 1 }).first(),
    `${path} drew a title`,
  ).toBeVisible();
  await page.waitForLoadState("networkidle").catch(() => {});
  await axe();
}
