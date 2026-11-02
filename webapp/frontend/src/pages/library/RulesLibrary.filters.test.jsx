/**
 * LIB-1 · The library's system filters (#1242): it asks the library's fetchers
 * (no campaign), and "Copy a link to it" carries the filters and the sort.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import RulesLibrary, { libraryLink } from "./RulesLibrary.jsx";

const packsApi = vi.hoisted(() => ({
  fetchRulesLibrary: vi.fn(),
  listPacks: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
  fetchRulesFilters: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaigns: vi.fn(() => Promise.resolve([])),
}));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({
  ...(await importOriginal()),
  searchRules: vi.fn(() => Promise.resolve([])),
}));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u1", is_admin: false } }) }));

const PF = { id: "g-pf", key: "pf2e", name: "Pathfinder 2e", packs: [{ id: "p1", name: "Pathfinder 2e core" }], gm_visible: true };
const SPELL = {
  id: "s-calm",
  kind: "spell",
  name: "Calm",
  level: 2,
  traits: [],
  summary: "Soothes.",
  visibility: "public",
  source: { pack_name: "Pathfinder 2e core" },
};
const FILTERS = {
  filters: [
    {
      key: "tradition",
      label: "Tradition",
      type: "multi",
      unit: null,
      replaces: null,
      choices: [
        { value: "occult", label: "Occult", count: 211 },
        { value: "primal", label: "Primal", count: 198 },
      ],
      range: null,
      count: null,
    },
  ],
  sorts: [
    { key: "name", label: "A–Z" },
    { key: "rank", label: "Rank" },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  packsApi.fetchRulesLibrary.mockResolvedValue({ systems: [PF] });
  packsApi.listPacks.mockResolvedValue([]);
  packsApi.fetchRuleKinds.mockResolvedValue({
    kinds: [{ kind: "spell", label: "Spells", count: 211, gm_only: 0 }],
    packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
    gm_only_total: 0,
  });
  packsApi.fetchRulesPage.mockResolvedValue({
    total: 211,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: 1, max: 10 },
    items: [SPELL],
  });
  packsApi.fetchRulesFilters.mockResolvedValue(FILTERS);
  packsApi.fetchReferenceEntry.mockResolvedValue({ ...SPELL, body_md: "Calm down." });
});

describe("the library's system filters", () => {
  it("asks the library's fetchers, with no campaign, and the filters from the address", async () => {
    render(
      <MemoryRouter initialEntries={["/rules?kind=spell&f_tradition=occult&sort=rank"]}>
        <RulesLibrary />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("button", { name: "Occult 211" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(packsApi.fetchRulesFilters).toHaveBeenCalled());
    expect(packsApi.fetchRulesFilters.mock.calls[0][0]).toBe("pf2e");
    expect(packsApi.fetchRulesFilters.mock.calls[0][1]).toBeNull();
    expect(packsApi.fetchRulesFilters.mock.calls[0][2]).toMatchObject({ kind: "spell", fvals: { tradition: "occult" } });
    expect(packsApi.fetchRulesPage.mock.calls.at(-1)[2]).toMatchObject({ fvals: { tradition: "occult" }, sort: "rank" });
  });

  it("Copy a link to it carries the filters and the sort", async () => {
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    render(
      <MemoryRouter initialEntries={["/rules?kind=spell&f_tradition=occult&f_rank=1..3&sort=rank&open=s-calm"]}>
        <RulesLibrary />
      </MemoryRouter>,
    );
    await user.click(await screen.findByRole("button", { name: "Copy a link to it" }));
    const link = new URL(write.mock.calls[0][0]);
    expect(link.pathname).toBe("/rules");
    expect(Object.fromEntries(link.searchParams)).toEqual({
      system: "pf2e",
      kind: "spell",
      q: "Calm",
      open: "s-calm",
      f_tradition: "occult",
      f_rank: "1..3",
      sort: "rank",
    });
  });

  it("libraryLink alone is as it was", () => {
    expect(libraryLink(PF, SPELL)).toBe(`${window.location.origin}/rules?system=pf2e&kind=spell&q=Calm&open=s-calm`);
  });
});
