/**
 * LIB-1 · The rules library (#1241): systems, kinds, a kind, an opened record,
 * nothing loaded, who sees GM-only counts, "Use it in a campaign…" and
 * "Copy a link to it".
 */

import { useEffect } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import RulesLibrary, { campaignsPlaying, inCampaignPath, libraryLink } from "./RulesLibrary.jsx";

const campaignsApi = vi.hoisted(() => ({ fetchCampaigns: vi.fn() }));
const packsApi = vi.hoisted(() => ({
  fetchRulesLibrary: vi.fn(),
  listPacks: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
}));
const rulesApi = vi.hoisted(() => ({ searchRules: vi.fn() }));
const auth = vi.hoisted(() => ({ user: { id: "u1", is_admin: false } }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...campaignsApi }));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/handouts.js", async (importOriginal) => ({ ...(await importOriginal()), ...rulesApi }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const PF = { id: "g-pf", key: "pf2e", name: "Pathfinder 2e", packs: [{ id: "p1", name: "Pathfinder 2e core" }], gm_visible: true };
const DND = { id: "g-dnd", key: "dnd5e", name: "D&D 5e (SRD 5.2.1)", packs: [{ id: "p2", name: "SRD 5.2.1" }], gm_visible: false };
const KINDS = {
  kinds: [
    { kind: "spell", label: "Spells", count: 1486, gm_only: 0 },
    { kind: "creature", label: "Creatures", count: 1152, gm_only: 1 },
  ],
  packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
  gm_only_total: 1,
};
const KELP = {
  id: "e-kelp",
  kind: "creature",
  name: "Kelp strangler",
  level: 4,
  traits: ["Plant"],
  summary: "A mass of fronds.",
  visibility: "public",
  source: { pack_name: "Pathfinder 2e core" },
};
const KELP_FULL = { ...KELP, body_md: "A mass of fronds that lies flat on the water.", source_ref: { book: "Monster Core", page: 214 } };

let here;
function Where() {
  const loc = useLocation();
  useEffect(() => {
    here = loc.pathname + loc.search;
  });
  return null;
}
const renderPage = (url = "/rules") =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <RulesLibrary />
      <Where />
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  auth.user = { id: "u1", is_admin: false };
  packsApi.fetchRulesLibrary.mockResolvedValue({ systems: [PF, DND] });
  packsApi.listPacks.mockResolvedValue([
    { id: "p1", name: "Pathfinder 2e core", status: "active", system_key: "pf2e", licence: { name: "ORC licence" } },
    { id: "p2", name: "SRD 5.2.1", status: "active", system_key: "dnd5e", licence: { name: "CC BY 4.0" } },
  ]);
  packsApi.fetchRuleKinds.mockResolvedValue(KINDS);
  packsApi.fetchRulesPage.mockResolvedValue({
    total: 1152,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: -1, max: 25 },
    items: [KELP],
  });
  packsApi.fetchReferenceEntry.mockResolvedValue(KELP_FULL);
  rulesApi.searchRules.mockResolvedValue([KELP]);
  campaignsApi.fetchCampaigns.mockResolvedValue([]);
});

describe("the systems", () => {
  it("gives the page its eyebrow, title and the first system's kinds", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { level: 1, name: "Rules library" })).toBeInTheDocument();
    expect(screen.getByText("This instance")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Spells\s*1,486/ })).toBeInTheDocument();
    // No campaign: the library reads, with none.
    expect(packsApi.fetchRuleKinds).toHaveBeenCalledWith("pf2e", null, expect.anything());
  });

  it("offers a pressed button per game system, and changes system in the URL", async () => {
    const user = userEvent.setup();
    renderPage();
    const group = await screen.findByRole("group", { name: "Game system" });
    expect(within(group).getByRole("button", { name: "Pathfinder 2e" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "D&D 5e (SRD 5.2.1)" })).toHaveAttribute("aria-pressed", "false");
    await user.click(within(group).getByRole("button", { name: "D&D 5e (SRD 5.2.1)" }));
    expect(here).toBe("/rules?system=dnd5e");
    await waitFor(() => expect(packsApi.fetchRuleKinds).toHaveBeenLastCalledWith("dnd5e", null, expect.anything()));
    expect(screen.getByRole("button", { name: "D&D 5e (SRD 5.2.1)" })).toHaveAttribute("aria-pressed", "true");
  });

  it("starts on the system in the link", async () => {
    renderPage("/rules?system=dnd5e");
    await screen.findByRole("group", { name: "Game system" });
    await waitFor(() => expect(packsApi.fetchRuleKinds).toHaveBeenCalledWith("dnd5e", null, expect.anything()));
  });

  it("has no system buttons for one system", async () => {
    packsApi.fetchRulesLibrary.mockResolvedValue({ systems: [PF] });
    renderPage();
    await screen.findByRole("button", { name: /Spells/ });
    expect(screen.queryByRole("group", { name: "Game system" })).not.toBeInTheDocument();
  });

  it("shows the licence line of the system's loaded packs", async () => {
    renderPage();
    expect(await screen.findByText(/used under the ORC licence/)).toBeInTheDocument();
    expect(screen.queryByText(/CC BY 4.0/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Licenses & notices" })).toBeInTheDocument();
  });

  it("says so when the licenses couldn't be read, and keeps the rules (#1753)", async () => {
    packsApi.listPacks.mockRejectedValueOnce(new Error("network down"));
    renderPage();
    expect(await screen.findByText(/couldn’t load the packs’ licenses/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Spells/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/used under the ORC licence/)).toBeInTheDocument();
  });
});

