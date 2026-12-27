/**
 * `homeContents`'s "This instance" group (D21, lane 9 page 4a) — and page
 * 4d's own addition: Plans & entitlements is `built: true` in
 * `adminSections.js` but also `hostedOnly`, so it must stay out of this list
 * (and out of `AdminIndex.jsx`'s groups, tested there instead — this file has
 * no JSX to render a page in) on every server that is not hosted, the same
 * `billing`/`hosted` fact `youGroup`'s own Plan & billing row already reads.
 */

import { barFor, campaignContents, homeContents, titleFor } from "./useContents.js";

function adminItems(billing) {
  const { defs } = homeContents({ name: "Dana", pathname: "/dashboard", billing, isAdmin: true });
  const admin = defs.find((g) => g.label === "This instance");
  return admin.items.find((i) => i.id === "admin").sub.map((s) => s.id);
}

it("holds the Rules library alone for a non-administrator (D305, #1241)", () => {
  const { defs } = homeContents({ name: "Priya", pathname: "/dashboard", billing: false, isAdmin: false });
  const group = defs.find((g) => g.label === "This instance");
  expect(group.items).toEqual([{ id: "library", label: "Rules library", icon: "rules", href: "/rules" }]);
});

it("holds the Rules library, then Admin with its sections, for an administrator", () => {
  const { defs } = homeContents({ name: "Dana", pathname: "/dashboard", billing: false, isAdmin: true });
  const group = defs.find((g) => g.label === "This instance");
  expect(group.items.map((i) => i.id)).toEqual(["library", "admin"]);
  expect(group.items[0]).toMatchObject({ label: "Rules library", icon: "rules", href: "/rules" });
  expect(group.items[1].sub.length).toBeGreaterThan(0);
});

it("marks the Rules library current at /rules, and titles the bar for it", () => {
  const { groups, defs } = homeContents({ name: "Priya", pathname: "/rules", billing: false, isAdmin: false });
  const library = groups.find((g) => g.label === "This instance").items[0];
  expect(library.current).toBe(true);
  const bar = barFor({ pathname: "/rules", defs });
  expect(bar.title).toBe("Rules library");
});

