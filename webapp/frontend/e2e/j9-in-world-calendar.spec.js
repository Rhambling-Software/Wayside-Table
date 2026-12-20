// J9 — a GM dates the story (#126, the in-world calendar).
//
// Dana makes a campaign of her own for the run, sets up its calendar from a
// preset in Settings → Calendar, dates a session on its page with the date
// picker (by keyboard, in the keyboard project), and sees "In the story" under
// the head. A second played session ends up eleven days later; the Storyline
// switches to "In the world" and says so, and the Sessions list carries the
// range as a second line.
//
// One campaign per project (a campaign's calendar is its own), named for the
// project so the three runs of a local suite never meet each other's dates.

import { test, expect, campaign, openAs, axe } from "./fixtures.js";

test.describe("J9 a GM dates the story", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  let dana;
  let table;
  let first;
  let second;

  test.beforeAll(async ({ browser }, testInfo) => {
    dana = await openAs(browser, testInfo, "dana");
    const name = `J9 Calendar ${testInfo.project.name}`;
    const mine = await api(dana.page, "GET", "/api/campaigns");
    table =
      mine.find((c) => c.name === name) ??
      (await api(dana.page, "POST", "/api/campaigns", {
        name,
        game_system: campaign.game_system,
        timezone: campaign.timezone,
      }));
  });

  test.afterAll(async () => {
    await dana?.context.close();
  });

  test("Settings → Calendar: choose a preset, rename a month, use it", async () => {
    const page = dana.page;
    const project = test.info().project.name;
    await page.goto(`/campaigns/${table.id}/settings/calendar`);
    await expect(page.getByRole("heading", { name: "Calendar", level: 1 })).toBeVisible();
    await axe(page);

    await choose(project, page.getByRole("radio", { name: /^Twelve months of thirty days/ }));
    await activate(project, page.getByRole("button", { name: "Preview the calendar" }));

    const name = page.getByRole("textbox", { name: "Name of month 1", exact: true });
    await expect(name).toBeVisible();
    await name.fill("Frostmoon");
    await axe(page);
    await activate(project, page.getByRole("button", { name: "Use this calendar" }));

    await expect(page.getByRole("button", { name: "Remove the calendar" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Name of month 1", exact: true })).toHaveValue("Frostmoon");
  });

  test("a session is dated with the picker, and the head says where it was in the story", async () => {
    const page = dana.page;
    const project = test.info().project.name;
    first = await api(page, "POST", `/api/campaigns/${table.id}/sessions`, {
      title: `J9 first ${project}`,
      scheduling_mode: "direct",
      proposed_times: [new Date(Date.now() + 30 * 86_400_000).toISOString()],
    });

    await page.goto(`/sessions/${first.id}`);
    await activate(project, page.getByRole("button", { name: /Manage/ }));
    await activate(project, page.getByRole("menuitem", { name: "In the story…" }));

    const dialog = page.getByRole("dialog", { name: "In the story" });
    await expect(dialog).toBeVisible();
    await activate(project, dialog.getByRole("button", { name: /^Started on:/ }));

    const picker = page.getByRole("dialog", { name: "Started on" });
    await expect(picker).toBeVisible();
    await axe(page);
    // The grid is reached and walked by keyboard: focus a day, move, pick.
    const day = picker.getByRole("button", { name: /^7 Frostmoon, 1$/ });
    await day.focus();
    await page.keyboard.press("ArrowRight");
    await expect(picker.getByRole("button", { name: /^8 Frostmoon, 1$/ })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(picker).toBeHidden();
    await expect(dialog.getByRole("button", { name: "Started on: 8 Frostmoon, 1" })).toBeVisible();

    await dialog.getByRole("spinbutton", { name: "Covered" }).fill("2");
    await expect(dialog.getByText("In the story: 8–9 Frostmoon, 1")).toBeVisible();
    await activate(project, dialog.getByRole("button", { name: "Save" }));
    await expect(dialog).toBeHidden();

    await expect(page.getByText("In the story:").first()).toContainText("8–9 Frostmoon, 1");
    await axe(page);
  });

  test("two played sessions: the Sessions list and the Storyline say how the story ran", async () => {
    const page = dana.page;
    const project = test.info().project.name;
    second = await api(page, "POST", `/api/campaigns/${table.id}/sessions`, {
      title: `J9 second ${project}`,
      scheduling_mode: "direct",
      proposed_times: [new Date(Date.now() + 31 * 86_400_000).toISOString()],
    });
    await api(page, "PATCH", `/api/sessions/${second.id}`, {
      world_start: { y: 1, m: 0, d: 20, precision: "day", about: false },
      world_span_amount: 1,
      world_span_unit: "days",
    });
    for (const s of [first, second]) await api(page, "POST", `/api/sessions/${s.id}/complete`);

    await page.goto(`/campaigns/${table.id}/sessions`);
    await activate(project, page.getByRole("tab", { name: /^Completed/ }));
    await expect(page.getByText("In the story: 8–9 Frostmoon, 1")).toBeVisible();
    await expect(page.getByText("In the story: 20 Frostmoon, 1")).toBeVisible();

    await page.goto(`/campaigns/${table.id}/storyline`);
    await choose(project, page.getByRole("radio", { name: "In the world" }));
    await expect(page.getByText("11 days later")).toBeVisible();
    await axe(page);

    // It is remembered: a fresh load opens the way it was left.
    await page.reload();
    await expect(page.getByRole("radio", { name: "In the world" })).toBeChecked();
  });
});

/** Press something the way this project's person would. */
async function activate(project, target) {
  if (project === "keyboard") await target.press("Enter");
  else if (project === "phone") await target.tap();
  else await target.click();
}

/** Choose a radio the way this project's person would. */
async function choose(project, radio) {
  if (project === "keyboard") {
    await radio.focus();
    await radio.press("Space");
  } else if (project === "phone") await radio.tap();
  else await radio.click();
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
  return response.status() === 204 ? null : response.json();
}
