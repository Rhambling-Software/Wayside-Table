// J0 — the harness proving itself (#726).
//
// Not one of the brief's seven journeys. It is the spec that fails when the
// *harness* is broken rather than the product: the fake issuer, the real
// sign-in, the seeded fiction, the shell around every signed-in page, the axe
// scan, and all three projects. Everything J1 onwards assumes is asserted here
// once, so a red lane is diagnosed by reading one file instead of seven.
//
// Rewritten against lane 1's frame (`src/shell/AppFrame.jsx`, #727): there is
// no nav bar any more. Who you are is the account menu, where you can go is the
// Contents, and what is waiting is the bell — and the first two are *different
// controls* on a phone, which is why this spec asks for them by meaning
// (`openAccount()`) rather than by looking for a disc.
//
// Deliberately read-only. It signs in as Dana and looks; it creates nothing, so
// it cannot leave anything behind for the next spec to trip over.

import { test, expect, campaign, people } from "./fixtures.js";

/** A row of the account surface, whichever role this viewport gave it. */
const accountRow = (region, name) =>
  region
    .getByRole("menuitem", { name })
    .or(region.getByRole("link", { name }))
    .or(region.getByRole("button", { name }));

test.describe("J0 the harness works", () => {
  test("Dana signs in through the fake issuer and lands in the shell", async ({
    page,
    signInAs,
    openAccount,
    closeAccount,
    axe,
  }, testInfo) => {
    const dana = await signInAs("dana");
    expect(dana.name).toBe("Dana Whitlock");

    // The redirect chain ends on Home, which is where the product sends
    // somebody with no `next` and no pending invite.
    await expect(page).toHaveURL(/\/dashboard\b/);

    // By role and visible name, never by class — the specs are written against
    // what a person sees and an assistive technology announces, so a lane may
    // rebuild the markup underneath without touching a journey. Home is lane
    // 1's own page now (#727); it was the pre-redesign `Dashboard.jsx` inside
    // the new frame when this spec was written, which is why the campaign it
    // names moved from a link to a card's heading.
    //
    // `.first()` is kept because it costs nothing and the Book's `<main>` is
    // the outer one either way: several pre-redesign pages still open a
    // `<main>` of their own, and a journey that walks into one should not
    // break here.
    const main = page.getByRole("main").first();
    await expect(
      main.getByRole("heading", { name: "Your campaigns" }),
    ).toBeVisible();

    // The seeded fiction is on the page. Scoped to <main> because the campaign
    // is named twice — once on its card and once in the Contents — and an
    // unscoped match resolves to both.
    // `has:` is resolved *relative to each article*, so the inner locator is
    // built from `page` and never from `main` — an inner locator that starts
    // at `main` asks each card to contain a `main`, and matches nothing.
    const card = main
      .getByRole("article")
      .filter({ has: page.getByRole("heading", { name: new RegExp(`^${campaign.name}\\b`) }) })
      .first();
    await expect(card).toBeVisible();

    // And the seeded upcoming session, by its number, in the card's "This
    // week" (#760, D86). This is the assertion that the *seed* worked and not
    // merely the sign-in.
    await expect(card).toContainText(`Session ${campaign.next_session_number} · `);

    // ── The shell ────────────────────────────────────────────────────────────

    // The bell is in the bar on every viewport. Its accessible name grows
    // ", N unread" when there is something (`/api/me/notifications`, #655), and
    // Playwright's `name` is a substring match, so this holds either way —
    // deliberately, because whether the seeded fiction leaves Dana with unread
    // notifications is J2's subject and not a fact J0 should be pinned to.
    await expect(page.getByRole("button", { name: "Notifications" })).toBeVisible();

    // Two shapes, and which one is a fact about the viewport rather than about
    // the project — but the projects are chosen to sit either side of the
    // shell's 640px container query, so asserting the pairing is worth doing
    // once. Getting this backwards is how a phone ends up with no way to reach
    // the account at all.
    const onPhone = testInfo.project.name === "phone";
    const disc = page.getByRole("button", { name: "Your account" });
    const contentsButton = page.getByRole("button", { name: "Contents" });
    const rail = page.getByRole("navigation", { name: "Contents" });

    if (onPhone) {
      await expect(disc).toBeHidden();
      await expect(contentsButton).toBeVisible();
      // The rail is gone with it; the sheet is the whole of the Contents here.
      await expect(rail).toBeHidden();
    } else {
      await expect(disc).toBeVisible();
      await expect(contentsButton).toBeHidden();
      // The campaign is a door in the Contents, not only a card on the page.
      await expect(
        rail.getByRole("link", { name: new RegExp(`^${campaign.name}\\b`) }),
      ).toBeVisible();
    }

    await axe();

    // ── Who am I ─────────────────────────────────────────────────────────────

    // Identity through the account menu, on all three projects: the disc's menu
    // on a wide viewport, the same rows inside the Contents sheet on a phone.
    const you = await openAccount();
    // `.first()` because on a phone the name is legitimately in the sheet
    // twice: `homeContents` titles the Contents with the person's name on Home,
    // and the account block below it names them again. Either is "you are
    // signed in as Dana", which is what this asserts.
    await expect(you.getByText(people.dana.name).first()).toBeVisible();

    // Pronouns, in the one place a person is named to themselves (#653).
    //
    // This was asserted *absent* until #727: nothing served them, so
    // `AppFrame.jsx` passed `undefined` and the line was not drawn — and the
    // comment said to turn it round the day the profile carried them. Profile
    // does now (IS-229), and the seed sets them from `identities.json`, so
    // this is the positive assertion it was always meant to be.
    await expect(you.getByText(people.dana.pronouns).first()).toBeVisible();

    // An admin — Dana is the first user this instance ever saw, so the product
    // made her one, and this row renders for nobody else. And the way out.
    //
    // Asked for by name across three roles, because the two shapes expose the
    // same rows differently and both are defensible: the disc's popover is a
    // `menu`, so its rows are `menuitem`s; the phone sheet is a `nav`, so its
    // rows are ordinary links and buttons. A journey cares that "Admin" is
    // there and reachable, not which of the two it got.
    await expect(accountRow(you, "Profile")).toBeVisible();
    await expect(accountRow(you, "Admin")).toBeVisible();
    await expect(accountRow(you, "Sign out")).toBeVisible();

    // The overlay is a surface a journey visits, so it is scanned too. This is
    // where accessibility bugs actually live — a menu that traps focus or loses
    // its name is invisible to a scan of the page behind it.
    await axe();

    await closeAccount();
    if (!onPhone) await expect(disc).toBeFocused();
  });

  test("a signed-out visitor is offered the real sign-in and nothing else", async ({
    page,
    axe,
  }) => {
    await page.goto("/login");

    // Lane 2 (#728) rebuilt this page: it is *Sign in*, a page behind the
    // front door (PUB-1, D62), so the wordmark is the crumb rather than the
    // heading and the page says what it is. The tagline that used to be here
    // has moved to `/`.
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    // And the wordmark is the way back to the front door, which is the whole
    // reason a stranger who lands here is not stuck.
    await expect(
      page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", {
        name: "Wayside Table",
      }),
    ).toHaveAttribute("href", "/");

    // An anchor to the backend's own /auth/login. If this ever becomes a
    // button wired to a test-only endpoint, the harness has been subverted and
    // this assertion is where it shows.
    //
    // Bare, because this page was reached with no `?next=`: one handed to the
    // page rides along to the provider (SH-087), so a visitor sent here from
    // an invitation would have `/auth/login?next=%2Fjoin%2F…` and this would
    // be the prefix instead. Exact while the scenario is exact.
    const signIn = page.getByRole("link", { name: "Sign in with Amberwake ID" });
    await expect(signIn).toBeVisible();
    await expect(signIn).toHaveAttribute("href", "/auth/login");
    // The stack's other way in, which J0c follows.
    await expect(page.getByRole("button", { name: "Email me a code" })).toBeVisible();

    // Signed out is outside the frame: no shell, nothing to reach.
    await expect(page.getByRole("button", { name: "Your account" })).toBeHidden();
    await expect(page.getByRole("navigation", { name: "Contents" })).toBeHidden();

    await axe();
  });

  // The keyboard project's whole claim is that a journey passing there passes
  // without a pointer. That claim rests on the proxy in fixtures.js, and a guard
  // that silently did nothing would be worse than no guard at all — every
  // journey would go on quietly clicking and reporting itself keyboard-clean.
  // So the guard is asserted, in the project it applies to and in the ones it
  // must not.
  test("the keyboard project cannot use a pointer", async ({ page }, testInfo) => {
    await page.goto("/login");
    const signIn = page.getByRole("link", { name: "Sign in with Amberwake ID" });
    // Asserted before anything is asked of it, in every project: the guard
    // below refuses *before* the locator is resolved, so a locator that had
    // quietly stopped matching anything would still pass every `toThrow` and
    // this test would certify nothing. Lane 2 rebuilt this page around it.
    await expect(signIn).toBeVisible();

    if (testInfo.project.name === "keyboard") {
      // The proxy refuses before the call is made, so these throw
      // synchronously rather than returning a rejected promise.
      expect(() => signIn.click()).toThrow(/keyboard project used/);
      expect(() => signIn.hover()).toThrow(/keyboard project used/);
      expect(() => page.click("body")).toThrow(/keyboard project used/);
      expect(() => page.mouse.move(0, 0)).toThrow(/keyboard project used/);
      // And a locator derived from a locator is still guarded — otherwise one
      // `.first()` would be all it took to get a pointer back.
      expect(() => page.getByRole("link").first().click()).toThrow(
        /keyboard project used/,
      );
      // What it must still allow: focus, keys and every assertion.
      await signIn.focus();
      await expect(signIn).toBeFocused();
    } else {
      // Guarded nowhere else, or `phone` could not tap and `desktop` could not
      // click. `hover` rather than `click`, so this proves the absence of the
      // guard without navigating anywhere the journey has not scanned.
      await signIn.hover();
      await page.hover("body");
      await expect(signIn).toBeVisible();
    }
  });
});
