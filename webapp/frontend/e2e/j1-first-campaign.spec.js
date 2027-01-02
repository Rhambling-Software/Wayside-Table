// J1 — a GM's first campaign (#726).
//
// "create, timezone, invite, Discord, first session" — docs/design/v4.5.0-brief.md §2.
// Kept green by lanes 2 (setup, sign in), 1 (Home), 3 (create, time zone,
// invite, Discord) and 9 (Admin's part); see the build plan's table.
//
// **The whole of it.** Lane 1 (#727) built the two surfaces at the front of
// this journey — the empty Home a first-time GM lands on, and New campaign —
// and lane 2 (#728) built the three before those: the front door, sign in, and
// setting the server up (PUB-8). Lane 3 (#729) built everything from the time
// zone onwards — Settings' General, Invites and Discord, the session form, the
// invitation a player opens, and This week — and the third test below walks
// them. All of it asserts for real.
//
// **What the setup steps below cannot walk, and why.** The journey's true
// first moment is a server nobody has set up: Home sends an administrator
// whose setup state is untouched — and who has no campaign, archived or
// binned — to `/setup` once, of its own accord. This stack is not that
// server. The seed signs Dana in first and gives her The Amberwake Accord and
// two sessions, so by the time any journey runs she is an administrator with
// campaigns, and the offer is correctly not made. Reseeding to get a first
// boot would cost every other journey its fiction, and weakening one of the
// assertions below to make room would be worse than not covering it. So the
// redirect itself is covered where it can be honestly: `src/firstRun.test.jsx`
// holds both of its halves, pristine and not. What is walked here is
// everything else the surface promises, on a server that is already running —
// the wizard at its own address, a step recorded on the way out, a step
// skipped, the skip remembered in the strip, the key step showing no key, and
// the list a skip leaves on Ready.
//
// Two tests, because the journey's first moment needs a person who has never
// had a campaign and its second one mutates:
//
//   - The three projects share one seeded database and run one after another,
//     so "a person with no campaigns" is single-use. Wren (`newcomer`) is
//     therefore only *looked* at — they stay campaign-less for lane 3's "a
//     person arrives on an invite" step, which is the other thing nobody has
//     signed in as yet is for. **And that step gives it back:** Wren joins
//     Dana's new campaign by its invite and then leaves it again, through
//     Members' own Leave, because the next project's first test needs them
//     in nothing. A run that fails between the two takes Wren out through the
//     same endpoint on its way down, so one red test does not become three.
//   - Creating is done as Dana, under a name unique to the run, which is the
//     harness's rule for anything that mutates (see README, "The seed").

import {
  test,
  expect,
  campaign,
  people,
  signOut,
  FAKEBOT_ORIGIN,
  OIDC_ORIGIN,
} from "./fixtures.js";

/** A name no other run and no other project can collide with. */
const unique = () => `The Tidewater ${Date.now().toString(36)} Accord`;

/* ── The two clocks (D17) ───────────────────────────────────────────────────
 *
 * The table plays on Tokyo's clock and Dana reads from Chicago's. Chosen so
 * that the two can never agree about the day of the session: a ten o'clock
 * morning in Tokyo is one in the morning UTC, which is the evening *before* in
 * Chicago whether Chicago is on summer time or not. So the reconciling line is
 * owed on every run, whatever the date.
 *
 * The reader's zone is Playwright's `timezoneId` — `TZ=` never reaches a
 * headless browser — and it is set only on the test that needs it, so no other
 * journey's dates move. The table's zone is the campaign's, and is set the way
 * a GM sets it: in Settings.
 */
const TABLE_ZONE = "Asia/Tokyo";
const READER_ZONE = "America/Chicago";
/** The hour the table meets, on its own clock. See above for why a morning. */
const TABLE_HOUR = 10;

/** The table's calendar day `days` from now, as a date input takes it. */
function tableDay(days) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: TABLE_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(Date.now() + days * 86_400_000));
}

/**
 * Fill one of the session form's time pickers (`ui/DateTime`): a day, then
 * the hour, the minute and AM/PM, each its own native control — so the same
 * calls work on a phone and from the keyboard.
 */
async function pickTime(page, name, day) {
  const picker = page.getByRole("group", { name, exact: true });
  await picker.getByLabel("Day").fill(day);
  await picker.getByRole("combobox", { name: "Hour" }).selectOption(String(TABLE_HOUR % 12 || 12));
  await picker.getByRole("combobox", { name: "Minute" }).selectOption("00");
  await picker.getByRole("combobox", { name: "AM or PM" }).selectOption(TABLE_HOUR < 12 ? "AM" : "PM");
}

/**
 * A stored reminder offset as General's form draws it: the largest whole
 * unit. The form's own rule, restated, because what is checked below is that
 * the rows on the page *are the campaign's stored minutes* — and that needs the
 * minutes turned into what a row shows. (The page module is JSX, which the
 * suite does not import.)
 */
function asRow(minutes) {
  if (minutes % 1440 === 0) return { value: String(minutes / 1440), unit: "days" };
  if (minutes % 60 === 0) return { value: String(minutes / 60), unit: "hours" };
  return { value: String(minutes), unit: "minutes" };
}

