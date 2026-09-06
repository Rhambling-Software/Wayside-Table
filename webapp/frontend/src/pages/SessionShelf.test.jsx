import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import SessionShelf from "./SessionShelf.jsx";
import * as shelfApi from "../api/shelf.js";
import * as sessionsApi from "../api/sessions.js";

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useParams: () => ({ id: "session-1" }),
    useNavigate: () => vi.fn(),
  };
});

vi.mock("../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  addShelfCard: vi.fn(),
  updateShelfCard: vi.fn(),
  deleteShelfCard: vi.fn(),
  pinShelfCard: vi.fn(),
  unpinShelfCard: vi.fn(),
  copyShelfFrom: vi.fn(),
  promoteShelfCard: vi.fn(),
  revealShelfCard: vi.fn(),
  fetchSessionReveals: vi.fn(),
  revokeSessionReveal: vi.fn(),
  fetchShelfColdOpen: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSession: vi.fn(),
  fetchSessions: vi.fn(),
}));

function buildCard(overrides = {}) {
  return {
    session_id: "session-1",
    position: {},
    tonight_notes: "",
    pinned: false,
    pin_origin_session_id: null,
    created_at: "2026-07-01T00:00:00Z",
    updated_at: "2026-07-01T00:00:00Z",
    ...overrides,
  };
}

const CARDS = [
  buildCard({
    id: "c1",
    card_kind: "generation",
    scene: "Docks",
    snapshot: {
      kind: "generation",
      title: "Ravenshade",
      output: { name: "Ravenshade", occupation: "shopkeeper" },
    },
  }),
  buildCard({
    id: "c2",
    card_kind: "lore",
    scene: "Market",
    snapshot: { kind: "lore", title: "Whispering Lantern", summary: "A supply store." },
  }),
  buildCard({
    id: "c3",
    card_kind: "lore",
    scene: null,
    snapshot: { kind: "lore", title: "Old Maribel", summary: "A retired sailor." },
  }),
];

async function renderShelf(cards = CARDS, { reveals = [], revealsError = null } = {}) {
  shelfApi.fetchShelf.mockResolvedValue(cards);
  // Nothing up on the table unless a test says so, which renders no strip.
  if (revealsError) shelfApi.fetchSessionReveals.mockRejectedValue(revealsError);
  else shelfApi.fetchSessionReveals.mockResolvedValue(reveals);
  // Nothing to open cold with, so the panel renders nothing and stays out of
  // the way of the board assertions below. Covered in ColdOpenPanel.test.jsx.
  shelfApi.fetchShelfColdOpen.mockResolvedValue({
    previously_on: null,
    open_loops: [],
    carried_count: 0,
  });
  sessionsApi.fetchSession.mockResolvedValue({ id: "session-1", campaign_id: "camp-1" });
  sessionsApi.fetchSessions.mockResolvedValue([]);
  render(
    <MemoryRouter>
      <SessionShelf />
    </MemoryRouter>,
  );
  // findAll, not find: a card that is also up on the table appears twice —
  // once on the board and once in the "shown to the table" strip.
  await screen.findAllByText("Ravenshade");
}

// The shelf is what a GM has open during play, and it was the one session
// surface with no route to the recording controls at all (#386).
describe("SessionShelf — reaching the recording controls (#386)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("links to the recording panel on the session page", async () => {
    await renderShelf();

    expect(screen.getByRole("link", { name: "Recording" })).toHaveAttribute(
      "href",
      "/sessions/session-1#recording",
    );
  });
});

describe("SessionShelf scene packs (#244)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows a chip per scene, plus All and Unfiled", async () => {
    await renderShelf();
    expect(screen.getByRole("tab", { name: /All/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Docks/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Market/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Unfiled/ })).toBeInTheDocument();
  });

  it("has no scene bar until a card is tagged", async () => {
    await renderShelf([buildCard({ ...CARDS[0], scene: null })]);
    expect(screen.queryByRole("tablist", { name: "Scenes" })).not.toBeInTheDocument();
  });

  it("swaps the board to the picked scene", async () => {
    await renderShelf();
    await userEvent.click(screen.getByRole("tab", { name: /Docks/ }));
    expect(screen.getByText("Ravenshade")).toBeInTheDocument();
    expect(screen.queryByText("Whispering Lantern")).not.toBeInTheDocument();
    expect(screen.queryByText("Old Maribel")).not.toBeInTheDocument();
  });

  it("shows only untagged cards under Unfiled", async () => {
    await renderShelf();
    await userEvent.click(screen.getByRole("tab", { name: /Unfiled/ }));
    expect(screen.getByText("Old Maribel")).toBeInTheDocument();
    expect(screen.queryByText("Ravenshade")).not.toBeInTheDocument();
  });

  it("returns every card when All is picked again", async () => {
    await renderShelf();
    await userEvent.click(screen.getByRole("tab", { name: /Docks/ }));
    await userEvent.click(screen.getByRole("tab", { name: /All/ }));
    expect(screen.getByText("Ravenshade")).toBeInTheDocument();
    expect(screen.getByText("Whispering Lantern")).toBeInTheDocument();
    expect(screen.getByText("Old Maribel")).toBeInTheDocument();
  });

  it("tags a card into an existing scene", async () => {
    await renderShelf();
    shelfApi.updateShelfCard.mockResolvedValue({ ...CARDS[2], scene: "Docks" });
    await userEvent.selectOptions(screen.getByLabelText("Scene for Old Maribel"), "Docks");
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("session-1", "c3", {
        scene: "Docks",
      }),
    );
  });

  it("clears a scene with the empty-string sentinel", async () => {
    await renderShelf();
    shelfApi.updateShelfCard.mockResolvedValue({ ...CARDS[0], scene: null });
    await userEvent.selectOptions(screen.getByLabelText("Scene for Ravenshade"), "");
    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith("session-1", "c1", {
        scene: "",
      }),
    );
  });
});

