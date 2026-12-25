/**
 * The prep sheet (PREP-1, lane 6): its states, its sections, and the saving
 * that has no Save button (D40).
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import PrepSheet from "./PrepSheet.jsx";
import * as prepApi from "../../api/prep.js";
import * as sessionsApi from "../../api/sessions.js";
import * as shelfApi from "../../api/shelf.js";
import * as scenesApi from "../../api/scenes.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/prep.js", () => ({
  fetchPrepSheet: vi.fn(),
  savePrepSheet: vi.fn(),
  draftPlan: vi.fn(),
  adoptPlanDraft: vi.fn(),
  planPartToShelf: vi.fn(),
  insertPrepItem: vi.fn(),
  removePrepItem: vi.fn(),
  restorePrepItem: vi.fn(),
  pinPrepItem: vi.fn(),
  unpinPrepItem: vi.fn(),
  shelvePrepItem: vi.fn(),
  unpinCarried: vi.fn(),
  pinCarriedAgain: vi.fn(),
  shelveCarried: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => ({ fetchRsvps: vi.fn(), fetchSession: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({ fetchShelf: vi.fn(), updateShelfCard: vi.fn(), addShelfCard: vi.fn() }));
// The margin (4b) reads what is open and how many articles there are; the
// sheet's own tests only need it to be quiet.
vi.mock("../../api/planning.js", () => ({
  fetchArcs: vi.fn(() => Promise.resolve([])),
  fetchQuestPages: vi.fn(() => Promise.resolve([])),
}));
vi.mock("../../api/campaigns.js", () => ({
  fetchLoreEntriesPage: vi.fn(() => Promise.resolve({ items: [], total: 0 })),
}));
vi.mock("../../api/scenes.js", () => ({
  fetchScenes: vi.fn(),
  createScene: vi.fn(),
  updateScene: vi.fn(),
  deleteScene: vi.fn(),
  restoreScene: vi.fn(),
}));

/**
 * The autosave waits a second after typing stops, so these waits carry that
 * second on top of the suite-wide 5s (src/test/setup.js), not less than it.
 * 4000 was below the default and flaked on a 2-CPU runner (#939).
 */
const SAVED = { timeout: 8000 };

const SESSION = {
  id: "s-14",
  campaign_id: "c-1",
  number: 14,
  title: null,
  status: "confirmed",
  confirmed_time: "2026-09-29T00:00:00Z",
  series_id: "series-1",
};

const PLAN = {
  strong_start: "The fog lifts for exactly as long as it takes.",
  scenes: [{ text: "The coast road.", shelf_card_id: "card-9", on_shelf: true }],
  secrets: [{ text: "The split-key mark is the assay office's.", shelf_card_id: null, on_shelf: false }],
  npcs: [
    { name: "Odile Marsh", note: "", lore_entry_id: "lore-1", shelf_card_id: null, on_shelf: false },
    { name: "The assay clerk", note: "", lore_entry_id: null, shelf_card_id: null, on_shelf: false },
  ],
  loose_ends: ["Who left the camp in the Halls."],
};

const sheet = (over = {}) => ({
  session: SESSION,
  want: "Get them to Kettlebridge before dusk.",
  beat_notes: "The coast road\nSallow Reach ferry",
  plan: null,
  plan_run: null,
  plan_drafted_at: null,
  inputs_changed_at: null,
  plan_stale: false,
  version: 3,
  updated_at: "2026-09-24T13:32:00Z",
  updated_by: { id: "u-dana", name: "Dana Whitlock" },
  where_we_left: {
    session_id: "s-13",
    number: 13,
    title: null,
    confirmed_time: null,
    summary: "…",
    truncated: false,
    closing_paragraphs: ["The fog came in off the marsh.", "Pike would not stop growling at the ferry."],
  },
  items: [],
  carried: [],
  history: [],
  ...over,
});

const PIKE = {
  pin_id: "pin-pike",
  card_kind: "note",
  generation_result_id: null,
  lore_entry_id: null,
  reference_entry_id: null,
  snapshot: { kind: "note", title: "Pike", summary: "The party’s marsh hound. Loyal, mostly." },
  scene_id: null,
  start: { session_id: "s-11", number: 11, title: null },
  end: null,
  shelf_start: null,
  pinned: true,
  on_shelf: false,
};

