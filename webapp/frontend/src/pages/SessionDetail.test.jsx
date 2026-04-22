import React from "react";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import SessionDetail from "./SessionDetail.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", display_name: "GM", is_admin: false };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "session-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../components/DateTimePicker.jsx", () => ({
  default: ({ value = "", onChange = () => {} }) => (
    <input
      aria-label="date-time-picker"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

vi.mock("../components/VotingGrid.jsx", () => ({
  default: () => <div data-testid="voting-grid" />,
}));

vi.mock("../api/campaigns.js", () => ({
  fetchMembers: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  approveAudio: vi.fn(),
  cancelSession: vi.fn(),
  completeSession: vi.fn(),
  confirmSession: vi.fn(),
  fetchAttendance: vi.fn(),
  fetchMyNotes: vi.fn(),
  generateNameOptions: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  generateLoreProposals: vi.fn(),
  retryAudio: vi.fn(),
  saveCanonicalName: vi.fn(),
  setAttendance: vi.fn(),
  updateSession: vi.fn(),
  upsertMyNote: vi.fn(),
}));

function buildSession(status, overrides = {}) {
  return {
    id: "session-1",
    campaign_id: "campaign-1",
    title: "Session One",
    description: null,
    scheduling_mode: "direct",
    status,
    confirmed_time: "2026-04-21T20:00:00Z",
    end_time: null,
    session_notes: null,
    created_by: "user-1",
    created_at: "2026-04-20T20:00:00Z",
    time_slots: [],
    recording_url: null,
    transcript: null,
    summary: null,
    canonical_names: [],
    transcript_updated_at: null,
    audio_processing_status: null,
    audio_processing_error: null,
    transcript_feedback_counts: null,
    ...overrides,
  };
}

async function renderPage(status, overrides = {}) {
  campaignsApi.fetchMembers.mockResolvedValue([
    { user_id: "user-1", role: "gm", display_name: "GM" },
  ]);
  sessionsApi.fetchSession.mockResolvedValue(buildSession(status, overrides));
  sessionsApi.fetchVotes.mockResolvedValue([]);
  sessionsApi.fetchMyNotes.mockResolvedValue([]);
  sessionsApi.fetchAttendance.mockResolvedValue([]);

  await act(async () => {
    render(
      <MemoryRouter>
        <SessionDetail />
      </MemoryRouter>
    );
  });
}

describe("SessionDetail", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", display_name: "GM", is_admin: false };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the complete control for confirmed sessions", async () => {
    await renderPage("confirmed");

    expect(await screen.findByRole("button", { name: "Complete Session" })).toBeInTheDocument();
  });

  it("hides the complete control for completed sessions", async () => {
    await renderPage("completed");

    expect(await screen.findByRole("heading", { level: 2, name: "Session One" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Complete Session" })).not.toBeInTheDocument();
  });

  it("shows a lore proposal action when session context exists", async () => {
    await renderPage("completed", { summary: "A big reveal happened." });

    expect(await screen.findByRole("button", { name: "Propose Lore Updates" })).toBeInTheDocument();
  });

  it("shows the recording dashboard entry point for in-progress sessions", async () => {
    await renderPage("in_progress");

    expect(await screen.findByRole("link", { name: "Dashboard →" })).toBeInTheDocument();
  });

  it("shows saved canonical names for the session", async () => {
    await renderPage("confirmed", {
      canonical_names: [
        { category: "place", prompt: "smuggler cove", selected_name: "Blackwake", options: [] },
      ],
    });

    expect(await screen.findByText("Name Generator")).toBeInTheDocument();
    expect(screen.getByText("Blackwake")).toBeInTheDocument();
  });
});
