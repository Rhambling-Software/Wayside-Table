/**
 * A game system's own filters (#1242, WIKI-15c): each control's param in the
 * address and back, level's replacement, counts, the type-ahead, "Clear them",
 * the sort, the phone's fold. Through the campaign's Rules page; the library and
 * Admin's pack browse have their own files for what differs.
 */

import { useEffect } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import Rules from "./Rules.jsx";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn(), fetchCampaign: vi.fn() }));
const packsApi = vi.hoisted(() => ({
  listPacks: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
  fetchRulesFilters: vi.fn(),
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
const KINDS = {
  kinds: [
    { kind: "spell", label: "Spells", count: 211, gm_only: 0 },
    { kind: "item", label: "Equipment", count: 38, gm_only: 0 },
  ],
  packs: [CORE],
  gm_only_total: 0,
};
const PAGE = (over = {}) => ({
  total: 211,
  page: 1,
  per_page: 50,
  capped: false,
  level_range: { min: 1, max: 10 },
  items: [
    {
      id: "s-calm",
      kind: "spell",
      name: "Calm",
      level: 2,
      traits: [],
      summary: "Soothes.",
      visibility: "public",
      source: { pack_name: CORE.name },
    },
  ],
  ...over,
});

const TRAITS = Array.from({ length: 13 }, (_, i) => ({
  value: i === 0 ? "undead" : `trait-${i}`,
  label: i === 0 ? "Undead" : `Trait ${i}`,
  count: 10 - i > 0 ? 10 - i : 0,
}));
const SPELL_FILTERS = {
  filters: [
    { key: "rank", label: "Rank", type: "range", unit: null, replaces: "level", choices: null, range: { min: 1, max: 10 }, count: null },
    {
      key: "tradition",
      label: "Tradition",
      type: "multi",
      unit: null,
      replaces: null,
      choices: [
        { value: "arcane", label: "Arcane", count: 263 },
        { value: "divine", label: "Divine", count: 171 },
        { value: "occult", label: "Occult", count: 211 },
        { value: "primal", label: "Primal", count: 198 },
      ],
      range: null,
      count: null,
    },
    { key: "cantrip", label: "Cantrips", type: "flag", unit: null, replaces: null, choices: null, range: null, count: 12 },
    { key: "focus", label: "Focus spells", type: "flag", unit: null, replaces: null, choices: null, range: null, count: 4 },
    {
      key: "rarity",
      label: "Rarity",
      type: "choice",
      unit: null,
      replaces: null,
      choices: [
        { value: "common", label: "Common", count: 189 },
        { value: "rare", label: "Rare", count: 2 },
        { value: "unique", label: "Unique", count: 0 },
      ],
      range: null,
      count: null,
    },
    { key: "traits", label: "Traits", type: "multi", unit: null, replaces: null, choices: TRAITS, range: null, count: null },
  ],
  sorts: [
    { key: "name", label: "A–Z" },
    { key: "rank", label: "Rank" },
  ],
};
const ITEM_FILTERS = {
  filters: [
    { key: "price", label: "Price", type: "range", unit: "gp", replaces: null, choices: null, range: { min: 0, max: 900 }, count: null },
  ],
  sorts: [{ key: "name", label: "A–Z" }],
};

let here;
function Where() {
  const loc = useLocation();
  useEffect(() => {
    here = loc.pathname + loc.search;
  });
  return null;
}
const renderPage = (url = "/?kind=spell") =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Rules />
      <Where />
    </MemoryRouter>,
  );
const lastPage = () => packsApi.fetchRulesPage.mock.calls.at(-1)[2];
const lastFilters = () => packsApi.fetchRulesFilters.mock.calls.at(-1)[2];
const openSpells = async (url) => {
  renderPage(url);
  await screen.findByRole("button", { name: "Calm" });
  await screen.findByRole("button", { name: /^Occult/ });
};

const realMatchMedia = window.matchMedia;
afterEach(() => {
  window.matchMedia = realMatchMedia;
});

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { key: "pf2e" } });
  packsApi.listPacks.mockResolvedValue([]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  rulesApi.searchRules.mockResolvedValue([{ id: "s-calm", kind: "spell", name: "Calm", source: { pack_name: CORE.name } }]);
  packsApi.fetchRuleKinds.mockResolvedValue(KINDS);
  packsApi.fetchRulesPage.mockImplementation(() => Promise.resolve(PAGE()));
  packsApi.fetchRulesFilters.mockImplementation((s, c, { kind }) =>
    Promise.resolve(kind === "item" ? ITEM_FILTERS : SPELL_FILTERS),
  );
});

