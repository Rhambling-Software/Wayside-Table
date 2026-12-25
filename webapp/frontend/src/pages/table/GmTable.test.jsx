/**
 * The GM's board (TABLE-1): cards and their menu, removal with Undo (D12),
 * scenes and filing (D33), Add a card (D119), reveal targets (D36), keys that
 * listen only on the board and the stage (D117), and Move and Resize without
 * a mouse (D117, WCAG 2.5.7).
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import TableMode from "./TableMode.jsx";
import { EVERYTHING, UNFILED, sceneToAddInto } from "./SceneBar.jsx";
import * as shelfApi from "../../api/shelf.js";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as scenesApi from "../../api/scenes.js";
import * as mapsApi from "../../api/sceneMaps.js";
import * as screensApi from "../../api/screens.js";
import * as turnsApi from "../../api/turns.js";
import * as searchApi from "../../api/search.js";
import { ApiError } from "../../api/client.js";
import { RecorderStatusContext } from "../session/recorderContext.js";

vi.mock("../../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  fetchSessionReveals: vi.fn(),
  fetchShelfColdOpen: vi.fn(),
  addShelfCard: vi.fn(),
  updateShelfCard: vi.fn(),
  deleteShelfCard: vi.fn(),
  restoreShelfCard: vi.fn(),
  pinShelfCard: vi.fn(),
  unpinShelfCard: vi.fn(),
  copyShelfFrom: vi.fn(),
  promoteShelfCard: vi.fn(),
  revealShelfCard: vi.fn(),
  revokeSessionReveal: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => ({
  fetchSession: vi.fn(),
  fetchSessions: vi.fn(),
  fetchSessionNotes: vi.fn(),
  addQuickNote: vi.fn(),
  fetchRecordingLive: vi.fn(),
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
  completeSession: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchCampaignLive: vi.fn(),
  fetchLoreEntry: vi.fn(),
}));
vi.mock("../../api/screens.js", () => ({
  fetchSessionScreens: vi.fn(() => Promise.resolve({ screens: [] })),
  pairScreen: vi.fn(),
  unpairScreen: vi.fn(),
  showLinesOnScreen: vi.fn(),
  takeLinesDown: vi.fn(),
  startBreak: vi.fn(() => Promise.resolve({})),
  endBreak: vi.fn(() => Promise.resolve(null)),
}));
vi.mock("../../api/turns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchTurns: vi.fn(() => Promise.resolve({ active: false })),
  startFight: vi.fn(),
  saveFight: vi.fn(),
  nextTurn: vi.fn(),
  endFight: vi.fn(),
}));
vi.mock("../../api/scenes.js", () => ({
  fetchScenes: vi.fn(),
  createScene: vi.fn(),
  updateScene: vi.fn(),
  deleteScene: vi.fn(),
  restoreScene: vi.fn(),
}));
vi.mock("../../api/sceneMaps.js", () => ({
  fetchFoundryMaps: vi.fn(),
  pairSceneMap: vi.fn(),
  unpairSceneMap: vi.fn(),
  fetchSceneOffer: vi.fn(),
  viewSceneInFoundry: vi.fn(),
}));
vi.mock("../../api/search.js", () => ({ searchCampaign: vi.fn(() => Promise.resolve({ items: [] })) }));
vi.mock("../../api/contentPacks.js", () => ({ fetchReferenceEntry: vi.fn() }));
// Table rules & safety's quiet count (lane 7) is TableMode.test's; here nothing waits.
vi.mock("../../api/sheets.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchSheetReveal: vi.fn(),
  showSheetToTable: vi.fn(),
  takeSheetBack: vi.fn(),
}));
vi.mock("../../api/safety.js", () => ({ fetchSafetyWaiting: vi.fn(() => Promise.resolve({ waiting: 0 })) }));

const SESSION = { id: "s-14", campaign_id: "camp-1", number: 14, title: "The coast road", status: "in_progress", my_role: "gm" };

const card = (id, o) => ({
  id,
  session_id: "s-14",
  position: {},
  tonight_notes: "",
  pinned: false,
  pin_origin_session_id: null,
  revealed: false,
  player_text: null,
  scene_id: null,
  created_at: "2026-09-25T00:00:00Z",
  updated_at: "2026-09-25T00:00:00Z",
  ...o,
});

const ODILE = card("c-odile", {
  card_kind: "generation",
  scene_id: "sc-road",
  position: { x: 16, y: 16, w: 260, h: 280 },
  snapshot: {
    kind: "generation",
    tool_id: "instant_npc",
    title: "Odile Marsh",
    output: {
      name: "Odile Marsh",
      pronouns: "she/her",
      occupation: "Tidewatch surveyor",
      want: "the ledger back",
      secret: "She stamped the split-key herself.",
      voice_cue: "Clipped, polite.",
    },
  },
});
const ADDER = card("c-adder", {
  card_kind: "lore",
  scene_id: "sc-ferry",
  snapshot: {
    kind: "lore",
    entry_type: "creature",
    title: "Blackfen adder",
    summary: "A small amphibious snake.",
    stats: { values: { ac: 19, hp: 45 }, visibility: "gm" },
  },
});
const WARRANT = card("c-warrant", {
  card_kind: "note",
  pinned: true,
  pin_origin_session_id: "s-13",
  revealed: true,
  snapshot: { kind: "note", title: "Surveyor’s warrant", summary: "Signed and sealed." },
});
const CARDS = [ODILE, ADDER, WARRANT];

const SCENES = [
  { id: "sc-road", name: "The coast road", sort: 0 },
  { id: "sc-ferry", name: "Sallow Reach ferry", sort: 1 },
  { id: "sc-kettle", name: "Kettlebridge", sort: 2 },
];

function renderBoard({
  cards = CARDS,
  scenes = SCENES,
  reveals = [],
  campaign = { id: "camp-1", guild_id: "g", notification_channel_id: "c" },
  path = "/sessions/s-14/table",
  recorder,
} = {}) {
  shelfApi.fetchShelf.mockResolvedValue(cards);
  shelfApi.fetchSessionReveals.mockResolvedValue(reveals);
  scenesApi.fetchScenes.mockResolvedValue(scenes);
  campaignsApi.fetchCampaign.mockResolvedValue(campaign);
  const router = createMemoryRouter(
    [
      { path: "/sessions/:id/table", element: <TableMode /> },
      { path: "/sessions/:id", element: <p>The session page</p> },
    ],
    { initialEntries: [path] },
  );
  const page = <RouterProvider router={router} />;
  render(
    recorder ? <RecorderStatusContext.Provider value={recorder}>{page}</RecorderStatusContext.Provider> : page,
  );
  return router;
}

const board = () => screen.getByRole("region", { name: "The board" });
const cardNamed = (name) => screen.getByRole("article", { name: new RegExp(name) });
const loaded = () => screen.findByRole("article", { name: /Odile Marsh/ });

beforeEach(() => {
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(SESSION);
  sessionsApi.fetchSessions.mockResolvedValue([{ id: "s-13", number: 13, title: "The Drowned Halls" }]);
  sessionsApi.fetchSessionNotes.mockResolvedValue({ gm: null, players: null, mine: null, table: null });
  shelfApi.fetchShelfColdOpen.mockResolvedValue({ previously_on: null, open_loops: [], carried_count: 0 });
  campaignsApi.fetchCampaignLive.mockResolvedValue({ session: null, recording: { state: "none" } });
  searchApi.searchCampaign.mockResolvedValue({ items: [] });
  sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
  // No Foundry world is open unless a test says so (#689, D36).
  mapsApi.fetchFoundryMaps.mockResolvedValue({ connected: false, world: null, maps: [] });
  mapsApi.fetchSceneOffer.mockResolvedValue({ offer: null });
  mapsApi.viewSceneInFoundry.mockResolvedValue({ queued: false });
});

/* ── This device's own microphone (#1726) ─────────────────────────────── */

describe("a recording from this device", () => {
  const MINE = { sessionId: "s-14", label: "Session 14", status: "recording", since: Date.now(), stopped: false, problem: false };

  it("says it is being recorded, and nothing more while all is well", async () => {
    renderBoard({ recorder: MINE });
    await loaded();
    expect(screen.getByText(/Recording from a microphone/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Open the recording" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open the recording" })).not.toBeInTheDocument();
  });

  it.each([
    ["The recording on this device stopped", { status: "idle", stopped: true }],
    ["The recording on this device stopped", { status: "idle", stopped: true, problem: true }],
    ["The microphone is muted", { muted: true }],
    ["The recording isn’t being saved", { problem: true }],
    ["The end of the recording isn’t sent", { status: "stopping", problem: true }],
  ])("says %s, with the way to it", async (words, change) => {
    renderBoard({ recorder: { ...MINE, ...change } });
    await loaded();
    expect(screen.getByText(words)).toBeInTheDocument();
    await userEvent.click(screen.getByText("Open the recording"));
    expect(await screen.findByText("The session page")).toBeInTheDocument();
  });

  it("says nothing about another session's", async () => {
    renderBoard({ recorder: { ...MINE, sessionId: "s-9", status: "idle", stopped: true } });
    await loaded();
    expect(screen.queryByText("The recording on this device stopped")).not.toBeInTheDocument();
  });
});

/* ── The cards ─────────────────────────────────────────────────────────── */

