/**
 * Rules & bestiary (WIKI-15, lane 8 page P6, #734).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Rules from "./Rules.jsx";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn(), fetchCampaign: vi.fn() }));
const packsApi = vi.hoisted(() => ({ listPacks: vi.fn(), fetchReferenceEntry: vi.fn() }));
const rulesApi = vi.hoisted(() => ({ searchRules: vi.fn(), makeRuleOurs: vi.fn() }));
const nav = vi.hoisted(() => ({ navigate: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({ ...(await importOriginal()), ...rulesApi }));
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
  expect(screen.getByRole("link", { name: "Licences & notices" })).toHaveAttribute("href", "/licences");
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
  expect(await screen.findByRole("link", { name: "Settings → Content packs" })).toHaveAttribute("href", "/campaigns/c1/settings/packs");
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
  const dialog = await screen.findByRole("dialog", { name: "Make “Marsh viper” ours" });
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
  expect(await screen.findByText("The rules did not load")).toBeInTheDocument();
});
