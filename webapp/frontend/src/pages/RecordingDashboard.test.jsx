import React from "react";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import RecordingDashboard from "./RecordingDashboard.jsx";
import * as sessionsApi from "../api/sessions.js";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useParams: () => ({ id: "session-1" }),
  };
});

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/sessions.js", () => ({
  approveAudio: vi.fn(),
  completeSession: vi.fn(),
  fetchAttendance: vi.fn(),
  fetchRecordingLive: vi.fn(),
  fetchSession: vi.fn(),
  retryAudio: vi.fn(),
  setAttendance: vi.fn(),
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
}));

function buildSession() {
  return {
    id: "session-1",
    title: "Session One",
    audio_processing_status: null,
    summary: null,
    transcript: null,
  };
}

describe("RecordingDashboard", () => {
  beforeEach(() => {
    sessionsApi.fetchSession.mockResolvedValue(buildSession());
    sessionsApi.fetchAttendance.mockResolvedValue([]);
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "session-1",
      session_title: "Session One",
      elapsed_seconds: 42,
      speakers: [{ display_name: "Speaking Player", seconds_captured: 40 }],
      uncaptured_members: [{ display_name: "Silent Player" }],
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows voice members who are present but not captured", async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <RecordingDashboard />
        </MemoryRouter>
      );
    });

    expect(await screen.findByText("Present, not captured (1)")).toBeInTheDocument();
    expect(screen.getByText("Silent Player")).toBeInTheDocument();
    expect(screen.getByText("Speaking Player")).toBeInTheDocument();
  });
});
