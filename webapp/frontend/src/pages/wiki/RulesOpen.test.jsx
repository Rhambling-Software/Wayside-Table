/**
 * The campaign's Rules page, after #1241: the `open` row in the URL, and the
 * door to the server's whole library.
 */

import { useEffect } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import Rules from "./Rules.jsx";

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

const SOURCE = { pack_name: "Pathfinder 2e core" };
const row = (id, name) => ({ id, kind: "creature", name, level: 2, traits: [], summary: "", visibility: "public", source: SOURCE });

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

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { key: "pf2e" } });
  packsApi.listPacks.mockResolvedValue([]);
  sheetsApi.fetchEditableSheets.mockResolvedValue([]);
  rulesApi.searchRules.mockResolvedValue([row("c-broom", "Animated broom")]);
  packsApi.fetchRuleKinds.mockResolvedValue({
    kinds: [{ kind: "creature", label: "Creatures", count: 2, gm_only: 0 }],
    packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
    gm_only_total: 0,
  });
  packsApi.fetchRulesPage.mockResolvedValue({
    total: 2,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: 1, max: 3 },
    items: [row("c-broom", "Animated broom"), row("c-adder", "Blackfen adder")],
  });
  packsApi.fetchReferenceEntry.mockImplementation((id) =>
    Promise.resolve({ ...row(id, id === "c-broom" ? "Animated broom" : "Blackfen adder"), body_md: `The text of ${id}.` }),
  );
});

describe("the open row", () => {
  it("opens the row named by open on the loaded page", async () => {
    renderPage("/?kind=creature&q=adder&open=c-adder");
    expect(await screen.findByText("The text of c-adder.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Blackfen adder" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Animated broom" })).toHaveAttribute("aria-expanded", "false");
    expect(packsApi.fetchReferenceEntry).toHaveBeenCalledWith("c-adder", expect.objectContaining({ campaignId: "c1" }));
  });

  it("opens nothing for a row that is not on the page", async () => {
    renderPage("/?kind=creature&open=gone");
    await screen.findByRole("button", { name: "Animated broom" });
    expect(screen.queryAllByRole("button", { expanded: true })).toHaveLength(0);
  });

  it("writes a row opened, and closed, to the URL", async () => {
    const user = userEvent.setup();
    renderPage("/?kind=creature");
    await user.click(await screen.findByRole("button", { name: "Animated broom" }));
    expect(here).toBe("/?kind=creature&open=c-broom");
    // Another row replaces it; closing it removes it.
    await user.click(screen.getByRole("button", { name: "Blackfen adder" }));
    expect(here).toBe("/?kind=creature&open=c-adder");
    await user.click(screen.getByRole("button", { name: "Blackfen adder" }));
    expect(here).toBe("/?kind=creature");
  });

  it("drops the open row when the page, a filter or the kind changes", async () => {
    const user = userEvent.setup();
    renderPage("/?kind=creature&open=c-broom");
    await screen.findByText("The text of c-broom.");
    await user.selectOptions(screen.getByLabelText("Lowest level"), "2");
    expect(here).toBe("/?kind=creature&lvlmin=2");
  });

  it("opens a search hit by open, too", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(await screen.findByLabelText(/Search the rules/), "broom");
    await user.click(await screen.findByRole("button", { name: "Animated broom" }));
    expect(here).toBe("/?open=c-broom");
    expect(await screen.findByText("The text of c-broom.")).toBeInTheDocument();
  });
});

describe("the whole library", () => {
  it("is a link under the kinds to the library for this campaign's system", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: "The whole library" });
    expect(link).toHaveAttribute("href", "/rules?system=pf2e");
  });

  it("is not there when nothing is loaded", async () => {
    rulesApi.searchRules.mockResolvedValue([]);
    renderPage();
    await screen.findByText(/No rules loaded yet/);
    expect(screen.queryByRole("link", { name: "The whole library" })).not.toBeInTheDocument();
  });
});
