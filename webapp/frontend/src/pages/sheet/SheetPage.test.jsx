/**
 * The sheet page, read (lane 11 PR 9, #737): drawn from a `SheetOut` built out
 * of the backend's own builtin definitions and fixtures (`sheetFixtures.js`) —
 * Ossian Vale for Pathfinder 2e, Tam Ridley for 5e, the generic sheet — so one
 * renderer is shown to draw all three, page by page, and to say what it should
 * when the sheet is not there, wouldn’t load, or is not the reader's to change.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { CampaignProvider, useActiveSheet } from "../../components/CampaignContext.jsx";
import SheetPage, { identityLine } from "./SheetPage.jsx";
import { evaluate } from "../../sheets/evaluate.js";
import { makeModel } from "./model.js";
import { MEMBER, buildSheet, buildSheetOut, loadDefinition } from "./sheetFixtures.js";

const api = vi.hoisted(() => ({ fetchLoreEntry: vi.fn(), fetchMembers: vi.fn(), fetchCampaigns: vi.fn() }));
const sheets = vi.hoisted(() => ({
  fetchSheet: vi.fn(),
  fetchSheetDefinition: vi.fn(),
  fetchSheetConvertOffer: vi.fn(),
  projectSheet: vi.fn(),
  offerLevel: vi.fn(),
  takeLevelBack: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-priya" } }) }));

const ENTRY = {
  id: "entry-1",
  entry_type: "player_character",
  title: "Ossian Vale",
  can_edit: true,
  sheet: { id: "sheet-1", entity_kind: "character", system_key: "pf2e", system_short_name: "PF2e", status: "active", can_edit: true },
};
const MEMBERS = [
  { user_id: "u-priya", display_name: "Priya", characters: [{ id: "c-1", name: "Ossian Vale", lore_entry_id: "entry-1" }] },
];

function serve({ entry = {}, with: fixture, members = MEMBERS } = {}) {
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry } });
  api.fetchMembers.mockResolvedValue(members);
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player" }]);
  if (fixture) {
    sheets.fetchSheet.mockResolvedValue(fixture.sheet);
    sheets.fetchSheetDefinition.mockResolvedValue({ definition: fixture.definition });
  }
}

function open(url = "/campaigns/campaign-1/wiki/entry-1/sheet") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const ossian = (changes) => buildSheet("pf2e", "ossian-vale-level-6", { changes });
const tam = (changes) => buildSheet("dnd5e", "tam-ridley-level-3", { changes });

/** A card of the sheet by its title (the heading may carry a hint or a pill after it). */
const card = (title) => {
  const heading = screen.getAllByRole("heading", { level: 2 }).find((h) => h.childNodes[0]?.textContent.trim() === title);
  if (!heading) throw new Error(`no card called ${title}`);
  return heading.closest(".csg");
};
/** A compact row by its label, and its terms read by pressing the value. */
const crow = (scope, label) => within(scope).getByText(label, { exact: false, selector: ".cmp__n" }).closest("li");
const terms = async (row) => {
  await userEvent.click(within(row).getByRole("button", { name: /how it.s worked out/i }));
  return row.querySelector(".cmp__terms")?.textContent ?? "";
};
const cardOf = async (title) => {
  await screen.findByRole("heading", { level: 2, name: new RegExp(`^${title}`) });
  return card(title);
};

beforeEach(() => {
  vi.clearAllMocks();
});

/* ── Pathfinder 2e: Ossian Vale ───────────────────────────────────────────── */

describe("Ossian Vale, Statistics (IS-400, IS-404, IS-405)", () => {
  beforeEach(() => serve({ with: ossian() }));

  it("names who this is: class, ancestry, background, level and XP, size, and who plays them", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Ossian Vale" })).toBeInTheDocument();
    expect(
      await screen.findByText("Rogue (Thief) · Human (Versatile) · Sailor · Level 6, 340/1,000 XP · Medium · played by Priya"),
    ).toBeInTheDocument();
  });

  it("shows armor class once, with what it is made of beneath", async () => {
    open();
    // The Player Core sheet's Armor Class: the figure once in its shield, its terms behind it.
    const box = await cardOf("Armor Class");
    const fig = within(box).getByRole("button", { name: /Armor Class, how it.s worked out/ });
    expect(fig.textContent.match(/23/g)).toHaveLength(1);
    await userEvent.click(fig);
    const said = box.querySelector(".pp-terms").textContent;
    for (const t of ["Dex 4", "Prof 8", "Item 1"]) expect(said).toContain(t);
  });

  it("draws the three saves with their rank and a bonus each", async () => {
    open();
    const defenses = await cardOf("Saving Throws");
    for (const [save, bonus, rank] of [
      ["Fortitude", "+12", /expert/i],
      ["Reflex", "+16", /master/i],
      ["Will", "+12", /expert/i],
    ]) {
      const stat = crow(defenses, save);
      expect(stat).toHaveTextContent(bonus);
      expect(stat).toHaveTextContent(rank);
    }
  });

  it("draws hit points, dying, wounded and hero points from the hot half", async () => {
    // Read by a party member: the figures, and none of the table's buttons.
    serve({ with: ossian({ access: MEMBER }) });
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    // Current, Temp and Max, as the paper sheet prints them.
    expect(hp.querySelector(".pp-pool__cur")).toHaveTextContent("51");
    expect(hp.querySelector(".pp-pool__side")).toHaveTextContent(/0\s*Temp/);
    expect(hp.querySelector(".pp-pool__side")).toHaveTextContent(/68\s*Max/);
    // No −/+ here: the sheet is read (the player's and the GM's have them, PR 11).
    expect(within(hp).queryByRole("button")).toBeNull();
    expect(screen.getByRole("img", { name: "Dying, 0 of 4" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Wounded, 0 of 3" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Hero Points, 2 of 3" })).toBeInTheDocument();
    // No "how it's worked out" line under a pool any more (owner, 2026-12-10).
    expect(card("Hit Points")).not.toHaveTextContent("Ancestry 8");
  });

  it("gives perception and the class DC their figures, and the skills and lores a list", async () => {
    open();
    const perception = within(await cardOf("Perception, Speed & Languages")).getByRole("group", { name: "Perception" });
    expect(perception).toHaveTextContent("+12");
    expect(crow(card("Class DC"), "Class DC")).toHaveTextContent("22");
    const skills = card("Skills");
    const row = (name) => within(skills).getByText(name, { exact: false, selector: ".cmp__n" }).closest("li");
    expect(row("Acrobatics")).toHaveTextContent("+16");
    expect(row("Acrobatics")).toHaveTextContent(/master/i);
    expect(row("Arcana")).toHaveTextContent("+1");
    expect(row("Sailing Lore")).toHaveTextContent("+9");
    // The armor-check penalty is marked where it applies, and named.
    expect(within(row("Acrobatics")).getByRole("img", { name: "armor check penalty applies" })).toBeInTheDocument();
    expect(within(row("Arcana")).queryByRole("img", { name: "armor check penalty applies" })).toBeNull();
  });

  it("lists the strikes from the inventory, with the arithmetic and where each came from", async () => {
    open();
    const table = await screen.findByRole("table", { name: "Strikes" });
    const rows = within(table).getAllByRole("row");
    const rapier = rows.find((r) => r.textContent.includes("+1 striking rapier"));
    expect(rapier).toHaveTextContent("+13");
    expect(rapier).toHaveTextContent("Prof 8 (Trained) + Item 1");
    expect(rapier).toHaveTextContent("2d6+4 P");
    expect(rapier).toHaveTextContent("deadly d8, disarm, finesse");
    expect(rapier).toHaveTextContent("Pathfinder Player Core");
    const dagger = rows.find((r) => r.textContent.includes("Dagger"));
    expect(dagger).toHaveTextContent("1d4+4 P/S");
    // The secondary columns are not drawn.
    expect(within(table).queryByRole("columnheader", { name: /second attack|melee or ranged/i })).toBeNull();
  });

  it("has no roll buttons anywhere (D85)", async () => {
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    for (const b of screen.queryAllByRole("button")) {
      // −/+ on a pool, Cast and Rest… are the hot half's (PR 11): they spend and
      // give back, and never roll.
      expect(b.textContent + (b.getAttribute("aria-label") ?? "")).not.toMatch(/\broll/i);
    }
  });

  it("puts the derivation behind a real button, for a phone (IS-404)", async () => {
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    await screen.findByRole("heading", { name: "Saving Throws" });
    const buttons = screen.getAllByRole("button", { name: /how it.s worked out/i });
    expect(buttons.length).toBeGreaterThanOrEqual(4);
    expect(buttons[0]).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(buttons[0]);
    expect(buttons[0]).toHaveAttribute("aria-expanded", "true");
  });
});

