/**
 * Fill it in in the wiki editor (#1328, D327 to D329; lane 6k): the dice, Roll
 * the rest, the pages a Save would also make, a name clash, the company
 * template, a player's suggestion, and the errors.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Editor from "./Editor.jsx";
import { ApiError } from "../../api/client.js";
import { applyRolled, saveBody } from "../../wiki/fillRows.js";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreOwners: vi.fn(),
  fetchWikiSettings: vi.fn(),
  fetchWikiTemplates: vi.fn(),
  fetchSuggestedFacts: vi.fn(),
  updateLoreEntry: vi.fn(),
  createLoreEntry: vi.fn(),
  deleteLoreImage: vi.fn(),
}));
const fill = vi.hoisted(() => ({ rollFill: vi.fn(), rollCompany: vi.fn(), saveFill: vi.fn() }));
const maps = vi.hoisted(() => ({ fetchAtlases: vi.fn(), fetchMaps: vi.fn() }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/fill.js", () => fill);
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...maps }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-dana" } }) }));

const FACTS = (type_label, labels, system = "pf2e") => ({
  system,
  system_label: system === "pf2e" ? "Pathfinder 2e" : "Generic",
  type_label,
  suggested: labels.map((l) => (typeof l === "string" ? { label: l } : l)),
});
const NPC_FACTS = FACTS("NPC", [
  "Role",
  "Ancestry",
  "Home",
  "Allegiances",
  "Status",
  { label: "First met", known: { value: "Session 9", source: "sessions" } },
]);
const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Brenna Hask",
  pronouns: null,
  text: "Boatwright.",
  sidebar_fields: [{ id: "f1", label: "Role", value: "Boatwright", audience: { kind: "table" } }],
  timeline_events: [],
  aliases: [],
  audience: { kind: "table" },
  can_edit: true,
  can_edit_relationships: true,
  edit_as: "edit",
  version_id: "v1",
  sections: [],
  unidentified: false,
  image_url: null,
  image_caption: null,
  image_map: null,
  facts: { ...NPC_FACTS, dismissed: [] },
};
const ICKHURST = { entry_type: "settlement", title: "Ickhurst", body: "", facts: [{ label: "Size", value: "Village" }] };
const BRAMS = { entry_type: "business", title: "Bram's Boarding House", body: "", facts: [{ label: "Trade", value: "Inn" }] };
const HOME = (existing = [{ id: "p-kettle", title: "Kettlebridge" }]) => ({
  label: "Home",
  kind: "page",
  new: { key: "n1", ...ICKHURST },
  existing,
});
const ALLEGIANCES = () => ({ label: "Allegiances", kind: "page", new: { key: "n2", ...BRAMS }, existing: [] });

function setup({ entry = {}, path = "/campaigns/campaign-1/wiki/entry-1/edit", role = "gm", facts = {} } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: role }]);
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", role, display_name: "Dana", characters: [] }]);
  api.fetchLoreEntries.mockResolvedValue([]);
  api.fetchLoreOwners.mockResolvedValue([]);
  api.fetchWikiSettings.mockResolvedValue({ viewer_may_create: role === "gm" ? "edit" : "suggest" });
  api.fetchWikiTemplates.mockResolvedValue([]);
  api.fetchSuggestedFacts.mockImplementation((_c, type) =>
    Promise.resolve(facts[type] ?? (type === "business" ? FACTS("Business", ["Owner", "Trade", "Staff", "Location", "Prices"]) : NPC_FACTS)),
  );
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry }, relationships: [], sessions: [], links: [], references: [], mentioned_in: [] });
  maps.fetchAtlases.mockResolvedValue([{ id: "a1" }]);
  maps.fetchMaps.mockResolvedValue([]);
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/new" element={<Editor />} />
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
        <Route path="/campaigns/:id/wiki/:entryId" element={<p>The page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

const facts = () =>
  waitFor(() => {
    const section = screen.getByRole("heading", { name: "The facts" }).closest("section");
    expect(section).not.toBeNull();
    return section;
  });
const valueOf = (s, label) => {
  const row = within(s)
    .getAllByRole("textbox", { name: "Fact" })
    .find((i) => i.value === label)
    .closest("li");
  return within(row).getByRole("textbox", { name: /^Value/ });
};
const user = () => userEvent.setup();
const said = () => document.querySelector("p.sr-only[role=status]");

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
});

describe("Fill it in: the die", () => {
  it("is on each empty rollable fact, named for what it does, and nowhere else", async () => {
    setup();
    const s = await facts();
    expect(within(s).getByRole("button", { name: "Roll Status" })).toBeInTheDocument();
    expect(within(s).getByRole("button", { name: "Roll Home: a new page or one you have" })).toBeInTheDocument();
    expect(within(s).queryByRole("button", { name: "Roll Role" })).toBeNull(); // filled
    expect(within(s).queryByRole("button", { name: "Roll Ancestry" })).toBeNull(); // no table
    expect(within(s).queryByRole("button", { name: "Roll First met" })).toBeNull(); // a known value
  });

  it("is absent, with Roll the rest, where nothing on the page can be rolled", async () => {
    setup({
      entry: { entry_type: "quest", facts: { ...FACTS("Quest", ["Giver", "Reward"]), dismissed: [] }, sidebar_fields: [] },
    });
    const s = await facts();
    expect(within(s).queryByRole("button", { name: /^Roll / })).toBeNull();
    expect(within(s).queryByRole("button", { name: "Roll the rest" })).toBeNull();
  });
});

describe("Fill it in: one fact", () => {
  it("rolls a value, marks it as rolled, announces it, and rolls again", async () => {
    fill.rollFill
      .mockResolvedValueOnce({ facts: [{ label: "Status", kind: "value", value: "Alive" }] })
      .mockResolvedValueOnce({ facts: [{ label: "Status", kind: "value", value: "Missing" }] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll Status" }));
    await waitFor(() => expect(valueOf(s, "Status")).toHaveValue("Alive"));
    expect(fill.rollFill).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ entryType: "npc", fact: "Status", filled: { Role: "Boatwright" }, known: ["First met"] }),
    );
    expect(within(s).getByText("Rolled, not saved yet")).toBeInTheDocument();
    expect(said()).toHaveTextContent("Status: Alive. Rolled, not saved yet");
    expect(within(s).queryByRole("button", { name: "Roll Status" })).toBeNull();
    await user().click(within(s).getByRole("button", { name: "Roll again, Status" }));
    await waitFor(() => expect(valueOf(s, "Status")).toHaveValue("Missing"));
  });

  it("lets typing over a rolled value make it the writer's own", async () => {
    fill.rollFill.mockResolvedValue({ facts: [{ label: "Status", kind: "value", value: "Alive" }] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll Status" }));
    await waitFor(() => expect(valueOf(s, "Status")).toHaveValue("Alive"));
    await user().type(valueOf(s, "Status"), "!");
    expect(within(s).queryByText("Rolled, not saved yet")).toBeNull();
    expect(within(s).queryByRole("button", { name: "Roll again, Status" })).toBeNull();
  });

  it("offers a new page for a link fact, or one you have, and goes back", async () => {
    fill.rollFill.mockResolvedValue({ facts: [HOME()] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll Home: a new page or one you have" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    const choice = within(s).getByRole("listitem", { name: "Roll Home: a new page or one you have" });
    expect(within(choice).getByRole("button", { name: "New: Ickhurst" })).toHaveAttribute("aria-pressed", "true");
    await user().click(within(choice).getByRole("button", { name: "One you have…" }));
    await user().click(within(choice).getByRole("button", { name: "Kettlebridge" }));
    expect(valueOf(s, "Home")).toHaveValue("Kettlebridge");
    expect(within(choice).getByRole("button", { name: "New: Ickhurst" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByText("This will also make")).toBeNull(); // a page the campaign has makes nothing
    await user().click(within(choice).getByRole("button", { name: "New: Ickhurst" }));
    expect(valueOf(s, "Home")).toHaveValue("Ickhurst");
    expect(screen.getByText("This will also make")).toBeInTheDocument();
  });

  it("offers no menu when the campaign has no page to offer", async () => {
    fill.rollFill.mockResolvedValue({ facts: [HOME([])] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll Home: a new page or one you have" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    expect(within(s).queryByRole("button", { name: "One you have…" })).toBeNull();
  });
});

describe("Fill it in: one fact, while its die is rolling", () => {
  it("never goes over a value typed since the press", async () => {
    let answer;
    fill.rollFill.mockReturnValue(new Promise((r) => (answer = r)));
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: /^Roll Status/ }));
    await user().type(valueOf(s, "Status"), "Drowned, probably");
    await act(async () => answer({ facts: [{ label: "Status", kind: "value", value: "Alive" }] }));
    expect(valueOf(s, "Status")).toHaveValue("Drowned, probably");
  });
});

describe("Fill it in: Roll the rest", () => {
  it("sends what is filled and what is known, and fills only the empty ones", async () => {
    fill.rollFill.mockResolvedValue({
      facts: [{ label: "Status", kind: "value", value: "Alive" }, HOME()],
    });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Status")).toHaveValue("Alive"));
    expect(fill.rollFill).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ fact: null, filled: { Role: "Boatwright" }, known: ["First met"] }),
    );
    expect(valueOf(s, "Role")).toHaveValue("Boatwright");
    expect(valueOf(s, "First met")).toHaveValue("");
    expect(valueOf(s, "Home")).toHaveValue("Ickhurst");
  });

  it("never goes over a value typed while the roll was on its way", async () => {
    let answer;
    fill.rollFill.mockReturnValue(new Promise((r) => (answer = r)));
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await user().type(valueOf(s, "Status"), "Dead");
    answer({ facts: [{ label: "Status", kind: "value", value: "Alive" }] });
    await waitFor(() => expect(fill.rollFill).toHaveBeenCalled());
    await waitFor(() => expect(said()).toHaveTextContent("Rolled, not saved yet"));
    expect(valueOf(s, "Status")).toHaveValue("Dead");
  });
});

describe("Fill it in: the pages a Save would also make", () => {
  async function rolled() {
    fill.rollFill.mockResolvedValue({ facts: [HOME(), ALLEGIANCES()] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    return s;
  }

  it("lists each page with its type and the fact it is for, and counts them on Save", async () => {
    await rolled();
    const group = screen.getByRole("group", { name: "This will also make" });
    const items = within(group).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByText("Ickhurst")).toBeInTheDocument();
    expect(within(items[0]).getByText("Settlement · for Home")).toBeInTheDocument();
    expect(within(items[1]).getByText("Business · for Allegiances")).toBeInTheDocument();
    expect(within(group).getByText("Each gets its own values rolled. Their own links stay empty until you fill them in.")).toBeInTheDocument();
    expect(within(group).getByText("Discard leaves nothing behind.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save, and make 2 pages" })).toBeEnabled();
  });

  it("empties the fact on Drop, says 1 page, and brings it back on Keep", async () => {
    const s = await rolled();
    await user().click(screen.getByRole("button", { name: "Drop Bram's Boarding House" }));
    expect(valueOf(s, "Allegiances")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Save, and make 1 page" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Drop Bram's Boarding House" })).toHaveAttribute("aria-pressed", "true");
    expect(within(s).getByRole("button", { name: "Roll Allegiances: a new page or one you have" })).toBeInTheDocument();
    await user().click(screen.getByRole("button", { name: "Keep Bram's Boarding House" }));
    expect(valueOf(s, "Allegiances")).toHaveValue("Bram's Boarding House");
    expect(screen.getByRole("button", { name: "Save, and make 2 pages" })).toBeInTheDocument();
  });

  it("leaves nothing behind on Discard, and puts the focus back on Roll the rest", async () => {
    const s = await rolled();
    await user().click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.queryByText("This will also make")).toBeNull();
    expect(valueOf(s, "Home")).toHaveValue("");
    expect(valueOf(s, "Role")).toHaveValue("Boatwright");
    await waitFor(() => expect(within(s).getByRole("button", { name: "Roll the rest" })).toHaveFocus());
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
  });

  it("saves the kept pages and the facts that point at them in one go", async () => {
    const s = await rolled();
    await user().click(screen.getByRole("button", { name: "Drop Bram's Boarding House" }));
    const fresh = { ...ENTRY, version_id: "v2", sidebar_fields: [{ id: "f1", label: "Role", value: "Boatwright", audience: { kind: "table" } }, { id: "s2", label: "Home", value: "Ickhurst", related_entry_id: "made-1", visibility: "public" }] };
    fill.saveFill.mockResolvedValue({ page: fresh, made: [{ key: "k1", id: "made-1", title: "Ickhurst" }] });
    await user().click(screen.getByRole("button", { name: "Save, and make 1 page" }));
    await waitFor(() => expect(fill.saveFill).toHaveBeenCalledTimes(1));
    const body = fill.saveFill.mock.calls[0][1];
    expect(body.page).toMatchObject({ id: "entry-1", entry_type: "npc", title: "Brenna Hask" });
    expect(body.pages).toEqual([
      { key: "k1", entry_type: "settlement", title: "Ickhurst", body: "", facts: [{ label: "Size", value: "Village" }] },
    ]);
    expect(body.page.facts).toEqual([{ label: "Home", page_key: "k1", visibility: "public" }]);
    await waitFor(() => expect(screen.queryByText("This will also make")).toBeNull());
    expect(api.updateLoreEntry).not.toHaveBeenCalled(); // nothing else was typed
    expect(valueOf(s, "Home")).toHaveValue("Ickhurst");
  });

  it("sends a fact's own audience, a party or chosen people, as it was chosen (#1724)", () => {
    const party = { kind: "party", party_id: "p1" };
    const row = (id, extra) => ({ id, label: id, value: "x", ...extra });
    const { body } = saveBody({
      page: {},
      rows: [row("a", { audience: party }), row("b", { audience: { kind: "gm" } }), row("c", { audience: { kind: "table" } }), row("d", { audience: { kind: "mine" } })],
    });
    expect(body.page.facts).toEqual([
      { label: "a", value: "x", audience: party },
      { label: "b", value: "x", visibility: "gm" },
      { label: "c", value: "x", visibility: "public" },
      { label: "d", value: "x", visibility: "player_private" },
    ]);
  });

  it("sets a roll on the row it was for, when two have the same label (#1724)", () => {
    const rows = [{ id: "a", label: "Status", value: "Alive" }, { id: "b", label: "Status", value: "" }];
    const after = applyRolled(rows, { label: "Status", kind: "value", value: "Missing" }, "b");
    expect(after.map((r) => r.value)).toEqual(["Alive", "Missing"]);
  });

  it("asks before making the pages when someone else has saved the page (#1715)", async () => {
    const s = await rolled();
    await user().click(screen.getByRole("button", { name: "Drop Bram's Boarding House" }));
    const theirs = { ...ENTRY, version_id: "v2", pronouns: "they/them" };
    const saved = {
      ...theirs,
      version_id: "v3",
      sidebar_fields: [{ id: "f1", label: "Role", value: "Boatwright", audience: { kind: "table" } }, { id: "s2", label: "Home", value: "Ickhurst", related_entry_id: "made-1", visibility: "public" }],
    };
    fill.saveFill
      .mockRejectedValueOnce(Object.assign(new Error("Priya saved."), { status: 409, body: { detail: "Priya saved.", current: theirs } }))
      .mockResolvedValueOnce({ page: saved, made: [{ key: "k1", id: "made-1", title: "Ickhurst" }] });
    await user().click(screen.getByRole("button", { name: "Save, and make 1 page" }));
    expect(await screen.findByText("Priya saved.")).toBeInTheDocument();
    expect(fill.saveFill.mock.calls[0][1].page.base_version_id).toBe(ENTRY.version_id);
    expect(valueOf(s, "Home")).toHaveValue("Ickhurst");
    await user().click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(fill.saveFill).toHaveBeenCalledTimes(2));
    const second = fill.saveFill.mock.calls[1][1];
    expect(second.page.base_version_id).toBe("v2");
    expect(second.page.facts).toEqual([{ label: "Home", page_key: "k1", visibility: "public" }]);
    await waitFor(() => expect(screen.queryByText("This will also make")).toBeNull());
    expect(api.updateLoreEntry).not.toHaveBeenCalled(); // Priya's pronouns stay
  });

  it("makes a new page and its pages together", async () => {
    fill.rollFill.mockResolvedValue({ facts: [HOME()] });
    setup({ path: "/campaigns/campaign-1/wiki/new?kind=npc" });
    const s = await facts();
    await user().type(screen.getByRole("textbox", { name: /^Name/ }), "Brenna Hask");
    await user().type(screen.getByRole("textbox", { name: "Pronouns" }), "she/her");
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    fill.saveFill.mockResolvedValue({ page: { ...ENTRY, id: "new-1", sidebar_fields: [{ id: "s2", label: "Home", value: "Ickhurst", related_entry_id: "made-1" }] }, made: [] });
    await user().click(screen.getByRole("button", { name: "Save, and make 1 page" }));
    await waitFor(() => expect(screen.getByText("The page")).toBeInTheDocument());
    expect(fill.saveFill.mock.calls[0][1].page).toMatchObject({ id: null, entry_type: "npc", title: "Brenna Hask" });
    expect(fill.saveFill.mock.calls[0][1].page.pronouns).toBe("she/her"); // in the one request, not a second one
    expect(api.createLoreEntry).not.toHaveBeenCalled();
    expect(api.updateLoreEntry).not.toHaveBeenCalled();
  });
});

describe("Fill it in: a name that is already a page (409)", () => {
  async function clashed() {
    fill.rollFill
      .mockResolvedValueOnce({ facts: [HOME(), ALLEGIANCES()] })
      .mockResolvedValueOnce({ facts: [{ ...HOME(), new: { key: "n1", ...ICKHURST, title: "Marlow" } }] });
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    fill.saveFill.mockRejectedValueOnce(
      new ApiError("Ickhurst is already a page.", 409, {
        detail: "Ickhurst is already a page.",
        clashes: [{ key: "k1", title: "Ickhurst", existing_id: "p-ick" }],
      }),
    );
    await user().click(screen.getByRole("button", { name: "Save, and make 2 pages" }));
    await screen.findByText("Ickhurst is already a page.");
    return s;
  }

  it("rolls that page again", async () => {
    const s = await clashed();
    await user().click(screen.getByRole("button", { name: "Roll again, Ickhurst" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Marlow"));
    expect(screen.queryByText("Ickhurst is already a page.")).toBeNull();
    expect(screen.getByRole("button", { name: "Save, and make 2 pages" })).toBeInTheDocument();
  });

  it("uses the one you have", async () => {
    const s = await clashed();
    await user().click(screen.getByRole("button", { name: "Use the one you have, Ickhurst" }));
    expect(valueOf(s, "Home")).toHaveValue("Ickhurst");
    expect(screen.queryByText("Ickhurst is already a page.")).toBeNull();
    expect(screen.getByRole("button", { name: "Save, and make 1 page" })).toBeInTheDocument();
    fill.saveFill.mockResolvedValueOnce({ page: ENTRY, made: [] });
    api.updateLoreEntry.mockResolvedValueOnce(ENTRY); // the server answers with the page
    await user().click(screen.getByRole("button", { name: "Save, and make 1 page" }));
    await waitFor(() => expect(fill.saveFill).toHaveBeenCalledTimes(2));
    expect(fill.saveFill.mock.calls[1][1].page.facts).toContainEqual({ label: "Home", related_entry_id: "p-ick", value: "Ickhurst", visibility: "public" });
  });
});

describe("Fill it in: the company", () => {
  const COMPANY = {
    size: "small",
    trade: "smithy",
    title: "Hask's Forge",
    body: "Horseshoes and hinges.",
    facts: [
      { label: "Trade", value: "Smithy" },
      { label: "Owner", value: "Hask Pennick", page_key: "p1" },
      { label: "Staff", value: "Wat Pennick", page_key: "p2" },
      { label: "Location", value: "Ickhurst", page_key: "p3" },
    ],
    does: ["Horseshoes, hinges and nails.", "Mends ploughs."],
    location: { place: "Ickhurst", need: "river", text: "", existing_id: null },
    pages: [
      { key: "p1", entry_type: "npc", title: "Hask Pennick", body: "", facts: [{ label: "Role", value: "Owner and smith" }, { label: "Trait", value: "Hums off-key" }] },
      { key: "p2", entry_type: "npc", title: "Wat Pennick", body: "", facts: [{ label: "Role", value: "Apprentice" }, { label: "Trait", value: "Wants the sea" }] },
      { key: "p3", entry_type: "settlement", title: "Ickhurst", body: "", facts: [] },
    ],
  };
  const open = () => setup({ path: "/campaigns/campaign-1/wiki/new?kind=business" });

  it("asks size and trade, with Surprise me, and rolls with nothing chosen as a surprise", async () => {
    fill.rollCompany.mockResolvedValue(COMPANY);
    open();
    const ask = await screen.findByRole("region", { name: "Roll the company" });
    expect(within(ask).getByRole("radiogroup", { name: "Size" })).toBeInTheDocument();
    const trade = within(ask).getByRole("combobox", { name: "Trade" });
    expect(within(trade).getByRole("option", { name: "Surprise me" }).selected).toBe(true);
    expect(within(trade).getByRole("option", { name: "Smithy" })).toBeInTheDocument();
    expect(await within(trade).findByRole("option", { name: "Magic & enchantments" })).toBeInTheDocument();
    await user().click(within(ask).getByRole("button", { name: "Roll the company" }));
    await waitFor(() => expect(fill.rollCompany).toHaveBeenCalledWith("campaign-1", { size: null, trade: null }));
  });

  it("offers no magic trade where the system does not sell magic", async () => {
    setup({
      path: "/campaigns/campaign-1/wiki/new?kind=business",
      facts: { business: FACTS("Business", ["Owner", "Trade"], "generic") },
    });
    const trade = await screen.findByRole("combobox", { name: "Trade" });
    expect(within(trade).getByRole("option", { name: "Smithy" })).toBeInTheDocument();
    expect(within(trade).queryByRole("option", { name: "Magic & enchantments" })).toBeNull();
  });

  it("shows the company, puts its people in the bundle, and saves through the same save", async () => {
    fill.rollCompany.mockResolvedValue(COMPANY);
    open();
    const ask = await screen.findByRole("region", { name: "Roll the company" });
    await user().click(within(ask).getByRole("radio", { name: "Small" }));
    await user().selectOptions(within(ask).getByRole("combobox", { name: "Trade" }), "smithy");
    await user().click(within(ask).getByRole("button", { name: "Roll the company" }));
    await waitFor(() => expect(fill.rollCompany).toHaveBeenCalledWith("campaign-1", { size: "small", trade: "smithy" }));
    const card = await screen.findByRole("region", { name: "Hask's Forge" });
    expect(within(card).getByText("Business · Small · Smithy")).toBeInTheDocument();
    expect(within(card).getByText("Horseshoes, hinges and nails. Mends ploughs.")).toBeInTheDocument();
    expect(within(card).getByText("Owner and staff · 2")).toBeInTheDocument();
    expect(within(card).getByText("Hask Pennick")).toBeInTheDocument();
    expect(within(card).getByText("Owner and smith")).toBeInTheDocument();
    expect(within(card).getByText("Hums off-key")).toBeInTheDocument();
    expect(within(card).getByText("Location · Ickhurst (new)")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /^Name/ })).toHaveValue("Hask's Forge");
    const group = screen.getByRole("group", { name: "This will also make" });
    expect(within(group).getAllByRole("listitem")).toHaveLength(3);
    expect(within(group).getByText("NPC · for Staff")).toBeInTheDocument();
    fill.saveFill.mockResolvedValue({ page: { ...ENTRY, id: "biz-1", entry_type: "business" }, made: [] });
    await user().click(screen.getByRole("button", { name: "Save, and make 3 pages" }));
    await waitFor(() => expect(fill.saveFill).toHaveBeenCalled());
    const body = fill.saveFill.mock.calls[0][1];
    expect(body.page).toMatchObject({ id: null, entry_type: "business", title: "Hask's Forge", body: "Horseshoes and hinges." });
    expect(body.pages.map((p) => p.title)).toEqual(["Hask Pennick", "Wat Pennick", "Ickhurst"]);
    expect(body.page.facts).toContainEqual({ label: "Trade", value: "Smithy", visibility: "public" });
    expect(body.page.facts).toContainEqual({ label: "Owner", page_key: "k1", visibility: "public" });
  });

  it("says a large company's people heading, and a place the campaign has", async () => {
    fill.rollCompany.mockResolvedValue({
      ...COMPANY,
      size: "large",
      location: { place: "Wexford", need: "river", text: "", existing_id: "p-wex" },
    });
    open();
    const ask = await screen.findByRole("region", { name: "Roll the company" });
    await user().click(within(ask).getByRole("button", { name: "Roll the company" }));
    const card = await screen.findByRole("region", { name: "Hask's Forge" });
    expect(within(card).getByText("Owner, manager and key people · 2")).toBeInTheDocument();
    expect(within(card).getByText("Location · Wexford (one you have)")).toBeInTheDocument();
  });

  it("goes away on Fill it in myself, and the focus moves to the name", async () => {
    open();
    const ask = await screen.findByRole("region", { name: "Roll the company" });
    await user().click(within(ask).getByRole("button", { name: "Fill it in myself" }));
    expect(screen.queryByRole("region", { name: "Roll the company" })).toBeNull();
    expect(screen.getByRole("textbox", { name: /^Name/ })).toHaveFocus();
  });
});

describe("Fill it in: a player where players suggest", () => {
  it("shows the app's own 'suggested' answer on a 202, not an error", async () => {
    fill.rollFill.mockResolvedValue({ facts: [HOME()] });
    setup({ path: "/campaigns/campaign-1/wiki/new?kind=npc", role: "player" });
    const s = await facts();
    await user().type(screen.getByRole("textbox", { name: /^Name/ }), "Brenna Hask");
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Home")).toHaveValue("Ickhurst"));
    fill.saveFill.mockResolvedValue({ detail: "Sent to the GMs.", suggested: true, page_id: "x", made: [] });
    await user().click(screen.getByRole("button", { name: "Save, and make 1 page" }));
    expect(await screen.findByRole("heading", { name: "Sent to the GM" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  // The server takes no new pages with a suggested change (#1717).
  it("offers no roll that makes a page on a change to a page, and sends it as a suggestion", async () => {
    fill.rollFill.mockResolvedValue({ facts: [HOME(), { label: "Status", kind: "value", value: "Alive" }] });
    api.updateLoreEntry.mockResolvedValue({ detail: "Sent to the GMs.", suggested: true });
    setup({ role: "player", entry: { edit_as: "suggest" } });
    const s = await facts();
    expect(within(s).getByRole("button", { name: "Roll Status" })).toBeInTheDocument();
    expect(within(s).queryByRole("button", { name: /^Roll Home/ })).toBeNull();
    expect(within(s).queryByRole("button", { name: /^Roll Allegiances/ })).toBeNull();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    await waitFor(() => expect(valueOf(s, "Status")).toHaveValue("Alive"));
    expect(fill.rollFill.mock.calls[0][1].known).toEqual(expect.arrayContaining(["Home", "Allegiances"]));
    expect(valueOf(s, "Home")).toHaveValue("");
    expect(said()).toHaveTextContent("Status: Alive. Rolled, not saved yet");
    expect(said()).not.toHaveTextContent("Ickhurst");
    await user().click(screen.getByRole("button", { name: "Suggest it" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(fill.saveFill).not.toHaveBeenCalled();
  });

  it("has no dice where every roll would make a page", async () => {
    setup({ role: "player", entry: { edit_as: "suggest", entry_type: "player_character", facts: { ...FACTS("Player character", ["Home", "Allegiances"], "generic"), dismissed: [] }, sidebar_fields: [] } });
    const s = await facts();
    expect(within(s).queryByRole("button", { name: /^Roll / })).toBeNull();
  });
});

describe("Fill it in: errors", () => {
  it("says it could not roll for a 5xx", async () => {
    fill.rollFill.mockRejectedValue(new ApiError("boom", 500, {}));
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll Status" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wayside Table couldn’t roll that. Try again.");
    expect(valueOf(s, "Status")).toHaveValue("");
    expect(within(s).getByRole("button", { name: "Roll Status" })).toBeEnabled();
  });

  it("shows the API's own sentence for a 4xx", async () => {
    fill.rollFill.mockRejectedValue(new ApiError("Slow down: too many rolls.", 429, {}));
    setup();
    const s = await facts();
    await user().click(within(s).getByRole("button", { name: "Roll the rest" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Slow down: too many rolls.");
  });

  it("says it could not roll the company for a 5xx, and shows a 4xx sentence", async () => {
    fill.rollCompany.mockRejectedValueOnce(new ApiError("boom", 502, {})).mockRejectedValueOnce(new ApiError("That trade isn't offered in this game system.", 422, {}));
    setup({ path: "/campaigns/campaign-1/wiki/new?kind=business" });
    const ask = await screen.findByRole("region", { name: "Roll the company" });
    await user().click(within(ask).getByRole("button", { name: "Roll the company" }));
    expect(await within(ask).findByRole("alert")).toHaveTextContent("Wayside Table couldn’t roll that. Try again.");
    await user().click(within(ask).getByRole("button", { name: "Roll the company" }));
    await waitFor(() => expect(within(ask).getByRole("alert")).toHaveTextContent("That trade isn't offered in this game system."));
  });
});