describe("the board's cards", () => {
  it("number the cards, and say what each is, whether it is shown and where it came from", async () => {
    renderBoard();
    await loaded();
    const odile = cardNamed("Odile Marsh");
    expect(within(odile).getByText("she/her")).toBeInTheDocument();
    expect(within(odile).getByText("NPC · Hidden")).toBeInTheDocument();
    expect(within(odile).getByText("Generated")).toBeInTheDocument();
    expect(within(odile).getByRole("button", { name: "Spotlight (or press 1)" })).toBeInTheDocument();
    const warrant = cardNamed("Surveyor’s warrant");
    expect(within(warrant).getByText("Note · Shown")).toBeInTheDocument();
    expect(within(warrant).getByText("Carried")).toBeInTheDocument();
    expect(within(warrant).getByRole("button", { name: /Pinned/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(warrant).getByRole("button", { name: /Shown to the table/ })).toBeInTheDocument();
    const adder = cardNamed("Blackfen adder");
    expect(within(adder).getByText("From the wiki")).toBeInTheDocument();
    expect(within(adder).getByText("AC 19 · HP 45")).toBeInTheDocument();
  });

  it("says a rules card's level with its kind, on the board and the stage, as drawn", async () => {
    const viper = card("c-viper", {
      card_kind: "rule",
      snapshot: { kind: "rule", title: "Marsh viper", entry_kind: "creature", level: 2, summary: "Poisonous." },
    });
    renderBoard({ cards: [ODILE, viper] });
    await loaded();
    expect(within(cardNamed("Marsh viper")).getByText("Creature 2 · Hidden")).toBeInTheDocument();
    await userEvent.click(within(cardNamed("Marsh viper")).getByRole("button", { name: /^Spotlight/ }));
    const stage = screen.getByRole("region", { name: "The stage" });
    expect(await within(stage).findByText(/Creature 2 · Hidden/)).toBeInTheDocument();
  });

  it("keeps an NPC's secret for Show more (TB-095), with tonight's notes", async () => {
    renderBoard();
    await loaded();
    const odile = cardNamed("Odile Marsh");
    expect(within(odile).queryByText(/split-key/)).not.toBeInTheDocument();
    await userEvent.click(within(odile).getByRole("button", { name: "Show more" }));
    expect(within(odile).getByText(/split-key/)).toBeInTheDocument();
    expect(within(odile).getByRole("textbox", { name: /Tonight’s notes/ })).toBeInTheDocument();
  });

  it("makes a card's body a stop of its own only while it scrolls (WCAG 2.1.1)", async () => {
    // jsdom lays nothing out, so the card whose body overflows is said to.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(cb) {
          this.cb = cb;
        }
        observe() {
          queueMicrotask(() => this.cb([]));
        }
        disconnect() {}
      },
    );
    const tall = vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(function () {
      return this.classList.contains("tc__body") && this.closest("[data-card-id='c-odile']") ? 400 : 0;
    });
    const box = vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(200);
    try {
      renderBoard();
      await loaded();
      const body = await within(cardNamed("Odile Marsh")).findByRole("region", { name: /Odile Marsh/ });
      expect(body).toHaveAttribute("tabindex", "0");
      expect(within(cardNamed("Blackfen adder")).queryByRole("region")).not.toBeInTheDocument();
    } finally {
      tall.mockRestore();
      box.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it("pins with the word, and says so while it is pinning", async () => {
    let done;
    shelfApi.pinShelfCard.mockReturnValue(new Promise((r) => (done = r)));
    renderBoard();
    await loaded();
    const pin = within(cardNamed("Odile Marsh")).getByRole("button", { name: /^Pin/ });
    await userEvent.click(pin);
    expect(pin).toHaveAttribute("aria-busy", "true");
    await act(async () => done({ ...ODILE, pinned: true }));
    expect(within(cardNamed("Odile Marsh")).getByRole("button", { name: /Pinned/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("changes only the pin, whatever else an answer that crossed another says (#1733)", async () => {
    let pinned;
    shelfApi.pinShelfCard.mockReturnValue(new Promise((r) => (pinned = r)));
    shelfApi.updateShelfCard.mockResolvedValue({ ...ODILE, scene_id: "sc-ferry" });
    renderBoard();
    await loaded();
    await userEvent.click(within(cardNamed("Odile Marsh")).getByRole("button", { name: /^Pin/ }));
    await userEvent.click(within(cardNamed("Odile Marsh")).getByRole("button", { name: "More" }));
    await userEvent.click(within(screen.getByRole("menu")).getByRole("menuitemradio", { name: "Sallow Reach ferry" }));
    expect(await screen.findByRole("button", { name: "Sallow Reach ferry 2" })).toBeInTheDocument();
    await act(async () => pinned({ ...ODILE, pinned: true }));
    expect(within(cardNamed("Odile Marsh")).getByRole("button", { name: /Pinned/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sallow Reach ferry 2" })).toBeInTheDocument();
  });

  it("says a pin that failed did not happen, with Try again", async () => {
    shelfApi.pinShelfCard.mockRejectedValueOnce(new ApiError("Boom", 500));
    renderBoard();
    await loaded();
    await userEvent.click(within(cardNamed("Odile Marsh")).getByRole("button", { name: /^Pin/ }));
    expect(await screen.findByText("Wayside Table couldn’t pin Odile Marsh")).toBeInTheDocument();
    shelfApi.pinShelfCard.mockResolvedValueOnce({ ...ODILE, pinned: true });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(shelfApi.pinShelfCard).toHaveBeenCalledTimes(2));
  });
});

/* ── The card's menu ───────────────────────────────────────────────────── */

describe("a card's menu", () => {
  const openMenu = async (name) => {
    await userEvent.click(within(cardNamed(name)).getByRole("button", { name: "More" }));
    return screen.getByRole("menu");
  };

  it("files the card in a scene, and says which one it is in", async () => {
    shelfApi.updateShelfCard.mockResolvedValue({ ...ODILE, scene_id: "sc-ferry" });
    renderBoard();
    await loaded();
    const menu = await openMenu("Odile Marsh");
    expect(within(menu).getByRole("menuitemradio", { name: "The coast road" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(within(menu).getByRole("menuitemradio", { name: "Sallow Reach ferry" }));
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-odile", { scene_id: "sc-ferry" });
  });

  it("unfiles it with No scene, an explicit null", async () => {
    shelfApi.updateShelfCard.mockResolvedValue({ ...ODILE, scene_id: null });
    renderBoard();
    await loaded();
    const menu = await openMenu("Odile Marsh");
    await userEvent.click(within(menu).getByRole("menuitemradio", { name: "No scene" }));
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-odile", { scene_id: null });
  });

  it("makes a new scene typed in place, and files the card in it", async () => {
    scenesApi.createScene.mockResolvedValue({ id: "sc-yard", name: "The assay yard" });
    shelfApi.updateShelfCard.mockResolvedValue({ ...ADDER, scene_id: "sc-yard" });
    renderBoard();
    await loaded();
    const menu = await openMenu("Blackfen adder");
    await userEvent.click(within(menu).getByRole("menuitem", { name: /New scene/ }));
    await userEvent.type(screen.getByRole("textbox", { name: "New scene name" }), "The assay yard{Enter}");
    expect(scenesApi.createScene).toHaveBeenCalledWith("camp-1", { name: "The assay yard" });
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-adder", { scene_id: "sc-yard" }),
    );
    expect(await screen.findByRole("button", { name: /The assay yard/ })).toBeInTheDocument();
  });

  it("files into the scene that has the name when it is taken", async () => {
    scenesApi.createScene.mockRejectedValue(
      new ApiError("There is already a scene called “Kettlebridge”.", 409, {
        detail: "taken",
        scene: SCENES[2],
      }),
    );
    shelfApi.updateShelfCard.mockResolvedValue({ ...ADDER, scene_id: "sc-kettle" });
    renderBoard();
    await loaded();
    const menu = await openMenu("Blackfen adder");
    await userEvent.click(within(menu).getByRole("menuitem", { name: /New scene/ }));
    await userEvent.type(screen.getByRole("textbox", { name: "New scene name" }), "kettlebridge{Enter}");
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-adder", { scene_id: "sc-kettle" }),
    );
  });

  it("takes a card off the shelf at once, with an Undo that puts it back (D12)", async () => {
    shelfApi.deleteShelfCard.mockResolvedValue(null);
    shelfApi.restoreShelfCard.mockResolvedValue(ADDER);
    renderBoard();
    await loaded();
    const menu = await openMenu("Blackfen adder");
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Take it off the shelf" }));
    expect(shelfApi.deleteShelfCard).toHaveBeenCalledWith("s-14", "c-adder");
    expect(await screen.findByText("Blackfen adder is off the shelf")).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: /Blackfen adder/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(shelfApi.restoreShelfCard).toHaveBeenCalledWith("s-14", "c-adder");
    expect(await screen.findByRole("article", { name: /Blackfen adder/ })).toBeInTheDocument();
    expect(screen.queryByText("Blackfen adder is off the shelf")).not.toBeInTheDocument();
  });

  it("keeps a card whose removal failed, and says so", async () => {
    shelfApi.deleteShelfCard.mockRejectedValue(new ApiError("Boom", 500));
    renderBoard();
    await loaded();
    const menu = await openMenu("Blackfen adder");
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Take it off the shelf" }));
    expect(await screen.findByText("Blackfen adder is still on the shelf")).toBeInTheDocument();
    expect(cardNamed("Blackfen adder")).toBeInTheDocument();
  });
});

/* ── Move and Resize from the keyboard (D117) ─────────────────────────── */

describe("Move and Resize without a mouse (D117)", () => {
  const start = async (name, what) => {
    await userEvent.click(within(cardNamed(name)).getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: what }));
    await waitFor(() => expect(cardNamed(name)).toHaveFocus());
    return cardNamed(name);
  };

  it("nudges by 8 with the arrows and 40 with Shift, announces it, and saves on Enter", async () => {
    shelfApi.updateShelfCard.mockImplementation((_s, _c, patch) => Promise.resolve({ ...ODILE, ...patch }));
    renderBoard();
    await loaded();
    const odile = await start("Odile Marsh", "Move card");
    await userEvent.keyboard("{ArrowRight}{ArrowRight}");
    await userEvent.keyboard("{Shift>}{ArrowDown}{/Shift}");
    expect(screen.getByText("Odile Marsh: 32 across, 56 down.")).toBeInTheDocument();
    expect(odile.style.left).toBe("2rem");
    expect(odile.style.top).toBe("3.5rem");
    // Nothing is saved until it is dropped.
    expect(shelfApi.updateShelfCard).not.toHaveBeenCalled();
    await userEvent.keyboard("{Enter}");
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-odile", {
      position: { x: 32, y: 56, w: 260, h: 280 },
    });
    expect(screen.getByText("Odile Marsh dropped.")).toBeInTheDocument();
  });

  it("puts it back where it was with Escape, and saves nothing", async () => {
    renderBoard();
    await loaded();
    const odile = await start("Odile Marsh", "Move card");
    await userEvent.keyboard("{ArrowLeft}{ArrowUp}");
    await userEvent.keyboard("{Escape}");
    expect(odile.style.left).toBe("1rem");
    expect(odile.style.top).toBe("1rem");
    expect(shelfApi.updateShelfCard).not.toHaveBeenCalled();
    expect(screen.getByText("Odile Marsh put back.")).toBeInTheDocument();
  });

  it("resizes, never below the smallest a card may be", async () => {
    shelfApi.updateShelfCard.mockImplementation((_s, _c, patch) => Promise.resolve({ ...ODILE, ...patch }));
    renderBoard();
    await loaded();
    await start("Odile Marsh", "Resize card");
    await userEvent.keyboard("{Shift>}{ArrowLeft}{ArrowLeft}{ArrowLeft}{/Shift}");
    expect(screen.getByText("Odile Marsh: 180 wide, 280 tall.")).toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-odile", {
      position: { x: 16, y: 16, w: 180, h: 280 },
    });
  });

  it("does not put a card on stage with the number keys while it is being moved", async () => {
    renderBoard();
    await loaded();
    await start("Blackfen adder", "Move card");
    await userEvent.keyboard("1");
    expect(screen.getByText(/Nothing on stage/)).toBeInTheDocument();
  });

  it("says where a position that did not save was put, and tries again", async () => {
    shelfApi.updateShelfCard.mockRejectedValueOnce(new ApiError("Boom", 500));
    renderBoard();
    await loaded();
    await start("Odile Marsh", "Move card");
    await userEvent.keyboard("{ArrowRight}{Enter}");
    expect(await screen.findByText("Wayside Table couldn’t save where you put Odile Marsh")).toBeInTheDocument();
    expect(screen.getByText(/Reloading before it saves puts it back/)).toBeInTheDocument();
    shelfApi.updateShelfCard.mockResolvedValueOnce(ODILE);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText(/did not save/)).not.toBeInTheDocument());
    expect(shelfApi.updateShelfCard).toHaveBeenLastCalledWith("s-14", "c-odile", {
      position: { x: 24, y: 16, w: 260, h: 280 },
    });
  });
});

/* ── The keys (D117, WCAG 2.1.4) ──────────────────────────────────────── */

describe("the keys", () => {
  it("put the Nth card on stage from the board, and step and clear it", async () => {
    renderBoard();
    await loaded();
    board().focus();
    await userEvent.keyboard("2");
    const stage = screen.getByRole("region", { name: "The stage" });
    expect(within(stage).getByRole("heading", { name: /Blackfen adder/ })).toBeInTheDocument();
    expect(within(stage).getByText(/2 of 3/)).toBeInTheDocument();
    await userEvent.keyboard("]");
    expect(within(stage).getByRole("heading", { name: /Surveyor’s warrant/ })).toBeInTheDocument();
    await userEvent.keyboard("{ArrowLeft}");
    expect(within(stage).getByRole("heading", { name: /Blackfen adder/ })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByText(/Nothing on stage/)).toBeInTheDocument();
  });

  it("are not heard anywhere else on the page", async () => {
    renderBoard();
    await loaded();
    // Focus on the shelf's head, outside the board and the stage.
    screen.getByRole("button", { name: /Add a card/ }).focus();
    await userEvent.keyboard("1");
    expect(screen.getByText(/Nothing on stage/)).toBeInTheDocument();
    // Nor on the window.
    fireEvent.keyDown(window, { key: "1" });
    expect(screen.getByText(/Nothing on stage/)).toBeInTheDocument();
  });

  it("are not heard while typing into a card's notes", async () => {
    renderBoard();
    await loaded();
    const odile = cardNamed("Odile Marsh");
    await userEvent.click(within(odile).getByRole("button", { name: "Show more" }));
    await userEvent.type(within(odile).getByRole("textbox", { name: /Tonight’s notes/ }), "1");
    expect(screen.getByText(/Nothing on stage/)).toBeInTheDocument();
  });

  it("but Ctrl K opens Find from anywhere", async () => {
    renderBoard();
    await loaded();
    await userEvent.keyboard("{Control>}k{/Control}");
    expect(await screen.findByRole("combobox", { name: "Find" })).toBeInTheDocument();
  });

  it("are written down behind the ?", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Show keys" }));
    const sheet = screen.getByRole("dialog", { name: "Keys" });
    expect(within(sheet).getByText("Put that card on stage")).toBeInTheDocument();
    expect(within(sheet).getByText(/work on the board or the stage/)).toBeInTheDocument();
    expect(within(sheet).getByText(/Move or Resize/)).toBeInTheDocument();
  });
});

/* ── Scenes (D33) ─────────────────────────────────────────────────────── */

describe("the scene bar", () => {
  it("lists the campaign's scenes with tonight's counts, an empty one included", async () => {
    renderBoard();
    await loaded();
    const bar = screen.getByRole("group", { name: "Scenes" });
    expect(within(bar).getByRole("button", { name: "Everything 3" })).toHaveAttribute("aria-pressed", "true");
    expect(within(bar).getByRole("button", { name: "The coast road 1" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Kettlebridge empty" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Unfiled 1" })).toBeInTheDocument();
  });

  it("fades the others in place and never moves a card (IS-320)", async () => {
    renderBoard();
    await loaded();
    const before = cardNamed("Odile Marsh").style.left;
    await userEvent.click(screen.getByRole("button", { name: /Sallow Reach ferry/ }));
    // Out of the reading order, still on the board where it was.
    expect(screen.queryByRole("article", { name: /Odile Marsh/ })).not.toBeInTheDocument();
    const hidden = document.querySelector("[data-card-id='c-odile']");
    expect(hidden).toHaveAttribute("aria-hidden", "true");
    expect(hidden.style.left).toBe(before);
    expect(within(cardNamed("Blackfen adder")).getByRole("button", { name: "Spotlight (or press 1)" })).toBeInTheDocument();
  });

  it("says an empty scene is empty, with Add a card to it", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Kettlebridge/ }));
    expect(screen.getByText("Nothing in Kettlebridge yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Add a card to it/ })).toBeInTheDocument();
  });

  it("has no chips until the campaign has a scene, but Scenes… is there to make one", async () => {
    renderBoard({ scenes: [] });
    await loaded();
    expect(screen.queryByRole("group", { name: "Scenes" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Scenes…" })).toBeInTheDocument();
  });
});

/* ── Scenes in this campaign (IS-318, IS-319) ─────────────────────────── */

describe("the scenes panel", () => {
  const openPanel = async (opts) => {
    renderBoard(opts);
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Scenes…" }));
    return screen.getByRole("dialog", { name: "Scenes in this campaign" });
  };

  it("lists the campaign's scenes with tonight's cards, an empty one as empty, and no Foundry link while no world is open (D36)", async () => {
    const panel = await openPanel();
    expect(within(panel).getByRole("textbox", { name: "Scene name: The coast road" })).toHaveValue("The coast road");
    expect(within(panel).getAllByText("1 card tonight")).toHaveLength(2);
    expect(within(panel).getByText("Empty")).toBeInTheDocument();
    expect(within(panel).queryByText(/Foundry/)).not.toBeInTheDocument();
    expect(within(panel).getByText(/Deleting a scene keeps its cards/)).toBeInTheDocument();
  });

  it("renames one in place, saved on Enter, and the bar follows", async () => {
    scenesApi.updateScene.mockResolvedValue({ ...SCENES[2], name: "Kettlebridge assay yard" });
    const panel = await openPanel();
    const field = within(panel).getByRole("textbox", { name: "Scene name: Kettlebridge" });
    await userEvent.clear(field);
    await userEvent.type(field, "Kettlebridge assay yard{Enter}");
    expect(scenesApi.updateScene).toHaveBeenCalledWith("camp-1", "sc-kettle", { name: "Kettlebridge assay yard" });
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(await screen.findByRole("button", { name: "Kettlebridge assay yard empty" })).toBeInTheDocument();
  });

  it("says a taken name is taken, in the server's words, and keeps what was typed", async () => {
    scenesApi.updateScene.mockRejectedValue(
      new ApiError("There is already a scene called “The coast road”.", 409, { scene: SCENES[0] }),
    );
    const panel = await openPanel();
    const field = within(panel).getByRole("textbox", { name: "Scene name: Kettlebridge" });
    await userEvent.clear(field);
    await userEvent.type(field, "the coast road{Enter}");
    expect(await within(panel).findByRole("alert")).toHaveTextContent("There is already a scene called “The coast road”.");
    expect(field).toHaveValue("the coast road");
    expect(field).toHaveAttribute("aria-invalid", "true");
  });

  it("makes a new, empty scene (IS-319)", async () => {
    scenesApi.createScene.mockResolvedValue({ id: "sc-yard", name: "The assay yard", sort: 3 });
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "New scene" }));
    await userEvent.type(within(panel).getByRole("textbox", { name: "New scene name" }), "The assay yard{Enter}");
    expect(scenesApi.createScene).toHaveBeenCalledWith("camp-1", { name: "The assay yard" });
    expect(await within(panel).findByRole("textbox", { name: "Scene name: The assay yard" })).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(screen.getByRole("button", { name: "The assay yard empty" })).toBeInTheDocument();
  });

  it("reorders them, numbering the list afresh and saving only what moved", async () => {
    scenesApi.updateScene.mockImplementation((_c, id, changes) => Promise.resolve({ id, ...changes }));
    const panel = await openPanel();
    expect(within(panel).getByRole("button", { name: "Move The coast road up" })).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(within(panel).getByRole("button", { name: "Move The coast road down" }));
    await waitFor(() => expect(scenesApi.updateScene).toHaveBeenCalledTimes(2));
    expect(scenesApi.updateScene).toHaveBeenCalledWith("camp-1", "sc-ferry", { sort: 0 });
    expect(scenesApi.updateScene).toHaveBeenCalledWith("camp-1", "sc-road", { sort: 1 });
    const tabs = within(screen.getByRole("group", { name: "Scenes", hidden: true })).getAllByRole("button", { hidden: true });
    expect(tabs.map((t) => t.textContent)).toEqual([
      "Everything 3",
      "Sallow Reach ferry 1",
      "The coast road 1",
      "Kettlebridge empty",
      "Unfiled 1",
    ]);
  });

  it("puts the order back when a move did not save, and says so", async () => {
    scenesApi.updateScene.mockRejectedValue(new ApiError("Boom", 500));
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "Move The coast road down" }));
    expect(await within(panel).findByText(/couldn’t finish moving The coast road/)).toBeInTheDocument();
    const names = within(panel)
      .getAllByRole("textbox")
      .map((f) => f.value);
    expect(names).toEqual(["The coast road", "Sallow Reach ferry", "Kettlebridge"]);
  });

  it("deletes one at once, keeps its cards in Unfiled, and Undo files them back (D12)", async () => {
    scenesApi.deleteScene.mockResolvedValue({ ...SCENES[1], deleted_at: "2026-09-26T00:00:00Z" });
    scenesApi.restoreScene.mockResolvedValue(SCENES[1]);
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "Delete Sallow Reach ferry" }));
    expect(scenesApi.deleteScene).toHaveBeenCalledWith("camp-1", "sc-ferry");
    expect(await within(panel).findByText("Sallow Reach ferry is deleted")).toBeInTheDocument();
    expect(within(panel).getByText("Its 1 card is in Unfiled.")).toBeInTheDocument();
    expect(within(panel).queryByRole("textbox", { name: /Sallow Reach ferry/ })).not.toBeInTheDocument();
    // Its Delete has gone with it: focus is on the way back, not lost.
    await waitFor(() => expect(within(panel).getByRole("button", { name: "Undo" })).toHaveFocus());
    // The card is where it was, now Unfiled.
    expect(screen.getByRole("button", { name: "Unfiled 2", hidden: true })).toBeInTheDocument();

    await userEvent.click(within(panel).getByRole("button", { name: "Undo" }));
    expect(scenesApi.restoreScene).toHaveBeenCalledWith("camp-1", "sc-ferry");
    const back = await within(panel).findByRole("textbox", { name: "Scene name: Sallow Reach ferry" });
    await waitFor(() => expect(back).toHaveFocus());
    expect(within(panel).queryByText("Sallow Reach ferry is deleted")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sallow Reach ferry 1", hidden: true })).toBeInTheDocument();
  });

  it("keeps the delete's Undo on the page once the panel is closed", async () => {
    scenesApi.deleteScene.mockResolvedValue({ ...SCENES[1], deleted_at: "2026-09-26T00:00:00Z" });
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "Delete Sallow Reach ferry" }));
    await within(panel).findByText("Sallow Reach ferry is deleted");
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(screen.getByText("Sallow Reach ferry is deleted")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("shows Unfiled when the scene on show is deleted", async () => {
    scenesApi.deleteScene.mockResolvedValue({ ...SCENES[0], deleted_at: "2026-09-26T00:00:00Z" });
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /The coast road/ }));
    await userEvent.click(screen.getByRole("button", { name: "Scenes…" }));
    const panel = screen.getByRole("dialog", { name: "Scenes in this campaign" });
    await userEvent.click(within(panel).getByRole("button", { name: "Delete The coast road" }));
    await within(panel).findByText("The coast road is deleted");
    expect(screen.getByRole("button", { name: "Unfiled 2", hidden: true })).toHaveAttribute("aria-pressed", "true");
  });

  it("says a delete that failed did not happen, with Try again", async () => {
    scenesApi.deleteScene.mockRejectedValueOnce(new ApiError("Boom", 500));
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "Delete Kettlebridge" }));
    expect(await within(panel).findByText("Wayside Table couldn’t delete Kettlebridge")).toBeInTheDocument();
    expect(within(panel).getByRole("textbox", { name: "Scene name: Kettlebridge" })).toBeInTheDocument();
    scenesApi.deleteScene.mockResolvedValueOnce({ ...SCENES[2], deleted_at: "2026-09-26T00:00:00Z" });
    await userEvent.click(within(panel).getByRole("button", { name: "Try again" }));
    expect(await within(panel).findByText("Kettlebridge is deleted")).toBeInTheDocument();
  });
});

