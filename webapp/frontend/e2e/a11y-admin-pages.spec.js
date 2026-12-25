// Axe on the admin sub-pages no journey reaches (#367). Dana is the instance
// admin (identities.json: the first person in is). Read-only.

import { test } from "./fixtures.js";
import { scanAll } from "./scan-pages.js";

const PAGES = [
  "about",
  "users",
  "campaigns",
  "recording",
  "files",
  "backup",
  "packs",
  "notices",
  "ai",
  "usage",
  "discord",
  "email",
  "health",
  "audit",
  "import",
  "plans",
];

test.describe("A11y admin pages (#367)", () => {
  test("every admin sub-page passes axe", async ({ page, signInAs, axe }) => {
    test.setTimeout(300_000);
    await signInAs("dana");
    await scanAll(
      page,
      axe,
      PAGES.map((name) => `/admin/${name}`),
    );
  });
});
