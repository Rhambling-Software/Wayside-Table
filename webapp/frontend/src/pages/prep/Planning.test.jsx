/**
 * Planning (PREP-4, lane 6 PR 4c): its five sections, their empty states,
 * Unpin from Planning (P8(a)), the arcs edited in place (IS-351), and the
 * margin keeping things for later (P11(a)).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import Planning, { sceneLine, sessionsWords, sheetState } from "./Planning.jsx";
import * as planningApi from "../../api/planning.js";
import * as prepApi from "../../api/prep.js";
import * as scenesApi from "../../api/scenes.js";
import * as workbenchApi from "../../api/workbench.js";
import { ApiError } from "../../api/client.js";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";

vi.mock("../../api/planning.js", () => ({
  fetchPlanning: vi.fn(),
  unpinFromPlanning: vi.fn(),
  pinAgainFromPlanning: vi.fn(),
  reorderArcs: vi.fn(),
  restoreArc: vi.fn(),
  createArc: vi.fn(),
  updateArc: vi.fn(),
  deleteArc: vi.fn(),
  fetchArcs: vi.fn(() => Promise.resolve([])),
  fetchQuestPages: vi.fn(() => Promise.resolve([])),
  createQuestPage: vi.fn(),
  saveCanonicalName: vi.fn(),
}));
vi.mock("../../api/prep.js", () => ({
  keepForLater: vi.fn(),
  moveToSheet: vi.fn(),
  removePrepItem: vi.fn(),
  restorePrepItem: vi.fn(),
}));
vi.mock("../../api/scenes.js", () => ({ createScene: vi.fn(), updateScene: vi.fn() }));
vi.mock("../../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  drawWorkbenchItem: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(() => Promise.resolve({})),
}));
vi.mock("../../api/prepLists.js", () => ({
  makeNpc: vi.fn(),
  fetchTables: vi.fn(() =>
    Promise.resolve({ own: [], written: [{ id: "road", name: "On the road", results: ["A cart"] }] }),
  ),
}));
vi.mock("../../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(() => Promise.resolve([])),
  fetchLoreEntriesPage: vi.fn(() => Promise.resolve({ items: [], total: 0 })),
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));
vi.mock("../../api/search.js", () => ({ searchCampaign: vi.fn() }));

const ref = (n) => ({ session_id: `s-${n}`, number: n, title: null });

const PLANNING = {
  campaign: { id: "c-1", name: "The Amberwake Accord" },
  sessions_ahead: [
    {
      id: "s-14",
      number: 14,
      title: null,
      status: "confirmed",
      scheduling_mode: "direct",
      confirmed_time: "2026-09-29T00:00:00Z",
      beats: 3,
      plan_drafted: true,
      has_sheet: true,
      items: 2,
      shelf_cards: 5,
    },
    {
      id: "s-15",
      number: 15,
      title: null,
      status: "proposed",
      scheduling_mode: "tentative",
      confirmed_time: null,
      beats: 0,
      plan_drafted: false,
      has_sheet: false,
      items: 0,
      shelf_cards: 0,
    },
  ],
  pins: [
    {
      pin_id: "p-pike",
      card_kind: "lore",
      title: "Pike",
      snapshot: { kind: "lore", entry_type: "creature", title: "Pike" },
      start: ref(11),
      end: null,
      shelf_start: null,
      pinned: true,
      on_shelf: false,
    },
  ],
  ended_pins: [
    {
      pin_id: "p-marrow",
      card_kind: "lore",
      title: "Captain Marrow",
      snapshot: { kind: "lore", entry_type: "npc", title: "Captain Marrow" },
      start: ref(8),
      end: ref(11),
      shelf_start: null,
      pinned: false,
      on_shelf: false,
    },
  ],
  scenes: [
    { id: "sc-1", name: "The coast road", sort: 0, made_for: null, sessions: [ref(13), ref(14)], total_cards: 3 },
    { id: "sc-3", name: "Kettlebridge", sort: 2, made_for: ref(14), sessions: [], total_cards: 0 },
  ],
  arcs: [
    { id: "a1", title: "The Tidewatch ledger", status: "active", notes: "Since Session 6.", sort_order: 1 },
    { id: "a2", title: "The split key", status: "planned", notes: null, sort_order: 2 },
  ],
  quests: [],
  later: [
    {
      id: "it-1",
      campaign_id: "c-1",
      session_id: null,
      section: "generated",
      kind: "generation",
      snapshot: { kind: "generation", tool_id: "names", title: "Kettlebridge watch", output: { names: ["Brannoc Hale"] } },
      created_at: "2026-09-26T11:20:00Z",
    },
  ],
};

const EMPTY = { ...PLANNING, sessions_ahead: [], pins: [], ended_pins: [], scenes: [], arcs: [], later: [] };

function renderAt(path = "/campaigns/c-1/planning") {
  const router = createMemoryRouter(
    [
      { path: "/campaigns/:id/planning", element: <Planning /> },
      { path: "*", element: <p>Elsewhere</p> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  planningApi.fetchPlanning.mockResolvedValue(PLANNING);
});

const section = (name) => screen.getByRole("heading", { level: 2, name }).closest("section");

describe("the words", () => {
  it("say a sheet's state, a scene's use, and a run of sessions", () => {
    expect(sheetState(PLANNING.sessions_ahead[0])).toBe("3 beats · the plan drafted · 2 kept · 5 cards on the shelf");
    expect(sheetState(PLANNING.sessions_ahead[1])).toBe("Nothing yet");
    expect(sceneLine(PLANNING.scenes[0])).toBe("Sessions 13–14 · 3 cards");
    expect(sceneLine(PLANNING.scenes[1])).toBe("Made for Session 14 · empty");
    expect(sessionsWords([ref(9), ref(12), ref(14)])).toBe("Sessions 9, 12 and 14");
  });
});

describe("Planning (PREP-4)", () => {
  it("draws the five sections, in order, with no Foundry (P2)", async () => {
    renderAt();
    // The loading state has the same heading, so wait for the page's label.
    expect(await screen.findByText("The Amberwake Accord · for the GM")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Planning" })).toBeInTheDocument();
    expect(screen.getByText("GMs only")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Sessions ahead",
      "Carried forward",
      "Scenes",
      "Story arcs",
      "For later",
    ]);
    const ahead = section("Sessions ahead");
    expect(within(ahead).getByRole("link", { name: "Open the sheet" })).toHaveAttribute("href", "/sessions/s-14/prep");
    expect(within(ahead).getByRole("link", { name: "Start its sheet" })).toHaveAttribute("href", "/sessions/s-15/prep");
    expect(within(ahead).getByText(/pencilled in/)).toBeInTheDocument();
    expect(within(section("Carried forward")).getByText("Pinned in Session 11 · on the sheets")).toBeInTheDocument();
    expect(screen.getByText(/Ended: Captain Marrow, carried Sessions 8 to 11\./)).toBeInTheDocument();
    expect(within(section("Scenes")).getByText("Made for Session 14 · empty")).toBeInTheDocument();
    expect(screen.queryByText(/Foundry/)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Generation history" })).toHaveAttribute(
      "href",
      "/campaigns/c-1/planning/history",
    );
  });

  it("says what fills each section of a campaign just started", async () => {
    planningApi.fetchPlanning.mockResolvedValue(EMPTY);
    renderAt();
    expect(await screen.findByText(/Nothing scheduled\. Propose a session/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing pinned yet\./)).toBeInTheDocument();
    expect(screen.getByText(/No scenes yet\./)).toBeInTheDocument();
    expect(screen.getByText("No arcs yet.")).toBeInTheDocument();
    expect(screen.getByText(/Nothing kept for later\./)).toBeInTheDocument();
  });

  it("stops a player who followed a link (D65)", async () => {
    planningApi.fetchPlanning.mockRejectedValue(new ApiError("Forbidden", 403));
    renderAt();
    expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
    expect(
      screen.getByText(/Planning is for the GMs of this campaign\./),
    ).toBeInTheDocument();
  });

  it("says it would not load, with Try again", async () => {
    planningApi.fetchPlanning.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderAt();
    expect(await screen.findByText("Wayside Table couldn’t load Planning")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The Amberwake Accord · for the GM")).toBeInTheDocument();
  });
});

describe("Carried forward (P8(a))", () => {
  it("unpins at the last session played, and Undo pins it again", async () => {
    planningApi.unpinFromPlanning.mockResolvedValue({ stopped_at: ref(13), pin: {} });
    planningApi.pinAgainFromPlanning.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Unpin Pike" }));
    expect(planningApi.unpinFromPlanning).toHaveBeenCalledWith("c-1", "p-pike");
    expect(await screen.findByText("Unpinned Pike")).toBeInTheDocument();
    expect(screen.getByText(/It stops at Session 13/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(planningApi.pinAgainFromPlanning).toHaveBeenCalledWith("c-1", "p-pike");
  });
});

describe("Story arcs (IS-351)", () => {
  it("moves an arc either way, by key or by button (PR-053)", async () => {
    planningApi.reorderArcs.mockResolvedValue([]);
    renderAt();
    const grip = await screen.findByRole("button", { name: /^Move The split key: 2 of 2/ });
    grip.focus();
    await userEvent.keyboard("{ArrowUp}");
    expect(planningApi.reorderArcs).toHaveBeenCalledWith("c-1", ["a2", "a1"]);
    // Said where it went, for a screen reader.
    expect(await screen.findByText("The split key moved to 1 of 2.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Move The Tidewatch ledger down" }));
    expect(planningApi.reorderArcs).toHaveBeenLastCalledWith("c-1", ["a2", "a1"]);
  });

  it("edits in place, and says so against the arcs when it did not save (PR-054)", async () => {
    planningApi.updateArc.mockRejectedValueOnce(new ApiError("Server error", 500)).mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Edit The split key" }));
    const title = screen.getByRole("textbox", { name: "Title" });
    await userEvent.clear(title);
    await userEvent.type(title, "The half key");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Where it stands" }), "active");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Wayside Table couldn’t save the arc")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue("The half key");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(planningApi.updateArc).toHaveBeenLastCalledWith("c-1", "a2", { title: "The half key", status: "active", notes: null });
  });

  it("doesn't write over an arc somebody else changed, and loads theirs when asked (#1633)", async () => {
    const at = (n) => `2026-09-26T11:20:0${n}Z`;
    const arcs = (title, n) => ({ ...PLANNING, arcs: [{ id: "a2", title, status: "planned", notes: null, sort_order: 1, updated_at: at(n) }] });
    planningApi.fetchPlanning.mockResolvedValueOnce(arcs("The split key", 1)).mockResolvedValue(arcs("The whole key", 2));
    planningApi.updateArc.mockRejectedValueOnce(new ApiError("Someone changed this", 409)).mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Edit The split key" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Notes" }), "Mine");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(planningApi.updateArc.mock.lastCall[2]).toMatchObject({ notes: "Mine", expected_updated_at: at(1) });
    expect(await screen.findByText("Someone else changed this arc while you were editing")).toBeInTheDocument();
    expect(screen.queryByText("Wayside Table couldn’t save the arc")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Notes" })).toHaveValue("Mine");

    await userEvent.click(screen.getByRole("button", { name: "Load their changes" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue("The whole key"));
    expect(screen.queryByText("Someone else changed this arc while you were editing")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(planningApi.updateArc.mock.lastCall[2]).toMatchObject({ title: "The whole key", expected_updated_at: at(2) });
  });

  it("deletes with no question, and Undo restores it (PR-019)", async () => {
    planningApi.deleteArc.mockResolvedValue(null);
    planningApi.restoreArc.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Edit The split key" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(planningApi.deleteArc).toHaveBeenCalledWith("c-1", "a2");
    expect(await screen.findByText("Deleted “The split key”")).toBeInTheDocument();
    expect(screen.getByText("Its notes went with it.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(planningApi.restoreArc).toHaveBeenCalledWith("c-1", "a2");
  });

  it("adds an arc", async () => {
    planningApi.createArc.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: /Add an arc/ }));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "The paper money");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(planningApi.createArc).toHaveBeenCalledWith("c-1", { title: "The paper money", status: "planned", notes: null });
  });

  it("closes the form when a second try saves the new arc, so it is not saved twice (#1753)", async () => {
    planningApi.createArc.mockRejectedValueOnce(new Error("network down")).mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: /Add an arc/ }));
    await userEvent.type(screen.getByRole("textbox", { name: "Title" }), "The paper money");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "Title" })).not.toBeInTheDocument());
    expect(planningApi.createArc).toHaveBeenCalledTimes(2);
  });

  it("names what it couldn’t do, with the server's own reason (#1753)", async () => {
    planningApi.reorderArcs.mockRejectedValue(new ApiError("Those are not this campaign's arcs.", 422));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Move The Tidewatch ledger down" }));
    expect(await screen.findByText("Wayside Table couldn’t move “The Tidewatch ledger”")).toBeInTheDocument();
    expect(screen.getByText(/Those are not this campaign's arcs\./)).toBeInTheDocument();
    expect(screen.queryByText(/still here/)).not.toBeInTheDocument();
  });

  it("ties a missing title to its box (#1754)", async () => {
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: /Add an arc/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveAccessibleDescription("Give the arc a title.");
  });
});

describe("For later (IS-352, P11(a))", () => {
  it("moves a kept thing to the next session's sheet, or removes it with an undo", async () => {
    prepApi.moveToSheet.mockResolvedValue({});
    prepApi.removePrepItem.mockResolvedValue({});
    prepApi.restorePrepItem.mockResolvedValue({});
    renderAt();
    const later = await waitFor(() => section("For later"));
    await userEvent.click(within(later).getByRole("button", { name: "Move to Session 14’s sheet" }));
    expect(prepApi.moveToSheet).toHaveBeenCalledWith("it-1", "s-14");
    await userEvent.click(within(section("For later")).getByRole("button", { name: "Remove: Kettlebridge watch" }));
    expect(await screen.findByText("Removed Kettlebridge watch")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(prepApi.restorePrepItem).toHaveBeenCalledWith("it-1");
  });

  it("keeps what the margin makes for later, and offers no shelf (IS-353)", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      id: "run-1",
      tool_id: "description",
      status: "ready",
      output: { paragraph: "Fog on the coast road." },
    });
    prepApi.keepForLater.mockResolvedValue({ id: "it-2" });
    renderAt();
    await screen.findByText("The Amberwake Accord · for the GM");
    const margin = screen.getByRole("complementary", { name: "Tools" });
    await userEvent.click(within(margin).getByRole("button", { name: /^Improv/ }));
    await userEvent.type(within(margin).getByRole("textbox", { name: "What to describe" }), "the coast road");
    await userEvent.click(within(margin).getByRole("button", { name: "Write it" }));
    // Made for no session.
    expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c-1", "description", { subject: "the coast road" }, null);
    await userEvent.click(await within(margin).findByRole("button", { name: "Keep for later" }));
    expect(prepApi.keepForLater).toHaveBeenCalledWith("c-1", { kind: "generation", generation_result_id: "run-1" });
    expect(await within(margin).findByText("Kept for later")).toBeInTheDocument();
    expect(within(margin).queryByRole("button", { name: /Add to shelf/ })).not.toBeInTheDocument();
  });
});

describe("Scenes (IS-349)", () => {
  it("renames a scene in place", async () => {
    scenesApi.updateScene.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Rename Kettlebridge" }));
    const field = screen.getByRole("textbox", { name: "Scene name" });
    await userEvent.clear(field);
    await userEvent.type(field, "Kettlebridge at dusk");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(scenesApi.updateScene).toHaveBeenCalledWith("c-1", "sc-3", { name: "Kettlebridge at dusk" });
  });
});

/* ── The campaign's switch for AI features (#1857) ────────────────────────── */