const READ_ALOUD = {
  id: "item-1",
  campaign_id: "c-1",
  session_id: "s-14",
  section: "generated",
  kind: "generation",
  generation_result_id: "run-1",
  lore_entry_id: null,
  reference_entry_id: null,
  snapshot: { kind: "generation", tool_id: "description", title: "The assay yard", output: { paragraph: "Lamplight on wet stone." } },
  sort: 0,
  pin: null,
  on_shelf: false,
  shelf_card_id: null,
  removed_at: null,
  created_at: "2026-09-23T02:22:00Z",
};

function renderAt(path = "/sessions/s-14/prep") {
  const router = createMemoryRouter(
    [
      { path: "/sessions/:id/prep", element: <PrepSheet /> },
      { path: "/sessions/:id/table", element: <p>Table mode</p> },
      { path: "/dashboard", element: <p>Home</p> },
      { path: "/campaigns/:id", element: <p>This week</p> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  prepApi.fetchPrepSheet.mockResolvedValue(sheet());
  sessionsApi.fetchRsvps.mockResolvedValue([
    { role: "player", display_name: "Ana", status: "yes" },
    { role: "player", display_name: "Dee", character_name: "Nix", status: "maybe" },
  ]);
  shelfApi.fetchShelf.mockResolvedValue([]);
  scenesApi.fetchScenes.mockResolvedValue([]);
});

const heading = (name) => screen.findByRole("heading", { level: 1, name });

describe("the sheet", () => {
  it("draws the header and every section, in the order a GM thinks", async () => {
    renderAt();
    expect(await heading("Prep — Session 14")).toBeInTheDocument();
    expect(screen.getByText("Sessions · Session 14 · Prep sheet")).toBeInTheDocument();
    // P7: every GM of the campaign can open it.
    expect(screen.getByText("GMs only")).toBeInTheDocument();
    expect(await screen.findByText(/ · 1 coming · Nix maybe$/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the table/ })).toHaveAttribute("href", "/sessions/s-14/table");
    const sections = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(sections).toEqual([
      "Where we left it",
      "Carried forward",
      "What I want from this session",
      "Beats",
      "The plan",
      "Generated",
      "Rules & bestiary",
      "Wiki",
      "Shelf",
      "History",
    ]);
    expect(screen.getByText("Pike would not stop growling at the ferry.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read it all" })).toHaveAttribute("href", "/sessions/s-13");
    expect(screen.getByRole("textbox", { name: "What I want from this session" })).toHaveValue(
      "Get them to Kettlebridge before dusk.",
    );
    expect(screen.getByRole("textbox", { name: "Beat 2" })).toHaveValue("Sallow Reach ferry");
    // Nothing carried, nothing kept: each says so rather than standing empty.
    expect(screen.getByText(/Nothing carried forward/)).toBeInTheDocument();
    expect(screen.getByText("Nothing drafted yet.")).toBeInTheDocument();
  });

  it("says a one-off is a one-off, and the first session has nothing before it", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({ session: { ...SESSION, number: 1, series_id: null }, where_we_left: null }),
    );
    renderAt();
    expect(await heading("Prep — Session 1")).toBeInTheDocument();
    expect(screen.getByText("Sessions · Session 1 · a one-off")).toBeInTheDocument();
    expect(screen.getByText("Nothing yet: this is the first session.")).toBeInTheDocument();
  });

  it("loads before anything is editable (PR-060)", async () => {
    prepApi.fetchPrepSheet.mockReturnValue(new Promise(() => {}));
    renderAt();
    expect(await screen.findByText("Loading the sheet…")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("says it would not load, and tries again (PR-006, PR-061)", async () => {
    prepApi.fetchPrepSheet.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderAt();
    expect(await screen.findByText("Wayside Table couldn’t load this sheet")).toBeInTheDocument();
    expect(screen.getByText("Nothing on it has been lost.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await heading("Prep — Session 14")).toBeInTheDocument();
  });

  it("stops somebody who is not a GM, softly (PR-007, D65)", async () => {
    prepApi.fetchPrepSheet.mockRejectedValue(new ApiError("Forbidden", 403));
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION });
    renderAt();
    expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
    // The plain line under it, whole (#1020).
    expect(
      screen.getByText(
        "Prep is for the GMs of this campaign. What the table sees of it arrives on the night.",
      ),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("link", { name: "Back to the campaign" })).toHaveAttribute("href", "/campaigns/c-1"),
    );
  });
});

