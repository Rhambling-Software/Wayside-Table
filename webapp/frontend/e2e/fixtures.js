// What every journey spec imports (#726).
//
//   import { test, expect } from "./fixtures.js";
//
//   test("…", async ({ page, signInAs, axe }) => {
//     await signInAs("dana");
//     await axe();
//   });
//
// Three things live here and nothing else should: signing in, the accessibility
// scan, and the pointer guard that makes the `keyboard` project mean what it
// says. Anything a *journey* knows belongs in the journey.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { test as base, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

import { splitViolations } from "./a11y-baseline.js";

const here = dirname(fileURLToPath(import.meta.url));

/** The fiction, read from the one file the issuer and the seed also read. */
export const fiction = JSON.parse(
  readFileSync(join(here, "identities.json"), "utf8"),
);

export const people = Object.fromEntries(
  fiction.identities.map((person) => [person.key, person]),
);

export const campaign = fiction.campaign;

/**
 * What the campaign has kept — the recaps, the highlights, the milestone and
 * the wiki's own timeline events (J6).
 *
 * The seed writes exactly these strings and the specs assert exactly these
 * strings, from the one file, so the fiction cannot drift between the two
 * halves of a fixture.
 */
export const canon = fiction.canon;

/**
 * J5's recorded session — its title and number, the lines its transcript holds,
 * the beats the fake extracts and the recap it writes. The seed checks the
 * pipeline produced exactly these, so a spec can assert them.
 */
export const recording = fiction.recording;

/**
 * The fake issuer. Exported for the one journey that has to sign somebody in
 * through a page's own door rather than `signInAs` — J1's invitation, whose
 * "Sign in to join" carries a `next` back to the invite — and so has to tell
 * the issuer who is at the keyboard first (`/pick`) without the second hop.
 */
export const OIDC_ORIGIN = process.env.E2E_OIDC_ORIGIN || "http://oidc:9000";
export const FAKEBOT_ORIGIN =
  process.env.E2E_FAKEBOT_ORIGIN || "http://fakebot:8080";
export const FAKE_AI_ORIGIN =
  process.env.E2E_FAKE_AI_ORIGIN || "http://fake-ai:9100";
export const MAILPIT_ORIGIN =
  process.env.E2E_MAILPIT_ORIGIN || "http://mailpit:8025";

// ── Signing in ────────────────────────────────────────────────────────────────

/**
 * Sign `who` in through the fake OIDC issuer and the product's real login.
 *
 * Two navigations, both of them real. The first tells the fake issuer who is at
 * the keyboard — its stand-in for a login form, and the only step in the whole
 * flow that is not the product's own code. The second is the app's own
 * `/auth/login`, after which the browser is carried through `/authorize`, the
 * token exchange, `/auth/callback` and on to the dashboard by ordinary HTTP
 * redirects.
 *
 * There is deliberately no back door: no injected cookie, no test-only
 * endpoint. The sign-in path is the most security-relevant code in the product
 * and a shortcut here would quietly stop testing it.
 */
export async function signInAs(page, who) {
  if (!people[who]) {
    throw new Error(
      `No such identity ${JSON.stringify(who)}. Known: ${Object.keys(people).join(", ")}. ` +
        "Add one to webapp/frontend/e2e/identities.json.",
    );
  }
  await page.goto(`${OIDC_ORIGIN}/pick?who=${encodeURIComponent(who)}`);

  // `/auth/login` and `/auth/callback` are rate limited to 10/minute per
  // client IP (app/limiter.py), and every test in this container shares one —
  // so a suite that signs somebody in more than ten times in a minute will
  // meet its own product's limiter. That is real behaviour and not something
  // to switch off for tests, so the suite waits for the window instead: a 429
  // is the one answer here worth retrying, and the alternative is a spec that
  // fails for a reason that has nothing to do with what it is testing.
  //
  // It is the third project that pays, which is what makes this worth saying
  // out loud: a journey added to the suite costs three sign-ins, not one.
  for (let attempt = 0; ; attempt += 1) {
    const response = await page.goto("/auth/login");
    if (response?.status() !== 429) break;
    if (attempt >= 3) {
      throw new Error(
        "Sign-in stayed rate limited after a minute of waiting. Either the " +
          "suite has grown more sign-ins than 10/minute will carry even " +
          "spread out, or PLAYWRIGHT_WORKERS is above 1 — see the note in " +
          "playwright.config.js.",
      );
    }
    const after = Number(response.headers()["retry-after"]);
    await page.waitForTimeout((Number.isFinite(after) && after > 0 ? after : 20) * 1000);
  }

  await page.waitForURL(/\/(dashboard|campaigns|join)\b/, { timeout: 30_000 });
  return people[who];
}