/* ── A scene and its Foundry map (#689, D383, D386) ───────────────────── */

describe("a scene and its Foundry map", () => {
  const MAPS = {
    connected: true,
    world: "The Amberwake Accord",
    maps: [
      { id: "m-fog", name: "Coast road — fog", scene_id: null, scene_name: null },
      { id: "m-yard", name: "Kettlebridge — assay yard", scene_id: "sc-kettle", scene_name: "Kettlebridge" },
      { id: "m-halls", name: "Drowned Halls — upper", scene_id: null, scene_name: null },
    ],
  };
  const PAIRED = [
    { ...SCENES[0], foundry_scene_id: "m-fog", foundry_scene_name: "Coast road — fog" },
    SCENES[1],
    { ...SCENES[2], foundry_scene_id: "m-yard", foundry_scene_name: "Kettlebridge — assay yard" },
  ];
  const openPanel = async (opts) => {
    renderBoard(opts);
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: "Scenes…" }));
    return screen.getByRole("dialog", { name: "Scenes in this campaign" });
  };

  it("marks a paired scene's chip, and only that one", async () => {
    renderBoard({ scenes: PAIRED });
    await loaded();
    const road = screen.getByRole("button", { name: /The coast road/ });
    expect(within(road).getByTitle("Paired with a Foundry map")).toBeInTheDocument();
    expect(within(screen.getByRole("button", { name: /Sallow Reach ferry/ })).queryByTitle("Paired with a Foundry map")).toBeNull();
  });

  it("shows a paired scene's map to the GM when its chip is picked, and says nothing", async () => {
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /The coast road/ }));
    expect(mapsApi.viewSceneInFoundry).toHaveBeenCalledWith("s-14", "sc-road");
    expect(screen.getByRole("button", { name: /The coast road/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("asks Foundry for nothing when an unpaired scene, Everything or Unfiled is picked", async () => {
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Sallow Reach ferry/ }));
    await userEvent.click(screen.getByRole("button", { name: /Unfiled/ }));
    await userEvent.click(screen.getByRole("button", { name: /Everything/ }));
    expect(mapsApi.viewSceneInFoundry).not.toHaveBeenCalled();
  });

  it("still switches when Foundry cannot be asked", async () => {
    mapsApi.viewSceneInFoundry.mockRejectedValue(new ApiError("Boom", 500));
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /The coast road/ }));
    expect(screen.getByRole("button", { name: /The coast road/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("offers a paired scene when Foundry moves the players, and never switches by itself", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValue({
      offer: { map_id: "m-fog", map_name: "Coast road — fog", scene_id: "sc-road", scene_name: "The coast road", at: "t1" },
    });
    renderBoard({ scenes: PAIRED });
    await loaded();
    expect(await screen.findByText(/Foundry is showing the players/)).toHaveTextContent(
      "Foundry is showing the players Coast road — fog",
    );
    expect(screen.getByText("That map is paired with The coast road.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Everything/ })).toHaveAttribute("aria-pressed", "true");
    expect(mapsApi.viewSceneInFoundry).not.toHaveBeenCalled();
  });

  it("switches to the offered scene on Show, and puts the offer away", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValue({
      offer: { map_id: "m-fog", map_name: "Coast road — fog", scene_id: "sc-road", scene_name: "The coast road", at: "t1" },
    });
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Show The coast road" }));
    expect(screen.getByRole("button", { name: /The coast road/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText(/Foundry is showing the players/)).not.toBeInTheDocument();
    // The players are already there: nothing is asked of Foundry.
    expect(mapsApi.viewSceneInFoundry).not.toHaveBeenCalled();
  });

  it("puts the offer away on Not now, until Foundry shows another map", async () => {
    const offer = { map_id: "m-fog", map_name: "Coast road — fog", scene_id: "sc-road", scene_name: "The coast road", at: "t1" };
    mapsApi.fetchSceneOffer.mockResolvedValue({ offer });
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/Foundry is showing the players/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Everything/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("does not offer the scene the table is already showing", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValue({
      offer: { map_id: "m-fog", map_name: "Coast road — fog", scene_id: "sc-road", scene_name: "The coast road", at: "t1" },
    });
    renderBoard({ scenes: PAIRED });
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Show The coast road" }));
    expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
  });

  it("offers nothing for a scene that is gone", async () => {
    mapsApi.fetchSceneOffer.mockResolvedValue({
      offer: { map_id: "m-x", map_name: "Somewhere", scene_id: "sc-deleted", scene_name: "Deleted", at: "t1" },
    });
    renderBoard({ scenes: PAIRED });
    await loaded();
    await waitFor(() => expect(mapsApi.fetchSceneOffer).toHaveBeenCalled());
    expect(screen.queryByText(/Foundry is showing the players/)).not.toBeInTheDocument();
  });

  it("offers nothing when the offer cannot be read", async () => {
    mapsApi.fetchSceneOffer.mockRejectedValue(new ApiError("Boom", 500));
    renderBoard({ scenes: PAIRED });
    await loaded();
    await waitFor(() => expect(mapsApi.fetchSceneOffer).toHaveBeenCalled());
    expect(screen.queryByText(/Foundry is showing the players/)).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("has no Pair a Foundry map while no world is open, but a pairing already made shows and unpairs", async () => {
    mapsApi.unpairSceneMap.mockResolvedValue({ ...SCENES[0], foundry_scene_id: null, foundry_scene_name: null });
    const panel = await openPanel({ scenes: PAIRED });
    expect(within(panel).queryByRole("button", { name: "Pair a Foundry map" })).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Pair another map" })).not.toBeInTheDocument();
    expect(within(panel).getByText("Coast road — fog")).toBeInTheDocument();
    await userEvent.click(within(panel).getAllByRole("button", { name: "Unpair" })[0]);
    expect(mapsApi.unpairSceneMap).toHaveBeenCalledWith("camp-1", "sc-road");
    await waitFor(() => expect(within(panel).getAllByRole("button", { name: "Unpair" })).toHaveLength(1));
  });

  it("offers Pair a Foundry map on an unpaired scene while a world is open", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue(MAPS);
    const panel = await openPanel({ scenes: PAIRED });
    const link = await within(panel).findByRole("button", { name: "Pair a Foundry map" });
    // Only the one unpaired scene has it.
    expect(within(panel).getAllByRole("button", { name: "Pair a Foundry map" })).toHaveLength(1);
    expect(within(panel).getByText("Coast road — fog")).toBeInTheDocument();
    expect(within(panel).getByText("Kettlebridge — assay yard")).toBeInTheDocument();
    expect(within(panel).getAllByRole("button", { name: "Unpair" })).toHaveLength(2);
    expect(link).toBeInTheDocument();
  });

  it("has no Pair a Foundry map when the world has no maps (D36)", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue({ ...MAPS, maps: [] });
    const panel = await openPanel({ scenes: [SCENES[0], SCENES[1]] });
    await waitFor(() => expect(mapsApi.fetchFoundryMaps).toHaveBeenCalled());
    expect(within(panel).queryByRole("button", { name: "Pair a Foundry map" })).not.toBeInTheDocument();
  });

  it("says when Foundry no longer has a scene's map, and offers another", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue({ ...MAPS, maps: MAPS.maps.slice(0, 2) });
    const gone = [{ ...SCENES[0], foundry_scene_id: "m-halls", foundry_scene_name: "Drowned Halls — upper" }, SCENES[1], SCENES[2]];
    const panel = await openPanel({ scenes: gone });
    expect(await within(panel).findByText(/Foundry no longer has its map,/)).toHaveTextContent(
      "Foundry no longer has its map, Drowned Halls — upper",
    );
    expect(within(panel).getByRole("button", { name: "Pair another map" })).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Unpair" })).not.toBeInTheDocument();
    // The scene keeps its place in the bar and its mark is still the pairing's.
    expect(within(panel).getByRole("textbox", { name: "Scene name: The coast road" })).toBeInTheDocument();
  });

  it("chooses a map from the world's, says where one is paired elsewhere, and pairs it", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue(MAPS);
    mapsApi.pairSceneMap.mockResolvedValue({ ...SCENES[1], foundry_scene_id: "m-halls", foundry_scene_name: "Drowned Halls — upper" });
    const panel = await openPanel({ scenes: PAIRED });
    await userEvent.click(await within(panel).findByRole("button", { name: "Pair a Foundry map" }));
    const chooser = await screen.findByRole("dialog", { name: "Pair a Foundry map with Sallow Reach ferry" });
    expect(within(chooser).getByText(/The maps in your Foundry world,/)).toHaveTextContent(
      "The maps in your Foundry world, The Amberwake Accord.",
    );
    expect(within(chooser).getAllByRole("radio")).toHaveLength(3);
    expect(within(chooser).getByText("Paired with Kettlebridge. Choosing it here moves it.")).toBeInTheDocument();
    const pair = within(chooser).getByRole("button", { name: "Pair the map" });
    expect(pair).toBeDisabled();
    await userEvent.click(within(chooser).getByRole("radio", { name: /Drowned Halls — upper/ }));
    await userEvent.click(pair);
    expect(mapsApi.pairSceneMap).toHaveBeenCalledWith("camp-1", "sc-ferry", "m-halls");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Pair a Foundry map with/ })).not.toBeInTheDocument());
    expect(await within(panel).findByText("Drowned Halls — upper")).toBeInTheDocument();
  });

  it("moves a map paired elsewhere: the other scene lets go at once", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue(MAPS);
    mapsApi.pairSceneMap.mockResolvedValue({ ...SCENES[1], foundry_scene_id: "m-yard", foundry_scene_name: "Kettlebridge — assay yard" });
    const panel = await openPanel({ scenes: PAIRED });
    await userEvent.click(await within(panel).findByRole("button", { name: "Pair a Foundry map" }));
    const chooser = await screen.findByRole("dialog", { name: "Pair a Foundry map with Sallow Reach ferry" });
    await userEvent.click(within(chooser).getByRole("radio", { name: /Kettlebridge — assay yard/ }));
    await userEvent.click(within(chooser).getByRole("button", { name: "Pair the map" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Pair a Foundry map with/ })).not.toBeInTheDocument());
    // Two scenes pair now: the coast road and the ferry. Kettlebridge has none.
    await waitFor(() => expect(within(panel).getAllByRole("button", { name: "Unpair" })).toHaveLength(2));
    expect(within(panel).getByRole("button", { name: "Pair a Foundry map" })).toBeInTheDocument();
  });

  it("cancels without pairing", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue(MAPS);
    const panel = await openPanel({ scenes: PAIRED });
    await userEvent.click(await within(panel).findByRole("button", { name: "Pair a Foundry map" }));
    const chooser = await screen.findByRole("dialog", { name: "Pair a Foundry map with Sallow Reach ferry" });
    await userEvent.click(within(chooser).getByRole("button", { name: "Cancel" }));
    expect(mapsApi.pairSceneMap).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: /Pair a Foundry map with/ })).not.toBeInTheDocument();
  });

  it("says a pairing that did not save, and keeps the chooser open", async () => {
    mapsApi.fetchFoundryMaps.mockResolvedValue(MAPS);
    mapsApi.pairSceneMap.mockRejectedValue(new ApiError("Boom", 500));
    const panel = await openPanel({ scenes: PAIRED });
    await userEvent.click(await within(panel).findByRole("button", { name: "Pair a Foundry map" }));
    const chooser = await screen.findByRole("dialog", { name: "Pair a Foundry map with Sallow Reach ferry" });
    await userEvent.click(within(chooser).getByRole("radio", { name: /Drowned Halls/ }));
    await userEvent.click(within(chooser).getByRole("button", { name: "Pair the map" }));
    expect(await within(chooser).findByRole("alert")).toHaveTextContent("Wayside Table couldn’t save the name. Try again.");
    expect(within(chooser).getByRole("button", { name: "Pair the map" })).toBeEnabled();
  });
});

