import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import SessionTable from "./SessionTable.jsx";
import * as shelfApi from "../api/shelf.js";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useParams: () => ({ id: "session-1" }) };
});

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/shelf.js", () => ({
  fetchSessionReveals: vi.fn(),
}));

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
});