it("trails a pack's browse page under Admin, Content packs", () => {
  const bar = barFor({ pathname: "/admin/packs/p1/browse", defs: [] });
  expect(bar.crumb.map((c) => c.label)).toEqual(["Home", "Admin", "Content packs"]);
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

/* ── A character's sheet: its pages under the person (lane 11 PR 9, IS-404) ── */

const SHEET = {
  entryId: "e1",
  title: "Ossian Vale",
  group: "People",
  page: "abilities",
  pages: [
    { id: "stats", label: "Statistics" },
    { id: "abilities", label: "Abilities & inventory" },
    { id: "notes", label: "Notes & actions" },
  ],
};
const SHEET_AT = "/campaigns/c1/wiki/e1/sheet";

function sheetContents(sheet = SHEET, pathname = SHEET_AT) {
  const campaign = { name: "The Amberwake Accord", my_role: "player" };
  const contents = campaignContents({ campaign, campaignId: "c1", pathname, sheet });
  return { contents, bar: barFor({ pathname, campaign, campaignId: "c1", defs: contents.defs, sheet }) };
}

it("hangs a sheet's pages under People, named for the person, with the page you are on marked", () => {
  const people = sheetContents().contents.groups.flatMap((g) => g.items).find((i) => i.id === "w-People");
  expect(people).toMatchObject({ current: true, subHead: "Ossian Vale · Sheet" });
  expect(people.sub.map((s) => [s.label, s.href, s.current])).toEqual([
    ["Statistics", "/campaigns/c1/wiki/e1/sheet?page=stats", false],
    ["Abilities & inventory", "/campaigns/c1/wiki/e1/sheet?page=abilities", true],
    ["Notes & actions", "/campaigns/c1/wiki/e1/sheet?page=notes", false],
  ]);
});

it("hangs a creature's pages under Lore, its own chapter of the Contents (#1020)", () => {
  const items = sheetContents({ ...SHEET, group: "Lore" }).contents.groups.flatMap((g) => g.items);
  expect(items.find((i) => i.id === "w-Lore")).toMatchObject({ current: true, subHead: "Ossian Vale · Sheet" });
  expect(items.find((i) => i.id === "w-People").sub).toBeUndefined();
});

it("lists the wiki's six groups in Browse by group's order, each to its group page (#1020)", () => {
  const items = campaignItems({}).filter((i) => i.id.startsWith("w-") && /^w-[A-Z]/.test(i.id));
  expect(items.map((i) => [i.id, i.label, i.href])).toEqual([
    ["w-People", "People", "/campaigns/c1/wiki/g/People"],
    ["w-Places", "Places", "/campaigns/c1/wiki/g/Places"],
    ["w-Groups", "Groups", "/campaigns/c1/wiki/g/Groups"],
    ["w-Things", "Things", "/campaigns/c1/wiki/g/Things"],
    ["w-Events", "Events", "/campaigns/c1/wiki/g/Events"],
    ["w-Lore", "Lore", "/campaigns/c1/wiki/g/Lore"],
  ]);
});

it("puts the sheet only on the address it declared, never on another page", () => {
  const items = sheetContents(SHEET, "/campaigns/c1/wiki/e1").contents.groups.flatMap((g) => g.items);
  expect(items.find((i) => i.id === "w-People").sub).toBeUndefined();
});

it("reads the sheet in the crumb, and 'Ossian Vale · Sheet · The Amberwake Accord · Wayside Table' in the tab (WCAG 2.4.2)", () => {
  const { bar } = sheetContents();
  expect(bar.crumb.map((c) => c.label)).toEqual(["The Amberwake Accord", "People", "Ossian Vale", "Sheet"]);
  expect(bar.crumb[2].href).toBe("/campaigns/c1/wiki/e1");
  expect(bar.title).toBe("Ossian Vale · Sheet");
  expect(titleFor(bar.crumb)).toBe("Ossian Vale · Sheet · The Amberwake Accord · Wayside Table");
});

it("ends the crumb at the page when it has no sheet: there is no Sheet to be on", () => {
  const { bar } = sheetContents({ ...SHEET, has: false, pages: [] });
  expect(bar.crumb.map((c) => c.label)).toEqual(["The Amberwake Accord", "People", "Ossian Vale"]);
  expect(bar.crumb[2].href).toBeUndefined();
  expect(titleFor(bar.crumb)).toBe("Ossian Vale · The Amberwake Accord · Wayside Table");
});

it("says the count could not be read rather than showing nothing (WK-017)", () => {
  const entry = campaignItems({ wikiWaiting: "failed" }).find((i) => i.id === "suggestions");
  expect(entry.count).toBe("?");
  expect(entry.countTitle).toMatch(/Wayside Table couldn’t count the suggestions/);
});

it("draws no list of pages for a sheet that has one (the generic sheet)", () => {
  const people = sheetContents({ ...SHEET, page: "sheet", pages: [{ id: "sheet", label: "Sheet" }] })
    .contents.groups.flatMap((g) => g.items)
    .find((i) => i.id === "w-People");
  expect(people).toMatchObject({ current: true });
  expect(people.sub).toBeUndefined();
  expect(people.subHead).toBeUndefined();
});

it("names the page of search results in the crumb and the tab, not as This week (#1033)", () => {
  const { contents, bar } = sheetContents(null, "/campaigns/c1/search");
  expect(bar.crumb.map((c) => c.label)).toEqual(["The Amberwake Accord", "Search"]);
  expect(bar.title).toBe("Search");
  expect(titleFor(bar.crumb)).toBe("Search · The Amberwake Accord · Wayside Table");
  // Reached from the box, not from the rail: no entry in the Contents is it.
  const current = contents.groups.flatMap((g) => g.items).filter((i) => i.current);
  expect(current).toEqual([]);
});

describe("an add-on's pages (#1143)", () => {
  const pages = [
    { slot: "account", path: "things", label: "Your things" },
    { slot: "admin", path: "all-things", label: "Everyone’s things" },
  ];
  const at = (pathname, isAdmin = true) => {
    const { defs, groups } = homeContents({ name: "Dana", pathname, isAdmin, addonPages: pages });
    return { groups, bar: barFor({ pathname, defs, addonPages: pages }) };
  };
  const group = (groups, label) => groups.find((g) => g.label === label);

  it("lists the account's under You, while one of those pages is open", () => {
    const { groups, bar } = at("/addon/things/7");
    const row = group(groups, "You").items.find((i) => i.label === "Your things");
    expect(row).toMatchObject({ href: "/addon/things", current: true });
    expect(bar.crumb.map((c) => c.label)).toEqual(["Home", "You", "Your things"]);
    expect(group(at("/dashboard").groups, "You")).toBeUndefined();
  });

  it("lists Admin's in Admin, and is in Admin there", () => {
    const { groups, bar } = at("/addon/all-things");
    const admin = group(groups, "This instance").items.find((i) => i.id === "admin");
    expect(admin.current).toBe(true);
    expect(admin.sub.at(-1)).toMatchObject({ label: "Everyone’s things", href: "/addon/all-things", current: true });
    expect(bar.crumb.map((c) => c.label)).toEqual(["Home", "Admin", "Everyone’s things"]);
    expect(bar.crumb[1].href).toBe("/admin");
  });
});
