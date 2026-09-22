// J1 — a GM's first campaign (#726).
//
// "create, timezone, invite, Discord, first session" — docs/design/v4.5.0-brief.md §2.
// Kept green by lanes 2 (setup, sign in), 1 (Home), 3 (create, time zone,
// invite, Discord) and 9 (Admin's part); see the build plan's table.
//
// **As far as Home carries it.** Lane 1 (#727) built the two surfaces at the
// front of this journey — the empty Home a first-time GM lands on, and New
// campaign — and lane 2 (#728) built the two before those, the front door and
// sign in, so all four are written here and assert for real. Everything from
// the time zone onwards is lane 3's and is still the list of steps below, so
// the lane that owns them fills in a list rather than inventing one.
//
// Two tests, because the journey's first moment needs a person who has never
// had a campaign and its second one mutates:
//
//   - The three projects share one seeded database and run one after another,
//     so "a person with no campaigns" is single-use. Wren (`newcomer`) is
//     therefore only *looked* at — they stay campaign-less for lane 3's "a
//     person arrives on an invite" step, which is the other thing nobody has
//     signed in as yet is for.
//   - Creating is done as Dana, under a name unique to the run, which is the
//     harness's rule for anything that mutates (see README, "The seed").

import { test, expect, campaign, people } from "./fixtures.js";

/** A name no other run and no other project can collide with. */
const unique = () => `The Tidewater ${Date.now().toString(36)} Accord`;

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
    // about Quest Board and stays one (D62).
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("heading", { name: "Play the game. Keep the story." }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "How a night runs" })).toBeVisible();

    // Sign in is the page behind it and not the provider, which is what keeps
    // the states that page carries reachable (D62, IS-386). `.first()` is the
    // one in the bar; the hero carries the same door, and `Front.test.jsx`
    // holds both to the same address.
    await axe();

    const signIn = page.getByRole("link", { name: "Sign in" }).first();
    await expect(signIn).toHaveAttribute("href", "/login");
    await signIn.press("Enter");
    await page.waitForURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await axe();

    // …and from there the fake issuer and the product's own `/auth/login`,
    // which is the only step of the sign-in path the harness stands in for.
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
        "You are not in a campaign yet. Start one, or join one with the link or code your GM sent you.",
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
    await expect(main.getByText(/in the bin/)).toHaveCount(0);

    await axe();
  });

  test("Dana starts a campaign from nothing and lands back on Home with it first", async ({
    page,
    signInAs,
    axe,
  }) => {
    const name = unique();
    await signInAs("dana");

    const main = page.getByRole("main").first();
    // She already runs one, so Home's head carries the way to another.
    await main.getByRole("link", { name: "New campaign" }).press("Enter");
    await page.waitForURL(/\/campaigns\/new$/);

    // A page that opens on a choice (D46, IS-356): four ways in, each with the
    // one line that says what it means.
    await expect(page.getByRole("heading", { name: "A new campaign" })).toBeVisible();
    const how = page.getByRole("group", { name: "How do you want to start?" });
    await expect(how.getByRole("radio")).toHaveCount(4);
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
    await expect(
      first.getByRole("link", { name: "Schedule the first session" }),
    ).toBeVisible();
    await expect(first.getByRole("link", { name: "Invite players" })).toBeVisible();

    // The campaign she already runs is still there, below it.
    await expect(
      main.getByRole("heading", { name: new RegExp(`^${campaign.name}\\b`) }),
    ).toBeVisible();

    await axe();
  });

  test.skip("Dana sets the campaign up and schedules its first session", async () => {
    // TODO (lane 3 — #729), carrying on from the test above:
    //
    //  1. Set the campaign's **time zone**, and check that every time shown
    //     afterwards is in it — this is the step the brief calls out by name,
    //     and the one that is silently wrong when it is missed.
    //  2. Set the reminder offsets. Never assert hardcoded timings: read them
    //     from the campaign (repo CLAUDE.md).
    //  3. Invite a player: create an invite link, then, as `newcomer`, open it
    //     signed out, sign in through the fake issuer, and be admitted to the
    //     campaign rather than dropped on Home. (Wren is deliberately left
    //     campaign-less by the first test above so this step has somebody.)
    //  4. Connect Discord: set the guild and notification channel, press the
    //     GM's "Send test message" button, and assert against the fake bot's
    //     log (`botRequests("/test-channel")`) that the bot was actually asked
    //     — and that the page reports what the bot answered, not what it
    //     hoped. Then queue a failure on the fake (`POST /__e2e/next-response`)
    //     and assert the campaign shows the delivery banner (#369).
    //  5. Schedule the first session, in vote mode, with candidate times.
    //     Assert the vote notification reached the bot.
    //  6. `axe()` on: campaign settings, the invite page as the invited player,
    //     the Discord panel, and the new session.
    //
    // Three projects for free, but two of them need thought: on `phone` the
    // settings flow is one thumb in the dark, and on `keyboard` every step
    // above has to be reachable by Tab/Enter/Space/arrows — `page.click`
    // throws there (see fixtures.js), which is the point.
  });
});
