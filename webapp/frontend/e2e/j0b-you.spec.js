// J0b — the pages that belong to a person (#727, HOME-5 to HOME-7).
//
// Not one of the brief's seven journeys either, and a sibling of J0: where
// that one proves the *harness* works, this one walks the one lane-1 surface
// no journey passes through. J1 to J7 are about campaigns and sessions; a
// person's own Profile is reached from the account menu and from nowhere else,
// so without this spec the first page of the redesign to be rebuilt would be
// the only one nothing scanned.
//
// What it is actually asserting, in order:
//
//   1. Profile is reachable the way a person reaches it — the account menu,
//      whichever of its two shapes this viewport has.
//   2. It is the rebuilt page: one document, six sections, no header of its
//      own (SH-128).
//   3. A real save through a real API: pronouns, which are #653's and which
//      the account menu draws the moment they exist.
//   4. Notifications, the grid, as a page of its own — and its Discord DM
//      column (D36, lane 10): absent with a pointer to Connected accounts for
//      Dana, whose Discord is not linked; present for Priya, whose is.
//   5. An axe scan on both, **strict**: no baseline entry, because a page
//      built on the design system is expected to have nothing to tolerate.
//
// Deliberately Dana rather than Priya: she is the instance's admin and the GM,
// so her Profile carries the export block and the most sections. Pronouns are
// the only thing it changes, and it sets them to what the fiction already says
// they are, so nothing here is left behind for another spec to trip over.

import { test, expect, people } from "./fixtures.js";

/** A row of the account surface, whichever role this viewport gave it. */
const accountRow = (region, name) =>
  region
    .getByRole("menuitem", { name })
    .or(region.getByRole("link", { name }))
    .or(region.getByRole("button", { name }));

