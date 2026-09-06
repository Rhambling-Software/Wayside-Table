import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import ColdOpenPanel from "./ColdOpenPanel.jsx";
import * as shelfApi from "../api/shelf.js";

vi.mock("../api/shelf.js", () => ({
  fetchShelfColdOpen: vi.fn(),
}));

const FULL = {
  previously_on: {
    session_id: "s0",
    title: "The Drowned Cove",
    confirmed_time: "2026-07-20T18:00:00Z",
    summary: "The party burned the smuggler's ledger.",
    truncated: false,
  },
  open_loops: [
    { id: "t1", title: "Who burned the docks?", status: "active", player_visible: true },
    { id: "t2", title: "A rumour of dragons", status: "rumored", player_visible: false },
  ],
  carried_count: 2,
};

function renderPanel(data = FULL, sessionId = "session-1") {
  shelfApi.fetchShelfColdOpen.mockResolvedValue(data);
  render(
    <MemoryRouter>
      <ColdOpenPanel sessionId={sessionId} />
    </MemoryRouter>,
  );
}

describe("ColdOpenPanel (#248)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it("shows the recap, the open quests, and the carried count", async () => {
    renderPanel();
    expect(await screen.findByText("Previously on")).toBeInTheDocument();
    expect(
      screen.getByText("The party burned the smuggler's ledger."),
    ).toBeInTheDocument();
    expect(screen.getByText(/The Drowned Cove/)).toBeInTheDocument();
    expect(screen.getByText("Open quests (2)")).toBeInTheDocument();
    expect(screen.getByText(/Who burned the docks\?/)).toBeInTheDocument();
    expect(screen.getByText(/2 cards carried forward/)).toBeInTheDocument();
  });

  it("renders nothing when there is nothing to open cold with", async () => {
    renderPanel({ previously_on: null, open_loops: [], carried_count: 0 });
    await waitFor(() => expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalled());
    expect(screen.queryByLabelText("Cold open")).not.toBeInTheDocument();
  });

  // #377 — a failed read used to render exactly like "nothing to recap yet".
  it("says the recap could not be read, without shouting about it", async () => {
    shelfApi.fetchShelfColdOpen.mockRejectedValue(new Error("boom"));
    render(
      <MemoryRouter>
        <ColdOpenPanel sessionId="session-1" />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load the recap of last session.",
    );
    // The backend's own words stay out of the way on a panel this incidental.
    expect(screen.queryByText("boom")).not.toBeInTheDocument();
  });

  it("re-reads the cold open from the retry and shows it", async () => {
    shelfApi.fetchShelfColdOpen.mockRejectedValueOnce(new Error("boom"));
    render(
      <MemoryRouter>
        <ColdOpenPanel sessionId="session-1" />
      </MemoryRouter>,
    );
    await screen.findByRole("alert");

    shelfApi.fetchShelfColdOpen.mockResolvedValueOnce(FULL);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Previously on")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("links to the full recap only when it was truncated", async () => {
    renderPanel({
      ...FULL,
      previously_on: { ...FULL.previously_on, truncated: true },
    });
    expect(await screen.findByText("read the full recap")).toHaveAttribute(
      "href",
      "/sessions/s0",
    );
  });

  it("stays dismissed for this session across a remount", async () => {
    renderPanel();
    await userEvent.click(await screen.findByLabelText("Dismiss cold open"));
    expect(screen.queryByLabelText("Cold open")).not.toBeInTheDocument();

    renderPanel();
    await waitFor(() => expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalledTimes(2));
    expect(screen.queryByLabelText("Cold open")).not.toBeInTheDocument();
  });

  it("shows again for a different session", async () => {
    renderPanel(FULL, "session-1");
    await userEvent.click(await screen.findByLabelText("Dismiss cold open"));

    renderPanel(FULL, "session-2");
    expect(await screen.findByLabelText("Cold open")).toBeInTheDocument();
  });

  // ── Collapsible (player surfaces, #388) ────────────────────────────────
  describe("collapsible", () => {
    function renderCollapsible(data = FULL, sessionId = "session-1") {
      shelfApi.fetchShelfColdOpen.mockResolvedValue(data);
      render(
        <MemoryRouter>
          <ColdOpenPanel sessionId={sessionId} collapsible />
        </MemoryRouter>,
      );
    }

    it("folds away and comes back, rather than dismissing for good", async () => {
      renderCollapsible();
      await userEvent.click(await screen.findByRole("button", { name: "Hide" }));

      expect(screen.queryByText("Previously on")).not.toBeInTheDocument();
      await userEvent.click(
        screen.getByRole("button", { name: "Previously on — show" }),
      );
      expect(await screen.findByText("Previously on")).toBeInTheDocument();
    });

    it("stays folded for this session across a remount", async () => {
      renderCollapsible();
      await userEvent.click(await screen.findByRole("button", { name: "Hide" }));

      renderCollapsible();
      expect(
        await screen.findByRole("button", { name: "Previously on — show" }),
      ).toBeInTheDocument();
    });

    it("offers no permanent dismissal", async () => {
      renderCollapsible();
      await screen.findByText("Previously on");
      expect(screen.queryByLabelText("Dismiss cold open")).not.toBeInTheDocument();
    });

    // The two gestures are separate on purpose: the GM's × on the shelf must
    // not silently swallow the players' recap on the session page.
    it("ignores a dismissal made on the shelf", async () => {
      renderPanel();
      await userEvent.click(await screen.findByLabelText("Dismiss cold open"));

      renderCollapsible();
      expect(await screen.findByText("Previously on")).toBeInTheDocument();
    });
  });
});