/* ── The canvas (D37) ──────────────────────────────────────────────────── */

describe("the canvas", () => {
  it("opens the whole board, with Back to 1:1, and Escape comes back (IS-327)", async () => {
    renderBoard();
    await loaded();
    const whole = screen.getByRole("button", { name: "Whole board" });
    expect(whole).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(whole);
    expect(whole).toHaveAttribute("aria-pressed", "true");
    const back = screen.getByRole("button", { name: "Back to 1:1" });
    await waitFor(() => expect(back).toHaveFocus());
    expect(screen.getByText("Click anywhere on the board to go there.")).toBeInTheDocument();
    // In the overview the cards are a picture, not controls.
    expect(document.querySelector(".fb")).toHaveAttribute("inert");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("button", { name: "Back to 1:1" })).not.toBeInTheDocument();
    expect(whole).toHaveAttribute("aria-pressed", "false");
    expect(board()).not.toHaveAttribute("inert");
  });

  it("is not offered for an empty shelf", async () => {
    renderBoard({ cards: [] });
    await screen.findByText("Nothing on the shelf for Session 14.");
    expect(screen.queryByRole("button", { name: "Whole board" })).not.toBeInTheDocument();
  });
});

/* ── The quick note (IS-381, D112) ─────────────────────────────────────── */

describe("the quick note", () => {
  const NOTE = {
    content: "Prep: the warrant is dated wrong.\n[1:12:40] Tomás wants a word about Bastian’s past.",
    updated_at: "2026-09-26T20:00:00Z",
    updated_by: { id: "u-dana", name: "Dana" },
  };

  it("shows the end of the GMs' note, with each stamp in its own column, and says where it goes", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue({ gm: NOTE, players: null, mine: null, table: null });
    renderBoard();
    await loaded();
    const note = screen.getByRole("region", { name: "Quick note" });
    expect(await within(note).findByText("Tomás wants a word about Bastian’s past.")).toBeInTheDocument();
    expect(within(note).getByText("1:12:40")).toBeInTheDocument();
    expect(within(note).getByText("Prep: the warrant is dated wrong.")).toBeInTheDocument();
    expect(within(note).getByText("Kept in the GMs’ notes for Session 14.")).toBeInTheDocument();
  });

  it("keeps a line on Enter, stamped by the server, and clears the box", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue({ gm: NOTE, players: null, mine: null, table: null });
    sessionsApi.addQuickNote.mockResolvedValue({
      line: "[1:38:05] Ossian is going to try to buy the ferryman.",
      stamped_at_seconds: 5885,
      audience: "gm",
      note: { ...NOTE, content: `${NOTE.content}\n[1:38:05] Ossian is going to try to buy the ferryman.` },
    });
    // The bar's own recording stream (PR 6) is what the quick note reads.
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: true, session_id: "s-14", elapsed_seconds: 5880 });
    renderBoard();
    await loaded();
    const box = screen.getByRole("textbox", { name: "Quick note" });
    await waitFor(() => expect(box).toHaveAttribute("placeholder", "Stamped with the recording time"));
    await userEvent.type(box, "Ossian is going to try to buy the ferryman.{Enter}");
    expect(sessionsApi.addQuickNote).toHaveBeenCalledWith("s-14", "Ossian is going to try to buy the ferryman.");
    const note = screen.getByRole("region", { name: "Quick note" });
    expect(await within(note).findByText("1:38:05")).toBeInTheDocument();
    expect(box).toHaveValue("");
  });

  it("says a line will have no time on it while nothing is recording", async () => {
    renderBoard();
    await loaded();
    expect(screen.getByRole("textbox", { name: "Quick note" })).toHaveAttribute(
      "placeholder",
      "Not recording, so it has no time on it",
    );
  });

  it("keeps what was typed when it was not kept, and says to try again", async () => {
    sessionsApi.addQuickNote.mockRejectedValueOnce(new ApiError("Boom", 500));
    renderBoard();
    await loaded();
    const box = screen.getByRole("textbox", { name: "Quick note" });
    await userEvent.type(box, "Ines asked about the heron again{Enter}");
    expect(await screen.findByText(/Wayside Table couldn’t keep the note/)).toBeInTheDocument();
    expect(box).toHaveValue("Ines asked about the heron again");
  });

  it("does not send an empty line", async () => {
    renderBoard();
    await loaded();
    await userEvent.type(screen.getByRole("textbox", { name: "Quick note" }), "   {Enter}");
    expect(sessionsApi.addQuickNote).not.toHaveBeenCalled();
  });
});