/**
 * A second browser, signed in as `who`, for a journey with two people in it.
 *
 * J2's lane 4 half is a conversation — Dana puts times up, Priya answers, Dana
 * confirms, Priya is told — and signing one page out and back in at every turn
 * would cost a sign-in per turn against a limiter that allows ten a minute
 * (see `signInAs`). So each person gets a context of their own, signed in
 * once, for as long as the journey needs them.
 *
 * The context is this project's: the same viewport, touch and device as the
 * `page` fixture would have had. And in the `keyboard` project its page is
 * guarded exactly as the fixture's is, so a second person cannot become the
 * way a pointer gets back into the keyboard project.
 *
 * Returns `{ context, page, person }`; close the context when done.
 */
export async function openAs(browser, testInfo, who) {
  const use = testInfo.project.use ?? {};
  const options = {
    baseURL: use.baseURL ?? process.env.PLAYWRIGHT_BASE_URL ?? "http://frontend",
    viewport: use.viewport,
    userAgent: use.userAgent,
    deviceScaleFactor: use.deviceScaleFactor,
    isMobile: use.isMobile,
    hasTouch: use.hasTouch,
  };
  const context = await browser.newContext(
    Object.fromEntries(Object.entries(options).filter(([, value]) => value !== undefined)),
  );
  const raw = await context.newPage();
  const page = testInfo.project.name === "keyboard" ? guard(raw, "page") : raw;
  const person = await signInAs(page, who);
  return { context, page, person };
}

/** Sign out through the product, and forget the issuer's session too. */
export async function signOut(page) {
  // A POST since #1163: a GET to /auth/logout ends nothing. page.request shares
  // the context's cookies, so this clears the session cookie the page holds.
  await page.request.post("/auth/logout");
  await page.goto(`${OIDC_ORIGIN}/forget`);
}

// ── The shell (src/shell/AppFrame.jsx) ───────────────────────────────────────

/**
 * Open whatever carries "you" on this viewport, and return the region holding
 * it.
 *
 * The shell has two shapes and they are not the same control (SH-4). On a wide
 * viewport the app bar carries the identity disc — a button named "Your
 * account" opening a `role="menu"` named "Account". On a phone the disc is gone
 * and the account rows ride inside the Contents sheet instead, which the bar's
 * "Contents" button opens; the region is then the sheet's `nav` named
 * "Contents". A journey that wants to reach Profile, Admin, the theme or Sign
 * out should ask for it by meaning and let this find the door.
 *
 * Chosen by what is *visible*, not by the project's name, so this asserts the
 * real responsive behaviour rather than a guess about it: the shell switches on
 * a container query (`@container app (max-width: 640px)`), which a project name
 * only approximates.
 *
 * Opened with Enter rather than a click, so the same helper works in the
 * keyboard project — where `click()` throws by design.
 */
export async function openAccount(page) {
  const disc = page.getByRole("button", { name: "Your account" });
  if (await disc.isVisible()) {
    await disc.press("Enter");
    const menu = page.getByRole("menu", { name: "Account" });
    await expect(menu).toBeVisible();
    // The popover is two things: the identity block (a heading, not something
    // to choose, so it sits outside the menu role since #745) and the
    // `role="menu"` panel of rows. "You" is the box that holds both, which is
    // the menu's parent; the name and pronouns are in the head, the rows in
    // the panel.
    return menu.locator("..");
  }
  const contents = page.getByRole("button", { name: "Contents" });
  await expect(
    contents,
    "with no identity disc the bar must offer Contents, or there is no way to reach your account at all",
  ).toBeVisible();
  await contents.press("Enter");
  const sheet = page.getByRole("navigation", { name: "Contents" });
  await expect(sheet).toBeVisible();
  return sheet;
}

/** Close whichever of the two the viewport opened. Escape shuts both. */
export async function closeAccount(page) {
  await page.keyboard.press("Escape");
}

/**
 * Open the Contents and return it, whichever shape this viewport gave it.
 *
 * The other half of `openAccount`'s problem, and the one every journey inside
 * a campaign meets: on a wide viewport the Contents is a rail that is simply
 * there, and on a phone it is a sheet behind a button in the bar. Both are a
 * `nav` named "Contents" once they are open, so the *locator* is the same and
 * only the door differs — which is what makes a single helper honest rather
 * than a branch on the project's name.
 *
 * Opened with Enter, so the keyboard project gets the same call. Ask for it
 * again after every navigation: following a link on a phone closes the sheet,
 * and a `nav` that has gone is not one to read the next link out of.
 */
export async function openContents(page) {
  const nav = page.getByRole("navigation", { name: "Contents" });
  if (await nav.isVisible()) return nav;
  const button = page.getByRole("button", { name: "Contents" });
  await expect(
    button,
    "with no Contents rail the bar must offer the Contents button, or there is no way to move around the campaign at all",
  ).toBeVisible();
  await button.press("Enter");
  await expect(nav).toBeVisible();
  return nav;
}