describe("the GM-only note", () => {
  it("appears when the server says GM-only records are visible", async () => {
    renderPage();
    expect(await screen.findByText("Counts include 1 entry only GMs see.")).toBeInTheDocument();
  });

  it("is left out when they are not", async () => {
    packsApi.fetchRulesLibrary.mockResolvedValue({ systems: [{ ...PF, gm_visible: false }] });
    packsApi.fetchRuleKinds.mockResolvedValue({ ...KINDS, gm_only_total: 1 });
    renderPage();
    await screen.findByRole("button", { name: /Spells/ });
    expect(screen.queryByText(/only GMs see/)).not.toBeInTheDocument();
  });
});

describe("a kind, and a record opened", () => {
  it("opens a kind, keeping the system, and back returns to the kinds with it", async () => {
    const user = userEvent.setup();
    renderPage("/rules?system=pf2e");
    await user.click(await screen.findByRole("button", { name: /Creatures/ }));
    expect(here).toBe("/rules?system=pf2e&kind=creature");
    expect(await screen.findByRole("button", { name: "Kelp strangler" })).toBeInTheDocument();
    expect(packsApi.fetchRulesPage.mock.calls.at(-1)[1]).toBeNull();
    await user.click(screen.getByRole("link", { name: "‹ All kinds" }));
    expect(here).toBe("/rules?system=pf2e");
  });

  it("opens a row in place with its text and source, and puts it in the URL", async () => {
    const user = userEvent.setup();
    renderPage("/rules?kind=creature");
    await user.click(await screen.findByRole("button", { name: "Kelp strangler" }));
    expect(await screen.findByText("A mass of fronds that lies flat on the water.")).toBeInTheDocument();
    expect(screen.getByText(/Monster Core · p\. 214 · Pathfinder 2e core/)).toBeInTheDocument();
    expect(packsApi.fetchReferenceEntry).toHaveBeenCalledWith("e-kelp", expect.objectContaining({ signal: expect.anything() }));
    expect(packsApi.fetchReferenceEntry.mock.calls[0][1].campaignId).toBeUndefined();
    expect(here).toBe("/rules?kind=creature&open=e-kelp");
    await user.click(screen.getByRole("button", { name: "Kelp strangler" }));
    expect(here).toBe("/rules?kind=creature");
  });

  it("opens the row named by open", async () => {
    renderPage("/rules?system=pf2e&kind=creature&q=Kelp+strangler&open=e-kelp");
    expect(await screen.findByText("A mass of fronds that lies flat on the water.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Kelp strangler" })).toHaveAttribute("aria-expanded", "true");
    expect(packsApi.fetchRulesPage.mock.calls.at(-1)[2]).toMatchObject({ kind: "creature", q: "Kelp strangler" });
  });

  it("opens nothing when open names a row that is not on the page", async () => {
    renderPage("/rules?kind=creature&open=nope");
    await screen.findByRole("button", { name: "Kelp strangler" });
    expect(screen.getByRole("button", { name: "Kelp strangler" })).toHaveAttribute("aria-expanded", "false");
  });

  it("searches the whole library with no campaign", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(await screen.findByLabelText(/Search the library/), "kelp");
    expect(await screen.findByText("Rules · 1")).toBeInTheDocument();
    expect(rulesApi.searchRules).toHaveBeenLastCalledWith("pf2e", null, "kelp", expect.anything());
  });
});

