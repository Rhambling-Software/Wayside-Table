import React from "react";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import RecordingDashboard from "./RecordingDashboard.jsx";
import * as sessionsApi from "../api/sessions.js";

const eventSources = [];

class MockEventSource {
  constructor(url) {
    this.url = url;
    this.listeners = {};
    this.close = vi.fn();
    eventSources.push(this);
  }

  addEventListener(type, callback) {
    this.listeners[type] = callback;
  }

  emit(type, payload) {
    this.listeners[type]?.({ data: JSON.stringify(payload) });
  }
}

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
    eventSources.length = 0;
    global.EventSource = MockEventSource;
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
    delete global.EventSource;
  });

  it("shows voice members who are present but not captured", async () => {
    await act(async () => {
      render(
        <MemoryRouter>
          <RecordingDashboard />
        </MemoryRouter>
      );
    });

    expect(await screen.findByText("Present, not captured yet (1)")).toBeInTheDocument();
    expect(screen.getByText("Silent Player")).toBeInTheDocument();
    expect(screen.getByText("Speaking Player")).toBeInTheDocument();
  });

  it("applies SSE recording updates after the initial live fetch", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValueOnce({ active: false });

    await act(async () => {
      render(
        <MemoryRouter>
          <RecordingDashboard />
        </MemoryRouter>
      );
    });

    expect(await screen.findByText("No active recording")).toBeInTheDocument();
    expect(eventSources).toHaveLength(1);
    expect(eventSources[0].url).toBe("/api/sessions/session-1/record/stream");

    await act(async () => {
      eventSources[0].emit("recording", {
        active: true,
        session_id: "session-1",
        session_title: "Session One",
        elapsed_seconds: 42,
        speakers: [{ display_name: "Speaking Player", seconds_captured: 40 }],
        uncaptured_members: [{ display_name: "Silent Player" }],
      });
    });

    expect(await screen.findByText("Recording in progress")).toBeInTheDocument();
    expect(screen.getByText("Present, not captured yet (1)")).toBeInTheDocument();
  });
});
