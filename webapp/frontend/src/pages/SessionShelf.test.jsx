import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import SessionShelf from "./SessionShelf.jsx";
import * as shelfApi from "../api/shelf.js";
import * as sessionsApi from "../api/sessions.js";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useParams: () => ({ id: "session-1" }),
    useNavigate: () => vi.fn(),
  };
});

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  addShelfCard: vi.fn(),
  updateShelfCard: vi.fn(),
  deleteShelfCard: vi.fn(),
  pinShelfCard: vi.fn(),
  unpinShelfCard: vi.fn(),
  copyShelfFrom: vi.fn(),
  promoteShelfCard: vi.fn(),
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

async function renderShelf(cards = CARDS) {
  shelfApi.fetchShelf.mockResolvedValue(cards);
  sessionsApi.fetchSession.mockResolvedValue({ id: "session-1", campaign_id: "camp-1" });
  sessionsApi.fetchSessions.mockResolvedValue([]);
  render(
    <MemoryRouter>
      <SessionShelf />
    </MemoryRouter>,
  );
  await screen.findByText("Ravenshade");
}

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