describe("each control sends its param and reads it back from the address", () => {
  it("a multi: several values, comma-joined", async () => {
    const user = userEvent.setup();
    await openSpells();
    const group = screen.getByRole("group", { name: "Tradition" });
    await user.click(within(group).getByRole("button", { name: /^Occult/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_tradition=occult"));
    await waitFor(() => expect(lastPage().fvals).toEqual({ tradition: "occult" }));
    expect(lastFilters().fvals).toEqual({ tradition: "occult" });
    await user.click(within(group).getByRole("button", { name: /^Arcane/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_tradition=occult%2Carcane"));
    await waitFor(() => expect(lastPage().fvals).toEqual({ tradition: "occult,arcane" }));
    await user.click(within(group).getByRole("button", { name: /^Occult/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_tradition=arcane"));
  });

  it("a choice: one value, and pressing it again clears it", async () => {
    const user = userEvent.setup();
    await openSpells();
    const group = screen.getByRole("group", { name: "Rarity" });
    await user.click(within(group).getByRole("button", { name: /^Rare/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_rarity=rare"));
    await user.click(within(group).getByRole("button", { name: /^Common/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_rarity=common"));
    expect(within(group).getByRole("button", { name: /^Rare/ })).toHaveAttribute("aria-pressed", "false");
    await user.click(within(group).getByRole("button", { name: /^Common/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell"));
  });

  it("a range: applied on Enter and on blur, as lo..hi, either side optional", async () => {
    const user = userEvent.setup();
    await openSpells();
    const lo = screen.getByLabelText("Lowest rank");
    const hi = screen.getByLabelText("Highest rank");
    await user.type(lo, "1");
    expect(here).toBe("/?kind=spell"); // not on every keystroke
    await user.keyboard("{Enter}");
    await waitFor(() => expect(here).toBe("/?kind=spell&f_rank=1.."));
    await user.type(hi, "3");
    await user.tab();
    await waitFor(() => expect(here).toBe("/?kind=spell&f_rank=1..3"));
    await waitFor(() => expect(lastPage().fvals).toEqual({ rank: "1..3" }));
    await user.clear(lo);
    await user.clear(hi);
    await user.keyboard("{Enter}");
    await user.tab();
    await waitFor(() => expect(here).toBe("/?kind=spell"));
  });

  it("a range with a unit, after the inputs, and no level of its own", async () => {
    const user = userEvent.setup();
    renderPage("/?kind=item");
    await screen.findByLabelText("Lowest price");
    expect(screen.getByText("gp")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Highest price"), "0.5{Enter}");
    await waitFor(() => expect(here).toBe("/?kind=item&f_price=..0.5"));
  });

  it("a flag: checkboxes under one Only label", async () => {
    const user = userEvent.setup();
    await openSpells();
    const only = screen.getByRole("group", { name: "Only" });
    expect(within(only).getAllByRole("checkbox")).toHaveLength(2);
    await user.click(within(only).getByRole("checkbox", { name: "Cantrips" }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_cantrip=1"));
    await waitFor(() => expect(lastPage().fvals).toEqual({ cantrip: "1" }));
    await user.click(within(only).getByRole("checkbox", { name: "Cantrips" }));
    await waitFor(() => expect(here).toBe("/?kind=spell"));
  });

  it("reads every control back from a link", async () => {
    await openSpells("/?kind=spell&f_tradition=occult&f_rank=1..3&f_cantrip=1&f_rarity=rare&sort=rank");
    expect(screen.getByRole("button", { name: /^Occult/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /^Arcane/ })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: /^Rare/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Lowest rank")).toHaveValue("1");
    expect(screen.getByLabelText("Highest rank")).toHaveValue("3");
    expect(screen.getByRole("checkbox", { name: "Cantrips" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Focus spells" })).not.toBeChecked();
    expect(screen.getByRole("combobox", { name: "Sort" })).toHaveValue("rank");
    expect(lastPage()).toMatchObject({ fvals: { tradition: "occult", rank: "1..3", cantrip: "1", rarity: "rare" }, sort: "rank" });
  });
});

describe("what the filters response shapes", () => {
  it("a range that replaces level takes its place; otherwise level stays first", async () => {
    await openSpells();
    expect(screen.queryByLabelText("Lowest level")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Lowest rank")).toBeInTheDocument();
  });

  it("keeps level when nothing replaces it", async () => {
    renderPage("/?kind=item");
    await screen.findByLabelText("Lowest price");
    expect(screen.getByLabelText("Lowest level")).toBeInTheDocument();
  });

  it("shows each choice with its count, and a choice with none left reads 0 and stays", async () => {
    await openSpells();
    expect(screen.getByRole("button", { name: "Occult 211" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unique 0" })).toBeInTheDocument();
  });

  it("asks again with the filters set, and counts the choices the server sends", async () => {
    const user = userEvent.setup();
    await openSpells();
    packsApi.fetchRulesFilters.mockImplementation(() =>
      Promise.resolve({
        ...SPELL_FILTERS,
        filters: SPELL_FILTERS.filters.map((f) =>
          f.key === "rarity" ? { ...f, choices: f.choices.map((c) => ({ ...c, count: 0 })) } : f,
        ),
      }),
    );
    await user.click(screen.getByRole("button", { name: /^Occult/ }));
    expect(await screen.findByRole("button", { name: "Common 0" })).toBeInTheDocument();
  });

  it("a kind with no filters is stage 1's row: level, search, no sort, no set count", async () => {
    packsApi.fetchRulesFilters.mockResolvedValue({ filters: [], sorts: [{ key: "name", label: "A–Z" }] });
    renderPage("/?kind=spell&lvlmin=2&q=calm");
    await screen.findByRole("button", { name: "Calm" });
    expect(screen.getByLabelText("Lowest level")).toBeInTheDocument();
    expect(screen.getByLabelText(/Search spells/)).toBeInTheDocument();
    expect(screen.queryByText(/ set$/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear them" })).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Sort" })).not.toBeInTheDocument();
  });

  it("is stage 1's row when the filters do not load", async () => {
    packsApi.fetchRulesFilters.mockRejectedValue(new Error("no"));
    renderPage("/?kind=spell");
    await screen.findByRole("button", { name: "Calm" });
    expect(screen.getByLabelText(/Search spells/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Tradition" })).not.toBeInTheDocument();
  });
});

describe("traits, typed", () => {
  it("adds a trait by typing it, shows a chip, and removes it with its ×", async () => {
    const user = userEvent.setup();
    await openSpells();
    expect(screen.queryByRole("group", { name: "Traits" })).not.toBeInTheDocument(); // not buttons: 13 choices
    await user.type(screen.getByPlaceholderText("Add a trait"), "undead{Enter}");
    await waitFor(() => expect(here).toBe("/?kind=spell&f_traits=undead"));
    await waitFor(() => expect(lastPage().fvals).toEqual({ traits: "undead" }));
    const remove = screen.getByRole("button", { name: "Remove Undead" });
    expect(screen.getByPlaceholderText("Add a trait")).toHaveValue("");
    await user.click(remove);
    await waitFor(() => expect(here).toBe("/?kind=spell"));
    expect(screen.queryByRole("button", { name: "Remove Undead" })).not.toBeInTheDocument();
  });

  it("ignores a word that is not a trait", async () => {
    const user = userEvent.setup();
    await openSpells();
    await user.type(screen.getByPlaceholderText("Add a trait"), "nonsense{Enter}");
    expect(here).toBe("/?kind=spell");
  });
});

describe("Clear them", () => {
  it("says how many are set, and clears the system's filters, the level and the search", async () => {
    const user = userEvent.setup();
    renderPage("/?kind=item&f_price=..5&lvlmin=2&q=kit");
    await screen.findByText("· 3 set");
    await user.click(screen.getByRole("button", { name: "Clear them" }));
    await waitFor(() => expect(here).toBe("/?kind=item"));
    expect(screen.queryByText(/ set$/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/Search equipment/)).toHaveValue("");
  });

  it("counts a rank that replaces level once", async () => {
    await openSpells("/?kind=spell&f_rank=1..3&f_tradition=occult");
    expect(await screen.findByText("· 2 set")).toBeInTheDocument();
  });

  it("is not there with nothing set", async () => {
    await openSpells();
    expect(screen.queryByRole("button", { name: "Clear them" })).not.toBeInTheDocument();
  });
});

describe("sort", () => {
  it("is a labelled select, only with more than one sort; A–Z leaves the address bare", async () => {
    const user = userEvent.setup();
    await openSpells();
    const sort = screen.getByRole("combobox", { name: "Sort" });
    expect(sort).toHaveValue("name");
    await user.selectOptions(sort, "rank");
    await waitFor(() => expect(here).toBe("/?kind=spell&sort=rank"));
    await waitFor(() => expect(lastPage().sort).toBe("rank"));
    await user.selectOptions(screen.getByRole("combobox", { name: "Sort" }), "name");
    await waitFor(() => expect(here).toBe("/?kind=spell"));
  });

  it("is not shown for a kind with only A–Z", async () => {
    renderPage("/?kind=item");
    await screen.findByLabelText("Lowest price");
    await screen.findByRole("button", { name: "Calm" });
    expect(screen.queryByRole("combobox", { name: "Sort" })).not.toBeInTheDocument();
  });
});

describe("paging", () => {
  it("changing a filter goes back to page 1", async () => {
    const user = userEvent.setup();
    await openSpells("/?kind=spell&page=3");
    await user.click(screen.getByRole("button", { name: /^Occult/ }));
    await waitFor(() => expect(here).toBe("/?kind=spell&f_tradition=occult"));
    await waitFor(() => expect(lastPage()).toMatchObject({ page: 1 }));
  });
});

describe("on a phone", () => {
  const narrow = () => {
    window.matchMedia = (q) => ({
      matches: q === "(max-width: 640px)",
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
    });
  };

  it("keeps rank and search in view and folds the rest behind Filters (N)", async () => {
    narrow();
    const user = userEvent.setup();
    renderPage("/?kind=spell&f_tradition=occult&f_rank=1..3");
    const toggle = await screen.findByRole("button", { name: "Filters (1)" });
    expect(screen.getByLabelText("Lowest rank")).toBeInTheDocument();
    expect(screen.getByLabelText(/Search spells/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Occult/ })).not.toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const panel = document.getElementById(toggle.getAttribute("aria-controls"));
    expect(panel).not.toBeNull();
    expect(within(panel).getByRole("button", { name: /^Occult/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(panel).getByRole("checkbox", { name: "Cantrips" })).toBeInTheDocument();

    await user.click(within(panel).getByRole("button", { name: /^Arcane/ }));
    await waitFor(() => expect(here).toContain("f_tradition=occult%2Carcane"));
    await user.click(screen.getByRole("button", { name: "Close filters" }));
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveFocus();
    expect(screen.queryByRole("button", { name: /^Occult/ })).not.toBeInTheDocument();
  });

  it("says Filters (0) with none set", async () => {
    narrow();
    renderPage("/?kind=spell");
    expect(await screen.findByRole("button", { name: "Filters (0)" })).toBeInTheDocument();
  });

  it("has no fold for a kind whose only filter is the level's", async () => {
    narrow();
    packsApi.fetchRulesFilters.mockResolvedValue({ filters: [SPELL_FILTERS.filters[0]], sorts: [] });
    renderPage("/?kind=spell");
    await screen.findByLabelText("Lowest rank");
    expect(screen.queryByRole("button", { name: /^Filters/ })).not.toBeInTheDocument();
  });
});
