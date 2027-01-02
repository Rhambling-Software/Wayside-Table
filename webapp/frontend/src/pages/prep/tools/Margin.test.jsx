/**
 * The prep sheet's tool margin (PREP-2, lane 6 PR 4b): its seven drawers, what
 * every tool's result row does, the two lookups, Suggest the next beat (P5),
 * Suggest a title (IS-342), Re-open (PR-015) and the Tools sheet (D42).
 *
 * Drawn through the sheet itself, because the margin's whole job is to make
 * things *for this sheet*: its session, its scenes, its sections.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import PrepSheet from "../PrepSheet.jsx";
import * as prepApi from "../../../api/prep.js";
import * as sessionsApi from "../../../api/sessions.js";
import * as shelfApi from "../../../api/shelf.js";
import * as scenesApi from "../../../api/scenes.js";
import * as workbenchApi from "../../../api/workbench.js";
import * as planningApi from "../../../api/planning.js";
import * as campaignsApi from "../../../api/campaigns.js";
import * as searchApi from "../../../api/search.js";
import * as contentPacksApi from "../../../api/contentPacks.js";
import * as sheetsApi from "../../../api/sheets.js";
import * as namesApi from "../../../api/names.js";
import * as foundryApi from "../../../api/foundry.js";
import * as listsApi from "../../../api/prepLists.js";
import { ApiError } from "../../../api/client.js";

vi.mock("../../../api/prep.js", () => ({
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
vi.mock("../../../api/prepLists.js", () => ({
  makeNpc: vi.fn(),
  makeVoice: vi.fn(),
  changeLine: vi.fn(),
  fetchTables: vi.fn(),
  saveTable: vi.fn(),
  deleteTable: vi.fn(),
  keepTable: vi.fn(),
}));
vi.mock("../../../api/names.js", () => ({
  fetchNameStyles: vi.fn(),
  makeNameSet: vi.fn(),
  describeName: vi.fn(),
}));
vi.mock("../../../api/sessions.js", () => ({
  fetchRsvps: vi.fn(),
  fetchSession: vi.fn(),
  generateNameOptions: vi.fn(),
  updateSession: vi.fn(),
}));
vi.mock("../../../api/shelf.js", () => ({ fetchShelf: vi.fn(), updateShelfCard: vi.fn(), addShelfCard: vi.fn() }));
vi.mock("../../../api/scenes.js", () => ({ fetchScenes: vi.fn(), createScene: vi.fn(), updateScene: vi.fn() }));
vi.mock("../../../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  drawWorkbenchItem: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(() => Promise.resolve({})),
}));
vi.mock("../../../api/planning.js", () => ({
  fetchArcs: vi.fn(),
  fetchQuestPages: vi.fn(),
  createArc: vi.fn(),
  createQuestPage: vi.fn(),
  saveCanonicalName: vi.fn(),
}));
vi.mock("../../../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
  fetchLoreEntry: vi.fn(),
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));
vi.mock("../../../api/contentPacks.js", () => ({ fetchReferenceEntry: vi.fn() }));
vi.mock("../../../api/search.js", () => ({ searchCampaign: vi.fn() }));
vi.mock("../../../api/sheets.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaignSheetDefinitions: vi.fn(),
  draftSheetBlock: vi.fn(),
}));
vi.mock("../../../api/loot.js", () => ({ createLoot: vi.fn() }));
vi.mock("../../../api/foundry.js", () => ({ fetchFoundry: vi.fn(), fetchPushStatus: vi.fn(), pushToFoundry: vi.fn() }));

const SESSION = {
  id: "s-14",
  campaign_id: "c-1",
  number: 14,
  title: null,
  status: "confirmed",
  confirmed_time: "2026-09-29T00:00:00Z",
  series_id: "series-1",
};

const sheet = (over = {}) => ({
  session: SESSION,
  want: "Get them to Kettlebridge.",
  beat_notes: "The coast road",
  plan: null,
  plan_run: null,
  plan_drafted_at: null,
  inputs_changed_at: null,
  plan_stale: false,
  version: 3,
  updated_at: "2026-09-24T13:32:00Z",
  updated_by: null,
  where_we_left: null,
  items: [],
  carried: [],
  history: [],
  ...over,
});

const ROAD = { id: "road", name: "On the road", results: ["A cart", "A toll gate", "A dog"] };

const ready = (id, tool_id, output, params = {}) => ({ id, tool_id, status: "ready", output, params, error: null });

function renderAt(path = "/sessions/s-14/prep") {
  const router = createMemoryRouter(
    [
      { path: "/sessions/:id/prep", element: <PrepSheet /> },
      { path: "*", element: <p>Elsewhere</p> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  foundryApi.fetchFoundry.mockResolvedValue({ world: null, world_system_mismatch: null, can_send: false });
  foundryApi.fetchPushStatus.mockResolvedValue({ linked: false, last_pushed_at: null, command: null });
  prepApi.fetchPrepSheet.mockResolvedValue(sheet());
  prepApi.insertPrepItem.mockResolvedValue({ id: "item-9" });
  sessionsApi.fetchRsvps.mockResolvedValue([]);
  shelfApi.fetchShelf.mockResolvedValue([]);
  shelfApi.addShelfCard.mockResolvedValue({ id: "card-9" });
  scenesApi.fetchScenes.mockResolvedValue([{ id: "sc-1", name: "The coast road", sort: 0 }]);
  planningApi.fetchArcs.mockResolvedValue([
    { id: "a1", title: "The Tidewatch ledger", status: "active" },
    { id: "a2", title: "The split key", status: "planned" },
    { id: "a3", title: "The Drowned Halls", status: "concluded" },
  ]);
  planningApi.fetchQuestPages.mockResolvedValue([
    { id: "q1", title: "Reach Kettlebridge with the ledger", status: "active" },
    { id: "q2", title: "An old one", status: "resolved" },
  ]);
  campaignsApi.fetchLoreEntriesPage.mockResolvedValue({ items: [], total: 42 });
  campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  listsApi.fetchTables.mockResolvedValue({ own: [], written: [ROAD] });
  // A PF2e campaign: a block can be drafted (IS-432).
  sheetsApi.fetchCampaignSheetDefinitions.mockResolvedValue({ character: { id: "d-c" }, creature: { id: "d-k" }, generic: false });
});

/** The desktop margin (the Tools sheet is a second copy, mounted only when open). */
const margin = () => screen.getByRole("complementary", { name: "Tools" });
const drawerButton = (name) => within(margin()).getByRole("button", { name: new RegExp(`^${name}`) });