/* ── Add a card (D119) ────────────────────────────────────────────────── */

describe("Add a card", () => {
  it("files into the scene being shown, and into none from Everything or Unfiled (D130)", () => {
    expect(sceneToAddInto("sc-kettle")).toBe("sc-kettle");
    expect(sceneToAddInto(EVERYTHING)).toBeNull();
    expect(sceneToAddInto(UNFILED)).toBeNull();
  });

  it("writes a note card with a title and its text", async () => {
    shelfApi.addShelfCard.mockResolvedValue(
      card("c-heron", { card_kind: "note", snapshot: { kind: "note", title: "Ask about the heron", summary: "Twice." } }),
    );
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Add a card/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Write a note" }));
    const dialog = screen.getByRole("dialog", { name: "Write a note" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Title" }), "Ask about the heron");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /What it says/ }), "Twice.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add to the shelf" }));
    expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s-14", {
      card_kind: "note",
      title: "Ask about the heron",
      text: "Twice.",
    });
    expect(await screen.findByRole("article", { name: /Ask about the heron/ })).toBeInTheDocument();
  });

  it("files it in the empty scene it was added to", async () => {
    shelfApi.addShelfCard.mockResolvedValue(
      card("c-new", { card_kind: "note", scene_id: "sc-kettle", snapshot: { kind: "note", title: "Scales" } }),
    );
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Kettlebridge/ }));
    await userEvent.click(screen.getByRole("button", { name: /Add a card to it/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Write a note" }));
    const dialog = screen.getByRole("dialog", { name: "Write a note" });
    expect(within(dialog).getByText("It goes in Kettlebridge.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Title" }), "Scales");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add to the shelf" }));
    expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s-14", { card_kind: "note", title: "Scales", scene_id: "sc-kettle" });
  });

  it("files a Find result added from the preview where a note would go (D130), the preview heading the aside", async () => {
    searchApi.searchCampaign.mockResolvedValue({
      items: [{ id: "w-heron", kind: "wiki", title: "The grey heron", line: "Creature" }],
    });
    campaignsApi.fetchLoreEntry.mockResolvedValue({
      entry: { id: "w-heron", entry_type: "creature", title: "The grey heron", summary: "" },
      relationships: [],
      sessions: [],
    });
    shelfApi.addShelfCard.mockResolvedValue(
      card("c-heron", { card_kind: "lore", scene_id: "sc-kettle", snapshot: { kind: "lore", entry_type: "creature", title: "The grey heron" } }),
    );
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Kettlebridge/ }));
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Find" }), "heron");
    await userEvent.click(await screen.findByRole("option", { name: /The grey heron/ }));
    const aside = screen.getByRole("complementary", { name: "Beside the table" });
    const add = await within(aside).findByRole("button", { name: /Add to the shelf/ });
    // Focus follows it out of Find, so where the aside is under the board it
    // scrolls into view rather than opening out of sight.
    await waitFor(() => expect(within(aside).getByRole("region", { name: "From the wiki" })).toHaveFocus());
    // The drawing's order: the preview first, the quick note after it.
    const note = within(aside).getByRole("region", { name: "Quick note" });
    expect(add.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await userEvent.click(add);
    expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s-14", {
      card_kind: "lore",
      lore_entry_id: "w-heron",
      scene_id: "sc-kettle",
    });
  });

  it("will not add an empty note, and says why", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Add a card/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Write a note" }));
    const dialog = screen.getByRole("dialog", { name: "Write a note" });
    const add = within(dialog).getByRole("button", { name: "Add to the shelf" });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(within(dialog).getByText("Give it a title or some text.")).toBeInTheDocument();
  });

  it("opens Find from Find something…", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Add a card/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Find something…" }));
    expect(await screen.findByRole("combobox", { name: "Find" })).toBeInTheDocument();
  });
});

/* ── Showing a card (D36) ─────────────────────────────────────────────── */

describe("showing a card to the table", () => {
  const openReveal = async () => {
    await userEvent.click(within(cardNamed("Odile Marsh")).getByRole("button", { name: "Show to the table" }));
    return screen.getByRole("dialog", { name: /Show Odile Marsh to the table/ });
  };

  it("offers Discord only when the campaign can post there", async () => {
    renderBoard({ campaign: { id: "camp-1", guild_id: null, notification_channel_id: null } });
    await loaded();
    const dialog = await openReveal();
    expect(within(dialog).getByRole("checkbox", { name: /Players’ screens/ })).toBeChecked();
    expect(within(dialog).queryByRole("checkbox", { name: /Discord/ })).not.toBeInTheDocument();
  });

  it("offers both where both work, and sends blank as the server's safe default", async () => {
    shelfApi.revealShelfCard.mockResolvedValue({
      id: "r-1",
      shelf_card_id: "c-odile",
      title: "Odile Marsh",
      player_text: "A surveyor.",
      targets: ["players", "discord"],
    });
    renderBoard();
    await loaded();
    const dialog = await openReveal();
    expect(within(dialog).getByRole("checkbox", { name: /Discord/ })).toBeChecked();
    await userEvent.click(within(dialog).getByRole("button", { name: "Show to the table" }));
    expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("s-14", "c-odile", {
      playerText: null,
      targets: ["players", "discord"],
    });
    const shown = await screen.findByRole("region", { name: "Shown to the table" });
    expect(within(shown).getByText("Odile Marsh")).toBeInTheDocument();
    expect(within(shown).getByText("Players · Discord")).toBeInTheDocument();
  });

  it("keeps a 422 in the dialog, beside what fixes it", async () => {
    shelfApi.revealShelfCard.mockRejectedValue(new ApiError("Nothing safe to show", 422));
    renderBoard();
    await loaded();
    const dialog = await openReveal();
    await userEvent.click(within(dialog).getByRole("button", { name: "Show to the table" }));
    expect(await within(dialog).findByText(/There’s nothing for the players to see yet/)).toBeInTheDocument();
  });

  it("will not show it nowhere, and says why", async () => {
    renderBoard();
    await loaded();
    const dialog = await openReveal();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Players’ screens/ }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Discord/ }));
    expect(within(dialog).getByRole("button", { name: "Show to the table" })).toHaveAttribute("aria-disabled", "true");
    expect(within(dialog).getByText("Choose where to show it.")).toBeInTheDocument();
  });
});

describe("what is shown", () => {
  const REVEALS = [
    { id: "r-w", shelf_card_id: "c-warrant", title: "Surveyor’s warrant", targets: ["players"] },
    { id: "r-gone", shelf_card_id: "c-gone", title: "The ferryman’s letter", targets: ["players"] },
  ];

  it("lists each reveal, and says when its card has gone", async () => {
    renderBoard({ reveals: REVEALS });
    await loaded();
    const shown = await screen.findByRole("region", { name: "Shown to the table" });
    expect(within(shown).getByText("Players · its card is off the shelf")).toBeInTheDocument();
  });

  it("takes one back, and the card is hidden again", async () => {
    shelfApi.revokeSessionReveal.mockResolvedValue({});
    renderBoard({ reveals: REVEALS });
    await loaded();
    const shown = await screen.findByRole("region", { name: "Shown to the table" });
    const [first] = within(shown).getAllByRole("button", { name: "Take it back" });
    await userEvent.click(first);
    expect(shelfApi.revokeSessionReveal).toHaveBeenCalledWith("s-14", "r-w");
    await waitFor(() => expect(within(shown).queryByText("Surveyor’s warrant")).not.toBeInTheDocument());
    expect(within(cardNamed("Surveyor’s warrant")).getByText("Note · Hidden")).toBeInTheDocument();
  });

  it("is not there when nothing is shown", async () => {
    renderBoard();
    await loaded();
    expect(screen.queryByRole("region", { name: "Shown to the table" })).not.toBeInTheDocument();
  });
});

/* ── The shelf's states ───────────────────────────────────────────────── */

describe("the shelf's states", () => {
  it("says it wouldn’t load, keeps nothing lost, and tries again", async () => {
    shelfApi.fetchShelf.mockRejectedValueOnce(new ApiError("Boom", 500));
    shelfApi.fetchSessionReveals.mockResolvedValue([]);
    scenesApi.fetchScenes.mockResolvedValue([]);
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "camp-1" });
    const router = createMemoryRouter([{ path: "/sessions/:id/table", element: <TableMode /> }], {
      initialEntries: ["/sessions/s-14/table"],
    });
    render(<RouterProvider router={router} />);
    expect(await screen.findByText("The shelf wouldn’t load")).toBeInTheDocument();
    expect(screen.getByText("Nothing on it has been lost.")).toBeInTheDocument();
    shelfApi.fetchShelf.mockResolvedValueOnce(CARDS);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await loaded()).toBeInTheDocument();
  });

  it("says an empty shelf is empty, with Copy from and Add a card", async () => {
    shelfApi.copyShelfFrom.mockResolvedValue(CARDS);
    renderBoard({ cards: [] });
    expect(await screen.findByText("Nothing on the shelf for Session 14.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy from another session…" }));
    const dialog = screen.getByRole("dialog", { name: /Copy another session’s shelf/ });
    await userEvent.click(within(dialog).getByRole("button", { name: "Copy its cards here" }));
    expect(shelfApi.copyShelfFrom).toHaveBeenCalledWith("s-14", "s-13");
    expect(await loaded()).toBeInTheDocument();
  });

  it("opens the sweep from ?sweep=1, once the shelf is in", async () => {
    renderBoard({ path: "/sessions/s-14/table?sweep=1" });
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    expect(within(sweep).getByText("Odile Marsh")).toBeInTheDocument();
  });

  it("offers to open the entry whose draft is in the way of a keep, or to carry it instead (TB-058)", async () => {
    shelfApi.promoteShelfCard.mockRejectedValue(
      new ApiError("This wiki entry already has an open draft.", 422, { detail: "x", entry_id: "e-9" }),
    );
    shelfApi.pinShelfCard.mockResolvedValue({ ...ODILE, pinned: true });
    renderBoard({ path: "/sessions/s-14/table?sweep=1" });
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    await userEvent.click(within(sweep).getAllByRole("button", { name: "Keep in the wiki" })[0]);
    expect(await within(sweep).findByText("This wiki entry already has an open draft.")).toBeInTheDocument();
    expect(within(sweep).getByRole("link", { name: "Open it" })).toHaveAttribute(
      "href",
      "/campaigns/camp-1/wiki/e-9/draft",
    );
    // The row's own way on: bring it back next time instead.
    const row = within(sweep).getByText("Odile Marsh").closest("li");
    await userEvent.click(within(row).getByRole("button", { name: "Carry to the next session" }));
    expect(await within(row).findByText(/Carried to/)).toBeInTheDocument();
  });
});

/* ── The sweep (TABLE-5) ─────────────────────────────────────────────── */

