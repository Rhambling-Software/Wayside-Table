/**
 * Browsing the rules (#1240): the kinds, and a kind a numbered page at a time,
 * with its state in the URL.
 */

import { useEffect } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import Rules from "./Rules.jsx";
import { pageItems } from "../../ui/Pager/index.jsx";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn(), fetchCampaign: vi.fn() }));
const packsApi = vi.hoisted(() => ({
  listPacks: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
}));
const rulesApi = vi.hoisted(() => ({ searchRules: vi.fn(), makeRuleOurs: vi.fn() }));
const sheetsApi = vi.hoisted(() => ({ fetchEditableSheets: vi.fn(), addSheetEntry: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({ ...(await importOriginal()), ...rulesApi }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheetsApi }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c1" }) };
});

const CORE = { id: "p1", name: "Pathfinder 2e core", scope: "instance" };
const OURS = { id: "p2", name: "The Amberwake Accord’s own", scope: "campaign" };
const PACK = { ...CORE, status: "active", system_key: "pf2e", licence: { name: "ORC licence" } };
const SOURCE = { pack_name: CORE.name };
const KINDS = {
  kinds: [
    { kind: "spell", label: "Spells", count: 1486, gm_only: 0 },
    { kind: "creature", label: "Creatures", count: 1152, gm_only: 3 },
  ],
  packs: [CORE],
  gm_only_total: 3,
};
const row = (id, name, extra = {}) => ({
  id,
  kind: "creature",
  name,
  level: 2,
  traits: [],
  summary: `${name} summary.`,
  visibility: "public",
  source: SOURCE,
  ...extra,
});
const PAGE = (over = {}) => ({
  total: 230,
  page: 1,
  per_page: 50,
  capped: false,
  level_range: { min: -1, max: 25 },
  items: [row("c-broom", "Animated broom"), row("c-adder", "Blackfen adder", { visibility: "gm" })],
  ...over,
});

let here;
function Where() {
  const loc = useLocation();
  useEffect(() => {
    here = loc.pathname + loc.search;
  });
  return null;
}
const renderPage = (url = "/") =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Rules />
      <Where />
    </MemoryRouter>,
  );
const lastPageCall = () => packsApi.fetchRulesPage.mock.calls.at(-1);

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { key: "pf2e" } });
  packsApi.listPacks.mockImplementation(({ scope }) => Promise.resolve(scope === "instance" ? [PACK] : []));
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  rulesApi.searchRules.mockResolvedValue([row("c-broom", "Animated broom")]);
  packsApi.fetchRuleKinds.mockResolvedValue(KINDS);
  packsApi.fetchRulesPage.mockImplementation(() => Promise.resolve(PAGE()));
});

describe("the kinds", () => {
  it("shows each kind with its count, the pack, and tells a GM how many only GMs see", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: "Browse" })).toBeInTheDocument();
    expect(screen.getByText("Pathfinder 2e core")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Spells\s*1,486/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Creatures\s*1,152/ })).toBeInTheDocument();
    expect(screen.getByText("Counts include 3 entries only GMs see.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "House rules" })).toBeInTheDocument();
  });

  it("says nothing about GM-only entries to a player", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
    packsApi.fetchRuleKinds.mockResolvedValue({ ...KINDS, gm_only_total: 0 });
    renderPage();
    await screen.findByRole("button", { name: /Spells/ });
    expect(screen.queryByText(/only GMs see/)).not.toBeInTheDocument();
  });

  it("opening a kind puts it in the URL and asks for its first page", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Creatures/ }));
    expect(here).toBe("/?kind=creature");
    expect(await screen.findByRole("button", { name: "Animated broom" })).toBeInTheDocument();
    expect(lastPageCall()[2]).toMatchObject({ kind: "creature", page: 1, q: "" });
    expect(screen.getByRole("heading", { name: "Creatures" })).toBeInTheDocument();
    // Back to the kinds.
    await user.click(screen.getByRole("link", { name: "‹ All kinds" }));
    expect(here).toBe("/");
    expect(await screen.findByRole("heading", { name: "Browse" })).toBeInTheDocument();
  });

  it("still searches everything when a kind is not open", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(await screen.findByLabelText(/Search the rules/), "broom");
    expect(await screen.findByText("Rules · 1")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Browse" })).not.toBeInTheDocument();
    expect(rulesApi.searchRules).toHaveBeenLastCalledWith("pf2e", "c1", "broom", expect.anything());
  });
});

