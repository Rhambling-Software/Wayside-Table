// J0w — the wide-screen layout (D110), on the pages anybody can open.
//
// The owner chose it at 2560×1440, a 4K monitor at 150%: the whole page scales
// up with the window, and the word-heavy pages gain "On this page" beside them
// at the side-column breakpoint (1800px). The three projects are all narrower
// than that, so without this spec nothing would ever look at the layout the
// owner actually uses. Two claims, each in the projects it is true in:
//
//   1. On a big screen, Help's guide strip is along the top, "On this page" is
//      beside the guide, following one of its links lands on that section,
//      nothing scrolls sideways, and the page is clean — including the
//      landmark rules the gate's tag set leaves out, because this adds two
//      navigation landmarks to a page that already had one.
//   2. On a phone, the strip is still there, "On this page" is not (it says
//      nothing scrolling does not), and nothing scrolls sideways either.
//
// Public pages only, deliberately: no sign-in, so it costs the rate limiter
// nothing (README, "Things that will bite"). Storyline's chapter list is
// checked where a journey already reads the story (J6).

/* global document, getComputedStyle -- the browser's, inside page.evaluate() */

import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "./fixtures.js";

const BIG = { width: 2560, height: 1440 };

/** The document's horizontal overflow, measured rather than eyeballed. */
const sideways = (page) =>
  page.evaluate(() => {
    const d = document.documentElement;
    return d.scrollWidth - d.clientWidth;
  });

test.describe("J0w wide screens (D110)", () => {
  test("a guide on a big screen has its sections beside it", async ({ page, axe }, testInfo) => {
    test.skip(testInfo.project.name === "phone", "a phone is not a big screen");
    await page.setViewportSize(BIG);
    await page.goto("/help/gm");

    await expect(
      page.getByRole("heading", { level: 1, name: "Running your first campaign" }),
    ).toBeVisible();

    // The type has grown with the window: 20px at 2560, from 16 at 1440.
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe(
      "20px",
    );

    const strip = page.getByRole("navigation", { name: "Guides" });
    await expect(strip).toBeVisible();
    await expect(strip.getByRole("link", { name: "Running your first campaign" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    const onThisPage = page.getByRole("navigation", { name: "On this page" });
    await expect(onThisPage).toBeVisible();
    await expect(onThisPage.getByRole("link")).toHaveCount(11);

    // Beside the guide, not under it: its left edge is past the guide's right.
    const guide = await page.getByRole("main").boundingBox();
    const side = await onThisPage.boundingBox();
    expect(side.x).toBeGreaterThanOrEqual(guide.x + guide.width);

    // Followed from the keyboard (every project here can), it lands on the
    // section and says so.
    const invite = onThisPage.getByRole("link", { name: "3. Invite your players" });
    await invite.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#invite-your-players$/);
    await expect(
      page.getByRole("heading", { level: 2, name: "3. Invite your players" }),
    ).toBeInViewport();
    await expect(invite).toHaveAttribute("aria-current", "true");

    expect(await sideways(page)).toBe(0);

    await axe();
    // The landmark rules are axe's best practice, outside the WCAG tag set the
    // gate uses — asked for by name here, because this page now has three
    // navigation landmarks and they must be told apart.
    const landmarks = await new AxeBuilder({ page })
      .withRules([
        "landmark-unique",
        "landmark-one-main",
        "landmark-no-duplicate-main",
        "landmark-main-is-top-level",
        "landmark-complementary-is-top-level",
      ])
      .analyze();
    expect(landmarks.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target)}`)).toEqual(
      [],
    );
  });

  test("the policy pages have theirs too", async ({ page, axe }, testInfo) => {
    test.skip(testInfo.project.name === "phone", "a phone is not a big screen");
    await page.setViewportSize(BIG);

    for (const [path, first] of [
      ["/privacy", "What is kept"],
      ["/accessibility", "What is done"],
      ["/licences", "If something here is yours"],
    ]) {
      await page.goto(path);
      const onThisPage = page.getByRole("navigation", { name: "On this page" });
      await expect(onThisPage.getByRole("link").first()).toHaveText(first);
      expect(await sideways(page), path).toBe(0);
      await axe();
    }
  });

  // The other pages in the public frame, scanned here because this is where a
  // journey already visits the frame with no sign-in (#367).
  test("the rest of the public frame is clean too", async ({ page, axe }) => {
    for (const [path, heading] of [
      ["/help", "Help"],
      ["/auth-error", null],
      ["/no-such-page-367", null],
    ]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
      if (heading) {
        await expect(page.getByRole("heading", { level: 1 }).first()).toHaveText(heading);
      }
      await axe();
    }
  });

  test("a guide on a phone keeps its strip and drops the side column", async ({
    page,
    axe,
  }, testInfo) => {
    test.skip(testInfo.project.name !== "phone", "the phone's own claim");
    await page.goto("/help/gm");

    await expect(page.getByRole("navigation", { name: "Guides" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "On this page" })).toBeHidden();
    // The root size is the browser's own under 1440: a phone is untouched.
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe(
      "16px",
    );
    expect(await sideways(page)).toBe(0);

    await axe();
  });
});