describe("Ossian Vale, the pages", () => {
  beforeEach(() => serve({ with: ossian() }));

  it("lists the pages he has, with the current one marked, and no Spells page for a rogue", async () => {
    open();
    const nav = await screen.findByRole("navigation", { name: "Pages of the sheet" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Character", "Feats & inventory", "Notes & actions"]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[1]).not.toHaveAttribute("aria-current");
    // Underlined tabs, as an article's Read · Talk · History (D293), not step pills.
    expect(nav).toHaveClass("tabs");
    expect(links[0]).toHaveClass("tabs__btn");
    expect(nav.querySelector(".wiz")).toBeNull();
  });

  it("falls back to the first page for a page that is not there", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
  });

  it("Abilities & inventory: feats by level, class features, the inventory with bulk and where each thing is (IS-410)", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    const feats = await screen.findByRole("table", { name: "Feats by level" });
    const level = (n) => within(feats).getByRole("rowheader", { name: String(n) }).closest("tr");
    expect(level(1)).toHaveTextContent("Natural Ambition ancestry");
    expect(level(1)).toHaveTextContent("Nimble Dodge class");
    expect(level(1)).toHaveTextContent("Underwater Marauder background");
    expect(level(6)).toHaveTextContent("Skirmish Strike class");
    expect(level(6)).toHaveTextContent("Wall Jump skill");
    expect(screen.getByText(/Class features: Sneak Attack 2d6, Surprise Attack, Deny Advantage, Weapon Tricks/)).toBeInTheDocument();

    // The inventory split as the Player Core sheet splits it: held, worn.
    const held = screen.getByRole("table", { name: "Held Items" });
    const worn = screen.getByRole("table", { name: "Worn Items" });
    expect(within(worn).getByText("Leather armor").closest("tr")).toHaveTextContent("worn · invested");
    const dagger = within(held).getByText("Dagger").closest("tr");
    expect(dagger).toHaveTextContent("held");
    expect(dagger).toHaveTextContent("L");
    // Each thing is in one box only.
    expect(screen.getAllByText("Arrows")).toHaveLength(1);
    expect(screen.getByText("Arrows").closest("tr")).toHaveTextContent("50");
    expect(card("Bulk")).toHaveTextContent("Bulk 4.9 · encumbered at 5, max 10");
    expect(card("Bulk")).toHaveTextContent("invested 1 of 10");
    expect(card("Wealth")).toHaveTextContent("34");
    expect(card("Wealth")).toHaveTextContent("12");
  });

  it("marks a row whose pack has gone, with where it came from (IS-411)", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await screen.findByRole("table", { name: "Held Items" });
    const shortbow = screen.getByText("Shortbow").closest("tr");
    const inventory = shortbow.closest("table");
    expect(shortbow).toHaveClass("gone");
    expect(shortbow).toHaveTextContent("no longer in the loaded content");
    expect(shortbow).toHaveTextContent("Pathfinder Player Core, removed 14 Sep");
    // It keeps its last numbers: the snapshot's bulk.
    expect(shortbow).toHaveTextContent("1");
    expect(within(inventory).getByRole("columnheader", { name: "From" })).toBeInTheDocument();
  });

  it("Notes & actions: the page's own sections, and Edit on the page (IS-402)", async () => {
    serve({
      with: ossian({ prose: { Appearance: "Salt-cracked hands.", Backstory: "Signed onto the Amberwake at fourteen." } }),
    });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const from = await cardOf("Appearance and Backstory");
    expect(from).toHaveTextContent("Appearance.");
    expect(from).toHaveTextContent("Salt-cracked hands.");
    expect(from).toHaveTextContent("Backstory.");
    expect(within(from).getByRole("link", { name: "Edit on the page" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1/edit",
    );
  });

  it("Notes & actions: the character's own actions, with their cost and their full text, and no buttons (D209, IS-459)", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    // Split as the Player Core sheet splits them: activities, then free actions and reactions.
    const actions = await screen.findByRole("table", { name: "Actions and Activities" });
    const free = screen.getByRole("table", { name: "Free Actions and Reactions" });
    const row = (name) => screen.getByText(name, { selector: "td, th, td *, th *" }).closest("tr");
    expect(free).toContainElement(row("Nimble Dodge"));
    expect(within(row("Nimble Dodge")).getByRole("img", { name: "reaction" })).toBeInTheDocument();
    expect(actions).toContainElement(row("Quick Draw"));
    expect(within(row("Quick Draw")).getByRole("img", { name: "one action" })).toBeInTheDocument();
    expect(free).toContainElement(row("Wall Jump"));
    expect(within(row("Wall Jump")).getByRole("img", { name: "free action" })).toBeInTheDocument();
    expect(row("Nimble Dodge")).toHaveTextContent(
      "You gain a +2 circumstance bonus to AC against that attack, as long as you are not encumbered and wear light armor or none.",
    );
    expect(row("Nimble Dodge")).toHaveTextContent("Rogue feat, level 1");
    expect(row("Quick Jump")).toHaveTextContent("Skill feat, level 4");
    expect(row("Healing potion (minor)")).toHaveTextContent("Inventory, 2 left");
    for (const b of [...within(card("Actions and Activities")).queryAllByRole("button"), ...within(card("Free Actions and Reactions")).queryAllByRole("button")]) {
      expect(b.textContent).not.toMatch(/roll|use|cast/i);
    }
  });

  it("keeps the basic actions in a fold under the character's own", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const fold = (await screen.findByText("Basic actions", { selector: "summary" })).closest("details");
    expect(fold).not.toHaveAttribute("open");
    const basic = within(fold).getByRole("table", { name: "Basic actions" });
    expect(within(basic).getByText("Stride").closest("tr")).toHaveTextContent("Move up to your Speed.");
  });
});

/* ── Who can see a group: the GM's colour, and the pill (lane 6a's rule) ──── */

describe("groups narrower than the table (IS-407)", () => {
  it("tints a private group and says so in words; a party group is drawn plain", async () => {
    const base = ossian();
    const me = { user_id: "u-priya", name: "Priya" };
    serve({
      with: ossian({
        data: { ...base.data, "notes.private": "Owes the Survey Office 30 gp.", "campaign.allies": "Wren, the Tidewatch clerk." },
        visibility: {
          private_notes: { kind: "mine", user: me, people: [], by: "players", gms: [{ user_id: "u-dana", name: "Dana" }] },
          campaign_notes: { kind: "party", people: [], by: "players", gms: [{ user_id: "u-dana", name: "Dana" }] },
        },
      }),
    });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const priv = await cardOf("Notes");
    expect(priv).toHaveClass("csg--gm");
    expect(priv).toHaveTextContent("Who can see it: Just you and the GM");
    expect(priv).toHaveTextContent("Owes the Survey Office 30 gp.");
    const party = screen.getByRole("heading", { name: /Campaign Notes/ }).closest(".csg");
    expect(party).not.toHaveClass("csg--gm");
    expect(party).toHaveTextContent("Who can see it: The party");
  });
});