const NEEDS = { title: "AI features need something", text: "Ask Dana.", action: null };

describe("AI features, on Prep", () => {
  afterEach(() => useCampaignAi.mockReset());
  const tools = () => within(screen.getByRole("complementary", { name: "Tools" }));

  it("leaves out what AI writes while they are off", async () => {
    useCampaignAi.mockReturnValue({ on: false, known: true, writing: null, recording: null });
    renderAt();
    await screen.findByText("The Amberwake Accord · for the GM");
    expect(tools().getByRole("button", { name: /^Names/ })).toBeInTheDocument();
    // What needs no AI is still in them (#1858).
    await userEvent.click(tools().getByRole("button", { name: /^NPCs/ }));
    expect(tools().getByRole("button", { name: "Make an NPC" })).toBeInTheDocument();
    expect(tools().queryByRole("button", { name: /with AI/ })).toBeNull();
    await userEvent.click(tools().getByRole("button", { name: /^Improv/ }));
    expect(await tools().findByRole("button", { name: "Roll" })).toBeInTheDocument();
    expect(tools().queryByRole("button", { name: /Read-aloud|Loot|Rumors/ })).toBeNull();
    await userEvent.click(tools().getByRole("button", { name: "New table" }));
    expect(tools().queryByRole("button", { name: /with AI/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Suggest arcs" })).toBeNull();
  });

  it("grays them out with 1 note when they can't be used now", async () => {
    useCampaignAi.mockReturnValue({ on: true, known: true, writing: NEEDS, recording: NEEDS });
    renderAt();
    await screen.findByText("The Amberwake Accord · for the GM");
    expect(screen.getAllByText(/AI features need something\. Ask Dana\./)).toHaveLength(1);
    await userEvent.click(tools().getByRole("button", { name: /^NPCs/ }));
    expect(tools().getByRole("button", { name: "Make an NPC" })).toBeEnabled();
    expect(tools().getByRole("button", { name: "Make one with AI" })).toBeDisabled();
    await userEvent.click(tools().getByRole("button", { name: /^Improv/ }));
    expect(tools().getByRole("button", { name: "Random table" })).toBeEnabled();
    expect(tools().getByRole("button", { name: "Loot" })).toBeDisabled();
    expect(tools().getByRole("button", { name: /^Names/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Suggest arcs" })).toBeDisabled();
  });
});