describe("the sweep", () => {
  const openSweep = async (sessions) => {
    if (sessions) sessionsApi.fetchSessions.mockResolvedValue(sessions);
    renderBoard({ path: "/sessions/s-14/table?sweep=1" });
    return screen.findByRole("dialog", { name: "Sweep the shelf" });
  };
  const rowOf = (sweep, name) => within(sweep).getByText(name).closest("li");

  it("opens from the bar, by the name the session page gives it (IS-476)", async () => {
    renderBoard();
    await loaded();
    expect(screen.queryByRole("button", { name: /End of session/ })).not.toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("banner")).getByRole("button", { name: "Sweep the shelf…" }));
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    // Each row settles on its own; Done is the only way out, and changes nothing.
    await userEvent.click(within(sweep).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Sweep the shelf" })).not.toBeInTheDocument();
  });

  it("takes ?sweep=1 off the address when it closes, in place, so a reload or Back does not reopen it", async () => {
    const router = renderBoard({ path: "/sessions/s-14/table?sweep=1&view=gm" });
    const before = router.state.historyAction;
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    await userEvent.click(within(sweep).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(router.state.location.search).toBe("?view=gm"));
    expect(router.state.location.pathname).toBe("/sessions/s-14/table");
    // Replaced, not pushed: there is no entry behind it that still says sweep.
    expect(before).toBe("POP");
    expect(router.state.historyAction).toBe("REPLACE");
    expect(screen.queryByRole("dialog", { name: "Sweep the shelf" })).not.toBeInTheDocument();
  });

  it("takes it off on Escape too", async () => {
    const router = renderBoard({ path: "/sessions/s-14/table?sweep=1" });
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    fireEvent(sweep, new Event("cancel", { cancelable: true }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(router.state.historyAction).toBe("REPLACE");
  });

  it("lists every card with what it is, and says what to do (TB-057)", async () => {
    const sweep = await openSweep();
    expect(within(sweep).getByText(/Every card you touched/)).toBeInTheDocument();
    expect(within(rowOf(sweep, "Blackfen adder")).getByText("Creature")).toBeInTheDocument();
    expect(within(sweep).getAllByRole("button", { name: "Keep in the wiki" })).toHaveLength(3);
    expect(within(sweep).getAllByRole("button", { name: "Discard it" })).toHaveLength(3);
    // Done comes first, so it is where focus lands.
    expect(within(sweep).getAllByRole("button")[0]).toHaveAccessibleName("Close");
  });

  it("keeps a card in the wiki, and links the draft (TB-058)", async () => {
    let finish;
    shelfApi.promoteShelfCard.mockReturnValue(new Promise((r) => (finish = r)));
    const sweep = await openSweep();
    const row = rowOf(sweep, "Odile Marsh");
    await userEvent.click(within(row).getByRole("button", { name: "Keep in the wiki" }));
    expect(within(row).getByText("Writing the draft…")).toBeInTheDocument();
    await act(async () => finish({ entry_id: "e-odile" }));
    expect(within(row).getByRole("link", { name: "Review it" })).toHaveAttribute(
      "href",
      "/campaigns/camp-1/wiki/e-odile/draft",
    );
    expect(row).toHaveTextContent("Wayside Table made a draft. Review it");
  });

  it("names the session a carried card rides to (TB-059)", async () => {
    shelfApi.pinShelfCard.mockResolvedValue({ ...ADDER, pinned: true });
    const sweep = await openSweep([
      { id: "s-13", number: 13, status: "completed" },
      { id: "s-16", number: 16, status: "proposed" },
      { id: "s-15", number: 15, status: "confirmed" },
    ]);
    const row = rowOf(sweep, "Blackfen adder");
    await userEvent.click(within(row).getByRole("button", { name: "Carry to the next session" }));
    expect(await within(row).findByText("Carried to Session 15")).toBeInTheDocument();
  });

  it("says the next session when there is none yet", async () => {
    shelfApi.pinShelfCard.mockResolvedValue({ ...ADDER, pinned: true });
    const sweep = await openSweep();
    const row = rowOf(sweep, "Blackfen adder");
    await userEvent.click(within(row).getByRole("button", { name: "Carry to the next session" }));
    expect(await within(row).findByText("Carried to the next session")).toBeInTheDocument();
  });

  it("lets a card go, with Undo (TB-060, D12)", async () => {
    shelfApi.deleteShelfCard.mockResolvedValue(null);
    shelfApi.restoreShelfCard.mockResolvedValue(ADDER);
    const sweep = await openSweep();
    const row = rowOf(sweep, "Blackfen adder");
    await userEvent.click(within(row).getByRole("button", { name: "Discard it" }));
    expect(await within(row).findByText("Discarded")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(shelfApi.restoreShelfCard).toHaveBeenCalledWith("s-14", "c-adder"));
    expect(await within(row).findByRole("button", { name: "Discard it" })).toBeInTheDocument();
  });

  it("says a failure that is not the card's once, at the top, with Try again", async () => {
    shelfApi.promoteShelfCard.mockRejectedValueOnce(new ApiError("Boom", 502));
    shelfApi.promoteShelfCard.mockResolvedValueOnce({ entry_id: "e-1" });
    const sweep = await openSweep();
    await userEvent.click(within(rowOf(sweep, "Odile Marsh")).getByRole("button", { name: "Keep in the wiki" }));
    expect(await within(sweep).findByText("Wayside Table couldn’t reach the wiki")).toBeInTheDocument();
    expect(within(sweep).getByText("Nothing was changed. The cards are all still here.")).toBeInTheDocument();
    await userEvent.click(within(sweep).getByRole("button", { name: "Try again" }));
    expect(await within(sweep).findByRole("link", { name: "Review it" })).toBeInTheDocument();
    expect(within(sweep).queryByText("Wayside Table couldn’t reach the wiki")).not.toBeInTheDocument();
  });

  it("says when there is nothing to sweep (TB-062)", async () => {
    shelfApi.fetchShelf.mockResolvedValue([]);
    shelfApi.fetchSessionReveals.mockResolvedValue([]);
    scenesApi.fetchScenes.mockResolvedValue([]);
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "camp-1" });
    const router = createMemoryRouter([{ path: "/sessions/:id/table", element: <TableMode /> }], {
      initialEntries: ["/sessions/s-14/table?sweep=1"],
    });
    render(<RouterProvider router={router} />);
    const sweep = await screen.findByRole("dialog", { name: "Sweep the shelf" });
    expect(within(sweep).getByText("Nothing on the shelf tonight.")).toBeInTheDocument();
  });
});

/* ── The recording, in the bar (TB-008, D35) ─────────────────────────── */

describe("the recording in the bar", () => {
  const eventSources = [];
  class MockEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = {};
      this.close = vi.fn();
      eventSources.push(this);
    }
    addEventListener(type, cb) {
      this.listeners[type] = cb;
    }
    emit(type, payload) {
      this.listeners[type]?.({ data: JSON.stringify(payload) });
    }
  }
  const bar = () => screen.getByRole("banner");

  beforeEach(() => {
    eventSources.length = 0;
    global.EventSource = MockEventSource;
  });
  afterEach(() => {
    delete global.EventSource;
  });

  it("says it is recording, with the clock, who is here (D120), and Stop", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "s-14",
      elapsed_seconds: 6137,
      speakers: [],
      here: { players_present: 4, players_total: 5 },
    });
    sessionsApi.stopRecording.mockResolvedValue({});
    sessionsApi.completeSession.mockResolvedValue({});
    renderBoard();
    await loaded();
    expect(await within(bar()).findByText("Recording")).toBeInTheDocument();
    expect(within(bar()).getByText(/^1:42:\d\d$/)).toBeInTheDocument();
    expect(within(bar()).getByText("4 of 5 here")).toBeInTheDocument();
    await userEvent.click(within(bar()).getByRole("button", { name: /Stop and end the session/ }));
    await waitFor(() => expect(sessionsApi.stopRecording).toHaveBeenCalledWith("s-14"));
    // The end of the evening: the session is marked played, as the session
    // page's Stop does by default (SE-040, TB1).
    await waitFor(() => expect(sessionsApi.completeSession).toHaveBeenCalledWith("s-14"));
  });

  it("pauses for a break without ending the session (TB1)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "s-14",
      elapsed_seconds: 600,
      speakers: [],
    });
    sessionsApi.stopRecording.mockResolvedValue({});
    renderBoard();
    await loaded();
    expect(await within(bar()).findByText("Recording")).toBeInTheDocument();
    await userEvent.click(within(bar()).getByRole("button", { name: "Pause for a break" }));
    await waitFor(() => expect(sessionsApi.stopRecording).toHaveBeenCalledWith("s-14"));
    expect(sessionsApi.completeSession).not.toHaveBeenCalled();
    // The shared screen says so (#1555).
    await waitFor(() => expect(screensApi.startBreak).toHaveBeenCalledWith("s-14"));
  });

  it("warns when nobody could be told the recording had started (D171)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "s-14",
      elapsed_seconds: 10,
      announced_in: null,
    });
    renderBoard();
    await loaded();
    await within(bar()).findByText("Recording");
    expect(await screen.findByText("Recording, but the bot couldn’t post the announcement")).toBeInTheDocument();
    expect(screen.getByText("Tell the table it’s being recorded.")).toBeInTheDocument();
  });

  it("never says 0 of N for want of data (D120)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: true, session_id: "s-14", elapsed_seconds: 10 });
    renderBoard();
    await loaded();
    await within(bar()).findByText("Recording");
    expect(within(bar()).queryByText(/ here$/)).not.toBeInTheDocument();
  });

  it("starts from the bar, and the session is read again (D116)", async () => {
    sessionsApi.startRecording.mockResolvedValue({ started: true, session: { status: "in_progress" } });
    renderBoard();
    await loaded();
    expect(await within(bar()).findByText("Not recording")).toBeInTheDocument();
    const calls = sessionsApi.fetchSession.mock.calls.length;
    await userEvent.click(within(bar()).getByRole("button", { name: /Start recording/ }));
    await waitFor(() => expect(sessionsApi.startRecording).toHaveBeenCalledWith("s-14"));
    await waitFor(() => expect(sessionsApi.fetchSession.mock.calls.length).toBeGreaterThan(calls));
  });

  it("holds Start until the start window opens (D123)", async () => {
    sessionsApi.fetchSession.mockResolvedValue({
      ...SESSION,
      status: "confirmed",
      confirmed_time: new Date(Date.now() + 5 * 3600_000).toISOString(),
    });
    renderBoard({ campaign: { id: "camp-1", guild_id: "g", recording_start_window_minutes: 30 } });
    await loaded();
    await waitFor(() =>
      expect(within(bar()).getByRole("button", { name: /Start recording/ })).toHaveAttribute("aria-disabled", "true"),
    );
    expect(within(bar()).getByText(/^Recording opens at /)).toBeInTheDocument();
  });

  it("shows the server's refusal above the table", async () => {
    sessionsApi.startRecording.mockRejectedValue(
      new ApiError("Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT.", 409, { detail: "x" }),
    );
    renderBoard();
    await loaded();
    await within(bar()).findByText("Not recording");
    await userEvent.click(within(bar()).getByRole("button", { name: /Start recording/ }));
    expect(await screen.findByText("The bot didn’t start recording")).toBeInTheDocument();
    expect(screen.getByText(/Recording opens at 6:30 PM CDT/)).toBeInTheDocument();
  });

  it("holds Start while the bot records another session, and says which", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "s-9",
      other: { number: 9, owner_name: "Tomás" },
    });
    renderBoard();
    await loaded();
    expect(await within(bar()).findByText("Not recording")).toBeInTheDocument();
    expect(within(bar()).getByText("The bot is recording Session 9 for Tomás’s campaign.")).toBeInTheDocument();
  });

  it("has no Start on a session that is not confirmed or being played (D10)", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, status: "proposed" });
    renderBoard();
    await loaded();
    await within(bar()).findByText("Not recording");
    expect(within(bar()).queryByRole("button", { name: /Start recording/ })).not.toBeInTheDocument();
  });
});

/* ── The GM on a phone (D34, IS-322) ─────────────────────────────────── */