async function openDrawer(name) {
  await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
  await userEvent.click(drawerButton(name));
  return within(margin()).getByRole("region", { name });
}

describe("the margin (PR-010)", () => {
  it("has the seven drawers, each with its count line, one open at a time", async () => {
    renderAt();
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    const names = within(margin())
      .getAllByRole("button", { expanded: false })
      .map((b) => b.textContent);
    expect(names).toEqual([
      expect.stringMatching(/^Story arcs/),
      expect.stringMatching(/^Quests/),
      expect.stringMatching(/^NPCs/),
      expect.stringMatching(/^Names/),
      expect.stringMatching(/^Improv/),
      expect.stringMatching(/^Rules & bestiary/),
      expect.stringMatching(/^Wiki/),
    ]);
    await waitFor(() => expect(drawerButton("Story arcs")).toHaveTextContent("2 open"));
    expect(drawerButton("Quests")).toHaveTextContent("1 open");
    expect(drawerButton("Names")).toHaveTextContent("13 kinds");
    await waitFor(() => expect(drawerButton("Wiki")).toHaveTextContent("42 articles"));

    await userEvent.click(drawerButton("Quests"));
    expect(drawerButton("Quests")).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(drawerButton("Improv"));
    expect(drawerButton("Quests")).toHaveAttribute("aria-expanded", "false");
    expect(drawerButton("Improv")).toHaveAttribute("aria-expanded", "true");
  });

  it("says the arcs didn't load, rather than that none are open, and tries again (#1753)", async () => {
    planningApi.fetchArcs.mockRejectedValueOnce(new Error("network down"));
    renderAt();
    const drawer = await openDrawer("Story arcs");
    expect(await within(drawer).findByText(/couldn’t load the arcs/)).toBeInTheDocument();
    expect(within(drawer).queryByText("No arcs are open.")).not.toBeInTheDocument();
    expect(drawerButton("Story arcs")).toHaveTextContent("Not loaded");
    await userEvent.click(within(drawer).getByRole("button", { name: "Try again" }));
    expect(await within(drawer).findByText("The Tidewatch ledger")).toBeInTheDocument();
    expect(within(drawer).queryByText(/couldn’t load the arcs/)).not.toBeInTheDocument();
  });

  it("opens the drawer an old link asked for (PR-013)", async () => {
    renderAt("/sessions/s-14/prep?tool=rumor");
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    const drawer = within(margin()).getByRole("region", { name: "Improv" });
    expect(within(drawer).getByRole("button", { name: "Rumors" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("Improv (IS-340)", () => {
  it("says what a Read-aloud needs beside the field, and sends nothing (PR-119)", async () => {
    renderAt();
    const drawer = await openDrawer("Improv");
    await userEvent.click(within(drawer).getByRole("button", { name: "Write it" }));
    expect(within(drawer).getByText("Say what to describe, or pick an article.")).toBeInTheDocument();
    expect(within(drawer).getByRole("textbox", { name: "What to describe" })).toHaveAttribute("aria-invalid", "true");
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("writes one for this sheet, inserts it, and puts it on the shelf in a scene", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-1", "description", { one_liner: "The gates are shut.", paragraph: "Lamplight on wet stone." }),
    );
    renderAt();
    const drawer = await openDrawer("Improv");
    await userEvent.type(within(drawer).getByRole("textbox", { name: "What to describe" }), "the assay yard");
    await userEvent.click(within(drawer).getByRole("button", { name: "Write it" }));
    expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith(
      "c-1",
      "description",
      { subject: "the assay yard" },
      "s-14",
    );
    expect(await within(drawer).findByText("Lamplight on wet stone.")).toBeInTheDocument();

    await userEvent.click(within(drawer).getByRole("button", { name: "Insert into sheet" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "generation", generation_result_id: "run-1" });
    expect(await within(drawer).findByText("In the sheet")).toBeInTheDocument();
    // The sheet reads again, so the block is in Generated.
    await waitFor(() => expect(prepApi.fetchPrepSheet).toHaveBeenCalledTimes(2));

    await userEvent.click(within(drawer).getByRole("button", { name: "Add to shelf: the assay yard" }));
    // In the margin the scenes open in place, under the button (not a popover
    // the margin's own scroll would cut off).
    const pick = within(drawer).getByRole("group", { name: "Add to the shelf, in" });
    await userEvent.click(within(pick).getByRole("button", { name: "The coast road" }));
    expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s-14", {
      card_kind: "generation",
      generation_result_id: "run-1",
      scene_id: "sc-1",
    });
    expect(await within(drawer).findByText("On the shelf")).toBeInTheDocument();
  });

  it("says the model did not answer, and that nothing typed is lost (PR-147)", async () => {
    workbenchApi.generateWorkbenchTool.mockRejectedValue(new ApiError("Server error", 500));
    renderAt();
    const drawer = await openDrawer("Improv");
    await userEvent.click(within(drawer).getByRole("button", { name: "Random table" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "New table" }));
    await userEvent.type(within(drawer).getByRole("textbox", { name: "Name" }), "surveyors");
    await userEvent.click(within(drawer).getByRole("button", { name: "Write one with AI" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Write results" }));
    expect(await within(drawer).findByText("That didn’t work")).toBeInTheDocument();
    expect(within(drawer).getByText(/Nothing you typed is lost\./)).toBeInTheDocument();
    expect(within(drawer).getByRole("textbox", { name: "Name" })).toHaveValue("surveyors");
  });

  it("puts a rumour in as a plot thread, or into the sheet on its own", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-r", "rumor", { rumors: [{ text: "The ferryman drowned last spring.", truth: "false" }] }),
    );
    planningApi.createQuestPage.mockResolvedValue({});
    renderAt();
    const drawer = await openDrawer("Improv");
    await userEvent.click(within(drawer).getByRole("button", { name: "Rumors" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Start them" }));
    expect(await within(drawer).findByText("False")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "As a plot thread" }));
    expect(planningApi.createQuestPage).toHaveBeenCalledWith("c-1", expect.objectContaining({ status: "rumored" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Insert" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", {
      kind: "note",
      title: "Rumor (false)",
      text: "The ferryman drowned last spring.",
    });
    expect(within(drawer).getByRole("button", { name: /Add all to shelf/ })).toBeInTheDocument();
  });
});

describe("a result once the fields have moved on (#1752)", () => {
  it("keeps the name it was made from", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-1", "description", { one_liner: "The gates are shut.", paragraph: "Lamplight on wet stone." }),
    );
    renderAt();
    const drawer = await openDrawer("Improv");
    const box = within(drawer).getByRole("textbox", { name: "What to describe" });
    await userEvent.type(box, "the assay yard");
    await userEvent.click(within(drawer).getByRole("button", { name: "Write it" }));
    await within(drawer).findByText("Lamplight on wet stone.");
    await userEvent.clear(box);
    await userEvent.type(box, "the ferry");
    expect(within(drawer).getByRole("button", { name: "Add to shelf: the assay yard" })).toBeInTheDocument();
  });

  it("offers a voice for the NPC it was made for, not the one picked since", async () => {
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "n1", title: "Sister Quill", entry_type: "npc" },
      { id: "n2", title: "Captain Thane", entry_type: "npc" },
    ]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue(ready("run-v", "npc_voice", { cues: ["Whispers"] }));
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Voice" }));
    await userEvent.type(within(drawer).getByRole("searchbox"), "qu");
    await userEvent.click(await within(drawer).findByRole("button", { name: /Sister Quill/ }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    await within(drawer).findByText("Whispers");
    await userEvent.click(within(drawer).getByRole("button", { name: /Take off Sister Quill/ }));
    await userEvent.type(within(drawer).getByRole("searchbox"), "th");
    await userEvent.click(await within(drawer).findByRole("button", { name: /Captain Thane/ }));
    expect(within(drawer).getByRole("button", { name: "Add to Sister Quill’s page" })).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: /Captain Thane’s page/ })).not.toBeInTheDocument();
  });
});

describe("NPCs", () => {
  it("draws an NPC from the AI for this sheet", async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue({
      item: { name: "Aldous Pellow", pronouns: "he/him", occupation: "assay clerk", want: "the ledger back", secret: "the camp was his" },
      result_id: "run-n",
    });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    expect(workbenchApi.drawWorkbenchItem).toHaveBeenCalledWith("c-1", "instant_npc", "s-14");
    expect(await within(drawer).findByText("Aldous Pellow")).toBeInTheDocument();
    expect(within(drawer).getByText("he/him · assay clerk")).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Make another NPC" })).toBeInTheDocument();
    // P2: nothing about Foundry.
    expect(within(drawer).queryByText(/Foundry/)).not.toBeInTheDocument();
  });

  const MERROW = {
    item: { name: "Merrow Tallis", pronouns: "she/her", occupation: "harbour pilot", want: "the Company off her dock" },
    result_id: "run-m",
  };

  it("saves the NPC as a page with a drafted block to check (IS-432)", async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue(MERROW);
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e-merrow", title: "Merrow Tallis" });
    sheetsApi.draftSheetBlock.mockResolvedValue({ id: "draft-1", status: "generating" });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Save as a page, with a block" }));

    expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c-1", {
      entry_type: "npc",
      title: "Merrow Tallis",
      pronouns: "she/her",
      sidebar_fields: [{ label: "Occupation", value: "harbour pilot" }],
      body: "## Wants\n\nthe Company off her dock",
    });
    expect(sheetsApi.draftSheetBlock).toHaveBeenCalledWith("c-1", "e-merrow");
    expect(await within(drawer).findByText(/is in the wiki, and a draft of the block is waiting for you/)).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Merrow Tallis" })).toHaveAttribute("href", "/campaigns/c-1/wiki/e-merrow");
    expect(within(drawer).getByRole("link", { name: "Review it" })).toHaveAttribute("href", "/campaigns/c-1/wiki/e-merrow/draft");
    // The plain save is still there, beside it.
    expect(within(drawer).getByRole("button", { name: "Save to the wiki" })).toBeInTheDocument();
  });

  it("Save to the wiki sends the NPC's fields, the secret in the GM block", async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue({
      item: { ...MERROW.item, secret: "owes the Company", voice_cue: "slow" },
      result_id: "run-m",
    });
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e-merrow", title: "Merrow Tallis" });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Save to the wiki" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(campaignsApi.createLoreEntry).toHaveBeenCalledTimes(1));
    expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c-1", {
      entry_type: "npc",
      title: "Merrow Tallis",
      pronouns: "she/her",
      sidebar_fields: [{ label: "Occupation", value: "harbour pilot" }],
      body: "## Personality\n\nVoice: slow\n\n## Wants\n\nthe Company off her dock\n\n:::gm\n## Secrets\n\nowes the Company\n\n:::",
    });
  });

  it("keeps the page when the block is not drafted, and drafts it again", async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue(MERROW);
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e-merrow", title: "Merrow Tallis" });
    sheetsApi.draftSheetBlock
      .mockRejectedValueOnce(new ApiError("No AI model is set up.", 422))
      .mockResolvedValueOnce({ id: "draft-1" });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Save as a page, with a block" }));
    expect(await within(drawer).findByText(/Wayside Table couldn’t draft the block: No AI model is set up\./)).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Try again" }));
    expect(await within(drawer).findByText(/a draft of the block is waiting for you/)).toBeInTheDocument();
    // One page, drafted twice.
    expect(campaignsApi.createLoreEntry).toHaveBeenCalledTimes(1);
    expect(sheetsApi.draftSheetBlock).toHaveBeenCalledTimes(2);
  });

  it("offers no block where the campaign's game has none to draft", async () => {
    sheetsApi.fetchCampaignSheetDefinitions.mockResolvedValue({ character: { id: "g-c" }, creature: { id: "g-k" }, generic: true });
    workbenchApi.drawWorkbenchItem.mockResolvedValue(MERROW);
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    expect(await within(drawer).findByRole("button", { name: "Save to the wiki" })).toBeInTheDocument();
    await waitFor(() => expect(sheetsApi.fetchCampaignSheetDefinitions).toHaveBeenCalledWith("c-1"));
    expect(within(drawer).queryByRole("button", { name: "Save as a page, with a block" })).not.toBeInTheDocument();
  });

  it("says so when the AI made none (PR-092, PR-093)", async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: null });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    expect(await within(drawer).findByText("The AI made no NPC")).toBeInTheDocument();
  });
});