test.describe("J1 a GM's first campaign", () => {
  test("a first-time GM is offered the two ways in, and nothing else", async ({
    page,
    signInAs,
    axe,
  }) => {
    // ── The way in (PUB-11, PUB-1; lane 2, #728) ────────────────────────────
    //
    // The journey starts where a GM who was sent a link starts: the bare
    // address. It used to be no route at all — the catch-all sent a stranger
    // to `/dashboard`, which bounced them to a sign-in button for an account
    // they have not got — so the first thing to assert is that `/` is a page
    // about Wayside Table and stays one (D62).
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("heading", { name: "Play the game. Keep the story." }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "How a night runs" })).toBeVisible();

    // This stack has two ways in (#1148), so Sign in goes to the page that
    // offers them. `.first()` is the one in the bar; `Front.test.jsx` holds the
    // hero's to the same address, and both to one click where a provider is
    // the only way in (#1550, D397).
    await axe();

    const signIn = page.getByRole("link", { name: "Sign in" }).first();
    await expect(signIn).toHaveAttribute("href", "/login");

    // …which is the fake issuer and the product's own `/auth/login`, the only
    // step of the sign-in path the harness stands in for.
    const wren = await signInAs("newcomer");
    expect(wren.name).toBe(people.newcomer.name);
    await expect(page).toHaveURL(/\/dashboard\b/);

    const main = page.getByRole("main").first();

    // The empty state names the next action rather than the feature — and
    // there are exactly two of them, because a first screen with four buttons
    // on it is a first screen nobody reads.
    await expect(main.getByRole("heading", { name: "Your campaigns" })).toBeVisible();
    await expect(
      main.getByText(
        "You aren’t in a campaign yet. Start one, or join with a link or code.",
      ),
    ).toBeVisible();
    await expect(main.getByRole("link", { name: "Start a campaign" })).toHaveAttribute(
      "href",
      "/campaigns/new",
    );
    await expect(main.getByRole("button", { name: "Join a campaign" })).toBeVisible();

    // Nothing waits on somebody who is in nothing, so Needs you is not drawn
    // at all — not an empty box and not "you're all caught up" (SH-040).
    await expect(page.getByRole("heading", { name: "Needs you" })).toHaveCount(0);
    // Nor is the put-away fold: there is nothing put away (IS-367).
    await expect(main.getByText(/in the trash/)).toHaveCount(0);

    await axe();
  });

  test("Dana starts a campaign from nothing and lands back on Home with it first", async ({
    page,
    signInAs,
    axe,
  }, testInfo) => {
    const name = unique();
    await signInAs("dana");

    // ── Setting the server up (PUB-8; lane 2, #728) ─────────────────────────
    //
    // See the header for what this can and cannot walk against a seeded stack.
    // Every step is an address, so the wizard is reachable whether or not the
    // offer was made — until setup is finished (D108, R1-8): from then on
    // every address of it goes to Admin, and what was skipped waits there with
    // a link to the tab that does it. The three projects share one database,
    // so only the first of them finds setup unfinished; the later ones walk
    // the closed half instead.
    const setupState = await (await page.request.get("/api/setup/state")).json();
    if (setupState.completed_at) {
      await page.goto("/setup?step=you");
      await page.waitForURL(/\/admin$/);
      await expect(page.getByRole("heading", { level: 1, name: "Admin" })).toBeVisible();
      await expect(page.locator('a[href^="/setup"]')).toHaveCount(0);

      // ── Admin's part, walked for real (D142, A5; lane 9 page 4a) ──────────
      //
      // Whether backups are still on the leftovers list depends on which
      // project ran first against this shared database (the same fact the
      // branch above is keyed on) — the desktop leg below settles it, so a
      // later project may find it already gone. Asked fresh rather than
      // assumed, the pattern `completed_at` above already uses.
      const state = await (await page.request.get("/api/setup/state")).json();
      // Every skipped step that Admin can do is listed with its own link;
      // the two only the wizard asks (who you are, the key) are not.
      const doneInAdmin = {
        backups: "backups",
        retention: "how long recordings are kept",
        ai: "AI",
        discord: "Discord",
      };
      const owed = state.skipped.filter((id) => id in doneInAdmin);
      if (owed.length) {
        await expect(page.getByText(/setup steps? skipped/)).toBeVisible();
        for (const id of owed) {
          await expect(
            page.getByRole("link", { name: `Set up ${doneInAdmin[id]}`, exact: true }),
          ).toBeVisible();
        }
      } else {
        await expect(page.getByText(/setup steps? skipped/)).toHaveCount(0);
      }
      if (state.skipped.includes("backups")) {
        await expect(page.getByRole("link", { name: "Set up backups" })).toHaveAttribute(
          "href",
          "/admin/backup",
        );
      }
      // A whole-page scan now that Admin's index is rebuilt, not scoped to
      // an alert (#735's legacy page failed contrast; this one is the Book).
      await axe();

      if (testInfo.project.name === "keyboard") {
        // Reached from the account menu, not by address (#727's own door).
        await page.getByRole("button", { name: "Your account" }).press("Enter");
        await page.getByRole("menuitem", { name: "Admin" }).press("Enter");
        await page.waitForURL(/\/admin$/);
        // Between sections through the Contents sub-list, same as Settings'.
        await page
          .getByRole("navigation", { name: "Contents" })
          .getByRole("link", { name: "Backup" })
          .press("Enter");
      } else {
        // A bookmark from R1-8 still works (paths are contracts, §2.4).
        await page.goto("/admin?tab=backup");
      }
      await page.waitForURL(/\/admin\/backup$/);
      await expect(page.getByRole("heading", { level: 1, name: "Backup" })).toBeVisible();
      if (testInfo.project.name !== "phone") {
        await expect(
          page.getByRole("navigation", { name: "Contents" }).getByRole("link", { name: "Backup" }),
        ).toHaveAttribute("aria-current", "location");
      } else {
        // No Contents on a phone (D21): the section carries its own bar back.
        await expect(page.locator(".leafbar__back")).toBeVisible();
        await expect(page.getByRole("link", { name: "Admin", exact: true }).first()).toHaveAttribute(
          "href",
          "/admin",
        );
        // One column: the document itself never scrolls sideways (WCAG 1.4.10;
        // the tables scroll inside their own box).
        expect(
          await page.evaluate(
            () => globalThis.document.documentElement.scrollWidth <= globalThis.innerWidth,
          ),
        ).toBe(true);
      }
      // The whole page: 4b rebuilt Backup, so the legacy section 4a had to
      // scope away from (#866) is gone.
      await axe();

      if (testInfo.project.name !== "phone") {
        // Settle the step for real, from the section that does its job
        // (D108). Set, not toggled, so a retry (or a project that follows
        // one which already did it) cannot turn it back off. The desktop
        // clicks Save; the keyboard project saves with Enter.
        const nightly = page.getByRole("switch", { name: "Back up every night" });
        if (testInfo.project.name === "keyboard") {
          await nightly.focus();
          if ((await nightly.getAttribute("aria-checked")) !== "true") await nightly.press(" ");
          await expect(nightly).toHaveAttribute("aria-checked", "true");
        } else {
          await nightly.setChecked(true);
        }
        const save = page.getByRole("button", { name: "Save", exact: true });
        if (testInfo.project.name === "keyboard") {
          await save.focus();
          await save.press("Enter");
        } else {
          await save.click();
        }
        await expect(page.getByText("Saved", { exact: true })).toBeVisible();
        await page.getByRole("link", { name: "Admin", exact: true }).first().press("Enter");
        await page.waitForURL(/\/admin$/);
        await expect(page.getByRole("link", { name: "Set up backups" })).toHaveCount(0);
        const after = await (await page.request.get("/api/setup/state")).json();
        expect(after.skipped).not.toContain("backups");
      }

      await page.goto("/dashboard");
    } else {
      await page.goto("/setup?step=you");
      await expect(page.getByRole("heading", { level: 1, name: "Your account" })).toBeVisible();
      const steps = page.getByRole("navigation", { name: "Setup steps" });
      // On a phone the list is folded into one line until it is asked for.
      const allSteps = steps.getByRole("button", { name: /All steps/ });
      const showSteps = async () => {
        if (await allSteps.isVisible()) await allSteps.press("Enter");
      };
      await showSteps();
      await expect(steps.getByRole("link")).toHaveCount(7);
      await axe();

      // The outcome of a step is recorded as the person leaves it, not at the
      // end — which is what makes a closed tab cost nothing.
      await page.getByRole("button", { name: "Continue" }).press("Enter");
      await page.waitForURL(/\/setup\?step=backups/);
      await expect(page.getByRole("heading", { level: 1, name: "Backups" })).toBeVisible();
      await expect(steps.getByRole("link", { name: "Your account, done" })).toBeVisible();

      // Every step can be skipped and every skip is remembered (D70). Nothing
      // refuses, and the strip says so from here on.
      await page.getByRole("button", { name: "Skip this step" }).press("Enter");
      await page.waitForURL(/\/setup\?step=key/);
      await expect(steps.getByRole("link", { name: "Backups, skipped" })).toBeVisible();

      // The key step shows no key material of any kind, and says the one thing
      // that matters instead. Its way on says why it will not fire yet.
      await expect(
        page.getByText(/Without it, a restored backup can’t read those passwords and keys/),
      ).toBeVisible();
      await expect(page.getByRole("button", { name: "Copy" })).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText("SECRET_KEY=");
      const onward = page.getByRole("button", { name: "Save and continue" });
      await expect(onward).toHaveAttribute("aria-disabled", "true");
      await page.getByRole("checkbox", { name: /I saved a copy of the key/ }).press(" ");
      await expect(onward).not.toHaveAttribute("aria-disabled", "true");
      await axe();

      // Ready is reached with a step outstanding, never refuses because of it,
      // and lists what is waiting with the way back to it (`IS-257`, `IS-258`).
      await page.goto("/setup?step=ready");
      await expect(page.getByRole("heading", { level: 1, name: "Wayside Table is ready" })).toBeVisible();
      await expect(page.getByText("Nobody has checked this server’s backups.")).toBeVisible();
      // Reaching Ready finished setup, so the way to a skipped step is
      // Admin's own section, not back into the wizard (D108).
      await expect(page.getByRole("link", { name: "Set up backups" })).toHaveAttribute(
        "href",
        "/admin/backup",
      );
      await axe();

      // And out of it to Admin, where what was skipped waits (#1848).
      await page.getByRole("link", { name: "Open Admin" }).press("Enter");
      await page.waitForURL(/\/admin$/);
      await page.goto("/dashboard");
    }

    const main = page.getByRole("main").first();
    const another = main.getByRole("link", { name: "New campaign" });
    await expect(another).toBeVisible();

    // ── Skip to the page (SH-7, `IS-292`, #780) ─────────────────────────────
    //
    // A fresh document, so the first Tab is the first stop on the page — and
    // it is the skip link, out of sight until then and drawn once it has
    // focus. Enter puts the reader in the page, and the next Tab is the
    // page's own first stop rather than the app bar's or the Contents'.
    // Every key is a key: this is the keyboard project's to prove.
    const skip = page.getByRole("link", { name: "Skip to the page" });
    await page.keyboard.press("Tab");
    await expect(skip).toBeFocused();
    // Drawn, not merely present: hidden, it is a 1px clip.
    expect((await skip.boundingBox())?.width ?? 0).toBeGreaterThan(40);
    await page.keyboard.press("Enter");
    await expect(page.locator("main#main")).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.locator("main#main :focus")).toHaveCount(1);
    // And gone again once it has done its job.
    expect((await skip.boundingBox())?.width ?? 0).toBeLessThanOrEqual(1);

    // She already runs one, so Home's head carries the way to another.
    await another.press("Enter");
    await page.waitForURL(/\/campaigns\/new$/);

    // A page that opens on a choice (D46, IS-356): five ways in since #125
    // added "Start from a file", each with the one line that says what it means.
    await expect(page.getByRole("heading", { name: "A new campaign" })).toBeVisible();
    const how = page.getByRole("group", { name: "How do you want to start?" });
    await expect(how.getByRole("radio")).toHaveCount(5);
    await expect(how.getByRole("radio", { name: /Start from a file/ })).toBeVisible();
    await expect(how.getByRole("radio", { name: /Start from nothing/ })).toBeChecked();
    await expect(how.getByRole("radio", { name: /A one-shot/ })).toBeVisible();

    // The bar says where this is — the breadcrumb on a wide viewport, the
    // title and its sub-line on a phone, which are the same fact in two
    // shapes and one markup (SH-1). Asked of the bar rather than of either, so
    // this holds on all three projects.
    //
    // And it says *Home* › New campaign: this is a page under Home, not a
    // campaign called "new", which is what `/campaigns/new` would otherwise
    // look like to `useActiveCampaignId`.
    const bar = page.getByRole("banner");
    await expect(bar).toContainText("New campaign");
    await expect(bar).toContainText("Home");

    await axe();

    await page.getByRole("textbox", { name: /^Name/ }).fill(name);

    // The game-system registry is a content pack an instance may or may not
    // have loaded, so the form draws either a registry select with a free-text
    // field beside it ("Which game?") or a free-text field on its own
    // ("Game"). The seed branches the same way; take whichever is here.
    const typedGame = page
      .getByRole("textbox", { name: "Which game?" })
      .or(page.getByRole("textbox", { name: "Game" }));
    await expect(typedGame).toBeVisible();
    await typedGame.fill("Mothership");

    await page.getByRole("button", { name: "Create the campaign" }).press("Enter");

    // Back on Home, with the new campaign first and wearing its "New" chip,
    // and with the two things a campaign that has never been played needs
    // next (SH-054, SH-065).
    await page.waitForURL(/\/dashboard\b/);
    const first = main.getByRole("article").first();
    await expect(first.getByRole("heading", { name: new RegExp(`^${name}`) })).toBeVisible();
    await expect(first.getByText("New")).toBeVisible();
    await expect(first).toContainText("Mothership");
    await expect(first).toContainText("1 member · you run it");
    await expect(first.getByText("Nothing scheduled yet")).toBeVisible();
    // Each straight to the page that does it (B12).
    const schedule = first.getByRole("link", { name: "Schedule the first session" });
    await expect(schedule).toBeVisible();
    await expect(schedule).toHaveAttribute("href", /^\/campaigns\/[0-9a-f-]{36}\/sessions\/new$/);
    const invite = first.getByRole("link", { name: "Invite players" });
    await expect(invite).toBeVisible();
    await expect(invite).toHaveAttribute("href", /^\/campaigns\/[0-9a-f-]{36}\/settings\/invites$/);

    // The campaign she already runs is still there, below it.
    await expect(
      main.getByRole("heading", { name: new RegExp(`^${campaign.name}\\b`) }),
    ).toBeVisible();

    await axe();
  });

  // ── IS-377 (lane 9 page 4a): the only test of it in a browser ──────────────
  //
  // Cheap on purpose — one address, one non-administrator, one stop — because
  // the server already 403s every admin route and every other Admin assertion
  // in this journey is Dana's, who is one.
  test("a non-administrator who types the address is stopped, in words", async ({
    page,
    signInAs,
    axe,
  }) => {
    await signInAs("priya");
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1, name: "You have strayed from the path" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/dashboard");
    await axe();
  });

  // ── Lane 3 (#729): the campaign set up, and its first session ─────────────
  //
  // The steps are the ones lane 1 left here as a list, walked in the order a
  // new campaign's own checklist on This week offers them: the time zone and
  // the reminders (Settings → General), a link to invite somebody (Settings →
  // Invites & joining), Discord (Settings → Discord), and the first session
  // (the session form). Then the invitation from the other side: Wren opens
  // the link signed out, signs in through its own door and is admitted to the
  // campaign — and then leaves it again, which is Members' Leave and is also
  // what hands Wren back campaign-less to the next project (see the header).
  //
  // **Step 1 is D17's, not the TODO's.** The list lane 1 wrote said "check
  // that every time shown afterwards is in [the campaign's zone]". D17 retired
  // that: a time is shown once, **in the reader's own zone**, always with its
  // zone marker, and the campaign's zone is what a line reconciles it *to* —
  // only when the two fall on different days. The campaign's zone is where a
  // time is *set*: "ten o'clock" typed into the session form means ten on the
  // table's clock. So the step asserts both halves — a session authored on the
  // table's clock is stored as that instant, and is read back on the reader's
  // clock with the reader's marker and the reconciling line — with the two
  // zones chosen so that neither could pass by coincidence.
  //
  // **Why there is a second session.** The first one is a vote, as the brief
  // has it, and a vote has no time: This week says "No time agreed yet" and
  // the sessions list says "2 times". The candidate times are only drawn on the
  // session's own page, which is lane 4's and not yet built to the bar (J6's
  // note on it), and confirming one is J2's. So D17 is checked on a session the
  // GM books directly through the same form — "I know the time" — which is
  // the other half of what that form is for.
  test.describe("with the table on another clock", () => {
    test.use({ timezoneId: READER_ZONE });

    test("Dana sets the campaign up and schedules its first session", async ({
      page,
      request,
      signInAs,
      goVia,
      botRequests,
      axe,
    }) => {
      // The whole of lane 3 in one breath, with two sign-ins in it that the
      // limiter may make wait (fixtures.js). The config's minute is for a
      // page; this is a journey.
      test.setTimeout(240_000);

      const name = unique();
      const run = Date.now().toString(36);
      const thisWeek = /\/campaigns\/[0-9a-f-]{36}$/;
      /** A row of the new campaign's checklist on This week. */
      const todo = (label) => page.getByRole("listitem").filter({ hasText: label });
      /** The campaign as the server holds it, read with Dana's own session. */
      const stored = async () => {
        const response = await page.request.get(`/api/campaigns/${campaignId}`);
        expect(response.ok(), "the campaign should be readable by its GM").toBe(true);
        return response.json();
      };

      let campaignId = null;
      let wrenIsIn = false;

      try {
        // ── A campaign of her own ────────────────────────────────────────────
        // Made through New campaign, as the test above does, under a name no
        // other run can have: everything below mutates it.
        await signInAs("dana");
        await page.goto("/campaigns/new");
        await page.getByRole("textbox", { name: /^Name/ }).fill(name);
        await page
          .getByRole("textbox", { name: "Which game?" })
          .or(page.getByRole("textbox", { name: "Game" }))
          .fill("Mothership");
        await page.getByRole("button", { name: "Create the campaign" }).press("Enter");
        await page.waitForURL(/\/dashboard\b/);

        // Into it by the Contents, where a campaign made in this tab is listed
        // as soon as Home is drawn (B11): its This week, whose checklist is
        // where each step lives.
        await goVia(name, thisWeek);
        campaignId = new URL(page.url()).pathname.split("/")[2];

        // A campaign with nothing scheduled is its checklist: four things,
        // each a door to the page that does it.
        const nothingYet = page.getByRole("heading", { level: 1, name: "Nothing scheduled yet" });
        await expect(nothingYet).toBeVisible();
        // And focus followed the navigation to it (#780, `IS-296`): the page's
        // heading, which is what a screen reader reads out on arrival — not
        // the Contents entry that was pressed, and not nowhere.
        await expect(nothingYet).toBeFocused();
        await expect(page.getByText("About the campaign")).toBeVisible();
        await expect(todo(/Set the campaign.s time zone/)).toContainText("still to do");
        await axe();

        /* ── 1. The table's clock, and the reminders (Settings → General) ── */

        await todo(/Set the campaign.s time zone/)
          .getByRole("link", { name: "Set the time zone" })
          .press("Enter");
        await page.waitForURL(/\/settings\/general$/);

        const zone = page.getByRole("combobox", { name: /The campaign.s time zone/ });
        await expect(zone).toHaveValue("");
        await expect(page.getByText("No time zone yet.")).toBeVisible();

        // The reminders the campaign already has are the ones on the form —
        // read from the campaign, never assumed (repo CLAUDE.md).
        const before = (await stored()).reminder_offsets_minutes ?? [10080, 1440, 60];
        expect(before.length, "a new campaign has room for another reminder").toBeLessThan(4);
        const amounts = page.getByRole("spinbutton", { name: /^Reminder \d+ · how long before$/ });
        await expect(amounts).toHaveCount(before.length);

        // One more, a day further out than the furthest there is, so it cannot
        // collide with whatever the campaign started with.
        const added = (Math.floor(Math.max(0, ...before) / 1440) + 1) * 1440;
        const n = before.length + 1;
        await page.getByRole("button", { name: /^\+ Add a/ }).press("Enter");
        await page
          .getByRole("spinbutton", { name: `Reminder ${n} · how long before` })
          .fill(asRow(added).value);
        await page
          .getByRole("combobox", { name: `Reminder ${n} · unit` })
          .selectOption(asRow(added).unit);

        // The table's zone, which is not the reader's: the field says so.
        await zone.selectOption(TABLE_ZONE);
        await expect(page.getByText(/Session times are set in this time zone\. Wayside Table shows each person the time in their own time zone\./)).toBeVisible();

        const general = page.waitForResponse(
          (r) =>
            r.request().method() === "PATCH" && r.url().endsWith(`/api/campaigns/${campaignId}`),
        );
        await page.getByRole("button", { name: "Save settings", exact: true }).press("Enter");
        expect((await general).ok()).toBe(true);
        await expect(page.getByText("Members read this on This week.")).toBeVisible();

        // What the campaign now holds…
        const saved = await stored();
        expect(saved.timezone).toBe(TABLE_ZONE);
        const after = saved.reminder_offsets_minutes;
        expect(after).toHaveLength(before.length + 1);
        expect(after).toEqual(expect.arrayContaining([...before, added]));

        // …and the form, opened afresh, draws exactly that: the rows are the
        // campaign's, not what was typed a moment ago.
        await page.reload();
        await expect(zone).toHaveValue(TABLE_ZONE);
        await expect(amounts).toHaveCount(after.length);
        for (const [i, minutes] of after.entries()) {
          await expect(
            page.getByRole("spinbutton", { name: `Reminder ${i + 1} · how long before` }),
          ).toHaveValue(asRow(minutes).value);
          await expect(
            page.getByRole("combobox", { name: `Reminder ${i + 1} · unit` }),
          ).toHaveValue(asRow(minutes).unit);
        }
        // The game-system registry is the page's last request: until it lands
        // the field is a disabled "Loading the systems…".
        await expect(page.getByLabel("Game system")).toBeEnabled();
        await axe();

        /* ── 2. A link to invite somebody (Settings → Invites & joining) ─── */

        await goVia("This week", thisWeek);
        await expect(todo(/Set the campaign.s time zone/)).toContainText("Done");
        await todo("Invite your players")
          .getByRole("link", { name: "Get the invite link" })
          .press("Enter");
        await page.waitForURL(/\/settings\/invites$/);
        await expect(page.getByText(/No invite links yet/)).toBeVisible();

        const forWren = `For Wren, ${run}`;
        await page.getByRole("textbox", { name: /What it’s for/ }).fill(forWren);
        await page.getByRole("button", { name: "Make the link" }).press("Enter");
        const link = page.getByRole("listitem").filter({ hasText: forWren });
        await expect(link.getByRole("button", { name: `Copy link, ${forWren}` })).toBeVisible();
        const inviteUrl = ((await link.getByText(/\/join\//).textContent()) ?? "").trim();
        expect(inviteUrl).toMatch(/^https?:\/\/[^/]+\/join\/[\w-]+$/);
        await axe();

        /* ── 3. Discord (Settings → Discord) ─────────────────────────────── */

        await goVia("Discord", /\/settings\/discord$/);

        // Nothing is set, so the page says out loud that nothing is posted
        // anywhere (IS-395)…
        await expect(page.getByText("Nothing is posted anywhere")).toBeVisible();

        // …and a test with nothing to test is not a dead button (D36, #367):
        // it is announced as unavailable, says why, stays in the tab order, and
        // pressing it asks the bot nothing — which is checked below, when the
        // first real test is the only one the bot has heard.
        const send = page.getByRole("button", { name: "Send a test message" });
        await expect(send).toHaveAttribute("aria-disabled", "true");
        await expect(send).toHaveAccessibleDescription("There’s no channel to send to yet.");
        const heard = (await botRequests("/test-channel")).length;
        await send.press("Enter");
        await expect(send).toBeFocused();
        await axe();

        // Snowflake-shaped and unique to the run: no such guild exists and
        // nothing here talks to Discord.
        const guild = `8${Date.now()}`;
        const channel = `9000${Date.now()}`;
        await page.getByRole("textbox", { name: "Server", exact: true }).fill(guild);
        await page.getByRole("textbox", { name: "Channel", exact: true }).fill(channel);
        await expect(page.getByText("Nothing is posted anywhere")).toHaveCount(0);
        await expect(send).not.toHaveAttribute("aria-disabled", "true");

        await send.press("Enter");
        await expect(page.getByText("Wayside Table sent the test. Check the channel you chose.")).toBeVisible();
        // The bot was actually asked, about these values, with the key — and
        // it was asked once: the press above, with no channel, asked nothing.
        const asked = await botRequests("/test-channel");
        expect(asked).toHaveLength(heard + 1);
        expect(asked.at(-1)).toMatchObject({
          authorised: true,
          body: { guild_id: guild, channel_id: channel, campaign_id: campaignId },
        });

        const discord = page.waitForResponse(
          (r) =>
            r.request().method() === "PATCH" && r.url().endsWith(`/api/campaigns/${campaignId}`),
        );
        await page.getByRole("button", { name: "Save Discord settings", exact: true }).press("Enter");
        expect((await discord).ok()).toBe(true);
        await expect(page.getByText("The next reminder this campaign sends goes here.")).toBeVisible();

        // Now the bot says no, in its own words. The page must report what the
        // bot answered rather than what it hoped — so the sentence is one only
        // this run could have written.
        const refusal = `The bot cannot see channel ${channel}: nobody has let it in (${run}).`;
        const queued = await request.post(`${FAKEBOT_ORIGIN}/__e2e/next-response`, {
          data: {
            path: "/test-channel",
            body: { ok: false, reason: "forbidden", message: refusal },
          },
        });
        expect(queued.ok()).toBe(true);
        await send.press("Enter");
        await expect(page.getByRole("alert").filter({ hasText: refusal })).toBeVisible();

        // …and the campaign carries it (#369): the failure is stored, and
        // This week puts it at the top where the GM will see it.
        await goVia("This week", thisWeek);
        await expect(page.getByText("Discord isn’t receiving notices")).toBeVisible();
        await expect(page.getByText(refusal)).toBeVisible();
        await expect(todo("Connect Discord")).toContainText("Done");
        await expect(page.getByText("About the campaign")).toBeVisible();
        await axe();

        // A passing test is the cheapest way to clear it, and it must: a
        // warning that outlives the fault is one a GM learns to ignore. By its
        // address, because the checklist has let go of Discord now it is done.
        await page.goto(`/campaigns/${campaignId}/settings/discord`);
        await page.getByRole("button", { name: "Send a test message" }).press("Enter");
        await expect(page.getByText("Wayside Table sent the test. Check the channel you chose.")).toBeVisible();
        await goVia("This week", thisWeek);
        await expect(page.getByText("About the campaign")).toBeVisible();
        await expect(page.getByText("Discord isn’t receiving notices")).toHaveCount(0);

        /* ── 4. The first session: a vote (the session form) ─────────────── */

        const ideas = page.waitForResponse((r) =>
          r.url().includes(`/api/campaigns/${campaignId}/session-title-suggestions`),
        );
        await todo("Schedule your first session")
          .getByRole("link", { name: "New session" })
          .press("Enter");
        await page.waitForURL(/\/sessions\/new$/);
        await expect(page.getByRole("heading", { level: 1, name: "A new session" })).toBeVisible();

        // A vote unless the GM says otherwise, and every time on this page is
        // a wall clock on the *table's* clock — which the row says.
        const how = page.getByRole("radiogroup", { name: "How the time gets picked" });
        await expect(how.getByRole("radio", { name: "Let them vote" })).toBeChecked();
        await expect(page.getByText(/Asia\/Tokyo, the campaign.s time zone/)).toBeVisible();

        const firstTitle = `The Tidewater crossing, ${run}`;
        await page.getByRole("textbox", { name: "Title", exact: true }).fill(firstTitle);
        // Relative to now and far enough out to be valid in all three
        // projects, however long the run.
        await pickTime(page, "The times they choose between, number 1", tableDay(10));
        await pickTime(page, "The times they choose between, number 2", tableDay(11));
        await ideas;
        await axe();

        await page.getByRole("button", { name: "Create the session" }).press("Enter");
        await page.waitForURL(/\/sessions\/[0-9a-f-]{36}$/);
        const voteId = new URL(page.url()).pathname.split("/")[2];

        // The table was actually asked (the invisible half): a proposal for
        // this session, to this campaign's channel, with both times on it. It
        // is a Celery task, so it is polled for rather than read once; which
        // of the bot's two paths carried it is the product's business.
        let proposed = null;
        await expect
          .poll(
            async () => {
              proposed =
                (await botRequests()).find(
                  (r) =>
                    r.body?.event_type === "session_proposed" && r.body?.session_id === voteId,
                ) ?? null;
              return proposed !== null;
            },
            { message: "the vote should reach the bot", timeout: 20_000 },
          )
          .toBe(true);
        expect(proposed).toMatchObject({
          authorised: true,
          body: {
            campaign_id: campaignId,
            guild_id: guild,
            channel_id: channel,
            extra: { title: firstTitle },
          },
        });
        expect(proposed.body.extra.slot_ids).toHaveLength(2);

        // The session's own page is lane 4's and is not walked (see J6's note
        // on it): straight back to This week, which is now the vote — once
        // the page has arrived. Leaving a page mid-arrival raced its own
        // settling in the keyboard project (lane 7 gave it one more request
        // and its Talk tab): the Enter on "This week" was lost, and focus
        // ended on the session's heading with the address unchanged.
        await expect(page.getByRole("heading", { level: 1, name: firstTitle })).toBeVisible();
        await goVia("This week", thisWeek);
        await expect(page.getByRole("heading", { level: 1, name: firstTitle })).toBeVisible();
        // A new campaign's first session is Session 1 (#760, D86): the number
        // is given when the session is made, and it rides above the title.
        await expect(page.getByText("This week · Session 1", { exact: true })).toBeVisible();
        await expect(page.getByText("No time agreed yet")).toBeVisible();
        await expect(page.getByText("The table is voting on 2 times.")).toBeVisible();
        // No players yet, so "Are you in?" prints no count at all (#1202:
        // it counts players, never the GM); the vote is what decides.
        await expect(page.getByText("You answer in the vote on a time.")).toBeVisible();
        await expect(page.getByText(/have answered/)).toHaveCount(0);
        await expect(page.getByText("About the campaign")).toBeVisible();
        await axe();

        /* ── 5. One time, the reader's own (D17) ─────────────────────────── */

        await goVia("Sessions", /\/sessions$/);
        const voteRow = page.getByRole("listitem").filter({ hasText: firstTitle });
        await expect(voteRow).toContainText("2 times");
        // Its number beside its title, never instead of it.
        await expect(voteRow.locator(".slist__n")).toHaveText("S1Session 1");
        await axe();

        await page.getByRole("link", { name: "New session" }).press("Enter");
        await page.waitForURL(/\/sessions\/new$/);
        const booked = page.getByRole("radiogroup", { name: "How the time gets picked" });
        // Arrows, not a click: the modes are one radio group.
        await booked.getByRole("radio", { checked: true }).press("ArrowRight");
        await expect(booked.getByRole("radio", { name: "I know the time" })).toBeChecked();

        const fixedTitle = `The Amberwake ferry, ${run}`;
        const fixedDay = tableDay(14);
        await page.getByRole("textbox", { name: "Title", exact: true }).fill(fixedTitle);
        await pickTime(page, "When", fixedDay);
        await page.getByRole("button", { name: "Create the session" }).press("Enter");
        await page.waitForURL(/\/sessions\/[0-9a-f-]{36}$/);
        const fixedId = new URL(page.url()).pathname.split("/")[2];

        const answer = page.waitForResponse(
          (r) => r.url().endsWith(`/api/campaigns/${campaignId}/this-week`) && r.ok(),
        );
        await goVia("This week", thisWeek);
        const { session } = await (await answer).json();
        // A confirmed session outranks an open vote on This week.
        expect(session.id).toBe(fixedId);
        expect(session.number).toBe(2);
        await expect(page.getByRole("heading", { level: 1, name: fixedTitle })).toBeVisible();
        await expect(page.getByText("This week · Session 2", { exact: true })).toBeVisible();

        // Half one: the time was *set* on the table's clock. Ten o'clock was
        // typed in Chicago and means ten in Tokyo — the instant stored is ten
        // on the table's clock, not on the browser's.
        const onTable = Object.fromEntries(
          new Intl.DateTimeFormat("en-CA", {
            timeZone: TABLE_ZONE,
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
            hourCycle: "h23",
          })
            .formatToParts(new Date(session.confirmed_time))
            .map((part) => [part.type, part.value]),
        );
        expect(`${onTable.year}-${onTable.month}-${onTable.day} ${onTable.hour}:${onTable.minute}`).toBe(
          `${fixedDay} ${String(TABLE_HOUR).padStart(2, "0")}:00`,
        );

        // Half two: it is *shown* on the reader's clock. Every string here is
        // asked of the browser, because a zone marker is locale data and not a
        // constant ("GMT+9" under one CLDR, "JST" under another), so what is
        // asserted is that there is one and that it is not the table's — never
        // what it spells.
        const read = await page.evaluate(
          ({ iso, reader, table }) => {
            const at = new Date(iso);
            const opts = {
              weekday: "short",
              day: "numeric",
              month: "short",
              hour: "numeric",
              minute: "2-digit",
              timeZoneName: "short",
            };
            const mark = (timeZone) =>
              new Intl.DateTimeFormat(undefined, { timeZone, timeZoneName: "short" })
                .formatToParts(at)
                .find((part) => part.type === "timeZoneName")?.value ?? "";
            return {
              reader: at.toLocaleString(undefined, { ...opts, timeZone: reader }),
              table: at.toLocaleString(undefined, { ...opts, timeZone: table }),
              readerMark: mark(reader),
              tableMark: mark(table),
              readerDay: at.toLocaleDateString("en-CA", { timeZone: reader }),
              tableDay: at.toLocaleDateString("en-CA", { timeZone: table }),
              tableWeekday: at.toLocaleDateString(undefined, { weekday: "long", timeZone: table }),
            };
          },
          { iso: session.confirmed_time, reader: READER_ZONE, table: TABLE_ZONE },
        );
        expect(read.readerDay, "the two clocks were chosen to disagree about the day").not.toBe(
          read.tableDay,
        );
        expect(read.readerMark, "the reader's zone has a marker to show").not.toBe("");
        expect(read.readerMark, "and it is not the table's").not.toBe(read.tableMark);
        expect(read.reader).toContain(read.readerMark);

        // One time, the reader's, carrying the reader's marker — and the
        // table's own reading of the same instant is nowhere on the page.
        const main = page.getByRole("main").first();
        await expect(main.getByText(read.reader, { exact: true })).toBeVisible();
        await expect(main).not.toContainText(read.table);
        // The days differ, so the line that reconciles them is owed — naming
        // the table's day, and which way the reader's clock is off from it.
        await expect(
          main.getByText(
            new RegExp(`The table calls this ${read.tableWeekday}.s session\\. You.re \\d+ hours behind\\.`),
          ),
        ).toBeVisible();
        // Still no players, so still no count (#1202).
        await expect(page.getByText(/have answered/)).toHaveCount(0);
        await expect(page.getByText("About the campaign")).toBeVisible();
        await axe();

        /* ── 6. The invitation, from the other side ──────────────────────── */

        // Signed out — of Wayside Table and of the issuer — and opening the
        // link as a stranger would: it says what they are being asked to join
        // and who asked, before anybody has an account.
        await signOut(page);
        await page.goto(inviteUrl);
        const invitation = page.getByRole("heading", { level: 1, name });
        await expect(invitation).toBeVisible();
        await expect(page.getByText(new RegExp(`invited by ${people.dana.name}`))).toBeVisible();
        const door = page.getByRole("link", { name: "Sign in to join" });
        await expect(door).toHaveAttribute("href", /^\/login\?next=/);
        await axe();

        // The issuer is told who is at the keyboard — its stand-in for a login
        // form — and sends them back to the invitation, still signed out of
        // Wayside Table. Then in by the invitation's own door, whose `next`
        // brings them back here.
        await page.goto(
          `${OIDC_ORIGIN}/pick?who=newcomer&next=${encodeURIComponent(inviteUrl)}`,
        );
        await expect(invitation).toBeVisible();
        const provider = page.getByRole("link", { name: "Sign in with Amberwake ID" });
        // The same wait-out-the-limiter as `signInAs` (fixtures.js), because
        // this is a sign-in too and the suite shares one client IP.
        for (let attempt = 0; ; attempt += 1) {
          await door.press("Enter");
          await expect(provider).toHaveAttribute("href", /^\/auth\/login\?next=/);
          const login = page.waitForResponse((r) => new URL(r.url()).pathname === "/auth/login");
          await provider.press("Enter");
          const response = await login;
          if (response.status() !== 429) break;
          if (attempt >= 3) throw new Error("Sign-in stayed rate limited after a minute of waiting.");
          const wait = Number(response.headers()["retry-after"]);
          await page.waitForTimeout((Number.isFinite(wait) && wait > 0 ? wait : 20) * 1000);
          await page.goto(inviteUrl);
        }

        // Back on the invitation, signed in: one button. (A person the server
        // has never seen is admitted by the sign-in itself and skips it — the
        // callback redeems the invite — so either is the right way in.)
        const join = page.getByRole("button", { name: "Join the campaign" });
        const inside = page.getByRole("heading", { level: 1, name: fixedTitle });
        await expect(join.or(inside)).toBeVisible();
        if (await join.isVisible()) await join.press("Enter");

        // Admitted to the campaign, not dropped on Home.
        await page.waitForURL(new RegExp(`/campaigns/${campaignId}$`));
        wrenIsIn = true;
        await expect(inside).toBeVisible();
        // Counted at the table and asked the question. The count is of
        // players (#1202): Wren is the only one, and has not answered yet.
        await expect(page.getByRole("group", { name: "Are you in?" })).toBeVisible();
        await expect(page.getByText(/No players have answered yet\./)).toBeVisible();
        // The same instant, on the reader's clock, with the same line.
        await expect(main.getByText(read.reader, { exact: true })).toBeVisible();
        await expect(main.getByText(/The table calls this/)).toBeVisible();
        await expect(page.getByText("About the campaign")).toBeVisible();
        await axe();

        /* ── 7. And out again (Members & characters) ─────────────────────── */

        // See the header: Wren is every project's stranger.
        await goVia("Members & characters", /\/members$/);
        await expect(page.getByRole("heading", { name: "Leaving" })).toBeVisible();
        await axe();
        await page.getByRole("button", { name: "Leave the campaign" }).press("Enter");
        const leaving = page.getByRole("dialog");
        await expect(leaving).toContainText(name);
        await leaving.getByRole("button", { name: "Leave the campaign" }).press("Enter");
        await page.waitForURL(/\/dashboard\b/);
        wrenIsIn = false;
        await expect(
          page.getByRole("main").first().getByText(/You aren.t in a campaign yet\./),
        ).toBeVisible();
      } finally {
        // A run that failed between joining and leaving still gives Wren back,
        // through the same endpoint Leave uses: the next project's first test
        // needs somebody who is in nothing.
        if (wrenIsIn && campaignId) {
          await page.request.delete(`/api/campaigns/${campaignId}/members/me`).catch(() => {});
        }
      }
    });
  });
});