test.describe("J0b you", () => {
  test("Dana opens her profile, sets her pronouns and reads her notifications", async ({
    page,
    signInAs,
    openAccount,
    axe,
  }) => {
    const dana = await signInAs("dana");

    // ── Reached from the account menu, and only from there ─────────────────
    // The bell is in the bar on every viewport, and waiting for it is waiting
    // for the frame: `signInAs` returns on the *navigation*, and asking
    // `openAccount` which of its two shapes this viewport has a beat before
    // the shell has painted gets "neither".
    await expect(page.getByRole("button", { name: "Notifications" })).toBeVisible();

    const you = await openAccount();
    const profile = accountRow(you, "Profile");
    await expect(profile).toBeVisible();
    // No billing anywhere: the e2e stack is self-hosted, like every real
    // instance (D49). `/api/me/plan` answers `{ hosted: false }` and the frame
    // draws nothing at all.
    await expect(accountRow(you, "Plan & billing")).toHaveCount(0);
    await profile.press("Enter");

    await expect(page).toHaveURL(/\/profile$/);

    // ── The rebuilt page ───────────────────────────────────────────────────
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
    for (const section of [
      "You",
      "When you can play",
      "Notifications",
      "Connected accounts",
      "Calendar",
      "Your data and leaving",
    ]) {
      // `exact`, because Playwright's `name` is a substring: "You" otherwise
      // matches "When you can play" and "Your data and leaving" as well.
      await expect(
        main.getByRole("heading", { level: 2, name: section, exact: true }),
        `Profile should have a "${section}" section`,
      ).toBeVisible();
    }
    // SH-128: its own "Back to Dashboard" header is gone — the app bar is the
    // same bar as everywhere else.
    await expect(page.getByRole("link", { name: /back to dashboard/i })).toHaveCount(0);

    await axe();

    // ── One real save (IS-229) ─────────────────────────────────────────────
    const pronouns = main.getByLabel("Pronouns");
    await pronouns.fill("");
    await main.getByRole("button", { name: dana.pronouns }).press("Enter");
    await expect(pronouns).toHaveValue(dana.pronouns);

    await main.getByRole("button", { name: "Save", exact: true }).first().press("Enter");
    // The line beside the button, not a toast (D22, IS-369): each section says
    // how it went where it happened.
    await expect(main.getByText("Saved").first()).toBeVisible();

    // And the one place a person is named to themselves now says so (#653).
    const after = await openAccount();
    await expect(after.getByText(dana.pronouns).first()).toBeVisible();
    await page.keyboard.press("Escape");

    // ── The grid, as a page of its own ─────────────────────────────────────
    await page.goto("/profile/notifications");
    const grid = page.getByRole("main");
    await expect(grid.getByRole("heading", { name: "Notifications", level: 1 })).toBeVisible();
    // D48's rows, including the one this PR split out of `sessions`.
    await expect(grid.getByRole("rowheader", { name: /^Sessions/ })).toBeVisible();
    await expect(grid.getByRole("rowheader", { name: /^Session recaps/ })).toBeVisible();
    // In-app is not a switch: the bell is the record, and the grid says so
    // rather than offering a control that is stuck on. *Which* of its two ways
    // it says so is the container query's business, not the project's — the
    // column on a wide screen, and one line above the rows on a narrow one,
    // where the column is hidden because it is the same on every row (D48). So
    // this asks by what is visible, as `openAccount` does. The one line names
    // the row that is the exception (D225/D232: the star-and-wish ask is on
    // Home, not the bell), so a phone reader is not told "always" untruly.
    const alwaysColumn = grid.getByText("Always", { exact: true }).first();
    const alwaysOnce = grid.getByText(
      /comes to the bell in Wayside Table, except One star, one wish \(On Home\)/,
    );
    if (await alwaysColumn.isVisible()) {
      await expect(grid.getByRole("columnheader", { name: "In Wayside Table" })).toBeVisible();
    } else {
      await expect(alwaysOnce).toBeVisible();
    }
    // The seeded instance has SMTP, so Email is a column. Discord DM is not,
    // for Dana: the bot can send DMs since lane 10 (#736), but her Discord is
    // not linked (the seed links Priya's alone), and D36 says a switch exists
    // only when it can work. So no column, and the line under the grid says
    // where it is fixed — the kit's own sentence for that one reason (SH-157),
    // not "arrive with a later release" and not "the bot needs updating".
    await expect(grid.getByRole("columnheader", { name: "Email" })).toBeVisible();
    await expect(grid.getByRole("columnheader", { name: "Discord DM" })).toHaveCount(0);
    await expect(grid.getByRole("switch")).toHaveCount(0);
    await expect(
      grid.getByText(
        "Discord DMs become a choice here once your Discord is linked, under Connected accounts.",
      ),
    ).toBeVisible();
    await expect(grid.getByText("Discord DMs arrive with a later release.")).toHaveCount(0);

    await axe();

    expect(dana.name).toBe(people.dana.name);
  });

  // The other side of D36, now that something delivers a DM (lane 10, #736):
  // a person whose Discord is linked and verified gets the column. Read-only —
  // Priya's grid is the one other journeys' notifications are delivered by, so
  // nothing here is switched.
  test("Priya, whose Discord is linked, can choose Discord DMs on the grid", async ({
    page,
    signInAs,
    axe,
  }) => {
    await signInAs("priya");
    await page.goto("/profile/notifications");
    const grid = page.getByRole("main");
    await expect(grid.getByRole("heading", { name: "Notifications", level: 1 })).toBeVisible();

    await expect(grid.getByRole("columnheader", { name: "Discord DM" })).toBeVisible();
    // A switch per row, named by its row and the column. Sessions by DM is off
    // until she turns it on: only GM tasks × DM starts on (D151).
    const sessions = grid.getByRole("switch", { name: "Sessions Discord DM", exact: true });
    await expect(sessions).toBeVisible();
    await expect(sessions).toHaveAttribute("aria-checked", "false");
    // The column is there, so the line that stands in for it is not.
    await expect(grid.getByText(/^Discord DMs become a choice here/)).toHaveCount(0);

    await axe();
  });
});