describe("Lore skills are named once", () => {
  it("does not say Lore twice for a lore stored with the word already in it", () => {
    const { sheet, definition } = ossian();
    const lores = [
      { name: "Sailing Lore", rank: 1 },
      { name: "Tidewatch", rank: 1 },
      { name: "warfare lore", rank: 1 },
    ];
    const run = evaluate(definition, { data: { ...sheet.data, lores }, entries: sheet.entries, resources: {}, overrides: {} });
    expect(run.values.lore_list.map((r) => r.name)).toEqual(["Sailing Lore", "Tidewatch Lore", "warfare Lore"]);
  });
});

/* ── Withheld fields (D295 left no banner to excuse a gap) ───────────────── */

/** `ossian` as a reader outside the party is sent it: the keys under `prefixes` gone, and named in `withheld`. */
function projected(prefixes, access = MEMBER) {
  const { sheet, definition } = ossian({ access });
  const gone = (k) => prefixes.some((p) => k === p || k.startsWith(`${p}.`));
  const drop = (o) => Object.fromEntries(Object.entries(o ?? {}).filter(([k]) => !gone(k)));
  const paths = [...makeModel(sheet, definition).specs.keys()].filter(gone);
  return {
    definition,
    sheet: {
      ...sheet,
      data: drop(sheet.data),
      values: drop(sheet.values),
      derivations: drop(sheet.derivations),
      resources: drop(sheet.resources),
      absent: (sheet.absent ?? []).filter((k) => !gone(k)),
      withheld: paths,
    },
  };
}

const headings = () => screen.getAllByRole("heading", { level: 2 }).map((h) => h.childNodes[0]?.textContent.trim());

describe("a sheet with fields withheld from its reader", () => {
  it("draws no attributes, skills or hero points, and no empty card for them", async () => {
    serve({ with: projected(["abilities", "skills", "lore_list", "hero"]) });
    open();
    await screen.findByRole("group", { name: "Hit Points" });
    expect(headings()).not.toContain("Attribute Modifiers");
    expect(headings()).not.toContain("Skills");
    expect(screen.queryByText(/A modifier each/)).toBeNull();
    expect(screen.queryByText(/1 Hero Point at the start/)).toBeNull();
    // A pool the reader was not sent is not drawn as full.
    expect(screen.queryByRole("img", { name: /^Hero Points/ })).toBeNull();
    // What they were sent is still there.
    expect(screen.getByRole("img", { name: "Dying, 0 of 4" })).toBeInTheDocument();
  });

  it("says so in one line when nothing is shared, and offers no tab", async () => {
    const { sheet, definition } = ossian({ access: MEMBER });
    const everything = [...makeModel(sheet, definition).specs.keys()];
    serve({
      with: {
        definition,
        sheet: { ...sheet, data: {}, values: {}, derivations: {}, resources: {}, entries: [], absent: [], withheld: everything },
      },
    });
    open();
    expect(await screen.findByText("Nothing on this sheet is shared with you.")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Pages of the sheet" })).toBeNull();
    expect(screen.queryByRole("heading", { level: 2 })).toBeNull();
  });

  it("changes nothing for a reader who is sent everything", async () => {
    serve({ with: ossian() });
    open();
    await screen.findByRole("group", { name: "Hit Points" });
    expect(headings()).toContain("Attribute Modifiers");
    expect(headings()).toContain("Skills");
    expect(screen.getAllByText(/Hero Points/).length).toBeGreaterThan(0);
  });

  it("still draws a pool that is visible and has no kept value, as full", async () => {
    const { sheet, definition } = ossian({ access: MEMBER });
    const resources = Object.fromEntries(Object.entries(sheet.resources).filter(([k]) => k !== "hero"));
    serve({ with: { definition, sheet: { ...sheet, resources, withheld: [] } } });
    open();
    expect(await screen.findByRole("img", { name: "Hero Points, 3 of 3" })).toBeInTheDocument();
  });
});

/* ── Not the reader's to change ───────────────────────────────────────────── */

describe("a sheet that is not the reader's to edit (IS-408)", () => {
  it("draws what the reader may see, with no banner about whose it is (D295)", async () => {
    serve({ with: ossian({ access: MEMBER }), entry: { can_edit: false } });
    open();
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
    expect(screen.queryByText(/You can read what the party sees/)).toBeNull();
    expect(screen.queryByText("Priya’s sheet")).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit the sheet" })).toBeNull();
  });

  it("says nothing of it for a creature's either", async () => {
    serve({
      entry: { entry_type: "npc", title: "Odile Marsh", sheet: { ...ENTRY.sheet, entity_kind: "creature" } },
      with: buildSheet("pf2e", "odile-marsh-block", { changes: { access: MEMBER } }),
    });
    open();
    await screen.findByRole("heading", { name: "Defenses" });
    expect(screen.queryByText(/You can read what the party sees/)).toBeNull();
  });

  it("says nothing of the kind to a reader who may edit it", async () => {
    serve({ with: ossian() });
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    expect(screen.queryByText(/You can read what the party sees/)).toBeNull();
  });
});

/* ── Pathfinder 2e: Wren, spells by rank ──────────────────────────────────── */

describe("Wren Halloway, Spells (IS-412, read)", () => {
  beforeEach(() => {
    serve({
      entry: { title: "Wren Halloway" },
      with: buildSheet("pf2e", "wren-halloway-druid-spells"),
      members: [],
    });
  });

  it("adds a Spells page for a caster", async () => {
    open();
    const nav = await screen.findByRole("navigation", { name: "Pages of the sheet" });
    expect(within(nav).getByRole("link", { name: "Spells" })).toBeInTheDocument();
  });

  it("draws each rank with 'n of m slots left' and marks what is expended", async () => {
    serve({ entry: { title: "Wren Halloway" }, with: buildSheet("pf2e", "wren-halloway-druid-spells", { changes: { access: MEMBER } }), members: [] });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    const rank3 = await cardOf("Rank 3");
    expect(rank3).toHaveTextContent("1 of 2 slots left");
    expect(within(rank3).getByText("Lightning Bolt").closest("li")).toHaveTextContent("expended");
    expect(within(rank3).getByText("Heal").closest("li")).not.toHaveTextContent("expended");
    // Every spell of a prepared caster is prepared, so no row says so.
    expect(rank3).not.toHaveTextContent("prepared");
    expect(screen.getByRole("heading", { name: /Rank 2/ }).closest(".csg")).toHaveTextContent("2 of 3 slots left");
    // A reader who does not play Wren casts nothing from here.
    expect(screen.queryByRole("button", { name: /cast/i })).toBeNull();
  });

  it("draws cantrips and the focus pool", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    const cantrips = await cardOf("Cantrips");
    for (const name of ["Electric Arc", "Guidance", "Stabilize"]) expect(within(cantrips).getByText(name)).toBeInTheDocument();
    expect(cantrips).toHaveTextContent("Cantrip rank: 3");
    expect(cantrips).not.toHaveTextContent("prepared");
    const focus = screen.getByRole("heading", { name: "Focus Spells" }).closest(".csg");
    expect(within(focus).getByRole("group", { name: "Focus Points" })).toHaveTextContent("1");
    expect(within(focus).getByRole("group", { name: "Focus Points" })).toHaveTextContent("/ 2");
    expect(focus).toHaveTextContent("Tempest Surge");
  });

  it("names the tradition and the spell DC and attack", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    const casting = await cardOf("Magical Tradition");
    expect(casting).toHaveTextContent("Primal");
    expect(casting).toHaveTextContent("Prepared");
    expect(within(card("Spell Statistics")).getByRole("group", { name: /Spell DC/i })).toBeInTheDocument();
  });
});

/* ── Frightened: what a condition does to a figure (IS-413, read) ─────────── */

