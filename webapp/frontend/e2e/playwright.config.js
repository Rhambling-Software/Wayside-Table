// Playwright configuration for the journeys suite (#726).
//
// Three projects, because the acceptance bar in docs/design/v4.5.0-brief.md §2
// is "each passes on desktop and on a phone, for the role it belongs to,
// keyboard-only as well as by touch". Every journey therefore runs three times
// rather than once with a note about the other two:
//
//   desktop   a 1280x800 Chromium, the case most development happens in
//   phone     an emulated Pixel 7 with touch, because the product is used at a
//             table, on a phone, in the dark, with one thumb (brief §3.1)
//   keyboard  no pointer at all. `fixtures.js` hands this project a `page`
//             whose click/tap/hover throw, so "keyboard-only" is enforced by
//             the harness and not by the discipline of whoever wrote the spec.
//
// The suite runs inside the Compose network (see docker-compose.e2e.yml), so
// `baseURL` is a service name. There is no `webServer` block: the stack is
// brought up by Compose before Playwright starts, because it is seven
// containers with a migration and a seed between them, not a dev server.

import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.PLAYWRIGHT_BASE_URL || "http://frontend";

// One worker by default, and the reason is not timidity. Two constraints meet
// here: `/auth/login` and `/auth/callback` are rate limited to 10/minute per
// client IP (app/limiter.py), and every worker in this container shares one IP;
// and the journeys share one seeded database, so parallel specs are only safe
// while each creates what it mutates under a unique name. Raise it deliberately
// with PLAYWRIGHT_WORKERS once a lane has enough specs for it to matter.
const workers = Number(process.env.PLAYWRIGHT_WORKERS || 1);

export default defineConfig({
  testDir: ".",
  testMatch: /.*\.spec\.js/,

  // Relative to this file, so both land under webapp/frontend/e2e/ — which is
  // what the CI job uploads on failure.
  outputDir: "./test-results",

  fullyParallel: false,
  workers,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,

  // Generous, because a cold stack's first request can wait on a lazily loaded
  // route chunk and a Celery worker warming up. A journey that needs longer
  // than this is telling you something.
  timeout: 60_000,
  expect: { timeout: 10_000 },

  reporter: [
    ["list"],
    ["html", { outputFolder: "./playwright-report", open: "never" }],
  ],

  use: {
    baseURL,
    // On failure and only on failure: a green run should leave nothing behind,
    // and a red one should leave everything.
    trace: "retain-on-failure",
    video: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },

  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
    },
    {
      name: "phone",
      use: { ...devices["Pixel 7"] },
    },
    {
      name: "keyboard",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 800 },
        // Belt and braces with the pointer guard in fixtures.js: a page that
        // reports no touch support also stops the app offering touch-only
        // affordances the keyboard project could not reach anyway.
        hasTouch: false,
      },
    },
  ],
});