describe("saving itself (D40)", () => {
  it("saves what was typed a second after it stops, on the version it read", async () => {
    prepApi.savePrepSheet.mockImplementation(async (_id, body) => sheet({ want: body.want, version: 4 }));
    renderAt();
    const want = await screen.findByRole("textbox", { name: "What I want from this session" });
    await userEvent.clear(want);
    await userEvent.type(want, "Dusk.");
    expect(screen.getByText("Saving…")).toBeInTheDocument();
    await waitFor(() => expect(prepApi.savePrepSheet).toHaveBeenCalledTimes(1), SAVED);
    expect(prepApi.savePrepSheet).toHaveBeenCalledWith("s-14", { expected_version: 3, want: "Dusk." });
    await waitFor(() => expect(screen.getByText(/^Saved at/)).toBeInTheDocument());
  });

  it("starts the next beat on Enter, and saves the list one a line", async () => {
    prepApi.savePrepSheet.mockImplementation(async () => sheet({ version: 4 }));
    renderAt();
    const second = await screen.findByRole("textbox", { name: "Beat 2" });
    await userEvent.click(second);
    await userEvent.keyboard("{End}{Enter}Kettlebridge at dusk");
    expect(screen.getByRole("textbox", { name: "Beat 3" })).toHaveValue("Kettlebridge at dusk");
    await waitFor(() => expect(prepApi.savePrepSheet).toHaveBeenCalled(), SAVED);
    expect(prepApi.savePrepSheet.mock.calls.at(-1)[1]).toEqual({
      expected_version: 3,
      beat_notes: "The coast road\nSallow Reach ferry\nKettlebridge at dusk",
    });
  });

  it("keeps the words and says so when Wayside Table cannot be reached (PR-065)", async () => {
    prepApi.savePrepSheet.mockRejectedValue(new TypeError("Failed to fetch"));
    renderAt();
    const want = await screen.findByRole("textbox", { name: "What I want from this session" });
    await userEvent.type(want, " Quickly.");
    expect(await screen.findByText(/Wayside Table can’t be reached/, {}, SAVED)).toBeInTheDocument();
    expect(screen.getAllByText("Not saved yet").length).toBeGreaterThan(0);
    expect(want).toHaveValue("Get them to Kettlebridge before dusk. Quickly.");
  });

  it("asks which wins when another window saved first, and Keep mine saves again (PR-062)", async () => {
    const theirs = sheet({ want: "Theirs.", version: 5, updated_at: "2026-09-24T13:40:00Z" });
    prepApi.savePrepSheet
      .mockRejectedValueOnce(
        new ApiError("This sheet changed in another window since you opened it.", 409, {
          detail: "This sheet changed in another window since you opened it.",
          current: theirs,
        }),
      )
      .mockResolvedValueOnce(sheet({ want: "Mine.", version: 6 }));
    renderAt();
    const want = await screen.findByRole("textbox", { name: "What I want from this session" });
    await userEvent.clear(want);
    await userEvent.type(want, "Mine.");
    expect(await screen.findByText(/This sheet changed in another window at/, {}, SAVED)).toBeInTheDocument();
    expect(screen.getByText("Your edits since then are still here, and not saved.")).toBeInTheDocument();
    expect(want).toHaveValue("Mine.");
    await userEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(prepApi.savePrepSheet).toHaveBeenCalledTimes(2), SAVED);
    expect(prepApi.savePrepSheet.mock.calls[1][1]).toEqual({ expected_version: 5, want: "Mine." });
  });

  it("…and Use the other window's takes theirs", async () => {
    prepApi.savePrepSheet.mockRejectedValueOnce(
      new ApiError("changed", 409, { detail: "changed", current: sheet({ want: "Theirs.", version: 5 }) }),
    );
    renderAt();
    const want = await screen.findByRole("textbox", { name: "What I want from this session" });
    await userEvent.type(want, "!");
    await userEvent.click(await screen.findByRole("button", { name: "Use the other window’s" }, SAVED));
    expect(want).toHaveValue("Theirs.");
    expect(screen.queryByText(/changed in another window/)).not.toBeInTheDocument();
  });
});

