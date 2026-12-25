/**
 * Rules & bestiary (WIKI-15, lane 8 page P6, #734).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Rules from "./Rules.jsx";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn(), fetchCampaign: vi.fn() }));
const packsApi = vi.hoisted(() => ({ listPacks: vi.fn(), fetchReferenceEntry: vi.fn(), fetchRuleKinds: vi.fn(), fetchRulesPage: vi.fn() }));
const rulesApi = vi.hoisted(() => ({ searchRules: vi.fn(), makeRuleOurs: vi.fn() }));
const nav = vi.hoisted(() => ({ navigate: vi.fn() }));
const sheetsApi = vi.hoisted(() => ({ fetchEditableSheets: vi.fn(), addSheetEntry: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({ ...(await importOriginal()), ...rulesApi }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheetsApi }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c1" }), useNavigate: () => nav.navigate };
});

const PACK = {
  id: "p1",
  name: "Pathfinder 2e Core (imported pack)",
  status: "active",
  system_key: "pf2e",
  licence: { name: "ORC licence", notice: "This product uses material from the Pathfinder Second Edition Remaster Core." },
};
const SOURCE = { pack_name: PACK.name };
const SLOWED = { id: "r-slowed", kind: "condition", name: "Slowed", level: null, traits: [], summary: "You start each turn with fewer actions.", visibility: "public", source: SOURCE };
const VIPER = { id: "r-viper", kind: "creature", name: "Marsh viper", level: 2, traits: ["animal"], summary: "A patient ambush snake.", visibility: "public", source: SOURCE };

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { key: "pf2e" } });
  packsApi.listPacks.mockImplementation(({ scope }) => Promise.resolve(scope === "instance" ? [PACK, { ...PACK, id: "p2", system_key: "dnd5e" }] : []));
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  packsApi.fetchRuleKinds.mockResolvedValue({ kinds: [], packs: [], gm_only_total: 0 });
  rulesApi.searchRules.mockImplementation((key, cid, q) =>
    Promise.resolve(!q ? [SLOWED] : q === "harpoon" ? [] : [SLOWED, VIPER]),
  );
});

const renderPage = () =>
  render(
    <MemoryRouter>
      <Rules />
    </MemoryRouter>,
  );

it("searches the campaign's rules, each hit tagged as rules, with the licence line at the foot", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  const user = userEvent.setup();
  renderPage();

  await user.type(await screen.findByLabelText(/Search the rules/), "water");
  expect(await screen.findByRole("button", { name: "Slowed" })).toBeInTheDocument();
  expect(screen.getByText("Rules · 2")).toBeInTheDocument();
  expect(screen.getAllByText("Rules", { selector: ".chip" })).toHaveLength(2);
  expect(screen.getByText("Creature 2")).toBeInTheDocument();
  expect(rulesApi.searchRules).toHaveBeenLastCalledWith("pf2e", "c1", "water", expect.anything());

  // D64: the pack's licence and its notice, once, for this game system's pack only.
  expect(screen.getByText(/used under the ORC licence: “This product uses material/)).toBeInTheDocument();
  expect(screen.getAllByText(/used under the ORC licence/)).toHaveLength(1);
  expect(screen.getByRole("link", { name: "Licenses & notices" })).toHaveAttribute("href", "/licences");
  // House rules are ordinary pages.
  expect(screen.getByRole("heading", { name: "House rules" })).toBeInTheDocument();
  // A player makes nothing ours.
  expect(screen.queryByRole("link", { name: /A house rule/ })).not.toBeInTheDocument();
});

it("says when nothing is found", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  const user = userEvent.setup();
  renderPage();
  await user.type(await screen.findByLabelText(/Search the rules/), "harpoon");
  expect(await screen.findByText("Nothing in the rules for “harpoon”.")).toBeInTheDocument();
});

it("says where a GM loads rules when none are loaded", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  rulesApi.searchRules.mockResolvedValue([]);
  renderPage();
  expect(await screen.findByText(/No rules loaded yet\. A GM loads a game system’s content pack in Settings → Content packs\./)).toBeInTheDocument();
  expect(screen.getByLabelText(/Search the rules/)).toBeDisabled();
});

it("a campaign with no game system has no rules loaded, and a GM is taken to Content packs", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: null });
  renderPage();
  expect(await screen.findByText(/No rules loaded yet/)).toBeInTheDocument();
  const packs = await screen.findByRole("link", { name: "Settings → Content packs" });
  expect(packs).toHaveAttribute("href", "/campaigns/c1/settings/packs");
  // In a sentence, so underlined rather than set apart by colour alone (#367).
  expect(packs).toHaveClass("textlink");
  expect(rulesApi.searchRules).not.toHaveBeenCalled();
});

it("opens a creature as a stat block and makes it ours (GM)", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  packsApi.fetchReferenceEntry.mockResolvedValue({
    ...VIPER,
    body_md: "It waits in the reeds.",
    stats: { system: "pf2e", schema_version: 1, values: { ac: 19, hp: 45, speed: "20 feet, swim 20 feet" } },
    source_ref: { book: "Monster Core", page: 312 },
    source: SOURCE,
  });
  rulesApi.makeRuleOurs.mockResolvedValue({ lore_entry_id: "new-page" });
  const user = userEvent.setup();
  renderPage();

  await user.type(await screen.findByLabelText(/Search the rules/), "viper");
  await user.click(await screen.findByRole("button", { name: "Marsh viper" }));
  expect(await screen.findByText("HP")).toBeInTheDocument();
  expect(screen.getByText("45")).toBeInTheDocument();
  expect(screen.getByText(/Monster Core · p\. 312 · Pathfinder 2e Core/)).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Make it ours" }));
  const dialog = await screen.findByRole("dialog", { name: "Copy “Marsh viper” into the wiki" });
  const name = within(dialog).getByLabelText("Its name here");
  await user.clear(name);
  await user.type(name, "Blackfen adder");
  await user.click(within(dialog).getByRole("button", { name: "Make it ours" }));
  await waitFor(() => expect(rulesApi.makeRuleOurs).toHaveBeenCalledWith("r-viper", "c1", "Blackfen adder"));
  expect(nav.navigate).toHaveBeenCalledWith("/campaigns/c1/wiki/new-page");
});

it("says so when the chapter does not load", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchCampaign.mockRejectedValue(new Error("boom"));
  renderPage();
  expect(await screen.findByText("The rules didn’t load")).toBeInTheDocument();
});

/* ── Add to a sheet ▾ (IS-433, lane 11 PR 14) ─────────────────────────── */