describe("SessionShelf reveal to table (#245)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const openReveal = async (title = "Ravenshade") => {
    await userEvent.click(
      screen.getByRole("button", { name: `Reveal ${title} to the table` }),
    );
    return screen.getByLabelText("What the players see");
  };

  it("reveals to players by default, sending null for the server's safe default", async () => {
    await renderShelf();
    shelfApi.revealShelfCard.mockResolvedValue({
      id: "r1",
      player_text: "Salt air and rope.",
    });

    await openReveal();
    await userEvent.click(screen.getByRole("button", { name: "Reveal" }));

    await waitFor(() =>
      expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("session-1", "c1", {
        playerText: null,
        targets: ["players"],
      }),
    );
  });

  it("sends the GM's edited text and the picked surfaces", async () => {
    await renderShelf();
    shelfApi.revealShelfCard.mockResolvedValue({
      id: "r1",
      player_text: "A lantern swings over the door.",
    });

    const box = await openReveal();
    await userEvent.type(box, "A lantern swings over the door.");
    await userEvent.click(screen.getByRole("checkbox", { name: /Discord/ }));
    await userEvent.click(screen.getByRole("button", { name: "Reveal" }));

    await waitFor(() =>
      expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("session-1", "c1", {
        playerText: "A lantern swings over the door.",
        targets: ["players", "discord"],
      }),
    );
  });

  it("keeps a 422 in the modal so the GM can fix it in place", async () => {
    await renderShelf();
    const err = new Error("This card has no player-safe text yet.");
    err.status = 422;
    shelfApi.revealShelfCard.mockRejectedValue(err);

    await openReveal();
    await userEvent.click(screen.getByRole("button", { name: "Reveal" }));

    expect(
      await screen.findByText("This card has no player-safe text yet."),
    ).toBeInTheDocument();
    // Still open, so the GM can write the text and retry.
    expect(screen.getByLabelText("What the players see")).toBeInTheDocument();
  });

  it("cannot reveal with no surface selected", async () => {
    await renderShelf();
    await openReveal();
    await userEvent.click(screen.getByRole("checkbox", { name: /Players/ }));
    expect(screen.getByRole("button", { name: "Reveal" })).toBeDisabled();
  });

  it("pre-fills the box with what the table was last shown", async () => {
    await renderShelf([
      buildCard({
        ...CARDS[0],
        player_text: "Already shown to the table.",
        revealed: true,
      }),
    ]);
    const box = await openReveal();
    expect(box).toHaveValue("Already shown to the table.");
  });
});


// ── Taking a reveal back down (#389) ─────────────────────────────────────────
//
// Revealing had no inverse in the UI, so a card shown by mistake stayed on the
// players' table view for the rest of the session.

describe("SessionShelf un-reveal (#389)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const LIVE = {
    id: "r1",
    session_id: "session-1",
    shelf_card_id: "c1",
    title: "Ravenshade",
    player_text: "Salt air and rope.",
    targets: ["players"],
    revealed_at: "2026-07-27T20:00:00Z",
    revoked_at: null,
  };

  it("lists what is currently shown to the table", async () => {
    await renderShelf(CARDS, { reveals: [LIVE] });
    const strip = await screen.findByLabelText("Shown to the table");
    expect(strip).toHaveTextContent("Shown to the table (1)");
    expect(within(strip).getByText(/Ravenshade/)).toBeInTheDocument();
  });

  it("has no strip when nothing is up", async () => {
    await renderShelf();
    expect(screen.queryByLabelText("Shown to the table")).not.toBeInTheDocument();
  });

  it("takes a reveal down and drops the row", async () => {
    await renderShelf(CARDS, { reveals: [LIVE] });
    shelfApi.revokeSessionReveal.mockResolvedValue({ ...LIVE, revoked_at: "now" });

    await userEvent.click(
      await screen.findByRole("button", { name: "Un-reveal Ravenshade" }),
    );

    await waitFor(() =>
      expect(shelfApi.revokeSessionReveal).toHaveBeenCalledWith("session-1", "r1"),
    );
    await waitFor(() =>
      expect(screen.queryByLabelText("Shown to the table")).not.toBeInTheDocument(),
    );
  });

  it("keeps the row and says so when taking it down fails", async () => {
    await renderShelf(CARDS, { reveals: [LIVE] });
    shelfApi.revokeSessionReveal.mockRejectedValue(new Error("Reveal not found"));

    await userEvent.click(
      await screen.findByRole("button", { name: "Un-reveal Ravenshade" }),
    );

    expect(await screen.findByText("Reveal not found")).toBeInTheDocument();
    expect(screen.getByLabelText("Shown to the table")).toBeInTheDocument();
  });

  it("says so when the list itself could not be read", async () => {
    await renderShelf(CARDS, { revealsError: new Error("boom") });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't read what is currently shown to the table.",
    );
  });
});


