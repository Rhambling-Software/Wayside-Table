/**
 * `homeContents`'s "This instance" group (D21, lane 9 page 4a) — and page
 * 4d's own addition: Plans & entitlements is `built: true` in
 * `adminSections.js` but also `hostedOnly`, so it must stay out of this list
 * (and out of `AdminIndex.jsx`'s groups, tested there instead — this file has
 * no JSX to render a page in) on every server that is not hosted, the same
 * `billing`/`hosted` fact `youGroup`'s own Plan & billing row already reads.
 */

import { homeContents } from "./useContents.js";

function adminItems(billing) {
  const { defs } = homeContents({ name: "Dana", pathname: "/dashboard", billing, isAdmin: true });
  const admin = defs.find((g) => g.label === "This instance");
  return admin.items[0].sub.map((s) => s.id);
}

it("is absent entirely for a non-administrator", () => {
  const { defs } = homeContents({ name: "Priya", pathname: "/dashboard", billing: false, isAdmin: false });
  expect(defs.find((g) => g.label === "This instance")).toBeUndefined();
});

it("lists every built section except Plans & entitlements on a self-hosted instance", () => {
  const ids = adminItems(false);
  expect(ids).toContain("packs");
  expect(ids).toContain("notices");
  expect(ids).not.toContain("plans");
});

it("adds Plans & entitlements once the instance is hosted", () => {
  const ids = adminItems(true);
  expect(ids).toContain("plans");
});