describe("on a phone", () => {
  let restore;
  beforeEach(() => {
    const before = window.matchMedia;
    window.matchMedia = (q) => ({
      matches: q === "(max-width: 640px)",
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
    });
    restore = () => {
      window.matchMedia = before;
    };
  });
  afterEach(() => restore());

  it("is the stage, tonight's cards, recording and the sweep — and no board", async () => {
    renderBoard();
    const list = await screen.findByRole("list");
    expect(screen.queryByRole("region", { name: "The board" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Shelf/ })).not.toBeInTheDocument();
    expect(within(list).getAllByRole("button")).toHaveLength(3);
    expect(screen.getByText("Nothing on stage. Tap a card to put it there.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Sweep the shelf/ }).length).toBeGreaterThan(0);
  });

  it("has no Find, quick note or scenes (D34), and Ctrl K opens nothing", async () => {
    renderBoard();
    await screen.findByRole("list");
    expect(screen.queryByRole("region", { name: "Quick note" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Scenes/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Beside the table" })).not.toBeInTheDocument();
    await userEvent.keyboard("{Control>}k{/Control}");
    expect(screen.queryByRole("combobox", { name: "Find" })).not.toBeInTheDocument();
  });

  it("puts a tapped card on stage, and steps with ‹ and ›", async () => {
    renderBoard();
    const list = await screen.findByRole("list");
    await userEvent.click(within(list).getByRole("button", { name: /Blackfen adder/ }));
    const stage = screen.getByRole("region", { name: "The stage" });
    expect(within(stage).getByRole("heading", { name: /Blackfen adder/ })).toBeInTheDocument();
    expect(stage).toHaveTextContent("2 of 3");
    expect(within(list).getByRole("button", { name: /Blackfen adder/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(stage).getByRole("button", { name: "Next card" }).parentElement).toBe(
      within(stage).getByRole("button", { name: "Previous card" }).parentElement,
    );
    await userEvent.click(within(stage).getByRole("button", { name: "Next card" }));
    expect(within(stage).getByRole("heading", { name: /Surveyor’s warrant/ })).toBeInTheDocument();
    await userEvent.click(within(stage).getByRole("button", { name: "Show to the table" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("shows a card to the table from the phone, and its row then says Shown", async () => {
    shelfApi.revealShelfCard.mockResolvedValue({
      id: "r-1",
      shelf_card_id: "c-odile",
      title: "Odile Marsh",
      player_text: "A surveyor.",
      targets: ["players", "discord"],
    });
    renderBoard();
    const list = await screen.findByRole("list");
    const row = within(list).getByRole("button", { name: /Odile Marsh/ });
    expect(row).toHaveTextContent("NPC");
    await userEvent.click(row);
    const stage = screen.getByRole("region", { name: "The stage" });
    // The glance face, not the desk stage's whole card: no secret on a phone
    // held where the table can see it.
    expect(stage).not.toHaveTextContent("She stamped the split-key herself.");
    await userEvent.click(within(stage).getByRole("button", { name: "Show to the table" }));
    const dialog = screen.getByRole("dialog", { name: "Show Odile Marsh to the table" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Show to the table" }));
    expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("s-14", "c-odile", {
      playerText: null,
      targets: ["players", "discord"],
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(within(list).getByRole("button", { name: /Odile Marsh/ })).toHaveTextContent("Shown");
  });

  /* Take it back, on the stage (D271): only while the card on stage is up. */
  describe("Take it back, on the stage", () => {
    const UP = [{ id: "r-w", shelf_card_id: "c-warrant", title: "Surveyor’s warrant", targets: ["players"] }];
    const stageOf = async (name) => {
      const list = await screen.findByRole("list");
      await userEvent.click(within(list).getByRole("button", { name: new RegExp(name) }));
      return screen.getByRole("region", { name: "The stage" });
    };

    it("is not offered for a card that is not shown, nor with nothing on stage", async () => {
      renderBoard({ reveals: UP });
      const list = await screen.findByRole("list");
      expect(screen.queryByRole("button", { name: "Take it back" })).not.toBeInTheDocument();
      await userEvent.click(within(list).getByRole("button", { name: /Odile Marsh/ }));
      const stage = screen.getByRole("region", { name: "The stage" });
      expect(within(stage).getByRole("button", { name: "Show to the table" })).toBeInTheDocument();
      expect(within(stage).queryByRole("button", { name: "Take it back" })).not.toBeInTheDocument();
    });

    it("is offered beside Show to the table when the card on stage is shown, and takes it back", async () => {
      shelfApi.revokeSessionReveal.mockResolvedValue({});
      renderBoard({ reveals: UP });
      const stage = await stageOf("Surveyor’s warrant");
      expect(within(stage).getByRole("button", { name: "Show to the table" })).toBeInTheDocument();
      await userEvent.click(within(stage).getByRole("button", { name: "Take it back" }));
      expect(shelfApi.revokeSessionReveal).toHaveBeenCalledWith("s-14", "r-w");
      await waitFor(() => expect(within(stage).queryByRole("button", { name: "Take it back" })).not.toBeInTheDocument());
      expect(within(stage).getByRole("button", { name: "Show to the table" })).toBeInTheDocument();
      expect(within(screen.getByRole("list")).getByRole("button", { name: /Surveyor’s warrant/ })).not.toHaveTextContent(
        "Shown",
      );
    });

    it("says it is busy while the table is being cleared, and cannot be pressed twice", async () => {
      let done;
      shelfApi.revokeSessionReveal.mockReturnValue(new Promise((r) => (done = r)));
      renderBoard({ reveals: UP });
      const stage = await stageOf("Surveyor’s warrant");
      await userEvent.click(within(stage).getByRole("button", { name: "Take it back" }));
      expect(within(stage).getByRole("button", { name: "Take it back" })).toHaveAttribute("aria-busy", "true");
      await act(async () => done({}));
    });

    it("says it did not work, beside the stage, and tries again", async () => {
      shelfApi.revokeSessionReveal.mockRejectedValueOnce(new ApiError("Boom", 500)).mockResolvedValueOnce({});
      renderBoard({ reveals: UP });
      const stage = await stageOf("Surveyor’s warrant");
      await userEvent.click(within(stage).getByRole("button", { name: "Take it back" }));
      expect(await within(stage).findByText("Surveyor’s warrant is still shown to the table")).toBeInTheDocument();
      expect(within(stage).getByRole("button", { name: "Take it back" })).toBeInTheDocument();
      await userEvent.click(within(stage).getByRole("button", { name: "Try again" }));
      await waitFor(() => expect(within(stage).queryByRole("button", { name: "Take it back" })).not.toBeInTheDocument());
      expect(within(stage).queryByText(/is still shown to the table/)).not.toBeInTheDocument();
      expect(shelfApi.revokeSessionReveal).toHaveBeenCalledTimes(2);
    });

    it("takes down every showing of a stat block shown by field", async () => {
      shelfApi.revokeSessionReveal.mockResolvedValue({});
      const lore = card("c-adder", { ...ADDER, lore_entry_id: "entry-adder" });
      renderBoard({
        cards: [ODILE, lore, WARRANT],
        reveals: [
          { id: "r-f1", kind: "stat_block", lore_entry_id: "entry-adder", title: "Blackfen adder", targets: ["players"] },
          { id: "r-f2", kind: "stat_block", lore_entry_id: "entry-adder", title: "Blackfen adder", targets: ["players"] },
        ],
      });
      const stage = await stageOf("Blackfen adder");
      await userEvent.click(within(stage).getByRole("button", { name: "Take it back" }));
      await waitFor(() => expect(shelfApi.revokeSessionReveal).toHaveBeenCalledTimes(2));
      expect(shelfApi.revokeSessionReveal).toHaveBeenCalledWith("s-14", "r-f1");
      expect(shelfApi.revokeSessionReveal).toHaveBeenCalledWith("s-14", "r-f2");
      await waitFor(() => expect(within(stage).queryByRole("button", { name: "Take it back" })).not.toBeInTheDocument());
    });
  });

  /* What jsdom cannot lay out is held by the stylesheet's own words (#1020):
     the phone face is at the phone's type scale, its dialogs do not make iOS
     zoom, and what a finger presses is 44px. */
  describe("its stylesheet", () => {
    const css = readFileSync(resolve(process.cwd(), "src/pages/table/TableMode.css"), "utf8").replace(/\r\n/g, "\n");
    const rule = (selector) => {
      const at = css.indexOf(`${selector} {`);
      expect(at, selector).toBeGreaterThan(-1);
      return css.slice(at, css.indexOf("}", at));
    };

    it("sets the phone stage's words at step 0, as drawn, not the desk stage's size up", () => {
      const lines = rule(
        ".tm .spot--phone .spot__body :is(.tc__line, .tc__lead, .fc__body, .fc__list, .tc__facts, .fc__flavour, .fc__read, .fc__tbl, .fc__stats, .tc__voice)",
      );
      expect(lines).toMatch(/font-size: var\(--step-0\)/);
      const first = rule(
        ".tm .spot--phone .spot__body > .tc__line:first-child,\n.tm .spot--phone .spot__body > .tc__lead:first-child",
      );
      expect(first).toMatch(/font: var\(--step-0\)/);
      expect(rule(".tm .spot--phone .spot__title")).toMatch(/font-size: var\(--step-2\)/);
    });

    it("keeps ‹ and › together as one unit at the row's end, so they wrap as a pair", () => {
      expect(rule(".tm .spot--phone .spot__steps")).toMatch(/display: flex;[\s\S]*margin-left: auto/);
    });

    it("lets nothing on the phone face be wider than the phone", () => {
      expect(rule(".tm .tmp--gm")).toMatch(/grid-template-columns: minmax\(0, 1fr\)/);
      expect(rule(".tm .spot--phone")).toMatch(/grid-template-columns: minmax\(0, 1fr\)/);
      expect(rule(".tm .spot--phone .spot__body")).toMatch(/overflow-wrap: anywhere/);
      expect(rule(".tm .phone-acts")).toMatch(/grid-template-columns: minmax\(0, 1fr\) minmax\(0, 1fr\)/);
    });

    it("makes the small buttons 44px on a phone, on the face and in its dialogs", () => {
      expect(rule('.tm[data-face="phone"] .btn--sm,\n.tm[data-face="phone"] .spot__top .btn')).toMatch(
        /min-height: var\(--touch\);\n\s+min-width: var\(--touch\);/,
      );
      expect(rule('.tm[data-face="phone"] .modal .btn--sm')).toMatch(/min-height: var\(--touch\)/);
      expect(rule(".tm .spot--phone .spot__actions .btn")).toMatch(/min-width: var\(--touch\)/);
    });

    it("gives a dialog's field 16px on a phone, so iOS does not zoom the page when it opens", () => {
      expect(rule('.tm[data-face="phone"] .modal .note,\n.tm[data-face="phone"] .modal .field')).toMatch(
        /font-size: 1rem/,
      );
    });

    it("keys every phone rule to the face the hook chose, never to a width of its own (D272)", () => {
      // A width in a container query or a media query here would be a second
      // opinion about what a phone is.
      expect(css).not.toMatch(/@container app \(max-width: 640px\)/);
      expect(css).not.toMatch(/@media \(max-width: 640px\)/);
    });
  });
});

/* ── Turning the phone (D272) ────────────────────────────────────────── */

describe("turning the phone over", () => {
  let sideways;
  let listeners;
  beforeEach(() => {
    sideways = false;
    listeners = new Set();
    const before = window.matchMedia;
    window.matchMedia = (q) => ({
      get matches() {
        return q.includes("pointer: coarse") && sideways;
      },
      addEventListener: (_e, fn) => listeners.add(fn),
      removeEventListener: (_e, fn) => listeners.delete(fn),
      addListener: () => {},
      removeListener: () => {},
    });
    window.__restoreMedia = () => {
      window.matchMedia = before;
    };
  });
  afterEach(() => window.__restoreMedia());
  const turn = (to) =>
    act(() => {
      sideways = to;
      listeners.forEach((fn) => fn());
    });

  it("swaps the face, keeps the card on stage, and keeps an open Show to the table", async () => {
    renderBoard();
    await loaded();
    fireEvent.keyDown(board(), { key: "1" });
    expect(within(screen.getByRole("region", { name: "The stage" })).getByRole("heading", { name: /Odile Marsh/ })).toBeInTheDocument();
    await turn(true);
    const stage = await screen.findByRole("region", { name: "The stage" });
    expect(screen.queryByRole("region", { name: "The board" })).not.toBeInTheDocument();
    expect(within(stage).getByRole("heading", { name: /Odile Marsh/ })).toBeInTheDocument();
    await userEvent.click(within(stage).getByRole("button", { name: "Show to the table" }));
    expect(screen.getByRole("dialog", { name: "Show Odile Marsh to the table" })).toBeInTheDocument();
    await turn(false);
    expect(await screen.findByRole("region", { name: "The board" })).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Show Odile Marsh to the table" })).toBeInTheDocument();
  });

  it("closes a dialog only the board has, instead of leaving it to come back", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(within(screen.getByRole("banner")).getByRole("button", { name: /Show keys|Shortcuts/ }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await turn(true);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await turn(false);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

/* ── A card whose page has a block (lane 11 PR 12, IS-420, IS-422) ────────── */

describe("a card with a block", () => {
  const BLOCK_CARD = card("c-odile-page", {
    card_kind: "lore",
    lore_entry_id: "entry-odile",
    snapshot: {
      kind: "lore",
      entry_type: "npc",
      title: "Odile Marsh",
      summary: "Tidewatch surveyor.",
      stats: {
        kind: "sheet",
        entity_kind: "creature",
        sheet_id: "sheet-odile",
        block: [{ type: "heading", fields: ["name"], text: "Odile Marsh", level: "Creature 4" }],
        values: {},
        visibility: { name: { kind: "gm" } },
        hot: { hp: { path: "hp", current: 44, max: 58, temp: 0 }, conditions: [] },
      },
    },
  });

  it("is shown by field, not by a text (Show to the table…, D206)", async () => {
    const sheetsApi = await import("../../api/sheets.js");
    sheetsApi.fetchSheetReveal.mockResolvedValue({
      groups: [{ id: "identity", label: "Name, level and traits", shown: false, gm_only: false }],
      targets: [{ id: "players", can: true }, { id: "discord", can: true }],
      playing_session_id: "s-14",
      live_reveal_ids: [],
    });
    sheetsApi.showSheetToTable.mockResolvedValue({ shown_groups: ["identity"], reveal_id: "r-9" });
    renderBoard({ cards: [BLOCK_CARD] });
    const odile = await screen.findByRole("article", { name: /Odile Marsh/ });
    expect(within(odile).getByRole("group", { name: "HP" })).toHaveTextContent("44");
    await userEvent.click(within(odile).getByRole("button", { name: "Show to the table" }));
    const dialog = await screen.findByRole("dialog", { name: /Show Odile Marsh to the table/ });
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Name, level and traits" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Show it" }));
    await waitFor(() =>
      expect(sheetsApi.showSheetToTable).toHaveBeenCalledWith("camp-1", "sheet-odile", {
        groups: ["identity"],
        targets: ["players", "discord"],
      }),
    );
    expect(shelfApi.revealShelfCard).not.toHaveBeenCalled();
  });
});

/* ── Turns, and lines and veils on the screen (#1553, #1555) ─────────── */

describe("the turns button and the lines button", () => {
  const PAIRED = { screens: [{ id: "sc-1", number: 1, paired_at: "2026-12-20T21:02:00Z", last_seen_at: null }] };
  afterEach(() => screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve({ screens: [] })));

  it("opens the turns panel from the bar, offering to start a fight", async () => {
    renderBoard();
    await loaded();
    await userEvent.click(screen.getByRole("button", { name: /Turns/ }));
    const dialog = await screen.findByRole("dialog", { name: "Turns" });
    expect(await within(dialog).findByRole("button", { name: "Start a fight" })).toBeInTheDocument();
    expect(turnsApi.fetchTurns).toHaveBeenCalledWith("s-14");
  });

  it("offers lines and veils only while a screen is paired", async () => {
    renderBoard();
    await loaded();
    expect(screen.queryByRole("button", { name: /Show lines and veils/ })).not.toBeInTheDocument();
  });

  it("shows them, then takes them down", async () => {
    screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
    screensApi.showLinesOnScreen.mockResolvedValue({});
    screensApi.takeLinesDown.mockResolvedValue(null);
    renderBoard();
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: /Show lines and veils/ }));
    expect(screensApi.showLinesOnScreen).toHaveBeenCalledWith("s-14");
    await userEvent.click(await screen.findByRole("button", { name: /Take them down/ }));
    expect(screensApi.takeLinesDown).toHaveBeenCalledWith("s-14");
    expect(await screen.findByRole("button", { name: /Show lines and veils/ })).toBeInTheDocument();
  });

  it("says so when no screen is paired any more", async () => {
    screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
    screensApi.showLinesOnScreen.mockRejectedValue(new ApiError("No screen is paired.", 409));
    renderBoard();
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: /Show lines and veils/ }));
    expect(await screen.findByText("Wayside Table couldn’t show the lines and veils")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Show lines and veils/ })).toBeInTheDocument();
  });

  it("offers a break with nothing recording only while a screen is paired (#1555)", async () => {
    renderBoard();
    await loaded();
    expect(screen.queryByRole("button", { name: "Pause for a break" })).not.toBeInTheDocument();
  });

  it("starts a break and ends it (#1555)", async () => {
    screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
    screensApi.startBreak.mockClear();
    renderBoard();
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Pause for a break" }));
    expect(screensApi.startBreak).toHaveBeenCalledWith("s-14");
    await userEvent.click(await screen.findByRole("button", { name: "End the break" }));
    expect(screensApi.endBreak).toHaveBeenCalledWith("s-14");
    expect(await screen.findByRole("button", { name: "Pause for a break" })).toBeInTheDocument();
  });

  it("recording again ends the break (#1555)", async () => {
    let hear;
    global.EventSource = class {
      addEventListener(_name, fn) {
        hear = (live) => act(() => fn({ data: JSON.stringify(live) }));
      }
      close() {}
    };
    try {
      screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
      sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, break_started_at: "2026-12-20T21:02:00Z" });
      renderBoard();
      await loaded();
      expect(await screen.findByRole("button", { name: "End the break" })).toBeInTheDocument();
      await waitFor(() => expect(hear).toBeTruthy());
      hear({ active: true, session_id: "s-14", elapsed_seconds: 5, speakers: [] });
      expect(await screen.findByRole("button", { name: /Stop and end the session/ })).toBeInTheDocument();
      hear({ active: false });
      expect(await screen.findByRole("button", { name: "Pause for a break" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "End the break" })).not.toBeInTheDocument();
    } finally {
      delete global.EventSource;
    }
  });

  it("says so when the break couldn't start (#1555)", async () => {
    screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
    screensApi.startBreak.mockRejectedValueOnce(new ApiError("No.", 500));
    renderBoard();
    await loaded();
    await userEvent.click(await screen.findByRole("button", { name: "Pause for a break" }));
    expect(await screen.findByText("Wayside Table couldn’t pause the table")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause for a break" })).toBeInTheDocument();
  });

  it("has both on the phone face", async () => {
    const before = window.matchMedia;
    window.matchMedia = (q) => ({
      matches: q === "(max-width: 640px)",
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
    });
    try {
      screensApi.fetchSessionScreens.mockImplementation(() => Promise.resolve(PAIRED));
      renderBoard();
      await screen.findByRole("list");
      expect(screen.getAllByRole("button", { name: /Turns/ }).length).toBeGreaterThan(0);
      expect((await screen.findAllByRole("button", { name: /Show lines and veils/ })).length).toBeGreaterThan(0);
    } finally {
      window.matchMedia = before;
    }
  });
});

describe("a change made elsewhere while the table is open (#1659)", () => {
  const page = (hp, notes) =>
    card("c-odile", {
      card_kind: "lore",
      tonight_notes: notes,
      snapshot: {
        kind: "lore",
        entry_type: "npc",
        title: "Odile Marsh",
        summary: "x",
        stats: {
          kind: "sheet",
          entity_kind: "creature",
          sheet_id: "sh-1",
          definition_id: "d",
          computed_at: `t${hp}`,
          block: [{ type: "heading", fields: ["name"], text: "Odile Marsh", level: "Creature 4" }],
          values: { "hp.max": 58 },
          visibility: { name: "party" },
          hot: { hp: { path: "hp", label: "HP", current: hp, max: 58, temp: 0 }, conditions: [] },
        },
      },
    });
  const refocus = async () => {
    const before = shelfApi.fetchShelf.mock.calls.length;
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    await waitFor(() => expect(shelfApi.fetchShelf.mock.calls.length).toBeGreaterThan(before));
  };
  const openNotes = async () => {
    await userEvent.click(within(await loaded()).getByRole("button", { name: /Show more/ }));
    return notesBox();
  };
  const notesBox = () => within(cardNamed("Odile Marsh")).getByRole("textbox", { name: /Tonight’s notes/ });

  it("hit points changed on the sheet reach the card", async () => {
    renderBoard({ cards: [page(44, "")] });
    expect((await loaded()).textContent).toContain("44");
    shelfApi.fetchShelf.mockResolvedValue([page(9, "")]);
    await refocus();
    await waitFor(() => expect(cardNamed("Odile Marsh").textContent).not.toContain("44"));
  });

  it("a co-GM’s notes are shown, and typing goes on from them", async () => {
    renderBoard({ cards: [page(44, "Mine")] });
    const box = await openNotes();
    shelfApi.fetchShelf.mockResolvedValue([page(44, "Mine\nTheirs")]);
    await refocus();
    await waitFor(() => expect(box).toHaveValue("Mine\nTheirs"));

    shelfApi.updateShelfCard.mockResolvedValue(page(44, "Mine\nTheirs too"));
    await userEvent.type(box, " too");
    await userEvent.tab();
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("s-14", "c-odile", {
        tonight_notes: "Mine\nTheirs too",
        tonight_notes_was: "Mine\nTheirs",
      }),
    );
  });

  it("notes a co-GM saved while this GM wrote are kept, and so is what was written", async () => {
    renderBoard({ cards: [page(44, "Ours")] });
    const box = await openNotes();
    shelfApi.updateShelfCard.mockRejectedValueOnce(
      new ApiError("Somebody else changed these notes.", 409, { card: page(44, "Theirs") }),
    );
    await userEvent.type(box, " and mine");
    await userEvent.tab();
    expect(await screen.findByText(/Somebody else changed the notes on Odile Marsh/)).toBeInTheDocument();
    expect(screen.getByText(/You wrote: “Ours and mine”/)).toBeInTheDocument();
    await waitFor(() => expect(notesBox()).toHaveValue("Theirs"));

    shelfApi.updateShelfCard.mockResolvedValue(page(44, "Ours and mine"));
    await userEvent.click(screen.getByRole("button", { name: "Save mine instead" }));
    await waitFor(() => expect(notesBox()).toHaveValue("Ours and mine"));
    expect(shelfApi.updateShelfCard).toHaveBeenLastCalledWith("s-14", "c-odile", {
      tonight_notes: "Ours and mine",
      tonight_notes_was: "Theirs",
    });
  });

  it("this GM’s own earlier save is not somebody else’s change", async () => {
    renderBoard({ cards: [page(44, "")] });
    const box = await openNotes();
    let land;
    shelfApi.updateShelfCard.mockImplementationOnce(() => new Promise((r) => (land = r)));
    await userEvent.type(box, "a");
    await userEvent.tab();
    await waitFor(() => expect(shelfApi.updateShelfCard).toHaveBeenCalledTimes(1));
    // Typing goes on before the first save has landed.
    shelfApi.updateShelfCard.mockResolvedValue(page(44, "ab"));
    await userEvent.type(box, "b");
    await userEvent.tab();
    await act(async () => land(page(44, "a")));
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenLastCalledWith("s-14", "c-odile", {
        tonight_notes: "ab",
        tonight_notes_was: "a",
      }),
    );
    await waitFor(() => expect(notesBox()).toHaveValue("ab"));
  });

  it("a refresh leaves a card where it is on this board (#1734)", async () => {
    renderBoard({ cards: [ODILE] });
    const odile = await loaded();
    expect(odile.style.left).toBe("1rem");
    shelfApi.fetchShelf.mockResolvedValue([{ ...ODILE, position: { ...ODILE.position, x: 160 } }]);
    await refocus();
    await act(async () => {});
    expect(cardNamed("Odile Marsh").style.left).toBe("1rem");
  });

  it("a refresh asked for before a change here does not undo it", async () => {
    renderBoard({ cards: [page(44, "Ours")] });
    const box = await openNotes();
    let answer;
    shelfApi.fetchShelf.mockImplementationOnce(() => new Promise((r) => (answer = r)));
    await refocus();
    shelfApi.updateShelfCard.mockResolvedValue(page(44, "Ours!"));
    await userEvent.type(box, "!");
    await userEvent.tab();
    await waitFor(() => expect(shelfApi.updateShelfCard).toHaveBeenCalled());
    await act(async () => {});
    await act(async () => answer([page(44, "Ours")]));
    expect(notesBox()).toHaveValue("Ours!");
  });
});