describe("an NPC from the lists, with no AI (#1858)", () => {
  const THISTLE = {
    name: "Thistle Marrow",
    pronouns: "they/them",
    occupation: "ferry hand",
    want: "to learn to read",
    secret: "they broke the bell",
    look: "gloves, always",
    voice_cue: "hums between sentences",
  };

  it("makes one for this sheet, and Change replaces one line of it", async () => {
    listsApi.makeNpc.mockResolvedValue(ready("run-t", "instant_npc", { npcs: [THISTLE] }));
    listsApi.changeLine.mockResolvedValue(
      ready("run-t", "instant_npc", { npcs: [{ ...THISTLE, secret: "they kept the key" }] }),
    );
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make an NPC" }));
    expect(listsApi.makeNpc).toHaveBeenCalledWith("c-1", "s-14");
    expect(await within(drawer).findByText("Thistle Marrow")).toBeInTheDocument();
    expect(within(drawer).getByText("gloves, always")).toBeInTheDocument();

    await userEvent.click(within(drawer).getByRole("button", { name: "Change what they hide" }));
    expect(listsApi.changeLine).toHaveBeenCalledWith("c-1", "run-t", "secret");
    expect(await within(drawer).findByText("they kept the key")).toBeInTheDocument();
    expect(within(drawer).queryByText("they broke the bell")).not.toBeInTheDocument();
    expect(within(drawer).getByText("to learn to read")).toBeInTheDocument();
    // Read out, because only the line changed.
    expect(within(drawer).getByText("Hides: they kept the key")).toHaveAttribute("role", "status");
    expect(within(drawer).getByRole("button", { name: "Make another NPC" })).toBeInTheDocument();
    // Nothing asked the AI, or warmed it up.
    expect(workbenchApi.drawWorkbenchItem).not.toHaveBeenCalled();
    expect(workbenchApi.triggerWorkbenchPrefetch).not.toHaveBeenCalled();
  });

  it("keeps the line when it can't be changed, and says why", async () => {
    listsApi.makeNpc.mockResolvedValue(ready("run-t", "instant_npc", { npcs: [THISTLE] }));
    listsApi.changeLine.mockRejectedValue(new ApiError("This campaign is read-only for now.", 403));
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make an NPC" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Change how they look" }));
    expect(await within(drawer).findByRole("alert")).toHaveTextContent("This campaign is read-only for now.");
    expect(within(drawer).getByText("gloves, always")).toBeInTheDocument();
  });

  it("makes a voice for an NPC in the wiki", async () => {
    campaignsApi.fetchLoreEntries.mockResolvedValue([{ id: "n1", title: "Oda Fenn", entry_type: "npc" }]);
    listsApi.makeVoice.mockResolvedValue(
      ready("run-v", "npc_voice", {
        speech: "very quiet",
        habit: "greets every cat",
        says: "Mind the step.",
        cues: ["Speech: very quiet", "Habit: greets every cat", "Says: “Mind the step.”"],
      }),
    );
    campaignsApi.startAppendDraft.mockResolvedValue({});
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Voice" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Make a voice" }));
    expect(within(drawer).getByRole("alert")).toHaveTextContent("Pick who the voice is for.");
    await userEvent.type(within(drawer).getByRole("searchbox"), "od");
    await userEvent.click(await within(drawer).findByRole("button", { name: /Oda Fenn/ }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Make a voice" }));
    expect(listsApi.makeVoice).toHaveBeenCalledWith("c-1", "n1", "s-14");
    expect(await within(drawer).findByText("“Mind the step.”")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Add to Oda Fenn’s page" }));
    expect(campaignsApi.startAppendDraft).toHaveBeenCalledWith(
      "c-1",
      "n1",
      "- Speech: very quiet\n- Habit: greets every cat\n- Says: “Mind the step.”",
    );
  });
});