describe("a kind, opened", () => {
  it("lists rows like search hits, with a GMs only chip", async () => {
    renderPage("/?kind=creature");
    expect(await screen.findByRole("button", { name: "Blackfen adder" })).toBeInTheDocument();
    expect(screen.getAllByText("Rules", { selector: ".chip" })).toHaveLength(2);
    expect(screen.getAllByText("GMs only")).toHaveLength(1);
    expect(screen.getByText("230")).toBeInTheDocument();
  });

  it("turns pages with a numbered pager and keeps the page in the URL", async () => {
    const user = userEvent.setup();
    packsApi.fetchRulesPage.mockImplementation((s, c, { page }) => Promise.resolve(PAGE({ page })));
    renderPage("/?kind=creature");
    const nav = await screen.findByRole("navigation", { name: "Pages" });
    expect(screen.getByText("Page 1 of 5")).toBeInTheDocument();
    expect(within(nav).getByRole("button", { name: "Page 1" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("button", { name: "Previous" })).toBeDisabled();

    await user.click(within(nav).getByRole("button", { name: "Page 3" }));
    await waitFor(() => expect(here).toBe("/?kind=creature&page=3"));
    await screen.findByText("Page 3 of 5");
    expect(lastPageCall()[2]).toMatchObject({ page: 3 });

    await user.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Page 4 of 5");
    expect(here).toBe("/?kind=creature&page=4");
    await user.click(screen.getByRole("button", { name: "Page 1" }));
    await screen.findByText("Page 1 of 5");
    expect(here).toBe("/?kind=creature");
  });

  it("starts on the page in the link", async () => {
    packsApi.fetchRulesPage.mockImplementation((s, c, { page }) => Promise.resolve(PAGE({ page })));
    renderPage("/?kind=creature&page=2");
    await screen.findByText("Page 2 of 5");
    expect(lastPageCall()[2]).toMatchObject({ page: 2 });
  });

  it("has no pager for one page", async () => {
    packsApi.fetchRulesPage.mockResolvedValue(PAGE({ total: 2 }));
    renderPage("/?kind=creature");
    await screen.findByRole("button", { name: "Animated broom" });
    expect(screen.queryByRole("navigation", { name: "Pages" })).not.toBeInTheDocument();
  });

  it("searches inside the kind, from page 1, after a pause", async () => {
    const user = userEvent.setup();
    renderPage("/?kind=creature&page=3");
    await user.type(await screen.findByLabelText(/Search creatures/), "drown");
    await waitFor(() => expect(here).toBe("/?kind=creature&q=drown"));
    await waitFor(() => expect(lastPageCall()[2]).toMatchObject({ kind: "creature", q: "drown", page: 1 }));
    expect(rulesApi.searchRules).toHaveBeenCalledTimes(1); // only the setup probe
  });

  it("filters by level, resets to page 1, and clears the level when nothing is found", async () => {
    const user = userEvent.setup();
    packsApi.fetchRulesPage.mockImplementation((s, c, { levelMin }) =>
      Promise.resolve(levelMin === 21 ? PAGE({ total: 0, items: [] }) : PAGE()),
    );
    renderPage("/?kind=creature&page=2");
    const from = await screen.findByLabelText("Lowest level");
    expect(within(from).getAllByRole("option")).toHaveLength(28); // Any, -1..25
    await user.selectOptions(from, "21");
    await waitFor(() => expect(here).toBe("/?kind=creature&lvlmin=21"));
    expect(await screen.findByText(/No creatures at level 21 or higher\./)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Highest level"), "25");
    expect(await screen.findByText(/No creatures between level 21 and 25\./)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear the level" }));
    await waitFor(() => expect(here).toBe("/?kind=creature"));
    expect(await screen.findByRole("button", { name: "Animated broom" })).toBeInTheDocument();
  });

  it("hides the level when the kind has none", async () => {
    // What the server sends for a kind with no levels: both ends null.
    packsApi.fetchRulesPage.mockResolvedValue(PAGE({ level_range: { min: null, max: null } }));
    renderPage("/?kind=creature");
    await screen.findByRole("button", { name: "Animated broom" });
    expect(screen.queryByLabelText("Lowest level")).not.toBeInTheDocument();
  });

  it("offers whole numbers for a 5e challenge rating, and takes in a fraction under the top one", async () => {
    const user = userEvent.setup();
    packsApi.fetchRulesPage.mockImplementation(() => Promise.resolve(PAGE({ level_range: { min: 0.125, max: 2.5 } })));
    renderPage("/?kind=creature");
    const to = await screen.findByLabelText("Highest level");
    expect(within(to).getAllByRole("option").map((o) => o.textContent)).toEqual(["Any", "0", "1", "2", "3"]);
    await user.selectOptions(to, "0");
    await waitFor(() => expect(lastPageCall()[2]).toMatchObject({ levelMax: 0.999 }));
  });

  it("says what a search found nothing for", async () => {
    packsApi.fetchRulesPage.mockResolvedValue(PAGE({ total: 0, items: [] }));
    renderPage("/?kind=creature&q=harpoon");
    expect(await screen.findByText("No creatures match “harpoon”.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear the level" })).not.toBeInTheDocument();
  });

  it("offers pack buttons only with more than one pack", async () => {
    renderPage("/?kind=creature");
    await screen.findByRole("button", { name: "Animated broom" });
    expect(screen.queryByRole("button", { name: "All packs" })).not.toBeInTheDocument();
  });

  it("filters by pack with pressed buttons", async () => {
    const user = userEvent.setup();
    packsApi.fetchRuleKinds.mockResolvedValue({ ...KINDS, packs: [CORE, OURS] });
    renderPage("/?kind=creature");
    const all = await screen.findByRole("button", { name: "All packs" });
    expect(all).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: OURS.name }));
    await waitFor(() => expect(here).toBe("/?kind=creature&pack=p2"));
    expect(screen.getByRole("button", { name: OURS.name })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(lastPageCall()[2]).toMatchObject({ packId: "p2", page: 1 }));
  });

  it("keeps the filters and tries again when the list does not load", async () => {
    const user = userEvent.setup();
    packsApi.fetchRulesPage.mockRejectedValueOnce(new Error("boom"));
    renderPage("/?kind=creature&lvlmin=3");
    expect(await screen.findByText(/The creatures didn’t load\. Your filters are kept\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Lowest level")).toHaveValue("3");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Animated broom" })).toBeInTheDocument();
    expect(lastPageCall()[2]).toMatchObject({ levelMin: 3 });
  });

  it("says when the search shows only the best 500", async () => {
    packsApi.fetchRulesPage.mockResolvedValue(PAGE({ capped: true, total: 500 }));
    renderPage("/?kind=creature&q=a");
    expect(await screen.findByText(/The search shows the best 500\. Narrow it/)).toBeInTheDocument();
  });
});

describe("the pager's numbers", () => {
  it("shows every page up to seven, then the ends and a window with ellipses", () => {
    expect(pageItems(1, 1)).toEqual([1]);
    expect(pageItems(3, 7)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(pageItems(1, 30)).toEqual([1, 2, "gap", 29, 30]);
    expect(pageItems(12, 30)).toEqual([1, 2, "gap", 11, 12, 13, "gap", 29, 30]);
    expect(pageItems(4, 30)).toEqual([1, 2, 3, 4, 5, "gap", 29, 30]);
    expect(pageItems(30, 30)).toEqual([1, 2, "gap", 29, 30]);
  });
});

it("says how many a kind has in one line, not by reading the page of them out (#1723)", async () => {
  renderPage("/?kind=creature");
  const row = await screen.findByText("Animated broom");
  expect(screen.getByText("230 results")).toHaveAttribute("role", "status");
  expect(row.closest("[aria-live], [role=status]")).toBeNull();
});