describe("a condition on the sheet", () => {
  it("shows the status penalty among the terms of the figure it changes", async () => {
    serve({ with: buildSheet("pf2e", "ossian-vale-frightened-off-guard") });
    open();
    const reflex = crow(await cardOf("Saving Throws"), "Reflex");
    expect(await terms(reflex)).toMatch(/Frightened/);
    const box = card("Armor Class");
    await userEvent.click(within(box).getByRole("button", { name: /Armor Class, how it.s worked out/ }));
    expect(box.querySelector(".pp-terms").textContent).toMatch(/circumstance|Off-guard/i);
  });
});

/* ── D&D 5e: Tam Ridley, the same page from another definition (D76) ──────── */

describe("Tam Ridley, D&D 5e", () => {
  beforeEach(() => {
    serve({
      entry: { title: "Tam Ridley", sheet: { ...ENTRY.sheet, system_key: "dnd5e", system_short_name: "D&D 5e" } },
      with: tam(),
      members: [{ user_id: "u-tomas", display_name: "Tomás", characters: [{ id: "c-2", name: "Tam Ridley", lore_entry_id: "entry-1" }] }],
    });
  });

  it("names them from the entries the sheet holds", async () => {
    open();
    await cardOf("Strength");
    expect(screen.getByRole("heading", { level: 1, name: "Tam Ridley" })).toBeInTheDocument();
    expect(
      await screen.findByText("Fighter (Champion) · Human · Soldier · Level 3, 900/2,700 XP · Medium · Neutral Good · played by Tomás"),
    ).toBeInTheDocument();
  });

  it("draws each ability in a card of its own: score, modifier and save, with its skills", async () => {
    open();
    // The 2024 sheet's card: the modifier in its circle, the score in its tab.
    const str = await cardOf("Strength");
    expect(str.querySelector(".pp-ms__mod")).toHaveTextContent("+3");
    expect(str.querySelector(".pp-ms__score")).toHaveTextContent("16");
    // The proficiency is the circle on the save's own row, not a row of its own.
    const save = (scope) => within(scope).getByText("Saving Throw").closest("li");
    expect(save(str)).toHaveTextContent("+5");
    expect(within(save(str)).getByRole("img", { name: "Proficient" })).toBeInTheDocument();
    expect(str).toHaveTextContent("Athletics");
    const dex = card("Dexterity");
    expect(dex.querySelector(".pp-ms__mod")).toHaveTextContent("+1");
    expect(within(save(dex)).getByRole("img", { name: "Not proficient" })).toBeInTheDocument();
    expect(dex).toHaveTextContent("Stealth");
    const cha = card("Charisma");
    expect(cha.querySelector(".pp-ms__mod")).toHaveTextContent("−1");
    expect(cha.querySelector(".pp-ms__score")).toHaveTextContent("8");
  });

  it("lays page one out like the 2024 sheet: the abilities in two columns down the left, the boxes and lists on the right", async () => {
    open();
    await cardOf("Strength");
    const cell = (name) => card(name).closest(".cs__cell").style.gridColumn;
    for (const name of ["Proficiency Bonus", "Strength", "Dexterity", "Constitution", "Heroic Inspiration"]) expect(cell(name)).toBe("1 / span 3");
    for (const name of ["Intelligence", "Wisdom", "Charisma"]) expect(cell(name)).toBe("4 / span 3");
    for (const name of ["Initiative, Speed, Size & Passive Perception", "Weapons & Damage Cantrips"]) expect(cell(name)).toBe("7 / span 6");
    expect(cell("Equipment Training & Proficiencies")).toBe("1 / span 6");
    expect(cell("Feats")).toBe("10 / span 3");
  });

  it("draws armor class, hit points, hit dice and death saves", async () => {
    open();
    // The shield-shaped box, with its Shield diamond filled: the shield is held.
    const ac = await cardOf("Armor Class");
    expect(ac.querySelector(".pp-shield__frame")).toHaveTextContent("18");
    expect(ac.querySelector(".pp-dia")).toHaveClass("pp-dia--on");
    // Current, and Temp and Max beside it.
    const hp = card("Hit Points");
    expect(hp.querySelector(".pp-pool__cur")).toHaveTextContent("24");
    // Temp is a box to type in for this reader (the sheet's owner); Max is the server's.
    expect(within(hp).getByLabelText("Temporary hit points")).toHaveValue(0);
    expect(hp.querySelector(".pp-pool__side")).toHaveTextContent(/Temp\s*31\s*Max/);
    // Spent and Max: two of three dice left is one spent.
    const dice = card("Hit Dice").querySelectorAll(".pp-ln");
    expect(dice[0]).toHaveTextContent("1");
    expect(dice[1]).toHaveTextContent(/^3/);
    expect(within(card("Death Saves")).getByLabelText("Death save successes, 0 of 3")).toBeInTheDocument();
    expect(within(card("Proficiency Bonus")).getByRole("group", { name: "Proficiency Bonus" })).toHaveTextContent("+2");
  });

  it("says each term's figure once, not in the label and again beside it", async () => {
    open();
    // A paper box: the figure, and what it is made of behind it.
    const box = async (scope, name) => {
      const group = within(scope).getByRole("group", { name });
      await userEvent.click(within(group).getByRole("button", { name: /how it.s worked out/i }));
      return group.querySelector(".bx__terms")?.textContent ?? "";
    };
    const acCard = await cardOf("Armor Class");
    await userEvent.click(within(acCard).getByRole("button", { name: /how it.s worked out/i }));
    const ac = acCard.querySelector(".pp-terms")?.textContent ?? "";
    expect(ac).toContain("Chain mail 16");
    expect(ac).toContain("Shield 2");
    expect(ac).not.toMatch(/16\s*16|2\s*2\b/);
    const said = await box(card("Initiative, Speed, Size & Passive Perception"), "Initiative");
    expect(said).toContain("Dex 1");
    expect(said).not.toMatch(/Dex 1\s*1/);
  });

  it("draws each skill under its ability, and the passive score in the strip", async () => {
    open();
    const str = await cardOf("Strength");
    expect(within(str).getByText("Athletics").closest("li")).toHaveTextContent("+5");
    expect(card("Wisdom")).toHaveTextContent("Perception");
    expect(within(card("Initiative, Speed, Size & Passive Perception")).getByRole("group", { name: "Passive Perception" })).toHaveTextContent("11");
  });

  it("offers Character, Spells & gear and Notes", async () => {
    open();
    const nav = await screen.findByRole("navigation", { name: "Pages of the sheet" });
    expect(within(nav).getAllByRole("link").map((l) => l.textContent)).toEqual(["Character", "Spells & gear", "Notes"]);
  });

  it("draws the weapons on the first page, and the inventory on the second", async () => {
    open();
    const attacks = await screen.findByRole("table", { name: "Weapon attacks" });
    expect(within(attacks).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Name", "Attack", "Damage"]);
    expect(within(attacks).getByText("Longsword").closest("tr")).toHaveTextContent("+5");
    expect(within(attacks).getByText("Longsword").closest("tr")).toHaveTextContent("1d8+3 Slashing");
    expect(within(attacks).getByText("Longsword").closest("tr").textContent).not.toMatch(/Str 3\s*3|Prof 2\s*2/);
  });

  it("draws the inventory, coins and attunement on the second page", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    expect(await cardOf("Equipment")).toBeInTheDocument();
    expect(card("Coins")).toBeInTheDocument();
    // Attunement: a line per slot (three), a diamond each, none attuned yet.
    const attune = card("Magic Item Attunement");
    expect(attune.querySelectorAll(".pp-attune__line")).toHaveLength(3);
    expect(within(attune).getAllByRole("img", { name: "free" })).toHaveLength(3);
  });

  it("puts the licence notice at the foot, with the game's reminders (IS-434)", async () => {
    open();
    // The reminders sit in a closed <details>; the attribution stays outside it.
    const reminders = await screen.findByRole("region", { name: "Reminders", hidden: true });
    expect(reminders).toHaveTextContent("Proficiency Bonus.");
    expect(reminders).toHaveTextContent("+2 at levels 1–4");
    expect(screen.getByText(/System Reference Document 5\.2\.1/)).toBeInTheDocument();
  });

  it("keeps the rules footer closed until it is opened, the attribution outside it", async () => {
    open();
    const summary = await screen.findByText("Rules on this sheet");
    const details = summary.closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(details).toContainElement(screen.getByRole("region", { name: "Reminders", hidden: true }));
    expect(details).not.toContainElement(screen.getByText(/System Reference Document 5\.2\.1/));
    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
  });

  it("has no roll buttons (D85)", async () => {
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    for (const b of screen.queryAllByRole("button")) {
      expect(b.textContent + (b.getAttribute("aria-label") ?? "")).not.toMatch(/\broll/i);
    }
  });
});

