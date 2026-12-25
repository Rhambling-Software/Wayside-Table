/**
 * The editor's infobox parts (#1279, D319 to D321): a kind's suggested facts,
 * what Wayside Table already knows, setting a suggestion aside, changing the
 * kind, and the picture's caption and map.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Editor from "./Editor.jsx";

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
const maps = vi.hoisted(() => ({ fetchAtlases: vi.fn(), fetchMaps: vi.fn() }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...maps }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-dana" } }) }));

const SOURCES = { known: { value: "Session 12 · The flooded crypt", source: "sessions", href: "/sessions/s12" } };
const NPC_FACTS = {
  system: "pf2e",
  system_label: "Pathfinder 2e",
  type_label: "NPC",
  suggested: [{ label: "Role" }, { label: "Ancestry" }, { label: "First met", ...SOURCES }],
};
const SETTLEMENT_FACTS = {
  system: "pf2e",
  system_label: "Pathfinder 2e",
  type_label: "Settlement",
  suggested: [{ label: "Region", known: { value: "The Saltmarsh Coast", source: "map" } }, { label: "Size" }, { label: "Role" }],
};

const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Ysolde Marr",
  pronouns: null,
  text: "Captain.",
  sidebar_fields: [{ id: "f1", label: "Role", value: "Captain", audience: { kind: "table" } }],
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

function setup({ entry = {}, path = "/campaigns/campaign-1/wiki/entry-1/edit" } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", role: "gm", display_name: "Dana", characters: [] }]);
  api.fetchLoreEntries.mockResolvedValue([]);
  api.fetchLoreOwners.mockResolvedValue([]);
  api.fetchWikiSettings.mockResolvedValue({ viewer_may_create: "edit" });
  api.fetchWikiTemplates.mockResolvedValue([]);
  api.fetchSuggestedFacts.mockImplementation((_c, type) => Promise.resolve(type === "settlement" ? SETTLEMENT_FACTS : NPC_FACTS));
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry }, relationships: [], sessions: [], links: [], references: [], mentioned_in: [] });
  maps.fetchAtlases.mockResolvedValue([{ id: "a1" }]);
  maps.fetchMaps.mockResolvedValue([
    { id: "m1", name: "The Saltmarsh Coast", has_image: true },
    { id: "m2", name: "Tidewatch hall", has_image: false },
  ]);
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/new" element={<Editor />} />
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
      </Routes>
    </MemoryRouter>,
  );
}

// Wait for the panel itself, not only its heading: on a slow runner the
// heading can be found a moment before its section is (#1331 CI).
const facts = () =>
  waitFor(() => {
    const section = screen.getByRole("heading", { name: "The facts" }).closest("section");
    expect(section).not.toBeNull();
    return section;
  });
const saved = () => api.updateLoreEntry.mock.calls[0][2];

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

describe("Editor — suggested facts", () => {
  it("lists the stored fact first, then the rest empty, with the sub-line and the quiet line", async () => {
    setup();
    const s = await facts();
    expect(within(s).getByText("Suggested for an NPC in Pathfinder 2e")).toBeInTheDocument();
    expect(within(s).getByText("Empty facts aren’t shown.")).toBeInTheDocument();
    const labels = within(s).getAllByRole("textbox", { name: "Fact" }).map((i) => i.value);
    expect(labels).toEqual(["Role", "Ancestry", "First met"]);
    expect(within(s).getAllByRole("textbox", { name: /^Value/ })[0]).toHaveValue("Captain");
  });

  it("names no system for a Generic campaign", async () => {
    setup({ entry: { facts: { ...NPC_FACTS, system: "generic", system_label: "Generic" } } });
    const s = await facts();
    expect(within(s).getByText("Suggested for an NPC")).toBeInTheDocument();
    expect(within(s).queryByText(/in Generic/)).toBeNull();
  });

  it("shows a known value as the placeholder with its source tag, and typing replaces it", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v2" });
    setup();
    const s = await facts();
    const value = within(s).getAllByRole("textbox", { name: /^Value/ })[2];
    expect(value).toHaveAttribute("placeholder", "Session 12 · The flooded crypt");
    expect(value).toHaveValue("");
    expect(within(s).getByText("from sessions")).toBeInTheDocument();
    fireEvent.change(value, { target: { value: "Session 2" } });
    expect(within(s).queryByText("from sessions")).toBeNull();
  });

  it("does not save, or choke on, suggestions left empty", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v2" });
    setup();
    const s = await facts();
    fireEvent.change(within(s).getAllByRole("textbox", { name: /^Value/ })[0], { target: { value: "Harbour captain" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(saved().sidebar_fields).toEqual([{ id: "f1", label: "Role", value: "Harbour captain", audience: { kind: "table" } }]);
    expect(saved().facts_dismissed).toBeUndefined();
  });

  it("sets a removed suggestion aside, and its renamed twin too", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v2" });
    setup();
    const s = await facts();
    await userEvent.click(within(s).getByRole("button", { name: "Remove this fact: Ancestry" }));
    const first = within(s).getAllByRole("textbox", { name: "Fact" })[1];
    fireEvent.change(first, { target: { value: "Met" } });
    fireEvent.change(within(s).getAllByRole("textbox", { name: /^Value/ })[1], { target: { value: "Last spring" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(saved().facts_dismissed).toEqual(["Ancestry", "First met"]);
    expect(saved().sidebar_fields.map((r) => r.label)).toEqual(["Role", "Met"]);
  });

  it("keeps filled facts and adds the new kind's under a divider, with the note, when the kind changes", async () => {
    setup({ entry: { sidebar_fields: [{ id: "f1", label: "Role", value: "Captain", audience: { kind: "table" } }, { id: "f9", label: "Odd", value: "Kept", audience: { kind: "table" } }] } });
    const s = await facts();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "settlement");
    await waitFor(() => expect(api.fetchSuggestedFacts).toHaveBeenCalledWith("campaign-1", "settlement", "entry-1"));
    expect(await screen.findByText("Settlement suggests 3 facts. Your 2 filled facts stay.")).toBeInTheDocument();
    const labels = within(s).getAllByRole("textbox", { name: "Fact" }).map((i) => i.value);
    expect(labels).toEqual(["Role", "Odd", "Region", "Size"]);
    expect(within(s).getByText("Suggested for a Settlement")).toBeInTheDocument();
    expect(within(s).getByText("Suggested for a Settlement in Pathfinder 2e")).toBeInTheDocument();
    expect(within(s).getByText("from the map")).toBeInTheDocument();
    expect(within(s).getAllByRole("textbox", { name: /^Value/ })[0]).toHaveValue("Captain");
  });

  it("starts a new page with its kind's facts, empty", async () => {
    setup({ path: "/campaigns/campaign-1/wiki/new" });
    const s = await facts();
    await waitFor(() => expect(within(s).getAllByRole("textbox", { name: "Fact" })).toHaveLength(3));
    expect(api.fetchSuggestedFacts).toHaveBeenCalledWith("campaign-1", "npc", undefined);
  });
});

describe("Editor — the picture and its caption", () => {
  const picture = async () => (await screen.findByRole("heading", { name: "Picture" })).closest("section");

  it("chooses a map from real buttons, and saves the map and the caption", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v2" });
    setup();
    const p = await picture();
    expect(within(p).getByRole("button", { name: "A picture", pressed: true })).toBeInTheDocument();
    await userEvent.click(within(p).getByRole("button", { name: "A map" }));
    expect(within(p).getByRole("button", { name: "A map", pressed: true })).toBeInTheDocument();
    const coast = await within(p).findByRole("button", { name: "The Saltmarsh Coast" });
    expect(coast).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(coast);
    expect(within(p).getByRole("button", { name: "The Saltmarsh Coast", pressed: true })).toBeInTheDocument();
    fireEvent.change(within(p).getByRole("textbox", { name: "Caption" }), { target: { value: "Kettlebridge on the coast" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(saved()).toMatchObject({ image_map_id: "m1", image_caption: "Kettlebridge on the coast" });
  });

  it("clears the map when the picture is chosen again", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v2" });
    setup({ entry: { image_map: { id: "m1", atlas_id: "a1", name: "The Saltmarsh Coast" } } });
    const p = await picture();
    expect(within(p).getByRole("button", { name: "A map", pressed: true })).toBeInTheDocument();
    await userEvent.click(within(p).getByRole("button", { name: "A picture" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(saved().image_map_id).toBeNull();
  });
});