describe("the plan (D38)", () => {
  it("drafts from the saved sheet, and says it is drafting (IS-328, PR-027)", async () => {
    const pending = sheet({
      plan_run: { id: "run-p", status: "pending", error: null, created_at: new Date().toISOString() },
    });
    prepApi.draftPlan.mockResolvedValue(pending);
    renderAt();
    const draft = await screen.findByRole("button", { name: /Draft the plan/ });
    // What the server says from now on, which the page polls while it drafts.
    prepApi.fetchPrepSheet.mockResolvedValue(pending);
    await userEvent.click(draft);
    expect(prepApi.draftPlan).toHaveBeenCalledWith("s-14");
    expect(await screen.findByText("Drafting from the sheet above")).toBeInTheDocument();
  });

  it("does not draft from an older sheet when what was typed could not be saved (#1748)", async () => {
    prepApi.savePrepSheet.mockRejectedValue(new TypeError("Failed to fetch"));
    renderAt();
    const want = await screen.findByRole("textbox", { name: "What I want from this session" });
    await userEvent.type(want, " Quickly.");
    await userEvent.click(screen.getByRole("button", { name: /Draft the plan/ }));
    expect(await screen.findByText(/What you typed isn’t saved yet/)).toBeInTheDocument();
    expect(prepApi.draftPlan).not.toHaveBeenCalled();
  });

  it("says a draft still going after a minute will land here (PR-146)", async () => {
    const created = new Date(Date.now() - 90_000).toISOString();
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({ plan_run: { id: "run-p", status: "pending", error: null, created_at: created } }),
    );
    renderAt();
    expect(
      await screen.findByText("Still drafting after a minute. It will appear here."),
    ).toBeInTheDocument();
  });

  it("says it failed and that the sheet is untouched (PR-147)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({ plan_run: { id: "run-p", status: "failed", error: "timeout", created_at: "2026-09-24T08:00:00Z" } }),
    );
    renderAt();
    expect(await screen.findByText("Wayside Table couldn’t draft the plan")).toBeInTheDocument();
    expect(screen.getByText(/The sheet above is untouched\./)).toBeInTheDocument();
  });

  it("draws the five parts, and puts one part on the shelf (PR-028, PR-029, IS-330)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        plan: PLAN,
        plan_run: { id: "run-p", status: "ready", error: null, created_at: "2026-09-24T08:31:00Z" },
        plan_drafted_at: "2026-09-24T08:31:00Z",
      }),
    );
    prepApi.planPartToShelf.mockResolvedValue(sheet({ plan: PLAN }));
    renderAt();
    expect(await screen.findByText("Strong start")).toBeInTheDocument();
    expect(screen.getByText(/^Drafted /)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Odile Marsh" })).toHaveAttribute("href", "/campaigns/c-1/wiki/lore-1");
    expect(screen.getByText("not in the wiki")).toBeInTheDocument();
    // The scene already went; the secret has not.
    const plan = screen.getByRole("heading", { name: "The plan" }).closest("section");
    expect(within(plan).getByText("On the shelf")).toBeInTheDocument();
    await userEvent.click(
      within(plan).getByRole("button", { name: "Add to shelf: The split-key mark is the assay office's." }),
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "No scene" }));
    expect(prepApi.planPartToShelf).toHaveBeenCalledWith("s-14", { part: "secrets", index: 0, sceneId: null });
  });

  it("says when what it was drafted from changed, and offers Redraft (IS-329)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        plan: PLAN,
        plan_run: { id: "run-p", status: "ready", error: null, created_at: "2026-09-24T08:31:00Z" },
        plan_drafted_at: "2026-09-24T08:31:00Z",
        plan_stale: true,
        inputs_changed_at: "2026-09-24T09:12:00Z",
      }),
    );
    renderAt();
    expect(await screen.findByText(/after this was drafted/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Redraft" })).toBeInTheDocument();
  });

  it("is edited in place, and the edit names the draft it was made on", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        plan: PLAN,
        plan_run: { id: "run-p", status: "ready", error: null, created_at: "2026-09-24T08:31:00Z" },
        plan_drafted_at: "2026-09-24T08:31:00Z",
      }),
    );
    prepApi.savePrepSheet.mockImplementation(async () => sheet({ plan: PLAN, version: 4 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: /Edit/ }));
    const start = screen.getByRole("textbox", { name: "Strong start" });
    await userEvent.clear(start);
    await userEvent.type(start, "Fog.");
    await waitFor(() => expect(prepApi.savePrepSheet).toHaveBeenCalled(), SAVED);
    const body = prepApi.savePrepSheet.mock.calls.at(-1)[1];
    expect(body.plan.strong_start).toBe("Fog.");
    expect(body.plan.scenes).toEqual([{ text: "The coast road.", shelf_card_id: "card-9" }]);
    expect(body.plan_drafted_at).toBe("2026-09-24T08:31:00Z");
  });
});