describe("nothing loaded", () => {
  beforeEach(() => packsApi.fetchRulesLibrary.mockResolvedValue({ systems: [] }));

  it("tells an admin where to load a starter pack, with a link", async () => {
    auth.user = { id: "a1", is_admin: true };
    renderPage();
    expect(await screen.findByText(/No rules are loaded on this server yet\./)).toBeInTheDocument();
    expect(screen.getByText(/Load a starter pack in/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Admin → Content packs" })).toHaveAttribute("href", "/admin/packs");
  });

  it("tells anyone else an admin loads them, without a link", async () => {
    renderPage();
    expect(
      await screen.findByText("No rules are loaded on this server yet. An admin loads them in Admin → Content packs."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Content packs/ })).not.toBeInTheDocument();
  });
});

describe("Use it in a campaign…", () => {
  const camp = (over) => ({
    id: "c1",
    name: "The Amberwake Accord",
    is_archived: false,
    my_role: "gm",
    game_system_id: "g-pf",
    game_system_ref: { id: "g-pf", key: "pf2e" },
    ...over,
  });
  const openIt = async (user) => {
    renderPage("/rules?kind=creature&open=e-kelp");
    await user.click(await screen.findByRole("button", { name: /Use it in a campaign/ }));
    return screen.findByRole("dialog", { name: "Use “Kelp strangler” in a campaign" });
  };

  it("lists the live campaigns that play the system, with the part the user has, linking in", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      camp(),
      camp({ id: "c2", name: "Lanterns", my_role: "player" }),
      camp({ id: "c3", name: "Elsewhere", game_system_id: "g-dnd", game_system_ref: { id: "g-dnd", key: "dnd5e" } }),
      camp({ id: "c4", name: "Last year", is_archived: true }),
    ]);
    const dialog = await openIt(userEvent.setup());
    const run = await within(dialog).findByRole("link", { name: "The Amberwake Accord" });
    expect(run).toHaveAttribute("href", "/campaigns/c1/wiki/rules?kind=creature&q=Kelp+strangler&open=e-kelp");
    expect(run.closest("li")).toHaveTextContent("You run it");
    expect(within(dialog).getByRole("link", { name: "Lanterns" }).closest("li")).toHaveTextContent("You play");
    expect(within(dialog).queryByText("Elsewhere")).not.toBeInTheDocument();
    expect(within(dialog).queryByText("Last year")).not.toBeInTheDocument();
    expect(within(dialog).getByText(/Your campaigns that play Pathfinder 2e\./)).toBeInTheDocument();
  });

  it("says so when none play the system, and Cancel closes it and returns focus", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([camp({ game_system_id: "g-dnd", game_system_ref: { id: "g-dnd", key: "dnd5e" } })]);
    const user = userEvent.setup();
    const dialog = await openIt(user);
    expect(await within(dialog).findByText("None of your campaigns play Pathfinder 2e.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: /Use it in a campaign/ })).toHaveFocus();
  });

  it("filters by id or by key, and knows no part when the role is missing", () => {
    expect(campaignsPlaying([camp({ game_system_id: undefined, game_system_ref: { id: "x", key: "pf2e" } })], PF)).toHaveLength(1);
    expect(campaignsPlaying([camp({ game_system_ref: undefined })], PF)).toHaveLength(1);
    expect(campaignsPlaying([camp({ game_system_id: null, game_system_ref: null })], PF)).toHaveLength(0);
    expect(inCampaignPath("c9", KELP)).toBe("/campaigns/c9/wiki/rules?kind=creature&q=Kelp+strangler&open=e-kelp");
  });
});

describe("Copy a link to it", () => {
  const link = () => libraryLink(PF, KELP);

  it("writes the address to the clipboard and says Link copied in a polite live region", async () => {
    const user = userEvent.setup();
    const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    renderPage("/rules?kind=creature&open=e-kelp");
    await user.click(await screen.findByRole("button", { name: "Copy a link to it" }));
    expect(write).toHaveBeenCalledWith(`${window.location.origin}/rules?system=pf2e&kind=creature&q=Kelp+strangler&open=e-kelp`);
    expect(write).toHaveBeenCalledWith(link());
    const note = await screen.findByText("Link copied");
    expect(note).toHaveAttribute("role", "status");
    expect(note).toHaveAttribute("aria-live", "polite");
  });

  it("shows the address in a read-only field when the clipboard refuses", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    renderPage("/rules?kind=creature&open=e-kelp");
    await user.click(await screen.findByRole("button", { name: "Copy a link to it" }));
    const field = await screen.findByRole("textbox", { name: "Link to it" });
    expect(field).toHaveAttribute("readonly");
    expect(field).toHaveValue(link());
    expect(screen.queryByText("Link copied")).not.toBeInTheDocument();
  });
});

it("says how many a search found in one line, not by reading them out (#1723)", async () => {
  const user = userEvent.setup();
  renderPage();
  await user.type(await screen.findByRole("searchbox"), "kelp");
  const hit = await screen.findByText("Kelp strangler");
  expect(screen.getByText("1 result")).toHaveAttribute("role", "status");
  expect(hit.closest("[aria-live], [role=status]")).toBeNull();
});