/**
 * Follow a Contents entry by name, and wait for the address it leads to.
 *
 * The wait is on the URL rather than on the page, because the sheet on a phone
 * is over the page it is about to leave: asserting a heading first would pass
 * against the page behind the sheet.
 */
export async function goVia(page, name, url) {
  const nav = await openContents(page);
  await nav.getByRole("link", { name, exact: true }).press("Enter");
  await page.waitForURL(url);
}

// ── Accessibility ─────────────────────────────────────────────────────────────

/**
 * The tag set for WCAG 2.2 AA (docs/design/v4.5.0-brief.md §5).
 *
 * All four levels below AA are included: 2.2 AA is cumulative, so a 2.0 level-A
 * failure is a 2.2 AA failure. `best-practice` is deliberately absent — it is
 * axe's opinion rather than the standard, and a gate that fails on opinions
 * gets switched off.
 */
export const WCAG_22_AA_TAGS = [
  "wcag2a",
  "wcag2aa",
  "wcag21a",
  "wcag21aa",
  "wcag22a",
  "wcag22aa",
];

/**
 * Scan the current page and fail on any WCAG 2.2 AA violation.
 *
 * Called on every page a journey visits — that is the rule from #726, and it is
 * what makes the accessibility bar a gate rather than an audit somebody does
 * once. The failure message names the rule, the impact, the help URL and the
 * offending selectors, because a bare "1 violation" costs the next person a
 * reproduction.
 *
 * `options.include` / `options.exclude` narrow the scan to a region; `disable`
 * turns off a rule. Reach for the last one rarely and leave the issue number
 * next to it: a disabled rule that outlives its reason is how a suite ends up
 * certifying nothing.
 *
 * What is already wrong on the pages the redesign has not reached yet is in
 * a11y-baseline.js, named node by node with the lane that removes it — read its
 * header before adding to it. QB_E2E_STRICT_A11Y=1 ignores the baseline, which
 * is how a lane asks "is my page clean now?".
 */
export async function axe(page, options = {}) {
  const { include, exclude, disable = [], tags = WCAG_22_AA_TAGS } = options;

  let builder = new AxeBuilder({ page }).withTags(tags);
  if (include) builder = builder.include(include);
  if (exclude) builder = builder.exclude(exclude);
  if (disable.length) builder = builder.disableRules(disable);

  const results = await builder.analyze();
  const { pathname } = new URL(page.url());
  const { failing, tolerated } = splitViolations(pathname, results.violations, {
    strict: process.env.QB_E2E_STRICT_A11Y === "1",
  });

  if (tolerated.length) {
    // Printed, never silent: a baseline nobody sees is a baseline nobody
    // shortens.
    console.warn(
      `[a11y] ${pathname}: ${tolerated.length} known violation(s) still tolerated —\n` +
        tolerated
          .map(
            (item) =>
              `    ${item.kind === "bug" ? "BUG " : ""}${item.rule} ` +
              `(${item.owner}): ${item.nodes.join(", ")}`,
          )
          .join("\n"),
    );
  }

  const summary = failing.map((violation) => ({
    rule: violation.id,
    impact: violation.impact,
    help: violation.help,
    helpUrl: violation.helpUrl,
    // Each offending element with axe's own sentence about it — the measured
    // contrast ratio, the missing child role, whatever it is. Per node rather
    // than one for the violation: a `color-contrast` failure covering four
    // elements is four different numbers, and reporting only the first sends
    // the next person back to re-run the scan by hand for the other three.
    nodes: violation.nodes.map((node) => ({
      target: node.target.join(" "),
      why: (node.failureSummary || "").replace(/\s*\n\s*/g, " ").trim(),
    })),
  }));

  expect(
    summary,
    `WCAG 2.2 AA violations on ${page.url()}:\n${JSON.stringify(summary, null, 2)}`,
  ).toEqual([]);

  return results;
}

// ── The keyboard-only project ────────────────────────────────────────────────

/** Everything that moves or presses a pointer. */
const POINTER_METHODS = new Set([
  "click",
  "dblclick",
  "tap",
  "hover",
  "dragTo",
  "dragAndDrop",
  "check",
  "uncheck",
  "setChecked",
]);

/** Page methods that hand back a locator, which must stay guarded. */
const LOCATOR_FACTORIES = new Set([
  "locator",
  "getByRole",
  "getByText",
  "getByLabel",
  "getByPlaceholder",
  "getByAltText",
  "getByTitle",
  "getByTestId",
  "frameLocator",
  "first",
  "last",
  "nth",
  "filter",
  "and",
  "or",
  "contentFrame",
]);

