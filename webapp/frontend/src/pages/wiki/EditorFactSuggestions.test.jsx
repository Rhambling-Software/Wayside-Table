/**
 * The editor's facts panel with a session's suggestion under a fact (#1280,
 * lane 6i/6j): Use it fills the row from the server's write and moves the base
 * version on, Not this one sets it aside, and other unsaved edits are kept.
 */

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  applyFactSuggestion: vi.fn(),
  dismissFactSuggestion: vi.fn(),
}));
const maps = vi.hoisted(() => ({ fetchAtlases: vi.fn(), fetchMaps: vi.fn() }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...maps }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-dana" } }) }));

const NPC_FACTS = {
  system: "pf2e",
  system_label: "Pathfinder 2e",
  type_label: "NPC",
  suggested: [{ label: "Role" }, { label: "Status" }],
};
const SUGG = {
  id: "fs-1",
  label: "Status",
  old_value: "Alive",
  value: "Dead",
  quote: "She went under with the bell.",
  speaker: "Wren",
  at_seconds: 3860,
  status: "pending",
  written: true,
  session: { id: "s12", number: 12, title: "The drowned bell" },
};
const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Ysolde Marr",
  pronouns: null,
  text: "Captain.",
  sidebar_fields: [
    { id: "f1", label: "Role", value: "Captain", audience: { kind: "table" } },
    { id: "f2", label: "Status", value: "Alive", audience: { kind: "gm" } },
  ],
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
  fact_suggestions: [SUGG],
};

function setup(entry = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", role: "gm", display_name: "Dana", characters: [] }]);
  api.fetchLoreEntries.mockResolvedValue([]);
  api.fetchLoreOwners.mockResolvedValue([]);
  api.fetchWikiSettings.mockResolvedValue({ viewer_may_create: "edit" });
  api.fetchWikiTemplates.mockResolvedValue([]);
  api.fetchSuggestedFacts.mockResolvedValue(NPC_FACTS);
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry }, relationships: [], sessions: [], links: [], references: [], mentioned_in: [] });
  maps.fetchAtlases.mockResolvedValue([]);
  maps.fetchMaps.mockResolvedValue([]);
  return render(
    <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/edit"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
      </Routes>
    </MemoryRouter>,
  );
}

const panel = async () => (await screen.findByRole("heading", { name: "The facts" })).closest("section");

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

describe("Editor — a fact a session may have changed", () => {
  it("shows the suggestion under its fact, with the quote inline", async () => {
    setup();
    const s = await panel();
    const group = within(s).getByRole("group", { name: "Suggestion for Status" });
    expect(within(group).getByText("Session 12")).toBeInTheDocument();
    expect(group).toHaveTextContent("suggests “Dead”");
    expect(within(group).getByText("“She went under with the bell.”").closest("blockquote")).toBeInTheDocument();
    expect(group).toHaveTextContent("— Wren, Session 12 at 1:04:20");
    expect(within(group).getByRole("button", { name: "Use it: Status Dead" })).toBeInTheDocument();
    expect(within(group).getByRole("button", { name: "Not this one: Status Dead" })).toBeInTheDocument();
  });

  it("shows it when the page answers before the person's role is known (#1724)", async () => {
    let role;
    setup();
    api.fetchCampaigns.mockReset().mockReturnValue(new Promise((r) => (role = r)));
    cleanup();
    render(
      <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/edit"]}>
        <Routes>
          <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
        </Routes>
      </MemoryRouter>,
    );
    await waitFor(() => expect(api.fetchLoreEntry).toHaveBeenCalled());
    await act(async () => {});
    await act(async () => role([{ id: "campaign-1", my_role: "gm" }]));
    expect(within(await panel()).getByRole("group", { name: "Suggestion for Status" })).toBeInTheDocument();
  });

  it("shows nothing when the page has no pending suggestion", async () => {
    setup({ fact_suggestions: [] });
    const s = await panel();
    expect(within(s).queryByRole("group")).toBeNull();
  });

  it("Use it sets the row, keeps other edits, and the next save carries the new version", async () => {
    api.applyFactSuggestion.mockResolvedValue({
      suggestion: { ...SUGG, status: "used" },
      sidebar_fields: [
        { id: "f1", label: "Role", value: "Captain", audience: { kind: "table" } },
        { id: "f2", label: "Status", value: "Dead", audience: { kind: "gm" } },
      ],
      version_id: "v2",
    });
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, version_id: "v3" });
    setup();
    const s = await panel();
    const role = within(s).getAllByRole("textbox", { name: /^Value/ })[0];
    fireEvent.change(role, { target: { value: "Harbour captain" } });
    await userEvent.click(within(s).getByRole("button", { name: "Use it: Status Dead" }));
    await waitFor(() => expect(api.applyFactSuggestion).toHaveBeenCalledWith("campaign-1", "fs-1"));
    await waitFor(() => expect(within(s).queryByRole("group")).toBeNull());
    const values = within(s).getAllByRole("textbox", { name: /^Value/ });
    expect(values[1]).toHaveValue("Dead");
    expect(values[0]).toHaveValue("Harbour captain");
    await waitFor(() => expect(values[1]).toHaveFocus());

    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    const body = api.updateLoreEntry.mock.calls[0][2];
    expect(body.base_version_id).toBe("v2");
    expect(body.sidebar_fields.map((r) => [r.label, r.value])).toEqual([
      ["Role", "Harbour captain"],
      ["Status", "Dead"],
    ]);
  });

  it("Use it with nothing else edited leaves the form with nothing to save", async () => {
    api.applyFactSuggestion.mockResolvedValue({
      suggestion: SUGG,
      sidebar_fields: [
        { id: "f1", label: "Role", value: "Captain", audience: { kind: "table" } },
        { id: "f2", label: "Status", value: "Dead", audience: { kind: "gm" } },
      ],
      version_id: "v2",
    });
    setup();
    const s = await panel();
    await userEvent.click(within(s).getByRole("button", { name: "Use it: Status Dead" }));
    await waitFor(() => expect(within(s).queryByRole("group")).toBeNull());
    expect(api.updateLoreEntry).not.toHaveBeenCalled();
  });

  it("says on the suggestion that it was not written, and keeps it", async () => {
    api.applyFactSuggestion.mockRejectedValue(Object.assign(new Error("down"), { status: 500 }));
    setup();
    const s = await panel();
    await userEvent.click(within(s).getByRole("button", { name: "Use it: Status Dead" }));
    expect(await within(s).findByText("Wayside Table couldn’t write it. The suggestion is still here. Try again.")).toBeInTheDocument();
    expect(within(s).getByRole("group", { name: "Suggestion for Status" })).toBeInTheDocument();
    expect(within(s).getAllByRole("textbox", { name: /^Value/ })[1]).toHaveValue("Alive");
  });

  it("Not this one sets it aside and puts focus back on the fact", async () => {
    api.dismissFactSuggestion.mockResolvedValue({ ...SUGG, status: "rejected" });
    setup();
    const s = await panel();
    await userEvent.click(within(s).getByRole("button", { name: "Not this one: Status Dead" }));
    await waitFor(() => expect(api.dismissFactSuggestion).toHaveBeenCalledWith("campaign-1", "fs-1"));
    await waitFor(() => expect(within(s).queryByRole("group")).toBeNull());
    expect(within(s).getAllByRole("textbox", { name: /^Value/ })[1]).toHaveFocus();
    expect(within(s).getAllByRole("textbox", { name: /^Value/ })[1]).toHaveValue("Alive");
  });
});
