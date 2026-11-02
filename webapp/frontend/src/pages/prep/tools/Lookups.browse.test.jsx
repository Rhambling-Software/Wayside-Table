/**
 * Browse in Prep's Rules & bestiary drawer (#1243, D315): the Search | Browse
 * switch, the kinds and a kind's list, Insert and the preview from a row, the
 * party's starting range for creatures, and the page's address left alone.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { RulesDrawer } from "./Lookups.jsx";
import { PrepToolsContext } from "./PrepTools.jsx";
import * as campaignsApi from "../../../api/campaigns.js";
import * as packsApi from "../../../api/contentPacks.js";
import * as sheetsApi from "../../../api/sheets.js";

vi.mock("../../../api/campaigns.js", () => ({ fetchCampaign: vi.fn(), fetchMembers: vi.fn(), fetchLoreEntry: vi.fn() }));
vi.mock("../../../api/contentPacks.js", () => ({
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
  fetchRulesFilters: vi.fn(),
  fetchReferenceEntry: vi.fn(),
}));
vi.mock("../../../api/sheets.js", () => ({ fetchSheet: vi.fn() }));
vi.mock("../../../api/search.js", () => ({ searchCampaign: vi.fn() }));
vi.mock("../../../api/shelf.js", () => ({ addShelfCard: vi.fn() }));

const KINDS = {
  kinds: [
    { kind: "creature", label: "Creatures", count: 568 },
    { kind: "spell", label: "Spells", count: 1486 },
  ],
  packs: [{ id: "p1", name: "Core" }],
  gm_only_total: 0,
};
const ADDER = { id: "ref-1", name: "Blackfen adder", kind: "creature", level: 3, summary: "A marsh snake.", source: { pack_name: "Core" } };
const PAGE = { total: 1, page: 1, per_page: 50, capped: false, level_range: { min: -1, max: 25 }, items: [ADDER] };

const player = (name, level, extra = {}) => ({
  role: "player",
  characters: [{ is_active: true, lore_entry_id: `lore-${name}`, ...extra }],
  _level: level,
});

let insert;
function Where() {
  const loc = useLocation();
  return <output data-testid="where">{loc.pathname + loc.search}</output>;
}

function renderDrawer() {
  insert = vi.fn().mockResolvedValue({});
  const ctx = { campaignId: "c-1", sessionId: "s-1", insert, scenes: [], routed: () => ({}), addToShelf: null };
  render(
    <MemoryRouter initialEntries={["/campaigns/c-1/sessions/s-1/prep"]}>
      <PrepToolsContext.Provider value={ctx}>
        <RulesDrawer />
      </PrepToolsContext.Provider>
      <Where />
    </MemoryRouter>,
  );
}

function party(system, members) {
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "c-1", game_system_ref: { key: system } });
  campaignsApi.fetchMembers.mockResolvedValue(members.map((m) => Object.fromEntries(Object.entries(m).filter(([k]) => k !== "_level"))));
  sheetsApi.fetchSheet.mockImplementation((_c, entryId) => {
    const m = members.find((x) => x.characters[0].lore_entry_id === entryId);
    return m?._level == null ? Promise.reject(new Error("none")) : Promise.resolve({ values: { level: m._level } });
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  packsApi.fetchRuleKinds.mockResolvedValue(KINDS);
  packsApi.fetchRulesPage.mockResolvedValue(PAGE);
  packsApi.fetchRulesFilters.mockResolvedValue({ filters: [], sorts: [] });
  packsApi.fetchReferenceEntry.mockResolvedValue({ id: "ref-1", name: "Blackfen adder", kind: "creature", body_md: "Hunts reed beds." });
  party("pf2e", [player("a", 6), player("b", 6), player("c", 5), player("d", 7)]);
});

const toBrowse = async () => {
  await userEvent.click(screen.getByRole("button", { name: "Browse" }));
};
const openCreatures = async () => {
  await toBrowse();
  await userEvent.click(await screen.findByRole("button", { name: /Creatures/ }));
};

describe("Rules & bestiary: Search | Browse", () => {
  it("switches, with a pressed state, and Search is the drawer as it was", async () => {
    renderDrawer();
    const group = screen.getByRole("group", { name: "Rules" });
    const search = within(group).getByRole("button", { name: "Search" });
    const browse = within(group).getByRole("button", { name: "Browse" });
    expect(search).toHaveAttribute("aria-pressed", "true");
    expect(browse).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("searchbox", { name: "Search rules and bestiary" })).toBeVisible();
    await userEvent.click(browse);
    expect(browse).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("searchbox", { name: "Search rules and bestiary", hidden: true })).not.toBeVisible();
    await userEvent.click(search);
    expect(screen.getByRole("searchbox", { name: "Search rules and bestiary" })).toBeVisible();
  });

  it("shows the kinds with their counts, for the campaign", async () => {
    renderDrawer();
    await toBrowse();
    expect(await screen.findByRole("button", { name: /^Creatures/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Spells/ })).toBeInTheDocument();
    expect(packsApi.fetchRuleKinds).toHaveBeenCalledWith("pf2e", "c-1", expect.anything());
  });

  it("opens a kind as a list, and goes back to the kinds with focus on its tile", async () => {
    renderDrawer();
    await userEvent.click(screen.getByRole("button", { name: "Browse" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Spells/ }));
    expect(await screen.findByRole("heading", { name: "Spells" })).toHaveFocus();
    expect(await screen.findByRole("button", { name: "Preview Blackfen adder" })).toBeInTheDocument();
    expect(packsApi.fetchRulesPage).toHaveBeenCalledWith("pf2e", "c-1", expect.objectContaining({ kind: "spell" }));
    await userEvent.click(screen.getByRole("button", { name: "‹ All kinds" }));
    expect(await screen.findByRole("button", { name: /^Spells/ })).toHaveFocus();
  });

  it("inserts from a row the way a search result does", async () => {
    renderDrawer();
    await openCreatures();
    await userEvent.click(await screen.findByRole("button", { name: "Insert Blackfen adder" }));
    expect(insert).toHaveBeenCalledWith({ kind: "rule", reference_entry_id: "ref-1" });
    expect(await screen.findByText("In the sheet")).toBeInTheDocument();
  });

  it("previews a row, with Insert, and Back to results returns to the same row", async () => {
    renderDrawer();
    await openCreatures();
    await userEvent.click(await screen.findByRole("button", { name: "Preview Blackfen adder" }));
    const preview = await screen.findByRole("region", { name: "From the rules" });
    expect(packsApi.fetchReferenceEntry).toHaveBeenCalledWith("ref-1", { campaignId: "c-1" });
    await userEvent.click(within(preview).getByRole("button", { name: "Insert Blackfen adder" }));
    expect(insert).toHaveBeenCalledWith({ kind: "rule", reference_entry_id: "ref-1" });
    await userEvent.click(within(preview).getByRole("button", { name: "Back to results" }));
    expect(screen.queryByRole("region", { name: "From the rules" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Preview Blackfen adder" })).toHaveFocus());
  });

  it("never changes the page's address", async () => {
    renderDrawer();
    const before = screen.getByTestId("where").textContent;
    await openCreatures();
    await screen.findByRole("button", { name: "Preview Blackfen adder" });
    await userEvent.click(screen.getByRole("button", { name: "Preview Blackfen adder" }));
    await screen.findByRole("region", { name: "From the rules" });
    await userEvent.click(screen.getByRole("button", { name: "Back to results" }));
    await userEvent.click(screen.getByRole("button", { name: "‹ All kinds" }));
    expect(screen.getByTestId("where").textContent).toBe(before);
  });
});

describe("creatures start at the party's range (D315)", () => {
  it("PF2e: level 4 to 9 for a party of four at level 6", async () => {
    packsApi.fetchRulesFilters.mockResolvedValue({
      filters: [{ key: "size", label: "Size", type: "choice", choices: [{ value: "large", label: "Large", count: 3 }] }],
      sorts: [],
    });
    renderDrawer();
    await openCreatures();
    await screen.findByText(/for a party of 4 at level 6/);
    await waitFor(() =>
      expect(packsApi.fetchRulesPage).toHaveBeenCalledWith(
        "pf2e",
        "c-1",
        expect.objectContaining({ kind: "creature", levelMin: 4, levelMax: 9 + 0.999 }),
      ),
    );
    expect(screen.getByRole("combobox", { name: "Lowest level" })).toHaveValue("4");
    expect(screen.getByRole("combobox", { name: "Highest level" })).toHaveValue("9");
    expect(screen.getByText("· 1 set")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear them" }));
    await waitFor(() => expect(screen.queryByText(/for a party of/)).not.toBeInTheDocument());
  });

  it("other kinds open with no preset", async () => {
    renderDrawer();
    await toBrowse();
    await userEvent.click(await screen.findByRole("button", { name: /^Spells/ }));
    await screen.findByRole("button", { name: "Preview Blackfen adder" });
    expect(packsApi.fetchRulesPage).toHaveBeenCalledWith(
      "pf2e",
      "c-1",
      expect.objectContaining({ levelMin: null, levelMax: null }),
    );
    expect(screen.queryByText(/for a party of/)).not.toBeInTheDocument();
  });

  it("5e: CR from a quarter of the level to level + 2, on f_cr", async () => {
    party("dnd5e", [player("a", 6), player("b", 6)]);
    packsApi.fetchRulesFilters.mockResolvedValue({
      filters: [{ key: "cr", label: "CR", type: "range", replaces: "level", range: { min: 0, max: 30 } }],
      sorts: [],
    });
    renderDrawer();
    await openCreatures();
    await screen.findByText(/for a party of 2 at level 6/);
    await waitFor(() =>
      expect(packsApi.fetchRulesPage).toHaveBeenCalledWith(
        "dnd5e",
        "c-1",
        expect.objectContaining({ kind: "creature", fvals: { cr: "1.5..8" }, levelMin: null }),
      ),
    );
  });

  it("opens with no preset and no party phrase when no level is known", async () => {
    party("pf2e", [player("a", null), { role: "player", characters: [] }]);
    renderDrawer();
    await openCreatures();
    await screen.findByRole("button", { name: "Preview Blackfen adder" });
    expect(packsApi.fetchRulesPage).toHaveBeenCalledWith(
      "pf2e",
      "c-1",
      expect.objectContaining({ levelMin: null, levelMax: null }),
    );
    expect(screen.queryByText(/for a party of/)).not.toBeInTheDocument();
  });

  it("counts only active player characters", async () => {
    party("pf2e", [
      player("a", 4),
      player("b", 4, { is_active: false }),
      { role: "gm", characters: [{ is_active: true, lore_entry_id: "lore-gm" }] },
    ]);
    renderDrawer();
    await openCreatures();
    expect(await screen.findByText(/for a party of 1 at level 4/)).toBeInTheDocument();
  });
});