describe("random tables (#1858)", () => {
  const openTables = async () => {
    const drawer = await openDrawer("Improv");
    await userEvent.click(within(drawer).getByRole("button", { name: "Random table" }));
    await within(drawer).findByRole("combobox", { name: "Table" });
    return drawer;
  };

  it("rolls here, marks the result and says it", async () => {
    vi.spyOn(Math, "random").mockReturnValue(0.5);
    renderAt();
    const drawer = await openTables();
    await userEvent.click(within(drawer).getByRole("button", { name: "Roll" }));
    expect(within(drawer).getByText("Rolled 2:").closest("[role=status]")).toHaveTextContent("Rolled 2: A toll gate");
    expect(within(drawer).getAllByRole("listitem")[1]).toHaveClass("is-on");
    Math.random.mockRestore();
  });

  it("is a run only once it is kept, and only one", async () => {
    listsApi.keepTable.mockResolvedValue(ready("run-k", "random_table", { entries: [] }));
    renderAt();
    const drawer = await openTables();
    expect(listsApi.keepTable).not.toHaveBeenCalled();
    await userEvent.click(within(drawer).getByRole("button", { name: "Insert into sheet" }));
    await within(drawer).findByText("In the sheet");
    expect(listsApi.keepTable).toHaveBeenCalledWith("c-1", "road", "s-14");
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith(
      "s-14",
      expect.objectContaining({ generation_result_id: "run-k" }),
    );
  });

  it("saves a table of the GM's own, 1 result a line", async () => {
    listsApi.saveTable.mockResolvedValue({ id: "t1", name: "Saltmere", results: ["A bell", "A goat"] });
    renderAt();
    const drawer = await openTables();
    await userEvent.click(within(drawer).getByRole("button", { name: "New table" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Save table" }));
    expect(within(drawer).getByRole("alert")).toHaveTextContent("Name the table.");
    await userEvent.type(within(drawer).getByRole("textbox", { name: "Name" }), "Saltmere");
    await userEvent.type(within(drawer).getByRole("textbox", { name: /^Results/ }), "A bell\n\nA goat");
    expect(within(drawer).getByText("2 results")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Save table" }));
    expect(listsApi.saveTable).toHaveBeenCalledWith("c-1", { id: null, name: "Saltmere", results: ["A bell", "A goat"] });
    expect(await within(drawer).findByRole("combobox", { name: "Table" })).toHaveValue("t1");
    expect(within(drawer).getByRole("button", { name: "Edit table" })).toBeInTheDocument();
  });

  it("asks before it deletes one, and offers that only for the campaign's own", async () => {
    listsApi.fetchTables.mockResolvedValue({ own: [{ id: "t1", name: "Saltmere", results: ["A bell"] }], written: [ROAD] });
    listsApi.deleteTable.mockResolvedValue(null);
    renderAt();
    const drawer = await openTables();
    await userEvent.click(within(drawer).getByRole("button", { name: "Delete table" }));
    expect(listsApi.deleteTable).not.toHaveBeenCalled();
    await userEvent.click(within(drawer).getByRole("button", { name: "Delete table" }));
    expect(listsApi.deleteTable).toHaveBeenCalledWith("c-1", "t1");
    await waitFor(() => expect(within(drawer).getByRole("combobox", { name: "Table" })).toHaveValue("road"));
    expect(within(drawer).queryByRole("button", { name: "Delete table" })).not.toBeInTheDocument();
  });

  it("adds what the AI writes under what is there", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-a", "random_table", { die_size: 6, entries: [{ roll: 1, text: "A crab" }] }),
    );
    renderAt();
    const drawer = await openTables();
    await userEvent.click(within(drawer).getByRole("button", { name: "New table" }));
    await userEvent.type(within(drawer).getByRole("textbox", { name: "Name" }), "Saltmere");
    await userEvent.type(within(drawer).getByRole("textbox", { name: /^Results/ }), "A bell");
    await userEvent.click(within(drawer).getByRole("button", { name: "Write one with AI" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Write results" }));
    await waitFor(() => expect(within(drawer).getByRole("textbox", { name: /^Results/ })).toHaveValue("A bell\nA crab"));
  });
});

describe("Names (IS-343, #1257)", () => {
  const STYLES = {
    kind: "npc",
    ai_configured: true,
    styles: [
      { id: "human-hearth", label: "Human: Hearthland", blurb: "Plain English names." },
      { id: "elvish", label: "Elvish", blurb: "" },
    ],
  };
  const SET = {
    options: [
      { name: "Wenna Stroud", description: "" },
      { name: "Hunstan Lorimer", description: "" },
    ],
    result_id: "run-names",
  };
  beforeEach(() => {
    namesApi.fetchNameStyles.mockResolvedValue(STYLES);
    namesApi.makeNameSet.mockResolvedValue(SET);
  });

  it("draws a set of the chosen style as a run for this sheet, and inserts it", async () => {
    renderAt();
    const drawer = await openDrawer("Names");
    expect(namesApi.fetchNameStyles).toHaveBeenCalledWith("c-1", "npc");
    const style = await within(drawer).findByRole("combobox", { name: "Style" });
    await waitFor(() => expect(style).toHaveValue("human-hearth"));
    expect(within(drawer).getByRole("combobox", { name: "Kind of name" })).toBeInTheDocument();
    expect(within(drawer).queryByText(/A feel/)).not.toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Get names" }));
    expect(namesApi.makeNameSet).toHaveBeenCalledWith("c-1", "s-14", { kind: "npc", style: "human-hearth" });
    expect(await within(drawer).findByText("Wenna Stroud")).toBeInTheDocument();
    expect(within(drawer).queryByText("Ready-made")).not.toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Another set" })).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Insert into sheet" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "generation", generation_result_id: "run-names" });
  });

  it("reloads the styles when the kind changes and picks the first", async () => {
    namesApi.fetchNameStyles.mockImplementation((c, k) =>
      Promise.resolve(
        k === "settlement"
          ? { kind: k, ai_configured: true, styles: [{ id: "village", label: "Hamlets & villages", blurb: "" }] }
          : STYLES,
      ),
    );
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.selectOptions(await within(drawer).findByRole("combobox", { name: "Kind of name" }), "settlement");
    await waitFor(() => expect(within(drawer).getByRole("combobox", { name: "Style" })).toHaveValue("village"));
    expect(namesApi.fetchNameStyles).toHaveBeenLastCalledWith("c-1", "settlement");
  });

  it("describes one name, with the name in the button, and offers another description", async () => {
    namesApi.describeName.mockResolvedValue({ description: "Keeps a tally stick." });
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Get names" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Describe: Wenna Stroud" }));
    expect(namesApi.describeName).toHaveBeenCalledWith("c-1", { kind: "npc", style: "human-hearth", name: "Wenna Stroud" });
    expect(await within(drawer).findByDisplayValue("Keeps a tally stick.")).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Another description: Wenna Stroud" })).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Describe: Hunstan Lorimer" })).toBeInTheDocument();
  });

  it("has no Describe button when the campaign has no AI", async () => {
    namesApi.fetchNameStyles.mockResolvedValue({ ...STYLES, ai_configured: false });
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Get names" }));
    expect(await within(drawer).findByRole("button", { name: "Save to the wiki: Wenna Stroud" })).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: /^Describe/ })).not.toBeInTheDocument();
  });

  it("drops Describe everywhere when the server answers 409", async () => {
    namesApi.describeName.mockRejectedValue(new ApiError("No AI is set up for this campaign.", 409));
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Get names" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Describe: Wenna Stroud" }));
    await waitFor(() => expect(within(drawer).queryByRole("button", { name: /Describe/ })).not.toBeInTheDocument());
  });

  it("saves a name to the wiki as the canonical name on a sheet", async () => {
    planningApi.saveCanonicalName.mockResolvedValue({});
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Get names" }));
    await userEvent.click(await within(drawer).findByRole("button", { name: "Save to the wiki: Wenna Stroud" }));
    expect(planningApi.saveCanonicalName).toHaveBeenCalledWith(
      "s-14",
      expect.objectContaining({ category: "npc", selected_name: "Wenna Stroud" }),
    );
    expect(await within(drawer).findByText("In the wiki as Wenna Stroud")).toBeInTheDocument();
  });

  it("says Wayside Table has no names for a kind with no styles, and offers no button", async () => {
    namesApi.fetchNameStyles.mockImplementation((c, k) =>
      Promise.resolve(k === "concept" ? { kind: k, ai_configured: true, styles: [] } : STYLES),
    );
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.selectOptions(await within(drawer).findByRole("combobox", { name: "Kind of name" }), "concept");
    expect(await within(drawer).findByText("Wayside Table has no names for concepts yet.")).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: "Get names" })).not.toBeInTheDocument();
  });

  it("says so, with Try again, when the set cannot be drawn", async () => {
    namesApi.makeNameSet.mockRejectedValue(new ApiError("Something broke.", 500));
    renderAt();
    const drawer = await openDrawer("Names");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Get names" }));
    expect(await within(drawer).findByText("That didn’t work")).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("the lookups (IS-171, IS-172)", () => {
  it("finds a creature in the packs and inserts it under Rules & bestiary", async () => {
    searchApi.searchCampaign.mockResolvedValue({
      items: [
        { id: "ref-1", kind: "rule", title: "Blackfen adder", line: "creature · a marsh snake", gm: true },
        { id: "ref-2", kind: "rule", title: "Treat Poison", line: "action · treat it", gm: false },
      ],
    });
    renderAt();
    const drawer = await openDrawer("Rules & bestiary");
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search rules and bestiary" }), "poison");
    expect(await within(drawer).findByText("Bestiary")).toBeInTheDocument();
    expect(within(drawer).getByText("Creature · GMs only")).toBeInTheDocument();
    expect(searchApi.searchCampaign).toHaveBeenCalledWith("c-1", "poison", expect.objectContaining({ kinds: ["rule"] }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Insert Blackfen adder" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "rule", reference_entry_id: "ref-1" });
    // P9: no bulk conversion link.
    expect(within(drawer).queryByText(/Convert stat blocks/)).not.toBeInTheDocument();
  });

  it("finds an article and inserts it under Wiki (P10)", async () => {
    searchApi.searchCampaign.mockResolvedValue({
      items: [{ id: "lore-1", kind: "wiki", title: "Kettlebridge", line: "settlement · a toll town", gm: false }],
    });
    renderAt();
    const drawer = await openDrawer("Wiki");
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search the wiki" }), "kettle");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Insert Kettlebridge" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "lore", lore_entry_id: "lore-1" });
  });
});

describe("reading a result before inserting it (#1020, IS-472)", () => {
  const RULES = {
    items: [
      { id: "ref-1", kind: "rule", title: "Blackfen adder", line: "creature 1 · a marsh snake", gm: true },
      { id: "ref-2", kind: "rule", title: "Treat Poison", line: "action · treat it", gm: false },
    ],
  };
  const ADDER = {
    name: "Blackfen adder",
    kind: "creature",
    level: 1,
    summary: "A small amphibious snake that hunts the reed beds.",
    traits: ["animal", "amphibious"],
    stats: null,
  };
  const WIKI = {
    items: [
      { id: "lore-1", kind: "wiki", title: "Odile Marsh", line: "npc · the quartermaster", gm: false },
      { id: "lore-2", kind: "wiki", title: "Bastian Crowe", line: "player character · owes Odile a favour", gm: false },
    ],
  };
  const ODILE = {
    entry: {
      id: "lore-1",
      entry_type: "npc",
      title: "Odile Marsh",
      summary: "Quartermaster of the Amberwake, and nobody's fool.",
      pronouns: "she/her",
      stats: null,
    },
    relationships: [],
    sessions: [],
  };

  async function rulesFound(scope = margin) {
    searchApi.searchCampaign.mockResolvedValue(RULES);
    contentPacksApi.fetchReferenceEntry.mockResolvedValue(ADDER);
    const drawer = within(scope()).getByRole("region", { name: "Rules & bestiary" });
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search rules and bestiary" }), "adder");
    await within(drawer).findByRole("button", { name: "Preview Blackfen adder" });
    return drawer;
  }

  it("draws a creature in the Rules & bestiary drawer, with Insert and a way back", async () => {
    renderAt();
    await openDrawer("Rules & bestiary");
    const drawer = await rulesFound();
    await userEvent.click(within(drawer).getByRole("button", { name: "Preview Blackfen adder" }));

    // Table mode's own preview, in the results' place, with focus on it.
    const preview = within(drawer).getByRole("region", { name: "From the rules" });
    expect(preview).toHaveFocus();
    expect(contentPacksApi.fetchReferenceEntry).toHaveBeenCalledWith("ref-1", { campaignId: "c-1" });
    expect(await within(preview).findByText("A small amphibious snake that hunts the reed beds.")).toBeInTheDocument();
    expect(within(preview).getByText("animal · amphibious")).toBeInTheDocument();
    expect(within(preview).getByText("GMs only")).toBeInTheDocument();
    // The list is out of the way, and the search box is still there.
    expect(within(drawer).queryByRole("button", { name: "Insert Treat Poison" })).not.toBeInTheDocument();
    expect(within(drawer).getByRole("searchbox", { name: "Search rules and bestiary" })).toHaveValue("adder");

    await userEvent.click(within(preview).getByRole("button", { name: "Insert Blackfen adder" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "rule", reference_entry_id: "ref-1" });
    expect(await within(preview).findByText("In the sheet")).toBeInTheDocument();

    await userEvent.click(within(preview).getByRole("button", { name: "Back to results" }));
    expect(within(drawer).queryByRole("region", { name: "From the rules" })).not.toBeInTheDocument();
    // Focus is back on the result it was opened from, which says it is in.
    const back = within(drawer).getByRole("button", { name: "Preview Blackfen adder" });
    expect(back).toHaveFocus();
    const state = within(back.closest("li")).getByText("In the sheet");
    // The row's action, beside its words: the stylesheet keeps `.lk`'s own
    // `.ins__state` on one line and lets the words wrap instead.
    expect(state).toHaveClass("ins__state");
    expect(state.parentElement).toHaveClass("lk");
    expect(state.parentElement.firstElementChild).toContainElement(back);
    expect(within(drawer).getByRole("button", { name: "Insert Treat Poison" })).toBeInTheDocument();
  });

  it("draws a wiki page in the Wiki drawer, by keyboard, and Escape goes back to the result", async () => {
    searchApi.searchCampaign.mockResolvedValue(WIKI);
    campaignsApi.fetchLoreEntry.mockResolvedValue(ODILE);
    renderAt();
    const drawer = await openDrawer("Wiki");
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search the wiki" }), "odile");
    const title = await within(drawer).findByRole("button", { name: "Preview Odile Marsh" });
    // The results in the order the server gave them: nothing here re-sorts.
    expect(within(drawer).getAllByRole("button", { name: /^Preview / }).map((b) => b.textContent)).toEqual([
      "Odile Marsh",
      "Bastian Crowe",
    ]);

    title.focus();
    await userEvent.keyboard("{Enter}");
    const preview = within(drawer).getByRole("region", { name: "From the wiki" });
    expect(preview).toHaveFocus();
    expect(campaignsApi.fetchLoreEntry).toHaveBeenCalledWith("c-1", "lore-1");
    expect(await within(preview).findByText("Quartermaster of the Amberwake, and nobody's fool.")).toBeInTheDocument();
    expect(within(preview).getByRole("button", { name: "Insert Odile Marsh" })).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(within(drawer).queryByRole("region", { name: "From the wiki" })).not.toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Preview Odile Marsh" })).toHaveFocus();
    expect(prepApi.insertPrepItem).not.toHaveBeenCalled();
  });

  it("goes back to the results when the search is typed in again", async () => {
    renderAt();
    await openDrawer("Rules & bestiary");
    const drawer = await rulesFound();
    await userEvent.click(within(drawer).getByRole("button", { name: "Preview Blackfen adder" }));
    expect(within(drawer).getByRole("region", { name: "From the rules" })).toBeInTheDocument();
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search rules and bestiary" }), "s");
    expect(within(drawer).queryByRole("region", { name: "From the rules" })).not.toBeInTheDocument();
    expect(await within(drawer).findByRole("button", { name: "Preview Blackfen adder" })).toBeInTheDocument();
  });

  it("says a page that would not load, and the way back still works", async () => {
    searchApi.searchCampaign.mockResolvedValue(WIKI);
    campaignsApi.fetchLoreEntry.mockRejectedValue(new Error("boom"));
    renderAt();
    const drawer = await openDrawer("Wiki");
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search the wiki" }), "odile");
    await userEvent.click(await within(drawer).findByRole("button", { name: "Preview Odile Marsh" }));
    const preview = within(drawer).getByRole("region", { name: "From the wiki" });
    expect(await within(preview).findByText("This wouldn’t load")).toBeInTheDocument();
    expect(within(preview).getByText("Nothing in the sheet changed.")).toBeInTheDocument();
    await userEvent.click(within(preview).getByRole("button", { name: "Back to results" }));
    expect(within(drawer).getByRole("button", { name: "Preview Odile Marsh" })).toHaveFocus();
  });

  it("puts the group of the best match first, as the server ordered them", async () => {
    searchApi.searchCampaign.mockResolvedValue({ items: [RULES.items[1], RULES.items[0]] });
    renderAt();
    const drawer = await openDrawer("Rules & bestiary");
    await userEvent.type(within(drawer).getByRole("searchbox", { name: "Search rules and bestiary" }), "poison");
    await within(drawer).findByRole("button", { name: "Preview Treat Poison" });
    expect(within(drawer).getAllByText(/^(Bestiary|Rules)$/).map((el) => el.textContent)).toEqual(["Rules", "Bestiary"]);
  });

  it("works in the phone's Tools sheet, where Escape closes the preview and not the sheet", async () => {
    renderAt();
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    await userEvent.click(screen.getByRole("button", { name: /^Tools$/ }));
    const dialog = () => screen.getByRole("dialog", { name: "Tools" });
    await userEvent.click(within(dialog()).getByRole("button", { name: /^Rules & bestiary/ }));
    const drawer = await rulesFound(dialog);
    await userEvent.click(within(drawer).getByRole("button", { name: "Preview Blackfen adder" }));
    const preview = within(drawer).getByRole("region", { name: "From the rules" });
    expect(await within(preview).findByText("A small amphibious snake that hunts the reed beds.")).toBeInTheDocument();
    expect(within(preview).getByRole("button", { name: "Insert Blackfen adder" })).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(within(drawer).queryByRole("region", { name: "From the rules" })).not.toBeInTheDocument();
    expect(dialog()).toBeInTheDocument();
    expect(within(drawer).getByRole("button", { name: "Preview Blackfen adder" })).toHaveFocus();
  });
});

describe("the arcs and quests drawers (IS-345)", () => {
  it("shows the open quests and adds one", async () => {
    planningApi.createQuestPage.mockResolvedValue({});
    renderAt();
    const drawer = await openDrawer("Quests");
    expect(await within(drawer).findByText("Reach Kettlebridge with the ledger")).toBeInTheDocument();
    expect(within(drawer).queryByText("An old one")).not.toBeInTheDocument();
    await userEvent.type(within(drawer).getByRole("textbox", { name: "A new quest" }), "Find the camp's owner");
    await userEvent.click(within(drawer).getByRole("button", { name: "Add" }));
    expect(planningApi.createQuestPage).toHaveBeenCalledWith("c-1", {
      title: "Find the camp's owner",
      status: "active",
      audience_kind: "gm",
    });
    expect(within(drawer).getByRole("link", { name: "The quest log" })).toHaveAttribute("href", "/campaigns/c-1/wiki/quests");
  });

  it("ties a quest's missing name to its box (#1754)", async () => {
    renderAt();
    const drawer = await openDrawer("Quests");
    await userEvent.click(within(drawer).getByRole("button", { name: "Add" }));
    expect(within(drawer).getByRole("textbox", { name: "A new quest" })).toHaveAccessibleDescription("Name the quest.");
  });

  it("suggests new arcs, queued, and accepts one as planned", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "run-a", tool_id: "arc_suggester", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue(
      ready("run-a", "arc_suggester", { arcs: [{ title: "The paper money", premise: "Scrip is good in one town.", hooks: ["Who prints it"] }] }),
    );
    planningApi.createArc.mockResolvedValue({});
    renderAt();
    const drawer = await openDrawer("Story arcs");
    expect(await within(drawer).findByText("The Tidewatch ledger")).toBeInTheDocument();
    expect(within(drawer).queryByText("The Drowned Halls")).not.toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Suggest new arcs" }));
    expect(await within(drawer).findByText("The paper money", {}, { timeout: 5000 })).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Accept" }));
    expect(planningApi.createArc).toHaveBeenCalledWith("c-1", expect.objectContaining({ title: "The paper money", status: "planned" }));
  });
});

describe("Suggest the next beat (P5)", () => {
  it("offers one beat, and nothing goes in until Add", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-b", "next_beat", { beat: "Halvard asks for the crate back.", why: "It sets up the ferry." }),
    );
    prepApi.savePrepSheet.mockImplementation(async () => sheet({ version: 4 }));
    renderAt();
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    const beats = screen.getByRole("heading", { name: "Beats" }).closest("section");
    await userEvent.click(within(beats).getByRole("button", { name: "Suggest the next beat" }));
    expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c-1", "next_beat", { session_id: "s-14" }, "s-14");
    expect(await within(beats).findByText("Halvard asks for the crate back.")).toBeInTheDocument();
    expect(prepApi.savePrepSheet).not.toHaveBeenCalled();
    expect(within(beats).queryByRole("textbox", { name: "Beat 2" })).not.toBeInTheDocument();

    await userEvent.click(within(beats).getByRole("button", { name: "Add" }));
    expect(within(beats).getByRole("textbox", { name: "Beat 2" })).toHaveValue("Halvard asks for the crate back.");
    // The autosave's 1s debounce on top of the suite-wide 5s (#939).
    await waitFor(() => expect(prepApi.savePrepSheet).toHaveBeenCalled(), { timeout: 8000 });
    expect(prepApi.savePrepSheet.mock.calls.at(-1)[1]).toEqual({
      expected_version: 3,
      beat_notes: "The coast road\nHalvard asks for the crate back.",
    });
  });
});