describe("a 5e caster's spells, by level", () => {
  it("draws each level with its slots, and the cantrips and spells the sheet holds", async () => {
    serve({
      entry: { title: "Sister Ines", sheet: { ...ENTRY.sheet, system_key: "dnd5e", system_short_name: "D&D 5e" } },
      with: buildSheet("dnd5e", "cleric-level-5-full-caster"),
      members: [],
    });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    // Spell Slots as the 2024 sheet prints them: a total and a diamond per
    // slot, filled when spent.
    const slots = await cardOf("Spell Slots");
    const row = (n) => within(slots).getByText(`Level ${n}`).closest(".pp-slots__row");
    expect(row(1)).toHaveTextContent("4");
    expect(row(1).querySelectorAll(".pp-dia")).toHaveLength(4);
    expect(row(1).querySelectorAll(".pp-dia--on")).toHaveLength(2);
    expect(row(3).querySelectorAll(".pp-dia")).toHaveLength(2);
    expect(row(3).querySelectorAll(".pp-dia--on")).toHaveLength(0);
    // One table of cantrips and spells, by level: cantrips are level 0.
    const table = card("Cantrips & Prepared Spells");
    const flame = within(table).getByRole("rowheader", { name: "Sacred Flame" }).closest("tr");
    expect(flame.querySelector("td")).toHaveTextContent("0");
    expect(within(table).getByRole("rowheader", { name: "Cure Wounds" })).toBeInTheDocument();
  });
});

/* ── Where the page is, for the Contents and the crumb ────────────────────── */

describe("declaring its place to the frame", () => {
  it("names its pages and the one on screen, for the Contents to hang under the person", async () => {
    serve({ with: ossian() });
    function Probe() {
      const place = useActiveSheet();
      return <output data-testid="place">{place ? [place.group, place.title, place.page, place.pages.map((p) => p.label).join(",")].join("|") : "none"}</output>;
    }
    render(
      <CampaignProvider>
        <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities"]}>
          <Routes>
            <Route
              path="/campaigns/:id/wiki/:entryId/sheet"
              element={
                <>
                  <SheetPage />
                  <Probe />
                </>
              }
            />
          </Routes>
        </MemoryRouter>
      </CampaignProvider>,
    );
    await waitFor(() =>
      expect(screen.getByTestId("place")).toHaveTextContent("People|Ossian Vale|abilities|Character,Feats & inventory,Notes & actions"),
    );
  });
});
/* ── The generic sheet (IS-425, read) ─────────────────────────────────────── */

describe("the generic sheet", () => {
  beforeEach(() => {
    serve({
      entry: { title: "Vasko", sheet: { ...ENTRY.sheet, system_key: "generic", system_short_name: "Generic" } },
      with: buildSheet("generic", "character-rows"),
      members: [],
    });
  });

  it("draws attributes, resources, tags, inventory and formulas as text", async () => {
    open();
    const attributes = await cardOf("Attributes");
    expect(attributes).toHaveTextContent(/\d/);
    const resources = screen.getByRole("heading", { name: /Resources/ }).closest(".csg");
    expect(within(resources).getAllByRole("group").length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { name: /Inventory/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Formulas/ })).toBeInTheDocument();
    expect(document.querySelectorAll("code").length).toBeGreaterThan(0);
  });

  it("has one page, so no strip of pages", async () => {
    open();
    await screen.findByRole("heading", { name: "Attributes" });
    expect(screen.queryByRole("navigation", { name: "Pages of the sheet" })).toBeNull();
  });
});

/* ── The states (IS-404, IS-426) ──────────────────────────────────────────── */

describe("loading, wouldn’t load", () => {
  it("says it is loading, then draws the sheet", async () => {
    serve({ with: ossian() });
    open();
    expect(screen.getByText("Loading the sheet…")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
    expect(screen.queryByText("Loading the sheet…")).toBeNull();
  });

  it("keeps the title and the way back when the sheet wouldn’t load, and Try again works", async () => {
    serve({ with: ossian() });
    sheets.fetchSheet.mockRejectedValueOnce(new Error("boom"));
    open();
    expect(await screen.findByText("The sheet wouldn’t load")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Ossian Vale" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the page" })).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-1");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
    expect(screen.queryByText("The sheet wouldn’t load")).toBeNull();
  });

  it("says the same when the page itself wouldn’t load", async () => {
    serve({ with: ossian() });
    api.fetchLoreEntry.mockReset();
    api.fetchLoreEntry.mockRejectedValueOnce(new Error("boom")).mockResolvedValue({ entry: ENTRY });
    open();
    expect(await screen.findByText("The sheet wouldn’t load")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
  });

  it("says a page that is not shared is not shared, and names nothing of it", async () => {
    api.fetchLoreEntry.mockRejectedValue(Object.assign(new Error("no"), { status: 403 }));
    open();
    expect(await screen.findByRole("heading", { name: "This page isn't shared with you" })).toBeInTheDocument();
  });
});

describe("a kind with no sheet (IS-426)", () => {
  it("says a settlement has none, and that a person or a creature does", async () => {
    serve({ entry: { entry_type: "settlement", title: "Kettlebridge", sheet: null } });
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Kettlebridge" })).toBeInTheDocument();
    expect(screen.getByText(/A settlement has no sheet: a person or a creature does\./)).toBeInTheDocument();
    expect(sheets.fetchSheet).not.toHaveBeenCalled();
  });

  it("says an artifact has none, with the right article", async () => {
    serve({ entry: { entry_type: "artifact", title: "The Ledger", sheet: null } });
    open();
    expect(await screen.findByText(/An artifact has no sheet/)).toBeInTheDocument();
  });

  it("says a person's page has no sheet yet, and offers Make a sheet to the one who plays them", async () => {
    serve({ entry: { sheet: null } });
    open();
    expect(await screen.findByText("This page has no sheet yet.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Make a sheet" })).toBeInTheDocument();
    // There is no sheet, so the label above the title does not end on one.
    expect(document.querySelector(".doc > .label")).toHaveTextContent("The wiki · People · Ossian Vale");
    expect(document.querySelector(".doc > .label")).not.toHaveTextContent("Sheet");
  });

  it("offers nothing to somebody who does not play them and does not run the table", async () => {
    serve({ entry: { sheet: null }, members: [{ user_id: "u-tomas", display_name: "Tomás", characters: [] }] });
    open();
    expect(await screen.findByText("This page has no sheet yet.")).toBeInTheDocument();
    await waitFor(() => expect(api.fetchMembers).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /make a sheet/i })).toBeNull();
  });
});

/* ── Export (IS-428) ──────────────────────────────────────────────────────── */

async function openMore() {
  await userEvent.click(await screen.findByRole("button", { name: "More" }));
}

