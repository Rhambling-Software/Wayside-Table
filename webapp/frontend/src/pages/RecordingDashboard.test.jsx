import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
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

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useParams: () => ({ id: "session-1" }),
  };
});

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

  it("puts a clock and a typical duration on 'Processing…' (#381)", async () => {
    // "Processing…" with no clock is indistinguishable from a hang, which is
    // what sends a GM to Retry and puts a second job in the queue.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-09-05T12:00:00Z"));
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    sessionsApi.fetchSession.mockResolvedValue({
      ...buildSession(),
      audio_processing_status: "processing",
      updated_at: "2026-09-05T11:57:00Z",
    });

    await act(async () => {
      render(
        <MemoryRouter>
          <RecordingDashboard />
        </MemoryRouter>
      );
    });

    const timer = screen.getByTestId("elapsed-timer");
    expect(timer).toHaveTextContent("Elapsed 3m 00s");
    expect(timer).toHaveTextContent("usually 2–5 minutes for a 3-hour session");

    vi.useRealTimers();
  });
});

// ── A failed read is not "not recording" (#377) ──────────────────────────────
//
// The worst of the swallowed failures: `fetchRecordingLive` rejecting used to
// set `{ active: false }`, so a dropped connection mid-session redrew the page
// as idle, with a Start button, while the bot was still recording.
describe("RecordingDashboard — losing the connection mid-session (#377)", () => {
  const LIVE = {
    active: true,
    session_id: "session-1",
    session_title: "Session One",
    elapsed_seconds: 42,
    speakers: [{ display_name: "Speaking Player", seconds_captured: 40 }],
    uncaptured_members: [],
  };

  beforeEach(() => {
    eventSources.length = 0;
    global.EventSource = MockEventSource;
    sessionsApi.fetchSession.mockResolvedValue(buildSession());
    sessionsApi.fetchAttendance.mockResolvedValue([]);
    sessionsApi.fetchRecordingLive.mockResolvedValue(LIVE);
  });

  afterEach(() => {
    vi.clearAllMocks();
    delete global.EventSource;
  });

  async function renderPage() {
    await act(async () => {
      render(
        <MemoryRouter>
          <RecordingDashboard />
        </MemoryRouter>
      );
    });
  }

  /** The stream drops, and the fallback read fails too. */
  async function dropConnection() {
    sessionsApi.fetchRecordingLive.mockRejectedValueOnce(new Error("network down"));
    await act(async () => {
      eventSources[eventSources.length - 1].onerror();
    });
  }

  it("keeps the last known live state and says the connection is lost", async () => {
    await renderPage();
    expect(await screen.findByText("Recording in progress")).toBeInTheDocument();

    await dropConnection();

    expect(screen.getByRole("status")).toHaveTextContent("Connection lost, retrying…");
    // The recording is still on screen, exactly as last read.
    expect(screen.getByText("Recording in progress")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText("Speaking Player")).toBeInTheDocument();
    // And emphatically not the thing that invites a second capture.
    expect(screen.queryByText("No active recording")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Start Recording/ })
    ).not.toBeInTheDocument();
  });

  it("says how stale the reading it is showing has become", async () => {
    await renderPage();
    await screen.findByText("Recording in progress");

    await dropConnection();

    expect(screen.getByRole("status")).toHaveTextContent(/Showing the last reading, from .* ago\./);
  });

  it("clears the indicator as soon as a read succeeds again", async () => {
    await renderPage();
    await dropConnection();
    expect(screen.getByRole("status")).toBeInTheDocument();

    await act(async () => {
      eventSources[eventSources.length - 1].emit("recording", { ...LIVE, elapsed_seconds: 99 });
    });

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByText("Recording in progress")).toBeInTheDocument();
  });

  it("says the state is unknown when it has never been read", async () => {
    sessionsApi.fetchRecordingLive.mockRejectedValue(new Error("network down"));
    await renderPage();

    expect(await screen.findByText("Recording status unknown")).toBeInTheDocument();
    expect(screen.getByText("Unknown")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Nothing has been heard from the recorder yet."
    );
    expect(screen.queryByText("No active recording")).not.toBeInTheDocument();
  });
});