function refuse(name) {
  return () => {
    throw new Error(
      `The keyboard project used ${name}(). This project exists to prove the ` +
        "journey is completable with no pointer at all, so use keyboard.press " +
        "(Tab, Shift+Tab, Enter, Space, the arrows) and focus assertions " +
        "instead. If the step is genuinely impossible by keyboard, that is the " +
        "bug — WCAG 2.2 AA, 2.1.1 Keyboard.",
    );
  };
}

function guard(target, label) {
  return new Proxy(target, {
    get(object, property, receiver) {
      if (typeof property === "string" && POINTER_METHODS.has(property)) {
        return refuse(`${label}.${property}`);
      }
      if (property === "mouse" || property === "touchscreen") {
        return new Proxy(
          {},
          { get: (_unused, method) => refuse(`${label}.${property}.${String(method)}`) },
        );
      }
      const value = Reflect.get(object, property, receiver);
      if (typeof value === "function" && typeof property === "string") {
        const bound = value.bind(object);
        if (LOCATOR_FACTORIES.has(property)) {
          return (...args) => guard(bound(...args), `${label}.${property}`);
        }
        return bound;
      }
      return value;
    },
  });
}

// ── The fixtures ──────────────────────────────────────────────────────────────

export const test = base.extend({
  // In the keyboard project the spec gets a page that cannot point at
  // anything. Every other project gets Playwright's own page untouched.
  page: async ({ page }, use, testInfo) => {
    await use(testInfo.project.name === "keyboard" ? guard(page, "page") : page);
  },

  /** `await signInAs("dana")` — the page is already bound. */
  signInAs: async ({ page }, use) => {
    await use((who) => signInAs(page, who));
  },

  /** `await axe()` — scans the page this test is holding. */
  axe: async ({ page }, use) => {
    await use((options) => axe(page, options));
  },

  /** `const you = await openAccount()` — see the helper above. */
  openAccount: async ({ page }, use) => {
    await use(() => openAccount(page));
  },

  /** `await closeAccount()`. */
  closeAccount: async ({ page }, use) => {
    await use(() => closeAccount(page));
  },

  /** `const toc = await openContents()` — see the helper above. */
  openContents: async ({ page }, use) => {
    await use(() => openContents(page));
  },

  /** `await goVia("Highlights", /\/highlights$/)` — the Contents, then wait. */
  goVia: async ({ page }, use) => {
    await use((name, url) => goVia(page, name, url));
  },

  /**
   * What the backend has asked the bot to do, newest last.
   * `await botRequests("/notify")` filters by path.
   */
  botRequests: async ({ request }, use) => {
    await use(async (path = "", since = 0) => {
      const response = await request.get(`${FAKEBOT_ORIGIN}/__e2e/requests`, {
        params: { path, since },
      });
      expect(response.ok(), "the fake bot's request log should be readable").toBe(
        true,
      );
      return (await response.json()).requests;
    });
  },

  /**
   * What the backend has asked the fake AI, newest last: `kind` is `"chat"`
   * (the LLM) or `"transcribe"` (Whisper). `since` is on the fake's own clock
   * — `aiNow()` reads it — so "nothing was sent" is a comparison on one clock
   * however the containers drift.
   */
  aiRequests: async ({ request }, use) => {
    await use(async (kind = "", since = 0) => {
      const response = await request.get(`${FAKE_AI_ORIGIN}/__e2e/requests`, {
        params: { kind, since },
      });
      expect(response.ok(), "the fake AI's request log should be readable").toBe(true);
      return (await response.json()).requests;
    });
  },

  /** The fake AI's clock, for `aiRequests(kind, since)`. */
  aiNow: async ({ request }, use) => {
    await use(async () => {
      const response = await request.get(`${FAKE_AI_ORIGIN}/__e2e/requests`, {
        params: { kind: "none" },
      });
      expect(response.ok(), "the fake AI's request log should be readable").toBe(true);
      return (await response.json()).now;
    });
  },

  /** Everything Mailpit has caught, newest first (its own ordering). */
  mail: async ({ request }, use) => {
    await use(async () => {
      const response = await request.get(`${MAILPIT_ORIGIN}/api/v1/messages`);
      expect(response.ok(), "Mailpit's message list should be readable").toBe(true);
      return (await response.json()).messages ?? [];
    });
  },

  /**
   * One message in full — `To`, `Subject`, `HTML`, `Text` — by the `ID` the
   * list gave. The list carries no body, and a subject is not always enough
   * to tell whose mail is whose: the three projects' own campaigns each have
   * a "Session 1".
   */
  mailMessage: async ({ request }, use) => {
    await use(async (id) => {
      const response = await request.get(`${MAILPIT_ORIGIN}/api/v1/message/${id}`);
      expect(response.ok(), "Mailpit's message should be readable").toBe(true);
      return response.json();
    });
  },
});

export { expect };
