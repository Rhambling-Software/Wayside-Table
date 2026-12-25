/**
 * Table mode's address (D111): one place, two faces, and the old one kept.
 */

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, RouterProvider, createMemoryRouter, useLocation } from "react-router";
import TableMode from "./TableMode.jsx";
import ShelfRedirect from "./ShelfRedirect.jsx";
import * as shelfApi from "../../api/shelf.js";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as scenesApi from "../../api/scenes.js";
import * as safetyApi from "../../api/safety.js";
import * as turnsApi from "../../api/turns.js";
import { ApiError } from "../../api/client.js";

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
  fetchMembers: vi.fn(),
}));
vi.mock("../../api/scenes.js", () => ({ fetchScenes: vi.fn(), createScene: vi.fn() }));
vi.mock("../../api/sceneMaps.js", () => ({
  fetchFoundryMaps: vi.fn(() => Promise.resolve({ connected: false, world: null, maps: [] })),
  pairSceneMap: vi.fn(),
  unpairSceneMap: vi.fn(),
  fetchSceneOffer: vi.fn(() => Promise.resolve({ offer: null })),
  viewSceneInFoundry: vi.fn(() => Promise.resolve({ queued: false })),
}));
vi.mock("../../api/search.js", () => ({ searchCampaign: vi.fn(() => Promise.resolve({ items: [] })) }));
vi.mock("../../api/contentPacks.js", () => ({ fetchReferenceEntry: vi.fn() }));
vi.mock("../../api/turns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchTurns: vi.fn(() => Promise.resolve({ active: false })),
}));
vi.mock("../../api/safety.js", () => ({ fetchSafetyWaiting: vi.fn(), sendToTheGms: vi.fn() }));

/** The first draw of the board, which a loaded runner can take a while over. */
const FIRST = { timeout: 10_000 };

const SESSION = { id: "s-14", campaign_id: "camp-1", number: 14, title: "The coast road", status: "in_progress" };

function Where() {
  const { pathname, search } = useLocation();
  return <p data-testid="where">{pathname + search}</p>;
}

function renderAt(path) {
  const router = createMemoryRouter(
    [
      {
        path: "/sessions/:id/table",
        element: (
          <>
            <TableMode />
            <Where />
          </>
        ),
      },
      { path: "/sessions/:id/shelf", element: <ShelfRedirect /> },
      { path: "/sessions/:id", element: <p>The session page</p> },
      { path: "/dashboard", element: <p>Home</p> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  turnsApi.fetchTurns.mockResolvedValue({ active: false });
  shelfApi.fetchShelf.mockResolvedValue([]);
  shelfApi.fetchSessionReveals.mockResolvedValue([]);
  shelfApi.fetchShelfColdOpen.mockResolvedValue({ previously_on: null, open_loops: [], carried_count: 0 });
  sessionsApi.fetchSessions.mockResolvedValue([]);
  sessionsApi.fetchSessionNotes.mockResolvedValue({ gm: null, players: null, mine: null, table: null });
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "camp-1", name: "The Amberwake Accord" });
  campaignsApi.fetchCampaignLive.mockResolvedValue({ session: null, recording: { state: "none" } });
  scenesApi.fetchScenes.mockResolvedValue([]);
  sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
  campaignsApi.fetchMembers.mockResolvedValue([
    { user_id: "u-dana", display_name: "Dana Whitlock", role: "gm" },
    { user_id: "u-priya", display_name: "Priya Raghunathan", role: "player" },
  ]);
  safetyApi.fetchSafetyWaiting.mockResolvedValue({ waiting: 0 });
  safetyApi.sendToTheGms.mockResolvedValue({ sent: true });
});

/* ── Table rules & safety's doors (IS-205, D115, T4(a); lane 7) ─────────── */

