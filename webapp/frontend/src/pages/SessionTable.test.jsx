import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import SessionTable from "./SessionTable.jsx";
import * as shelfApi from "../api/shelf.js";
import * as sessionsApi from "../api/sessions.js";
import { CampaignProvider, useActiveCampaignId } from "../components/CampaignContext.jsx";

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "session-1" }) };
});

vi.mock("../api/shelf.js", () => ({
  fetchSessionReveals: vi.fn(),
  // ColdOpenPanel reads through the same module (#388).
  fetchShelfColdOpen: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSession: vi.fn(),
}));

const COLD_OPEN = {
  previously_on: {
    session_id: "s0",
    title: "The Drowned Cove",
    confirmed_time: "2026-07-20T18:00:00Z",
    summary: "The party burned the smuggler's ledger.",
    truncated: false,
  },
  open_loops: [],
  carried_count: 0,
};

const REVEALS = [
  {
    id: "r2",
    session_id: "session-1",
    shelf_card_id: "c2",
    title: "The Whispering Lantern",
    player_text: "A lantern swings over the door.",
    targets: ["players"],
    revealed_at: "2026-07-27T20:05:00Z",
    revoked_at: null,
  },
  {
    id: "r1",
    session_id: "session-1",
    shelf_card_id: "c1",
    title: "Blackwake",
    player_text: "A drowned smuggler's cove.",
    targets: ["players", "discord"],
    revealed_at: "2026-07-27T20:00:00Z",
    revoked_at: null,
  },
];

async function renderTable(reveals = REVEALS) {
  shelfApi.fetchSessionReveals.mockResolvedValue(reveals);
  render(
    <MemoryRouter>
      <SessionTable />
    </MemoryRouter>,
  );
  await screen.findByText("At the table");
}

describe("SessionTable (#245)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    // Every render fetches the session for its campaign id, and mounts the
    // cold-open panel; both default to "nothing to show" so the tests below
    // are unchanged by them.
    sessionsApi.fetchSession.mockResolvedValue({
      id: "session-1",
      campaign_id: "campaign-1",
    });
    shelfApi.fetchShelfColdOpen.mockResolvedValue({
      previously_on: null,
      open_loops: [],
      carried_count: 0,
    });
  });

  it("shows each reveal's title and player-safe text", async () => {
    await renderTable();
    expect(await screen.findByText("The Whispering Lantern")).toBeInTheDocument();
    expect(screen.getByText("A lantern swings over the door.")).toBeInTheDocument();
    expect(screen.getByText("Blackwake")).toBeInTheDocument();
    expect(screen.getByText("A drowned smuggler's cove.")).toBeInTheDocument();
  });

  it("tells players nothing has been shown yet when the list is empty", async () => {
    await renderTable([]);
    expect(
      await screen.findByText(/Nothing has been shown to the table yet/),
    ).toBeInTheDocument();
  });

  it("surfaces an error from the initial load", async () => {
    shelfApi.fetchSessionReveals.mockRejectedValue(new Error("Forbidden"));
    render(
      <MemoryRouter>
        <SessionTable />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Forbidden")).toBeInTheDocument();
  });

  // #377 — a frozen table looked exactly like a GM who had revealed nothing.
  it("says the connection is lost while polls fail, keeping the last reveals", async () => {
    await renderTable();
    await screen.findByText("Blackwake");

    shelfApi.fetchSessionReveals.mockRejectedValueOnce(new Error("network down"));
    await act(async () => {
      fireEvent.focus(window);
    });

    expect(screen.getByRole("status")).toHaveTextContent("Connection lost, retrying…");
    expect(screen.getByText("Blackwake")).toBeInTheDocument();
    expect(screen.getByText("The Whispering Lantern")).toBeInTheDocument();
  });

  // ── The players' cold open (#388) ────────────────────────────────────
  //
  // The panel is ColdOpenPanel itself, not a copy: these assert that this page
  // mounts something reading `fetchShelfColdOpen` for *this* session id, which
  // is the one API call that component makes.
  it("shows the same previously-on recap the GM's shelf shows", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD_OPEN);
    await renderTable();

    expect(await screen.findByText("Previously on")).toBeInTheDocument();
    expect(
      screen.getByText("The party burned the smuggler's ledger."),
    ).toBeInTheDocument();
    expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalledWith("session-1");
  });

  it("declares the session's campaign so the nav bar can link to it (#378)", async () => {
    function Probe() {
      return <span data-testid="active-campaign">{useActiveCampaignId() ?? "none"}</span>;
    }
    shelfApi.fetchSessionReveals.mockResolvedValue(REVEALS);
    await act(async () => {
      render(
        <MemoryRouter>
          <CampaignProvider>
            <SessionTable />
            <Probe />
          </CampaignProvider>
        </MemoryRouter>,
      );
    });

    expect(sessionsApi.fetchSession).toHaveBeenCalledWith("session-1");
    expect(screen.getByTestId("active-campaign")).toHaveTextContent("campaign-1");
  });

  it("keeps the reveals when the session read fails", async () => {
    sessionsApi.fetchSession.mockRejectedValue(new Error("nope"));
    await renderTable();

    expect(await screen.findByText("Blackwake")).toBeInTheDocument();
    expect(screen.queryByText("nope")).not.toBeInTheDocument();
  });

  it("clears the indicator on the next successful poll", async () => {
    await renderTable();
    shelfApi.fetchSessionReveals.mockRejectedValueOnce(new Error("network down"));
    await act(async () => {
      fireEvent.focus(window);
    });
    expect(screen.getByRole("status")).toBeInTheDocument();

    await act(async () => {
      fireEvent.focus(window);
    });

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