describe("Suggest a title (IS-342)", () => {
  it("is on a recurring session's heading, and titles the session", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(
      ready("run-t", "series_titles", { suggestions: [{ title: "The Ferryman's Crate", description: "What Halvard carried." }] }),
    );
    sessionsApi.updateSession.mockResolvedValue({});
    renderAt();
    const suggest = await screen.findByRole("button", { name: "Suggest a title" });
    await userEvent.click(suggest);
    expect(suggest).toHaveAttribute("aria-pressed", "true");
    expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c-1", "series_titles", { session_id: "s-14" }, "s-14");
    await userEvent.click(await screen.findByRole("button", { name: "Use this title" }));
    expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-14", {
      title: "The Ferryman's Crate",
      description: "What Halvard carried.",
    });
    expect(await screen.findByText("Titled this session")).toBeInTheDocument();
  });

  it("says a first session has nothing to suggest from (PR-043)", async () => {
    workbenchApi.generateWorkbenchTool.mockResolvedValue(ready("run-t", "series_titles", { suggestions: [] }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Suggest a title" }));
    expect(
      await screen.findByText("Nothing to suggest from yet: this is the first session of the series."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save the title" })).toBeInTheDocument();
  });

  it("is not on a one-off", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(sheet({ session: { ...SESSION, series_id: null } }));
    renderAt();
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    expect(screen.queryByRole("button", { name: "Suggest a title" })).not.toBeInTheDocument();
  });
});

describe("History's Re-open (PR-015)", () => {
  it("opens the run's drawer with what it made", async () => {
    prepApi.fetchPrepSheet.mockResolvedValue(
      sheet({
        history: [
          {
            ...ready("run-old", "description", { paragraph: "Fog on the coast road." }, { subject: "the coast road" }),
            label: "the coast road",
            created_at: "2026-09-23T01:00:00Z",
            clears_at: "2099-01-01T00:00:00Z",
            replaced: false,
          },
        ],
      }),
    );
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Re-open: the coast road" }));
    // jsdom lays nothing out, so the margin is "not on screen" and the Tools
    // sheet opens with the drawer in it — the phone's path. (On a wide
    // screen the margin beside the sheet opens it instead; the render check
    // is where that is seen.)
    const dialog = screen.getByRole("dialog", { name: "Tools" });
    const drawer = within(dialog).getByRole("region", { name: "Improv" });
    expect(within(drawer).getByText("Fog on the coast road.")).toBeInTheDocument();
    expect(within(drawer).getByRole("textbox", { name: "What to describe" })).toHaveValue("the coast road");
  });
});

describe("the Tools sheet (D42)", () => {
  it("opens the same drawers in a dialog from the header's Tools button", async () => {
    renderAt();
    await screen.findByRole("heading", { level: 1, name: /Prep — Session 14/ });
    await userEvent.click(screen.getByRole("button", { name: /^Tools$/ }));
    const dialog = screen.getByRole("dialog", { name: "Tools" });
    expect(within(dialog).getByRole("button", { name: /^Names/ })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Tools" })).not.toBeInTheDocument());
  });
});

describe("NPCs · Send to Foundry (#9, IS-277)", () => {
  const NPC = { name: "Aldous Pellow", pronouns: "he/him", occupation: "assay clerk", want: "the ledger back" };
  const paired = { world: { world_title: "W", system_id: "pf2e" }, world_system_mismatch: null, can_send: true };
  const conjure = async () => {
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: NPC, result_id: "run-n" });
    renderAt();
    const drawer = await openDrawer("NPCs");
    await userEvent.click(within(drawer).getByRole("button", { name: "Make one with AI" }));
    await within(drawer).findByText("Aldous Pellow");
    return drawer;
  };

  it("sends the NPC as a generation result, with the name-and-notes line once", async () => {
    foundryApi.fetchFoundry.mockResolvedValue(paired);
    foundryApi.pushToFoundry.mockResolvedValue({ command: { id: "k", kind: "create_actor", status: "queued" }, delivery: "waiting" });
    const drawer = await conjure();
    await userEvent.click(await within(drawer).findByRole("button", { name: "Send to Foundry: Aldous Pellow" }));
    expect(foundryApi.pushToFoundry).toHaveBeenCalledWith("c-1", {
      source_type: "generation_result",
      source_id: "run-n",
      source_index: 0,
    });
    expect(within(drawer).getAllByText("A name and notes only. This NPC has no stat block.")).toHaveLength(1);
    expect(foundryApi.fetchFoundry).toHaveBeenCalledTimes(1);
  });

  it("is absent when no world is paired", async () => {
    const drawer = await conjure();
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(within(drawer).queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
    expect(within(drawer).queryByText(/has no stat block/)).not.toBeInTheDocument();
  });

  it("is absent on a system mismatch", async () => {
    foundryApi.fetchFoundry.mockResolvedValue({ ...paired, world_system_mismatch: { campaign: "pf2e", world: "dnd5e" }, can_send: false });
    const drawer = await conjure();
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(within(drawer).queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });
});