const SWORD = { id: "r-sword", kind: "item", name: "Longsword", level: 0, traits: ["versatile-p"], summary: "1d8 slashing.", visibility: "public", source: SOURCE };
const OSSIAN = {
  sheet_id: "s-ossian",
  lore_entry_id: "e-ossian",
  title: "Ossian Vale",
  entity_kind: "character",
  mine: false,
  fields: [{ path: "inventory", label: "Inventory" }],
};
const ODILE = { ...OSSIAN, sheet_id: "s-odile", lore_entry_id: "e-odile", title: "Odile Marsh", entity_kind: "creature" };

async function openSword(user) {
  rulesApi.searchRules.mockImplementation((key, cid, q) => Promise.resolve(!q ? [SLOWED] : [SWORD]));
  packsApi.fetchReferenceEntry.mockResolvedValue({ ...SWORD, body_md: "A blade.", source: SOURCE });
  renderPage();
  await user.type(await screen.findByLabelText(/Search the rules/), "long");
  await user.click(await screen.findByRole("button", { name: "Longsword" }));
  await screen.findByText("A blade.");
}

it("adds a rules result to a sheet the reader may edit, with a way to it", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([OSSIAN, ODILE]);
  sheetsApi.addSheetEntry.mockResolvedValue({ id: "s-ossian" });
  const user = userEvent.setup();
  await openSword(user);

  const add = await screen.findByRole("button", { name: "Add to a sheet" });
  expect(sheetsApi.fetchEditableSheets).toHaveBeenCalledWith("c1", "item", expect.anything());
  await user.click(add);
  const menu = screen.getByRole("menu", { name: "Add to a sheet" });
  expect(within(menu).getByRole("menuitem", { name: "Ossian Vale" })).toBeInTheDocument();
  // A block says it is one.
  expect(within(menu).getByRole("menuitem", { name: /Odile Marsh\s*· block/ })).toBeInTheDocument();
  await user.click(within(menu).getByRole("menuitem", { name: "Ossian Vale" }));

  expect(sheetsApi.addSheetEntry).toHaveBeenCalledWith("c1", "s-ossian", { field: "inventory", ref: { entry_id: "r-sword" } });
  expect(await screen.findByText(/Longsword is on Ossian Vale’s sheet\./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open the sheet" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-ossian/sheet");
});

it("offers each list when a sheet has two that take the record", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([
    { ...OSSIAN, mine: true, fields: [{ path: "feats", label: "Feats" }, { path: "class_features", label: "Class features" }] },
  ]);
  sheetsApi.addSheetEntry.mockResolvedValue({});
  const user = userEvent.setup();
  await openSword(user);
  await user.click(await screen.findByRole("button", { name: "Add to a sheet" }));
  await user.click(screen.getByRole("menuitem", { name: "Ossian Vale · Class features" }));
  expect(sheetsApi.addSheetEntry).toHaveBeenCalledWith("c1", "s-ossian", { field: "class_features", ref: { entry_id: "r-sword" } });
});

it("has no menu for a reader with nothing to edit", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  const user = userEvent.setup();
  await openSword(user);
  await waitFor(() => expect(sheetsApi.fetchEditableSheets).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "Add to a sheet" })).not.toBeInTheDocument();
});

it("says so beside the menu when the record was not added, and tries again", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([OSSIAN]);
  sheetsApi.addSheetEntry.mockRejectedValueOnce(new Error("This sheet has nowhere to put that.")).mockResolvedValueOnce({});
  const user = userEvent.setup();
  await openSword(user);
  await user.click(await screen.findByRole("button", { name: "Add to a sheet" }));
  await user.click(screen.getByRole("menuitem", { name: "Ossian Vale" }));
  expect(await screen.findByText("Not added: This sheet has nowhere to put that.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Try again/ }));
  expect(await screen.findByText(/Longsword is on Ossian Vale’s sheet\./)).toBeInTheDocument();
  expect(sheetsApi.addSheetEntry).toHaveBeenCalledTimes(2);
});

it("says how many it found in one line, not by reading the list out (#1723)", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  const user = userEvent.setup();
  renderPage();
  const box = await screen.findByLabelText(/Search the rules/);
  await user.type(box, "water");
  const hit = await screen.findByRole("button", { name: "Slowed" });
  expect(screen.getByText("2 results")).toHaveAttribute("role", "status");
  expect(hit.closest("[aria-live], [role=status]")).toBeNull();
  await user.clear(box);
  await user.type(box, "harpoon");
  await waitFor(() => expect(screen.getByText("No results")).toHaveAttribute("role", "status"));
});

it("says the licence lines didn't load, and reads them again (#1725)", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  packsApi.listPacks.mockRejectedValueOnce(new Error("boom"));
  renderPage();
  expect(await screen.findByRole("alert")).toHaveTextContent("their licenses, didn’t load");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText(/used under the ORC licence/)).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});