describe("the flag, in Table mode", () => {
  it("gives the players' face “Flag something quietly”, about this session", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "player" });
    renderAt("/sessions/s-14/table");
    await userEvent.click(await screen.findByRole("button", { name: "Flag something quietly" }));
    const dialog = await screen.findByRole("dialog", { name: "Flag something to the GM" });
    expect(dialog).toHaveTextContent("About Session 14. No name is stored with it.");
    await userEvent.type(screen.getByRole("textbox", { name: "What you want to flag" }), "Too long in the water.");
    await userEvent.click(screen.getByRole("button", { name: "Send it" }));
    await waitFor(() =>
      expect(safetyApi.sendToTheGms).toHaveBeenCalledWith("camp-1", {
        kind: "concern",
        text: "Too long in the water.",
        sessionId: "s-14",
      }),
    );
    expect(await screen.findByRole("dialog", { name: "Sent" })).toHaveTextContent(/A spoken word counts/);
    // The GM's count is the GM's: a player's face never asks.
    expect(safetyApi.fetchSafetyWaiting).not.toHaveBeenCalled();
  });

  it("puts a quiet count on the GM's face in place of the flag, opening in a new tab", async () => {
    safetyApi.fetchSafetyWaiting.mockResolvedValue({ waiting: 2 });
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    const link = await screen.findByRole("link", { name: /2 waiting in Table rules & safety/ }, FIRST);
    expect(link).toHaveAttribute("href", "/campaigns/camp-1/safety");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAccessibleName(/opens in a new tab/);
    expect(screen.queryByRole("button", { name: /Flag something/ })).not.toBeInTheDocument();
  });

  it("says nothing on the GM's face when nothing waits", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    await screen.findByRole("heading", { name: /Shelf/ }, FIRST);
    await waitFor(() => expect(safetyApi.fetchSafetyWaiting).toHaveBeenCalledWith("camp-1"));
    expect(screen.queryByText(/waiting in Table rules/)).not.toBeInTheDocument();
  });
});

/* ── The same quiet count, under a phone GM's stage (T15) ────────────────── */

