// J8 — a GM deletes a session nothing has happened on (D298, #1156).
//
// Dana makes a session by mistake in The Saltglass Survey, the campaign with
// no players and no Discord (identities.json's `prep` block), so nothing she
// makes there tells anybody and the session is genuinely empty. She opens it,
// finds Delete in Manage, reads what it costs, deletes it, and lands on the
// Sessions list where it is gone; its address is the ordinary "not here". A
// session someone has answered offers only Cancel.
//
// **Written, not run** (no stack where this was authored). The series half of
// #1156 (a deleted occurrence is not made again; the move form's "already on"
// line) is covered by the backend and component tests: a series' occurrences
// are made by the beat task, which the journeys stack does not run, so there is
// nothing for a journey to move onto.

import { test, expect, fiction, openAs } from "./fixtures.js";

const PREP = fiction.prep;

test.describe("J8 a GM deletes an empty session", () => {
  test.describe.configure({ mode: "serial", timeout: 120_000 });

  let dana;
  let campaignId;

  test.beforeAll(async ({ browser }, testInfo) => {
    dana = await openAs(browser, testInfo, "dana");
    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === PREP.campaign.name)?.id;
    expect(campaignId, "the seed made the prep campaign, and it is Dana's").toBeTruthy();
  });

  test.afterAll(async () => {
    await dana?.context.close();
  });

  test("Delete is offered, says what it costs, and the session is gone afterwards", async () => {
    const page = dana.page;
    const stamp = Date.now().toString(36);
    const made = await api(page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: `J8 a session made by mistake ${test.info().project.name} ${stamp}`,
      scheduling_mode: "direct",
      proposed_times: [new Date(Date.now() + 40 * 86_400_000).toISOString()],
    });

    const project = test.info().project.name;
    await page.goto(`/sessions/${made.id}`);
    await activate(project, page.getByRole("button", { name: /Manage/ }));
    await activate(project, page.getByRole("menuitem", { name: "Delete the session…" }));

    const dialog = page.getByRole("dialog", { name: /^Delete / });
    await expect(dialog).toContainText("Wayside Table deletes it permanently and tells nobody. This can’t be undone.");
    // Not in a series, so it says nothing of one.
    await expect(dialog).not.toContainText("series");
    await activate(project, dialog.getByRole("button", { name: "Delete the session" }));

    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/sessions$`));
    await expect(page.getByText(`J8 a session made by mistake`).first()).toHaveCount(0);

    // Its address is the ordinary Not found.
    const gone = await page.request.get(`/api/sessions/${made.id}`);
    expect(gone.status()).toBe(404);
    await page.goto(`/sessions/${made.id}`);
    await expect(page.getByRole("heading", { name: "This session isn’t here" })).toBeVisible();
  });

  test("a session with an answer on it offers only Cancel", async () => {
    const page = dana.page;
    const stamp = Date.now().toString(36);
    const made = await api(page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: `J8 a session someone answered ${test.info().project.name} ${stamp}`,
      scheduling_mode: "direct",
      proposed_times: [new Date(Date.now() + 41 * 86_400_000).toISOString()],
    });
    // Dana's own answer is an answer.
    await api(page, "PUT", `/api/sessions/${made.id}/rsvp`, { status: "yes" });

    await page.goto(`/sessions/${made.id}`);
    await activate(test.info().project.name, page.getByRole("button", { name: /Manage/ }));
    await expect(page.getByRole("menuitem", { name: "Cancel the session" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /Delete/ })).toHaveCount(0);

    // The server says the same.
    const refused = await page.request.post(`/api/sessions/${made.id}/delete`);
    expect(refused.status()).toBe(409);
  });
});

/**
 * Press something the way this project's person would: a pointer on the
 * desktop, a thumb on the phone, Enter on the keyboard.
 */
async function activate(project, target) {
  if (project === "keyboard") await target.press("Enter");
  else if (project === "phone") await target.tap();
  else await target.click();
}

async function api(page, method, url, body) {
  const response = await page.request.fetch(url, {
    method,
    ...(body === undefined ? {} : { data: body }),
  });
  expect(
    response.ok(),
    `${method} ${url} answered ${response.status()}: ${await response.text()}`,
  ).toBe(true);
  return response.json();
}
