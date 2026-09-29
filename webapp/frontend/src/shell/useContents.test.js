/**
 * `homeContents`'s "This instance" group (D21, lane 9 page 4a) — and page
 * 4d's own addition: Plans & entitlements is `built: true` in
 * `adminSections.js` but also `hostedOnly`, so it must stay out of this list
 * (and out of `AdminIndex.jsx`'s groups, tested there instead — this file has
 * no JSX to render a page in) on every server that is not hosted, the same
 * `billing`/`hosted` fact `youGroup`'s own Plan & billing row already reads.
 */

import { campaignContents, homeContents } from "./useContents.js";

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

/* ── A campaign's wiki: Wiki health and the queue's count (lane 8 PR P4) ──── */

function campaignItems({ role = "gm", pathname = "/campaigns/c1", wikiWaiting = null } = {}) {
  const { groups } = campaignContents({
    campaign: { name: "The Amberwake Accord", my_role: role },
    campaignId: "c1",
    pathname,
    wikiWaiting,
  });
  return groups.flatMap((g) => g.items);
}

it("gives a GM Wiki health under the wiki, current on its own page", () => {
  const health = campaignItems({ pathname: "/campaigns/c1/wiki/health" }).find((i) => i.id === "w-health");
  expect(health).toMatchObject({ label: "Wiki health", href: "/campaigns/c1/wiki/health", current: true });
});

it("gives a player no Wiki health and no queue", () => {
  const ids = campaignItems({ role: "player" }).map((i) => i.id);
  expect(ids).not.toContain("w-health");
  expect(ids).not.toContain("suggestions");
});

it("counts Suggested wiki updates, and shows none when nothing waits (WK-005)", () => {
  expect(campaignItems({ wikiWaiting: 4 }).find((i) => i.id === "suggestions").count).toBe(4);
  expect(campaignItems({ wikiWaiting: 0 }).find((i) => i.id === "suggestions").count).toBeUndefined();
});

it("says the count could not be read rather than showing nothing (WK-017)", () => {
  const entry = campaignItems({ wikiWaiting: "failed" }).find((i) => i.id === "suggestions");
  expect(entry.count).toBe("?");
  expect(entry.countTitle).toMatch(/Couldn’t count the suggestions/);
});