describe("the flag, in Table mode — on a phone", () => {
  let restoreMedia;
  beforeEach(() => {
    const before = window.matchMedia;
    window.matchMedia = (q) => ({
      matches: q === "(max-width: 640px)",
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
    });
    restoreMedia = () => {
      window.matchMedia = before;
    };
    shelfApi.fetchShelf.mockResolvedValue([
      {
        id: "c-1",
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
        card_kind: "note",
        snapshot: { kind: "note", title: "A note" },
      },
    ]);
  });
  afterEach(() => restoreMedia());

  it("puts the same quiet count under the stage, with the same words (T15)", async () => {
    safetyApi.fetchSafetyWaiting.mockResolvedValue({ waiting: 2 });
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    const stage = await screen.findByRole("region", { name: "The stage" }, FIRST);
    const link = await screen.findByRole("link", { name: /2 waiting in Table rules & safety/ });
    expect(link).toHaveAttribute("href", "/campaigns/camp-1/safety");
    expect(link).toHaveAttribute("target", "_blank");
    expect(stage.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says nothing under the phone GM's stage when nothing waits", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    await screen.findByRole("region", { name: "The stage" }, FIRST);
    await waitFor(() => expect(safetyApi.fetchSafetyWaiting).toHaveBeenCalledWith("camp-1"));
    expect(screen.queryByText(/waiting in Table rules/)).not.toBeInTheDocument();
  });
});

describe("/sessions/:id/table (D111)", () => {
  it("is the GM's board for a GM of the campaign", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    expect(await screen.findByRole("heading", { name: /Shelf/ }, FIRST)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).toBeInTheDocument();
    // Asked for in an effect after the board first paints, so waited for
    // rather than asserted straight after the heading (a race on a busy runner).
    await waitFor(() => expect(shelfApi.fetchShelf).toHaveBeenCalledWith("s-14"));
  });

  it("names the campaign in the tab title, as every other page does (#796)", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    await waitFor(() =>
      expect(document.title).toBe("Session 14 · Table mode · The Amberwake Accord · Wayside Table"),
    );
  });

  it("is the players' face for anyone else in it", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "player" });
    renderAt("/sessions/s-14/table");
    expect(await screen.findByText(/Nothing shown to the table yet/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Shelf/ })).not.toBeInTheDocument();
    // The GM's shelf is never asked for on a player's behalf.
    expect(shelfApi.fetchShelf).not.toHaveBeenCalled();
    // The players' bar: the session and Leave, not the GM's tools.
    expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Find/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Leave/ })).toHaveAttribute("href", "/sessions/s-14");
  });

  it("says whose turn it is, and who is next, while a fight runs", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "player" });
    turnsApi.fetchTurns.mockResolvedValue({
      active: true,
      source: "quest_board",
      round: 3,
      current: "o",
      entries: [
        { id: "o", name: "Ossian Vale", initiative: 18, hidden: false, kind: "character" },
        { id: "w", name: "Wren Halloway", initiative: 15, hidden: false, kind: "character" },
      ],
    });
    renderAt("/sessions/s-14/table");
    const line = await screen.findByRole("region", { name: "Turns" });
    expect(line).toHaveTextContent("Round 3 · Ossian Vale’s turn");
    expect(line).toHaveTextContent("Next: Wren Halloway");
  });

  it("has no turns line when no fight runs", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "player" });
    turnsApi.fetchTurns.mockResolvedValue({ active: false });
    renderAt("/sessions/s-14/table");
    await screen.findByText(/Nothing shown to the table yet/);
    expect(screen.queryByRole("region", { name: "Turns" })).not.toBeInTheDocument();
  });

  it("shows even a GM the players' face with ?view=players", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table?view=players");
    expect(await screen.findByText(/Nothing shown to the table yet/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Shelf/ })).not.toBeInTheDocument();
  });

  it("gives the GM a Players' view that opens that face in a new tab", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    const view = await screen.findByRole("link", { name: /Players’ view/ });
    expect(view).toHaveAttribute("href", "/sessions/s-14/table?view=players");
    expect(view).toHaveAttribute("target", "_blank");
    expect(view).toHaveAccessibleName(/opens in a new tab/);
  });

  it("has no Contents, footer or live bar — its own bar, and one main", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    await screen.findByRole("heading", { name: /Shelf/ }, FIRST);
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.queryByRole("navigation", { name: /Contents/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Skip to the page" })).toHaveAttribute("href", "#table-main");
  });

  it("says the session is not here on a 404, with the way out", async () => {
    sessionsApi.fetchSession.mockRejectedValue(new ApiError("Not found", 404));
    renderAt("/sessions/s-14/table");
    expect(await screen.findByText("This session isn’t here.")).toBeInTheDocument();
  });

  it("says it would not open on anything else, and tries again", async () => {
    sessionsApi.fetchSession.mockRejectedValueOnce(new ApiError("Boom", 500));
    sessionsApi.fetchSession.mockResolvedValueOnce({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    const again = await screen.findByRole("button", { name: "Try again" });
    again.click();
    expect(await screen.findByRole("heading", { name: /Shelf/ }, FIRST)).toBeInTheDocument();
  });
});

describe("the players' face (TABLE-2)", () => {
  const PLAYER = { ...SESSION, my_role: "player" };
  const REVEALS = [
    { id: "r-1", title: "The coast road", player_text: "Fog to the knee.", revealed_at: "2026-09-26T01:32:00Z" },
    { id: "r-2", title: "Surveyor’s warrant", player_text: "Signed, sealed.", revealed_at: "2026-09-26T01:46:00Z" },
  ];
  const RECAP = {
    previously_on: {
      session_id: "s-13",
      number: 13,
      title: "The Drowned Halls",
      summary: "x",
      closing_paragraphs: ["They came out of the Drowned Halls onto a shore none of them knew."],
    },
    open_loops: [],
    carried_count: 0,
  };

  beforeEach(() => {
    localStorage.clear();
    sessionsApi.fetchSession.mockResolvedValue(PLAYER);
  });

  it("lists what has been shown, newest first, with when (TB-102, TB-109)", async () => {
    shelfApi.fetchSessionReveals.mockResolvedValue(REVEALS);
    renderAt("/sessions/s-14/table");
    const cards = await screen.findAllByRole("article");
    expect(cards[0]).toHaveAccessibleName("Surveyor’s warrant");
    expect(cards[1]).toHaveAccessibleName("The coast road");
    expect(cards[1]).toHaveTextContent("Fog to the knee.");
    expect(screen.getByText("2 shown")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Shown to the table" })).toBeInTheDocument();
  });

  it("says the session is being recorded, from the live read", async () => {
    campaignsApi.fetchCampaignLive.mockResolvedValue({
      session: { id: "s-14", number: 14, status: "in_progress" },
      recording: { state: "recording", since: "2026-09-26T00:00:00Z" },
    });
    renderAt("/sessions/s-14/table");
    expect(await screen.findByText("The bot is recording")).toBeInTheDocument();
    // The GM's stream is not a player's to open.
    expect(sessionsApi.fetchRecordingLive).not.toHaveBeenCalled();
  });

  it("keeps the list when a poll fails, and says how old it is (TB-104)", async () => {
    shelfApi.fetchSessionReveals.mockResolvedValueOnce(REVEALS);
    renderAt("/sessions/s-14/table");
    await screen.findAllByRole("article");
    shelfApi.fetchSessionReveals.mockRejectedValue(new ApiError("down", 502));
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
    });
    expect(await screen.findByText("Wayside Table lost the connection and is trying again.")).toBeInTheDocument();
    expect(screen.getByText(/What you see is from a few seconds ago/)).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("says when nothing has loaded yet, and keeps trying (TB-107)", async () => {
    shelfApi.fetchSessionReveals.mockRejectedValue(new ApiError("down", 502));
    renderAt("/sessions/s-14/table");
    expect(
      await screen.findByText(/This page couldn’t reach Wayside Table. Nothing has loaded yet, and it’s trying again./),
    ).toBeInTheDocument();
  });

  it("folds Previously on away and brings it back, remembering (TB-098, TB-099, TB-100)", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(RECAP);
    renderAt("/sessions/s-14/table");
    expect(await screen.findByText(/onto a shore none of them knew/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Hide “Previously on”" }));
    expect(screen.queryByText(/onto a shore none of them knew/)).not.toBeInTheDocument();
    expect(localStorage.getItem("qb.coldopen.collapsed.s-14")).toBe("1");
    await userEvent.click(screen.getByRole("button", { name: /Show “Previously on”/ }));
    expect(screen.getByText(/onto a shore none of them knew/)).toBeInTheDocument();
  });

  it("says the recap wouldn’t load, with Try again and no Hide (TB-101)", async () => {
    shelfApi.fetchShelfColdOpen.mockRejectedValueOnce(new ApiError("down", 502));
    shelfApi.fetchShelfColdOpen.mockResolvedValueOnce(RECAP);
    renderAt("/sessions/s-14/table");
    expect(await screen.findByText(/Last session’s recap wouldn’t load/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide “Previously on”" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/onto a shore none of them knew/)).toBeInTheDocument();
  });
});

describe("arriving (#780)", () => {
  it("puts focus on the bar's heading when you come from another page", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    const router = createMemoryRouter(
      [
        { path: "/sessions/:id/table", element: <TableMode /> },
        { path: "/sessions/:id", element: <Link to="/sessions/s-14/table">Open the table</Link> },
      ],
      { initialEntries: ["/sessions/s-14"] },
    );
    render(<RouterProvider router={router} />);
    await userEvent.click(screen.getByRole("link", { name: "Open the table" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).toHaveFocus());
  });

  it("leaves focus alone when the page is loaded fresh", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/table");
    await screen.findByRole("heading", { name: /Shelf/ }, FIRST);
    expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).not.toHaveFocus();
  });
});

describe("/sessions/:id/shelf, the old address", () => {
  it("brings you to the table, keeping its query", async () => {
    sessionsApi.fetchSession.mockResolvedValue({ ...SESSION, my_role: "gm" });
    renderAt("/sessions/s-14/shelf?sweep=1");
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/sessions/s-14/table?sweep=1"));
  });
});