describe("what the sheet keeps (D39)", () => {
  it("carries a pin from an earlier sheet, and Unpin can be undone (IS-333)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ carried: [PIKE] }));
    prepApi.unpinCarried.mockResolvedValue(
      sheet({ carried: [{ ...PIKE, pinned: false, end: { session_id: "s-14", number: 14, title: null } }] }),
    );
    prepApi.pinCarriedAgain.mockResolvedValue(sheet({ carried: [PIKE] }));
    renderAt();
    expect(await screen.findByText("Carried from Session 11")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Pinned", pressed: true }));
    expect(prepApi.unpinCarried).toHaveBeenCalledWith("s-14", "pin-pike");
    expect(await screen.findByText("Unpinned Pike")).toBeInTheDocument();
    expect(
      screen.getByText("Pike stays on Sessions 11 to 14 and won’t be carried to Session 15."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pin again" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(prepApi.pinCarriedAgain).toHaveBeenCalledWith("s-14", "pin-pike");
  });

  it("shows a past sheet's span and nothing to press (IS-335)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        session: { ...SESSION, id: "s-10", number: 10, status: "completed" },
        carried: [{ ...PIKE, start: { session_id: "s-8", number: 8 }, end: { session_id: "s-11", number: 11 }, pinned: false }],
      }),
    );
    renderAt("/sessions/s-10/prep");
    expect(await screen.findByText("Carried from Session 8 · pinned until Session 11")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Pin/ })).not.toBeInTheDocument();
  });

  it("puts a carried pin on the shelf, in a scene (TB-085)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ carried: [PIKE] }));
    scenesApi.fetchScenes.mockResolvedValue([{ id: "sc-1", name: "The coast road", sort: 0 }]);
    prepApi.shelveCarried.mockResolvedValue(sheet({ carried: [{ ...PIKE, on_shelf: true }] }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Add to shelf: Pike" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "The coast road" }));
    expect(prepApi.shelveCarried).toHaveBeenCalledWith("s-14", "pin-pike", "sc-1");
    expect(await screen.findByText("On the shelf")).toBeInTheDocument();
  });

  it("keeps what was inserted, newest at the bottom, and Remove can be undone (IS-332)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ items: [READ_ALOUD] }));
    prepApi.removePrepItem.mockResolvedValue({ ...READ_ALOUD, removed_at: "2026-09-24T09:00:00Z" });
    prepApi.restorePrepItem.mockResolvedValue(READ_ALOUD);
    renderAt();
    expect(await screen.findByText("1 kept · newest at the bottom")).toBeInTheDocument();
    expect(screen.getByText("Read-aloud")).toBeInTheDocument();
    prepApi.fetchPrepSheet.mockResolvedValue(sheet());
    await userEvent.click(screen.getByRole("button", { name: "Remove: The assay yard" }));
    expect(await screen.findByText("Removed The assay yard")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(prepApi.restorePrepItem).toHaveBeenCalledWith("item-1");
  });

  it("pins an item, and says what the pin does (IS-333)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ items: [READ_ALOUD] }));
    prepApi.pinPrepItem.mockResolvedValue(READ_ALOUD);
    renderAt();
    const pin = await screen.findByRole("button", { name: "Pin", pressed: false });
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        items: [
          {
            ...READ_ALOUD,
            pin: { pin_id: "p1", scene_id: null, start: { session_id: "s-14", number: 14 }, end: null, shelf_start: null, pinned: true },
          },
        ],
      }),
    );
    await userEvent.click(pin);
    expect(prepApi.pinPrepItem).toHaveBeenCalledWith("item-1");
    expect(await screen.findByText("Pinned · carries to Session 15 and on")).toBeInTheDocument();
  });

  it("offers what was made for the sheet and not kept (History)", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        history: [
          { id: "run-2", tool_id: "rumor", status: "ready", label: "4 rumours", created_at: "2026-09-23T01:51:00Z", clears_at: "2099-01-01T00:00:00Z", replaced: false },
          { id: "run-3", tool_id: "session_prep", status: "ready", label: "Session 14", created_at: "2026-09-24T08:12:00Z", clears_at: "2099-01-01T00:00:00Z", replaced: true },
        ],
      }),
    );
    prepApi.insertPrepItem.mockResolvedValue(READ_ALOUD);
    prepApi.adoptPlanDraft.mockResolvedValue(sheet());
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Insert into sheet: 4 rumours" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "generation", generation_result_id: "run-2" });
    await userEvent.click(screen.getByRole("button", { name: "Use this draft" }));
    expect(prepApi.adoptPlanDraft).toHaveBeenCalledWith("s-14", "run-3");
  });
});