// ── Tonight's notes survive a tab close mid-typing (#410) ────────────────────
//
// This field saved only on `onBlur`. Ctrl+W with focus still inside never
// fires onBlur, so everything typed since the last accidental blur was lost —
// during live play, on the app's primary at-the-table writing surface.

describe("SessionShelf tonight-notes (#410)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("saves typed notes without ever losing focus", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    shelfApi.updateShelfCard.mockResolvedValue(
      buildCard({ id: "c1", card_kind: "generation", tonight_notes: "lever" }),
    );
    await renderShelf();

    const field = screen.getAllByLabelText("Tonight's notes")[0];
    await user.type(field, "lever");

    // No blur anywhere in this test — that is the whole point.
    await vi.advanceTimersByTimeAsync(2000);

    await waitFor(() =>
      expect(shelfApi.updateShelfCard).toHaveBeenCalledWith(
        "session-1",
        "c1",
        { tonight_notes: "lever" },
      ),
    );
  });

  it("does not save on every keystroke", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    shelfApi.updateShelfCard.mockResolvedValue(buildCard({ id: "c1" }));
    await renderShelf();

    const field = screen.getAllByLabelText("Tonight's notes")[0];
    await user.type(field, "a lever in the crypt");

    // Debounced: one PATCH for the burst, not one per character.
    await vi.advanceTimersByTimeAsync(2000);
    await waitFor(() => expect(shelfApi.updateShelfCard).toHaveBeenCalledTimes(1));
  });

  it("still commits immediately on blur rather than waiting out the timer", async () => {
    const user = userEvent.setup();
    shelfApi.updateShelfCard.mockResolvedValue(buildCard({ id: "c1" }));
    await renderShelf();

    const field = screen.getAllByLabelText("Tonight's notes")[0];
    await user.type(field, "lever");
    await user.tab();

    await waitFor(() => expect(shelfApi.updateShelfCard).toHaveBeenCalled());
  });

  it("does not save when nothing changed", async () => {
    const user = userEvent.setup();
    await renderShelf([
      buildCard({
        id: "c1",
        card_kind: "generation",
        tonight_notes: "already here",
        snapshot: { kind: "generation", title: "Ravenshade", output: {} },
      }),
    ]);

    const field = screen.getAllByLabelText("Tonight's notes")[0];
    await user.click(field);
    await user.tab();

    expect(shelfApi.updateShelfCard).not.toHaveBeenCalled();
  });
});

describe("SessionShelf — a position that never reached the server (#377)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  /** Drag a card by its header and drop it. */
  function dragCard(title) {
    const header = screen.getByText(title).parentElement;
    fireEvent.pointerDown(header, { clientX: 10, clientY: 10 });
    fireEvent.pointerMove(window, { clientX: 60, clientY: 40 });
    fireEvent.pointerUp(window);
  }

  it("says the layout was not saved instead of swallowing the failure", async () => {
    await renderShelf();
    shelfApi.updateShelfCard.mockRejectedValueOnce(new Error("Server said no"));

    dragCard("Ravenshade");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/Couldn't save where you put/);
    expect(alert).toHaveTextContent("Ravenshade");
    expect(alert).toHaveTextContent("Server said no");
  });

  it("re-sends the position from the retry and clears the note when it lands", async () => {
    await renderShelf();
    shelfApi.updateShelfCard.mockRejectedValueOnce(new Error("Server said no"));

    dragCard("Ravenshade");
    await screen.findByRole("alert");
    expect(shelfApi.updateShelfCard).toHaveBeenCalledTimes(1);

    shelfApi.updateShelfCard.mockResolvedValueOnce(CARDS[0]);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(shelfApi.updateShelfCard).toHaveBeenCalledTimes(2);
    expect(shelfApi.updateShelfCard).toHaveBeenLastCalledWith(
      "session-1",
      "c1",
      expect.objectContaining({ position: expect.any(Object) }),
    );
  });
});