describe("More: the exports", () => {
  beforeEach(() => serve({ with: ossian() }));

  it("offers the JSON export and Print the sheet under More, and no Foundry actor (D200)", async () => {
    open();
    await openMore();
    const menu = screen.getByRole("menu", { name: "More" });
    const names = within(menu).getAllByRole("menuitem").map((i) => i.textContent);
    expect(names).toContain("Export as Quest Board JSON");
    expect(names).toContain("Print the sheet");
    expect(names.some((n) => /foundry/i.test(n))).toBe(false);
  });

  it("keeps Open the page, Versions, the exports and Make a block… under More, with their conditions", async () => {
    serve({ with: ossian({ access: { ...MEMBER, role: "owner", can_edit: true, can_project: true } }) });
    open();
    await openMore();
    const menu = screen.getByRole("menu", { name: "More" });
    expect(within(menu).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([
      "Open the page",
      "Versions",
      "Export as Quest Board JSON",
      "Print the sheet",
      "Import from Pathbuilder…",
      "Make a block…",
    ]);
  });

  it("offers Import from Pathbuilder only to one who can change a Pathfinder 2e character's sheet (#958)", async () => {
    serve({ with: ossian({ access: MEMBER }) });
    open();
    await openMore();
    expect(screen.queryByRole("menuitem", { name: "Import from Pathbuilder…" })).toBeNull();
  });

  it("offers Import from Pathbuilder beside Make a sheet on a character's page with no sheet (#958)", async () => {
    serve({ entry: { sheet: null } });
    api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player", game_system_ref: { key: "pf2e" } }]);
    open();
    expect(await screen.findByRole("button", { name: "Make a sheet" })).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Import from Pathbuilder…" }));
    expect(screen.getByRole("dialog", { name: "Import from Pathbuilder" })).toBeInTheDocument();
  });

  it("offers no Pathbuilder import on a page with no sheet in a D&D 5e campaign", async () => {
    serve({ entry: { sheet: null } });
    api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player", game_system_ref: { key: "dnd5e" } }]);
    open();
    expect(await screen.findByRole("button", { name: "Make a sheet" })).toBeInTheDocument();
    await waitFor(() => expect(api.fetchCampaigns).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Import from Pathbuilder…" })).toBeNull();
  });

  it("offers a reader only Open the page and the exports: no Versions, no Make a block…", async () => {
    serve({ with: ossian({ access: MEMBER }) });
    open();
    await openMore();
    const menu = screen.getByRole("menu", { name: "More" });
    expect(within(menu).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([
      "Open the page",
      "Export as Quest Board JSON",
      "Print the sheet",
    ]);
  });

  it("keeps Edit and Rest… on the bar, not under More", async () => {
    open();
    expect(await screen.findByRole("button", { name: "Edit the sheet" })).toBeInTheDocument();
    for (const name of ["Versions", "Export the sheet…", "Make a block…", "Open the page"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
      expect(screen.queryByRole("link", { name })).toBeNull();
    }
  });

  it("downloads the Quest Board JSON from the export route", async () => {
    const clicked = [];
    const spy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function click() {
      clicked.push({ href: this.getAttribute("href"), download: this.hasAttribute("download") });
    });
    open();
    await openMore();
    await userEvent.click(screen.getByRole("menuitem", { name: "Export as Quest Board JSON" }));
    expect(clicked).toEqual([{ href: "/api/campaigns/campaign-1/sheets/sheet-ossian-vale-level-6/export?format=questboard", download: true }]);
    spy.mockRestore();
  });

  it("prints every page of the sheet, and goes back to one when the print is over", async () => {
    const print = vi.fn();
    window.print = print;
    open();
    await openMore();
    await userEvent.click(screen.getByRole("menuitem", { name: "Print the sheet" }));
    await waitFor(() => expect(print).toHaveBeenCalledTimes(1));
    expect(document.body).toHaveClass("printing-sheet");
    // Each page under its own heading (a page and its banner box can share a name, "Character").
    const pageHeads = () => [...document.querySelectorAll("h2.cs__pagehead")].map((h) => h.textContent.trim());
    expect(pageHeads()).toEqual(["Character", "Feats & inventory", "Notes & actions"]);
    window.dispatchEvent(new Event("afterprint"));
    await waitFor(() => expect(document.body).not.toHaveClass("printing-sheet"));
    expect(screen.queryByRole("heading", { level: 2, name: "Feats & inventory" })).toBeNull();
  });
});

/* ── A definition with a view of its own ──────────────────────────────────── */

describe("one renderer for every definition", () => {
  it("draws a page whose fields are the pack's own, from views.sheet alone", async () => {
    const definition = {
      sheet: { id: "mothership", system: "generic", entity_kind: "character", version: 1, name: "Mothership", licence: null },
      fields: {
        name: { type: "str", label: "Name" },
        panic: { type: "int", label: "Panic", default: 2 },
        stress: { type: "resource", label: "Stress", max: 20, reset: "long" },
      },
      views: { sheet: [{ page: "Sheet", id: "sheet", groups: [{ title: "Nerves", blocks: [{ field: "panic" }, { field: "stress" }, { text: "Roll it at the table." }] }] }] },
    };
    serve({
      with: buildSheet("generic", "character-rows", {
        definition,
        evaluated: false,
        changes: { values: { panic: 2 }, data: { name: "Vasko" }, resources: { stress: { current: 4 } } },
      }),
    });
    open();
    const nerves = await cardOf("Nerves");
    expect(nerves).toHaveTextContent("Panic: 2");
    expect(within(nerves).getByRole("group", { name: "Stress" })).toHaveTextContent("4");
    expect(nerves).toHaveTextContent("Roll it at the table.");
  });
});

/* ── The header's line, alone ─────────────────────────────────────────────── */

describe("identityLine", () => {
  it("leaves out what the definition does not have, and says nothing of a player who is not known", () => {
    const sheet = buildSheetOut("pf2e", "level-1-fighter-typed-by-hand");
    const line = identityLine(makeModel(sheet, loadDefinition("pf2e/character")), null);
    expect(line).toMatch(/^Fighter/);
    expect(line).not.toMatch(/played by/);
  });
});

/* ── Render-check fixes ───────────────────────────────────────────────────── */

describe("the page's own frame", () => {
  it("does not carry `sheet`, the phone Contents' bottom-sheet class, and is not laid over the chrome", async () => {
    serve({ with: ossian() });
    const { container } = open();
    await screen.findByRole("heading", { name: "Hit Points" });
    const root = container.querySelector(".doc");
    expect(root).not.toHaveClass("sheet");
    expect(root).toHaveClass("charsheet");
    expect(container.querySelector(".sheet")).toBeNull();
  });

  it("labels the page 'The wiki · People · Ossian Vale · Sheet', and puts the actions on the bar under the title", async () => {
    serve({ with: ossian() });
    const { container } = open();
    await screen.findByRole("heading", { name: "Hit Points" });
    const h1 = screen.getByRole("heading", { level: 1, name: "Ossian Vale" });
    expect(container.querySelector(".doc > .label")).toHaveTextContent("The wiki · People · Ossian Vale · Sheet");
    // The title's row has the name; the bar under it has the save line and the actions.
    const bar = container.querySelector(".cs__bar");
    expect(bar).not.toBeNull();
    expect(within(bar).getByRole("button", { name: "More" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Edit the sheet" })).toBeInTheDocument();
    expect(h1.parentElement).not.toContainElement(bar);
  });

  it("tells the frame where it is before the sheet has arrived", async () => {
    serve({ with: ossian() });
    sheets.fetchSheet.mockReturnValue(new Promise(() => {}));
    function Probe() {
      const place = useActiveSheet();
      return <output data-testid="place">{place ? `${place.group}|${place.title}|${place.pages.length}` : "none"}</output>;
    }
    render(
      <CampaignProvider>
        <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/sheet"]}>
          <Routes>
            <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<><SheetPage /><Probe /></>} />
          </Routes>
        </MemoryRouter>
      </CampaignProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("place")).toHaveTextContent("People|Ossian Vale|0"));
    expect(screen.getByText("Loading the sheet…")).toBeInTheDocument();
  });
});

describe("a private group's pill", () => {
  const mine = (role) =>
    ossian({
      data: { ...ossian().sheet.data, "notes.private": "Owes the Survey Office 30 gp." },
      access: { ...MEMBER, role, can_edit: true, can_edit_visibility: true },
    });

  it("says 'Just you and the GM' to its owner, and says the label once", async () => {
    serve({ with: mine("owner") });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const priv = await cardOf("Notes");
    expect(priv).toHaveClass("csg--gm");
    expect(priv).toHaveTextContent("Who can see it: Just you and the GM");
    expect(priv.textContent.match(/Notes/g)).toHaveLength(1);
    expect(priv).toHaveTextContent("Owes the Survey Office 30 gp.");
  });

  it("uses the player's short name, not the whole one, as the drawing does", async () => {
    const members = [
      { user_id: "u-priya", display_name: "Priya Raghunathan", characters: [{ id: "c-1", name: "Ossian Vale", lore_entry_id: "entry-1" }] },
    ];
    serve({ with: mine("gm"), members });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const priv = await cardOf("Notes");
    expect(priv).toHaveTextContent("Who can see it: Just Priya and the GM");
    expect(priv).not.toHaveTextContent("Raghunathan");
  });

  it("says the same when the server names them in the audience it kept", async () => {
    const said = {
      kind: "mine",
      user: { user_id: "u-tomas", name: "Tomás Rivera" },
      people: [],
      gms: [{ user_id: "u-dana", name: "Dana Whitlock" }],
    };
    serve({ with: { ...mine("gm"), sheet: { ...mine("gm").sheet, visibility: { "*": said } } } });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const priv = await cardOf("Notes");
    expect(priv).toHaveTextContent("Who can see it: Tomás and the GM");
    expect(priv).not.toHaveTextContent("Rivera");
  });

  it("says 'Just Priya and the GM' to the GM, never naming a GM", async () => {
    serve({ with: mine("gm") });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const priv = await cardOf("Notes");
    expect(priv).toHaveTextContent("Just Priya and the GM");
    expect(priv).not.toHaveTextContent(/Dana/);
  });
});

describe("Actions with none of the character's own", () => {
  it("draws no table, keeps the basic actions fold, and no empty band", async () => {
    const base = ossian();
    serve({
      with: ossian({
        values: { ...base.sheet.values, "actions_from.feats": [], "actions_from.items": [], "actions_from.features": [] },
      }),
    });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const actions = await cardOf("Actions and Activities");
    expect(within(actions).queryByRole("table", { name: "Actions and Activities" })).toBeNull();
    expect(within(actions).getByText("Basic actions", { selector: "summary" })).toBeInTheDocument();
    // The free actions and reactions have none, and no fold of their own: an
    // empty box, as any empty list on a paper page, with no table in it.
    const free = card("Free Actions and Reactions");
    expect(free).toHaveTextContent("None yet");
    expect(within(free).queryByRole("table")).toBeNull();
    expect(within(free).queryByText("Basic actions")).toBeNull();
  });
});

describe("the Export menu and the tables", () => {
  beforeEach(() => serve({ with: ossian() }));

  it("uses the library's menu list, so the items have padding, hover and focus", async () => {
    open();
    await openMore();
    const item = screen.getByRole("menuitem", { name: "Export as Quest Board JSON" });
    expect(item.closest("ul.menu__list")).not.toBeNull();
  });

  it("makes each table that scrolls sideways a focusable, named region", async () => {
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    const region = await screen.findByRole("region", { name: "Held Items" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveClass("scroll-x");
  });

  it("leaves the parts that are nothing out of a derivation", async () => {
    open();
    const table = await screen.findByRole("table", { name: "Strikes" });
    const shortbow = within(table).getByText("Shortbow").closest("tr");
    expect(shortbow).toHaveTextContent("Prof 8 (Trained)");
    expect(shortbow).not.toHaveTextContent(/Item 0|Clumsy or enfeebled 0/);
  });

  it("styles .rem in the kit's base, so the wiki article, the table card and Resource get it too", () => {
    const here = dirname(fileURLToPath(import.meta.url));
    const base = readFileSync(join(here, "../../ui/base.css"), "utf-8");
    const sheet = readFileSync(join(here, "Sheet.css"), "utf-8");
    expect(base).toMatch(/\n\.rem \{\s*font-size: var\(--step--1\)/);
    expect(sheet).not.toMatch(/\.charsheet \.rem \{/);
  });

  it("hides the header controls and the save line on paper, where the actions are now (the title's row)", () => {
    const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "Sheet.css"), "utf-8");
    const print = css.slice(css.indexOf("@media print"));
    // The @media block ends at the first closing brace that starts a line.
    const rule = print.slice(0, print.indexOf("\n}\n"));
    expect(rule).toMatch(/\.charsheet \.cs__acts,/);
    expect(rule).toMatch(/\.charsheet \.cs__titlerow \.save,/);
    expect(rule).toMatch(/\.cs__pages \{\s*display: none !important/);
    // The old selector needed the actions to sit in the header meta, which they no longer do.
    expect(rule).not.toMatch(/\.doc__meta \.cs__acts/);
  });

  it("hangs Print off the Export menu: the class, every page, and the chrome's own rules", async () => {
    const print = vi.fn();
    window.print = print;
    open();
    await openMore();
    await userEvent.click(screen.getByRole("menuitem", { name: "Print the sheet" }));
    await waitFor(() => expect(print).toHaveBeenCalled());
    expect(document.body).toHaveClass("printing-sheet");
    expect([...document.querySelectorAll("h2.cs__pagehead")].map((h) => h.textContent.trim())).toEqual([
      "Character",
      "Feats & inventory",
      "Notes & actions",
    ]);
    window.dispatchEvent(new Event("afterprint"));
    await waitFor(() => expect(document.body).not.toHaveClass("printing-sheet"));
  });
});

/* ── Make a block (lane 11 PR 12, IS-421) ─────────────────────────────────── */

describe("Make a block (IS-421)", () => {
  it("offers the GM a block made from the character, and opens the page it made", async () => {
    serve({ with: ossian() });
    sheets.projectSheet.mockResolvedValue({ lore_entry_id: "entry-new", sheet_id: "sheet-new" });
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/sheet"]}>
        <Routes>
          <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
          <Route path="/campaigns/:id/wiki/:entryId" element={<p>The new page</p>} />
        </Routes>
      </MemoryRouter>,
    );
    await user.click(await screen.findByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "Make a block…" }));
    const dialog = screen.getByRole("dialog", { name: "Make a block from Ossian Vale" });
    expect(within(dialog).getByText(/level 6, AC 23, HP 68/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Make the block" }));
    expect(await screen.findByText("The new page")).toBeInTheDocument();
    expect(sheets.projectSheet).toHaveBeenCalledWith("campaign-1", expect.any(String), "Ossian Vale");
  });

  it("is the GM's alone", async () => {
    serve({ with: ossian({ access: MEMBER }) });
    open();
    await screen.findByRole("heading", { level: 1, name: "Ossian Vale" });
    await openMore();
    expect(screen.queryByRole("menuitem", { name: "Make a block…" })).not.toBeInTheDocument();
  });
});

/* ── Level n is waiting (lane 11 PR 16, IS-437, D204) ─────────────────────── */

describe("The header's level (IS-437)", () => {
  const ADV = { mode: "xp", xp_current: 1000, xp_next: 1000, level: 6, next_level: 7, max_level: 20, level_waiting: true };

  beforeEach(() => localStorage.clear());

  it("says Level 7 is waiting to the player once the XP awards reach it", async () => {
    serve({ with: ossian({ advancement: ADV, access: { ...MEMBER, role: "owner", can_edit: true, can_level: true } }) });
    open();
    expect(await screen.findByText("Level 7 is waiting")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Level up" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1/sheet/level-up",
    );
    expect(screen.getByRole("button", { name: "Don’t approve yet" })).toBeInTheDocument();
  });

  it("offers a player who can't level nothing, and a milestone campaign's line no XP", async () => {
    serve({ with: ossian({ advancement: { ...ADV, mode: "milestone", level_waiting: false }, access: MEMBER }) });
    open();
    expect(
      await screen.findByText("Rogue (Thief) · Human (Versatile) · Sailor · Level 6 · Medium · played by Priya"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Level up" })).toBeNull();
  });

  /* A milestone campaign's GM hands the level over (D255, #1007). */
  const MILESTONE = { ...ADV, mode: "milestone", xp_current: null, xp_next: null };
  const GM_HERE = { role: "gm", can_edit: true, can_level: true, can_offer_level: true };
  const gmSheet = (waiting) => ossian({ advancement: { ...MILESTONE, level_waiting: waiting }, access: { ...MEMBER, ...GM_HERE } });

  it("lets a milestone campaign's GM hand the level to the player, and take it back", async () => {
    const user = userEvent.setup();
    const before = gmSheet(false);
    const after = gmSheet(true);
    serve({ with: before });
    sheets.offerLevel.mockResolvedValue(after.sheet);
    sheets.takeLevelBack.mockResolvedValue(before.sheet);
    open();

    const let_ = await screen.findByRole("button", { name: "Let Priya level up" });
    expect(screen.getByRole("link", { name: "Level up" })).toBeInTheDocument();
    expect(screen.queryByText(/is waiting/)).toBeNull();
    await user.click(let_);
    expect(sheets.offerLevel).toHaveBeenCalledWith("campaign-1", before.sheet.id);

    // The server's answer is the sheet: the header says who it is waiting for.
    expect(await screen.findByText("Level 7 is waiting for Priya")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Let Priya level up" })).toBeNull();
    expect(screen.getByRole("link", { name: "Level up" })).toBeInTheDocument();
    // The header says it, and that is all (D20): it is not a save, and the save line stays empty.
    expect(document.getElementById("cs-save")).toBeEmptyDOMElement();

    await user.click(screen.getByRole("button", { name: "Take it back" }));
    expect(sheets.takeLevelBack).toHaveBeenCalledWith("campaign-1", before.sheet.id);
    expect(await screen.findByRole("button", { name: "Let Priya level up" })).toBeInTheDocument();
    expect(screen.queryByText(/is waiting/)).toBeNull();
  });

  it("says so when the level could not be handed over, and leaves the header as it was", async () => {
    const user = userEvent.setup();
    serve({ with: gmSheet(false) });
    sheets.offerLevel.mockRejectedValue(Object.assign(new Error("Nobody plays this character yet."), { status: 409 }));
    open();
    await user.click(await screen.findByRole("button", { name: "Let Priya level up" }));
    expect(await screen.findByText("Nobody plays this character yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Let Priya level up" })).toBeInTheDocument();
    const dismiss = screen.getByRole("button", { name: "Dismiss" });
    expect(dismiss).toHaveClass("btn");
    await user.click(dismiss);
    expect(screen.queryByText("Nobody plays this character yet.")).toBeNull();
  });

  it("says Level 7 is waiting to a milestone campaign's player once the GM has said so", async () => {
    serve({
      with: ossian({
        advancement: MILESTONE,
        access: { ...MEMBER, role: "owner", can_edit: true, can_level: true, can_offer_level: false },
      }),
    });
    open();
    // The same cue an XP campaign's player gets, and none of the GM's.
    expect(await screen.findByText("Level 7 is waiting")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Level up" })).toHaveClass("btn--primary");
    // One primary at a time: Edit steps back while Level up is the thing to do.
    expect(screen.getByRole("button", { name: "Edit the sheet" })).not.toHaveClass("btn--primary");
    expect(screen.getByRole("button", { name: "Don’t approve yet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take it back" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Let / })).toBeNull();
  });
});

/* ── Changing who plays them (#1121) ──────────────────────────────────────── */

describe("who plays them, for a GM", () => {
  const asRole = (role) => api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: role }]);

  it("is a link to Members & characters", async () => {
    serve({ with: ossian() });
    asRole("gm");
    open();
    const link = await screen.findByRole("link", { name: "played by Priya" });
    expect(link).toHaveAttribute("href", "/campaigns/campaign-1/members");
    expect(screen.getByText(/Level 6, 340\/1,000 XP · Medium/)).toBeInTheDocument();
  });

  it("offers to choose when nobody plays them", async () => {
    serve({ with: ossian(), members: [] });
    asRole("gm");
    open();
    const link = await screen.findByRole("link", { name: "Choose who plays them" });
    expect(link).toHaveAttribute("href", "/campaigns/campaign-1/members");
  });

  it("is plain text for a player, with no link to choose", async () => {
    serve({ with: ossian() });
    asRole("player");
    open();
    expect(await screen.findByText(/· Medium · played by Priya$/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /played by|Choose who plays/ })).toBeNull();
  });
});

/* ── A sheet saved for another system (#958, IS-424) ──────────────────────── */

describe("a sheet saved for another game", () => {
  const OTHER = { campaign_system: { id: "sys-pf2e", key: "pf2e", short_name: "PF2e" } };
  const OFFER = {
    offered: true,
    ai_configured: true,
    detail: null,
    from: { key: "dnd5e", short_name: "D&D 5e" },
    to: { key: "pf2e", short_name: "PF2e" },
  };

  beforeEach(() => {
    window.localStorage.clear();
    sheets.fetchSheetConvertOffer.mockResolvedValue(OFFER);
  });

  it("says so, and offers to convert it or keep it as it is", async () => {
    serve({ with: tam({ other_system: OTHER }) });
    open();
    expect(await screen.findByText("This sheet is for D&D 5e")).toBeInTheDocument();
    expect(sheets.fetchSheetConvertOffer).toHaveBeenCalledWith("campaign-1", "entry-1");
    expect(screen.getByRole("button", { name: "Convert into PF2e, as a draft" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep it as it is" }));
    expect(screen.queryByText("This sheet is for D&D 5e")).toBeNull();
    // Kept as it is, the sheet reads as ever, and the menu still has the way to convert.
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.getByRole("menuitem", { name: "Convert into PF2e…" })).toBeInTheDocument();
  });

  it("says nothing for a sheet of the campaign's own system, and asks no one", async () => {
    serve({ with: tam({ other_system: null }) });
    open();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(/This sheet is for/)).toBeNull();
    expect(sheets.fetchSheetConvertOffer).not.toHaveBeenCalled();
  });

  it("offers nothing when the server says it is not offered", async () => {
    sheets.fetchSheetConvertOffer.mockResolvedValue({ ...OFFER, offered: false, reason: "no_target" });
    serve({ with: tam({ other_system: OTHER }) });
    open();
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(sheets.fetchSheetConvertOffer).toHaveBeenCalled());
    expect(screen.queryByText(/This sheet is for/)).toBeNull();
  });
});

describe("a 5e sheet's rules edition (#1513)", () => {
  const withEditions = () => {
    const fixture = tam();
    const definition = structuredClone(fixture.definition);
    definition.views.sheet = [{ page: "Plain", id: "plain", groups: [{ title: "Plain card", blocks: [{ field: "speed" }] }] }];
    definition.views.sheet_editions = {
      2014: [{ page: "Old", id: "old", groups: [{ title: "Edition 2014 card", blocks: [{ field: "speed" }] }] }],
    };
    return { ...fixture, definition };
  };
  const campaigns = (rules) =>
    api.fetchCampaigns.mockResolvedValue([
      { id: "campaign-1", my_role: "player", game_system_ref: { key: "dnd5e" }, ...(rules ? { dnd5e_rules: rules } : {}) },
    ]);

  it("draws the 2014 pages when the campaign plays the 2014 rules", async () => {
    serve({ with: withEditions() });
    campaigns("2014");
    open();
    expect(await screen.findByRole("heading", { name: "Edition 2014 card" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Plain card" })).toBeNull();
  });

  it("falls back to the sheet view for an edition the definition has no pages for", async () => {
    serve({ with: withEditions() });
    campaigns("2024");
    open();
    expect(await screen.findByRole("heading", { name: "Plain card" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Edition 2014 card" })).toBeNull();
  });
});