describe("the Shelf section (D43)", () => {
  it("groups the cards by scene, with an empty scene and the unfiled ones", async () => {
    scenesApi.fetchScenes.mockResolvedValue([
      { id: "sc-1", name: "The coast road", sort: 0 },
      { id: "sc-2", name: "Kettlebridge", sort: 1 },
    ]);
    shelfApi.fetchShelf.mockResolvedValue([
      { id: "k1", card_kind: "lore", scene_id: "sc-1", snapshot: { kind: "lore", entry_type: "npc", title: "Odile Marsh" }, pin_origin_session_id: null },
      { id: "k2", card_kind: "note", scene_id: null, snapshot: { kind: "note", title: "The ledger's map" }, pin_origin_session_id: "s-11" },
    ]);
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ carried: [PIKE] }));
    renderAt();
    await screen.findByRole("heading", { name: "Shelf" });
    // The heading can be found in a loading render, before it sits in its
    // section (#955), so the section is looked up inside the wait too.
    let shelf = null;
    // The shelf and the scenes are their own reads, after the sheet: waited for.
    // All in one wait: under a loaded runner the groups can land a render
    // after the count (a flake seen once in the full suite). No `timeout`
    // here: an explicit 4000 used to be *shorter* than the suite-wide
    // asyncUtilTimeout (src/test/setup.js), and it failed again with two
    // vitest workers on a 2-CPU runner (#939).
    await waitFor(() => {
      shelf = screen.getByRole("heading", { name: "Shelf" }).closest("section");
      expect(shelf).not.toBeNull();
      expect(within(shelf).getByText("2 cards")).toBeInTheDocument();
      expect(within(shelf).getByText("Kettlebridge")).toBeInTheDocument();
      expect(within(shelf).getByText("Nothing in it yet.")).toBeInTheDocument();
      expect(within(shelf).getByText("No scene yet")).toBeInTheDocument();
      expect(within(shelf).getByText("Carried from Session 11")).toBeInTheDocument();
    });
    // P6: the row says what the card is, never whether it "shows at the start".
    expect(within(shelf).queryByText(/Shows at the start|Hidden until/)).not.toBeInTheDocument();
    // P2: no Foundry.
    expect(within(shelf).queryByText(/Foundry/)).not.toBeInTheDocument();
    expect(within(shelf).getByRole("link", { name: /Open the board/ })).toHaveAttribute(
      "href",
      "/sessions/s-14/table",
    );
  });

  it("makes a scene for this session, empty (IS-319)", async () => {
    scenesApi.createScene.mockResolvedValue({ id: "sc-3", name: "The assay yard" });
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: /New scene/ }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name the new scene" }), "The assay yard");
    await userEvent.click(screen.getByRole("button", { name: "Make the scene" }));
    expect(scenesApi.createScene).toHaveBeenCalledWith("c-1", { name: "The assay yard", sessionId: "s-14" });
  });

  it("files a card from its menu", async () => {
    scenesApi.fetchScenes.mockResolvedValue([{ id: "sc-1", name: "The coast road", sort: 0 }]);
    shelfApi.fetchShelf.mockResolvedValue([
      { id: "k2", card_kind: "note", scene_id: null, snapshot: { kind: "note", title: "The ledger's map" } },
    ]);
    shelfApi.updateShelfCard.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "File it in a scene: The ledger's map" }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "The coast road" }));
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "k2", { scene_id: "sc-1" });
  });

  const TWO_SCENES = [
    { id: "sc-1", name: "The coast road", sort: 0 },
    { id: "sc-2", name: "Kettlebridge", sort: 1 },
  ];
  const ODILE = {
    id: "k1",
    card_kind: "lore",
    scene_id: "sc-1",
    snapshot: { kind: "lore", entry_type: "npc", title: "Odile Marsh" },
    pin_origin_session_id: null,
  };

  it("offers every scene of the session, with the card's own marked (#1020)", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    shelfApi.updateShelfCard.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Move to a scene: Odile Marsh" }));
    const menu = screen.getByRole("menu", { name: "File Odile Marsh in" });
    // Each scene, in the bar's order, then No scene: the one it is in is
    // there too, checked — it used to be left out.
    expect(within(menu).getAllByRole("menuitemradio").map((i) => i.textContent)).toEqual([
      "✓The coast road",
      "Kettlebridge",
      "No scene",
    ]);
    expect(within(menu).getByRole("menuitemradio", { name: "The coast road" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(within(menu).getByRole("menuitemradio", { name: "Kettlebridge" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    // Choosing the one it is in changes nothing; another moves it.
    await userEvent.click(within(menu).getByRole("menuitemradio", { name: "The coast road" }));
    expect(shelfApi.updateShelfCard).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Move to a scene: Odile Marsh" }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Kettlebridge" }));
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "k1", { scene_id: "sc-2" });
  });

  it("offers the one scene a session has, to a card already in it", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES.slice(0, 1));
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    shelfApi.updateShelfCard.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Move to a scene: Odile Marsh" }));
    expect(screen.getByRole("menuitemradio", { name: "The coast road" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("menuitemradio", { name: "No scene" }));
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "k1", { scene_id: null });
  });

  it("lets the card's menu out of its list, which would clip it (#1020)", () => {
    const css = readFileSync(resolve(process.cwd(), "src/pages/prep/PrepSheet.css"), "utf8");
    const rule = css.match(/\.qb-prep \.sg \.list \{([^}]*)\}/);
    expect(rule?.[1]).toMatch(/overflow:\s*visible/);
  });

  it("deletes a scene at once, leaves its card in No scene yet, and Undo files it back (D12, #1020)", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    scenesApi.deleteScene.mockImplementation(async () => {
      // The server keeps the scene; the shelf then reads its card as in none.
      scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES.slice(1));
      shelfApi.fetchShelf.mockResolvedValue([{ ...ODILE, scene_id: null }]);
      return { ...TWO_SCENES[0], deleted: true };
    });
    scenesApi.restoreScene.mockImplementation(async () => {
      scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
      shelfApi.fetchShelf.mockResolvedValue([ODILE]);
      return TWO_SCENES[0];
    });
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete The coast road" }));
    expect(scenesApi.deleteScene).toHaveBeenCalledWith("c-1", "sc-1");

    const shelf = screen.getByRole("heading", { name: "Shelf" }).closest("section");
    expect(await within(shelf).findByText("The coast road is deleted")).toBeInTheDocument();
    expect(within(shelf).getByText("Its 1 card is unfiled, under “No scene yet”.")).toBeInTheDocument();
    expect(within(shelf).queryByRole("heading", { name: "The coast road" })).not.toBeInTheDocument();
    expect(within(shelf).getByRole("heading", { name: "No scene yet" })).toBeInTheDocument();
    expect(within(shelf).getByText("Odile Marsh")).toBeInTheDocument();
    // The Delete that was pressed has gone with its group: focus is on Undo.
    const undo = within(shelf).getByRole("button", { name: "Undo" });
    await waitFor(() => expect(undo).toHaveFocus());

    await userEvent.click(undo);
    expect(scenesApi.restoreScene).toHaveBeenCalledWith("c-1", "sc-1");
    const back = await within(shelf).findByRole("heading", { name: "The coast road" });
    await waitFor(() => expect(within(shelf).queryByText("The coast road is deleted")).not.toBeInTheDocument());
    // The Undo has gone with its notice: focus is on the scene that is back,
    // not on the page. Its name takes focus without joining the tab order.
    await waitFor(() => expect(back).toHaveFocus());
    expect(back).toHaveAttribute("tabindex", "-1");
    expect(within(shelf).queryByRole("heading", { name: "No scene yet" })).not.toBeInTheDocument();
  });

  it("deletes an empty scene with nothing to say about cards", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    scenesApi.deleteScene.mockImplementation(async () => {
      scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES.slice(0, 1));
      return { ...TWO_SCENES[1], deleted: true };
    });
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete Kettlebridge" }));
    expect(await screen.findByText("Kettlebridge is deleted")).toBeInTheDocument();
    expect(screen.queryByText(/unfiled/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("says a scene was not deleted, and tries again", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    scenesApi.deleteScene.mockRejectedValueOnce(new ApiError("Server error", 500));
    scenesApi.deleteScene.mockResolvedValueOnce({ ...TWO_SCENES[0], deleted: true });
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete The coast road" }));
    expect(await screen.findByText("Wayside Table couldn’t delete The coast road")).toBeInTheDocument();
    expect(screen.getByText("It is still there, with its cards in it.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The coast road" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The coast road is deleted")).toBeInTheDocument();
    expect(scenesApi.deleteScene).toHaveBeenCalledTimes(2);
    // Try again has become Undo: focus is on it, not lost with the button.
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());
  });

  it("says why a deleted scene did not come back: its name was taken", async () => {
    scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
    shelfApi.fetchShelf.mockResolvedValue([ODILE]);
    scenesApi.deleteScene.mockImplementation(async () => {
      scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES.slice(1));
      shelfApi.fetchShelf.mockResolvedValue([{ ...ODILE, scene_id: null }]);
      return { ...TWO_SCENES[0], deleted: true };
    });
    scenesApi.restoreScene.mockRejectedValueOnce(
      new ApiError("There is already a scene called “The coast road”.", 409),
    );
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete The coast road" }));
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("The coast road didn’t come back")).toBeInTheDocument();
    expect(
      screen.getByText("There is already a scene called “The coast road”. Rename that one, then try again."),
    ).toBeInTheDocument();
    // The Undo has become Try again, and focus goes with it.
    const again = screen.getByRole("button", { name: "Try again" });
    await waitFor(() => expect(again).toHaveFocus());

    // …and when trying again works, to the scene that is back.
    scenesApi.restoreScene.mockImplementation(async () => {
      scenesApi.fetchScenes.mockResolvedValue(TWO_SCENES);
      shelfApi.fetchShelf.mockResolvedValue([ODILE]);
      return TWO_SCENES[0];
    });
    await userEvent.click(again);
    const back = await screen.findByRole("heading", { name: "The coast road" });
    await waitFor(() => expect(back).toHaveFocus());
    expect(screen.queryByText("The coast road didn’t come back")).not.toBeInTheDocument();
  });
});
