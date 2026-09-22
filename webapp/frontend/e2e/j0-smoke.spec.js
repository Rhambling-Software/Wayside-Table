// J0 — the harness proving itself (#726).
//
// Not one of the brief's seven journeys. It is the spec that fails when the
// *harness* is broken rather than the product: the fake issuer, the real
// sign-in, the seeded fiction, the axe scan and all three projects. Everything
// J1 onwards assumes is asserted here once, so a red lane is diagnosed by
// reading one file instead of seven.
//
// Deliberately read-only. It signs in as Dana and looks; it creates nothing, so
// it cannot leave anything behind for the next spec to trip over.

import { test, expect, campaign } from "./fixtures.js";

test.describe("J0 the harness works", () => {
  test("Dana signs in through the fake issuer and sees her campaign", async ({
    page,
    signInAs,
    axe,
  }) => {
    const dana = await signInAs("dana");
    expect(dana.name).toBe("Dana Okafor");

    // The redirect chain ends on the dashboard, which is where the product
    // sends somebody with no `next` and no pending invite.
    await expect(page).toHaveURL(/\/dashboard\b/);

    // By role and visible name, never by class — the specs are written against
    // what a person sees and an assistive technology announces, so a lane may
    // rebuild the markup underneath without touching a journey.
    await expect(
      page.getByRole("heading", { name: "Your Campaigns" }),
    ).toBeVisible();

    // The seeded fiction is there, and it is hers. Anchored at the start of the
    // accessible name: the dashboard also carries an "RSVP — Session 14: The
    // Amberwake Council" link, and an unanchored match resolves to both.
    await expect(
      page.getByRole("link", { name: new RegExp(`^${campaign.name}\\b`) }),
    ).toBeVisible();

    // And the seeded upcoming session, by its title. This is the assertion that
    // the *seed* worked and not merely the sign-in.
    await expect(
      page.getByRole("link", { name: new RegExp(campaign.next_session_title) }),
    ).toBeVisible();

    // Signed in, and as an admin — Dana is the first user this instance ever
    // saw, so the product made her one, and the Admin link renders for nobody
    // else. Deliberately *not* asserting her name in the shell: the
    // pre-redesign nav bar hides it below the `sm` breakpoint (`hidden
    // sm:inline` in NavBar.jsx), so on the phone project there is no sign at
    // all of who you are signed in as. That is a finding, not a test problem;
    // lane 1's account menu is where it is fixed.
    await expect(page.getByRole("link", { name: "Sign out" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Admin" })).toBeVisible();

    await axe();
  });

  test("a signed-out visitor is offered the real sign-in and nothing else", async ({
    page,
    axe,
  }) => {
    await page.goto("/login");

    await expect(page.getByRole("heading", { name: "Quest Board" })).toBeVisible();
    // An anchor to the backend's own /auth/login. If this ever becomes a
    // button wired to a test-only endpoint, the harness has been subverted and
    // this assertion is where it shows.
    const signIn = page.getByRole("link", { name: "Sign in" });
    await expect(signIn).toBeVisible();
    await expect(signIn).toHaveAttribute("href", "/auth/login");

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
    const signIn = page.getByRole("link", { name: "Sign in" });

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
