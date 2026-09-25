/**
 * RecordingPanel — the live half of the old Recording Dashboard, now a panel on
 * the session page (#386).
 *
 * Most of what is here moved from `pages/RecordingDashboard.test.jsx` with the
 * behaviour it covers: the SSE stream and its fallback read, the three-state
 * connection machine (#377), per-speaker capture and "Present, not captured
 * yet". Two of that file's cases did not move: the "Processing…" clock (#381),
 * which is the audio pipeline's and is covered where that lives, the session
 * page's recording state (`pages/session/TranscriptState.test.jsx`); and the
 * attendance roster, which the session page already owns and which now has
 * one label rather than two.
 */

import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import RecordingPanel from "./RecordingPanel.jsx";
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

vi.mock("../api/sessions.js", () => ({
  completeSession: vi.fn(),
  fetchRecordingLive: vi.fn(),
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
}));

const SESSION = { id: "session-1", campaign_id: "campaign-1", title: "Session One", status: "confirmed" };
const CAMPAIGN = { id: "campaign-1", guild_id: "guild-1" };

const LIVE = {
  active: true,
  session_id: "session-1",
  session_title: "Session One",
  elapsed_seconds: 42,
  speakers: [{ user_id: "1", display_name: "Speaking Player", seconds_captured: 40 }],
  uncaptured_members: [{ user_id: "2", display_name: "Silent Player" }],
};

async function renderPanel({ session = SESSION, isGm = true, campaign = CAMPAIGN, onSessionChange } = {}) {
  await act(async () => {
    render(
      <MemoryRouter>
        <RecordingPanel
          session={session}
          isGm={isGm}
          campaign={campaign}
          onSessionChange={onSessionChange}
        />
      </MemoryRouter>
    );
  });
}

beforeEach(() => {
  eventSources.length = 0;
  global.EventSource = MockEventSource;
  sessionsApi.fetchRecordingLive.mockResolvedValue(LIVE);
});

afterEach(() => {
  vi.clearAllMocks();
  delete global.EventSource;
});

describe("RecordingPanel", () => {
  it("shows the elapsed clock, who is captured, and who is present but not", async () => {
    await renderPanel();

    expect(await screen.findByText("Recording in progress")).toBeInTheDocument();
    expect(screen.getByText("00:42")).toBeInTheDocument();
    expect(screen.getByText("Speakers (1)")).toBeInTheDocument();
    expect(screen.getByText("Speaking Player")).toBeInTheDocument();
    expect(screen.getByText("00:40 captured")).toBeInTheDocument();
    expect(screen.getByText("Present, not captured yet (1)")).toBeInTheDocument();
    expect(screen.getByText("Silent Player")).toBeInTheDocument();
  });

  it("applies SSE recording updates after the initial live fetch", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValueOnce({ active: false });

    await renderPanel();

    expect(await screen.findByText("No active recording")).toBeInTheDocument();
    expect(eventSources).toHaveLength(1);
    expect(eventSources[0].url).toBe("/api/sessions/session-1/record/stream");

    await act(async () => {
      eventSources[0].emit("recording", LIVE);
    });

    expect(await screen.findByText("Recording in progress")).toBeInTheDocument();
    expect(screen.getByText("Present, not captured yet (1)")).toBeInTheDocument();
  });

  it("says nothing has been captured yet when the bot is in an empty channel", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      speakers: [],
      uncaptured_members: [],
    });

    await renderPanel();

    expect(
      await screen.findByText("No audio captured yet — waiting for speakers.")
    ).toBeInTheDocument();
  });

  // The live capture tripwire (#327): every track is padded against one session
  // clock, so a track that falls behind elapsed time is the shape of the bug
  // #320 fixed coming back.
  it("warns when a speaker's track falls behind the session clock", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      elapsed_seconds: 600,
      speakers: [
        { user_id: "1", display_name: "Speaking Player", seconds_captured: 300, track_seconds: 200 },
      ],
    });

    await renderPanel();

    expect(
      await screen.findByText(/Recording timeline is falling behind\./)
    ).toBeInTheDocument();
  });

  it("renders nothing for a player", async () => {
    const { container } = render(
      <MemoryRouter>
        <RecordingPanel session={SESSION} isGm={false} campaign={CAMPAIGN} />
      </MemoryRouter>
    );

    expect(container).toBeEmptyDOMElement();
    expect(sessionsApi.fetchRecordingLive).not.toHaveBeenCalled();
  });
});

// ── Reachable before a session has a date (#386) ─────────────────────────────
//
// The old page's entry link only appeared once a session left `proposed`, so a
// GM could not test the recording before committing to a time. The backend has
// never had a status rule on `/record/start` — only a GM check — so there was
// nothing to hide behind.
describe("RecordingPanel — a session with no confirmed time", () => {
  it("offers the controls on a proposed session", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });

    await renderPanel({ session: { ...SESSION, status: "proposed" } });

    const start = await screen.findByRole("button", { name: "▶ Start Recording" });
    expect(start).toBeEnabled();
    expect(
      screen.getByText(/This session has no confirmed time yet\./)
    ).toBeInTheDocument();
  });

  it("starts a recording on a proposed session", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    sessionsApi.startRecording.mockResolvedValue({ started: true });

    await renderPanel({ session: { ...SESSION, status: "proposed" } });

    await userEvent.click(screen.getByRole("button", { name: "▶ Start Recording" }));

    expect(sessionsApi.startRecording).toHaveBeenCalledWith("session-1");
  });
});

// ── Saying why, instead of hiding the button ─────────────────────────────────
describe("RecordingPanel — when a recording cannot be started", () => {
  it("disables Start and says so when the campaign has no Discord server", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });

    await renderPanel({ campaign: { id: "campaign-1", guild_id: null } });

    expect(await screen.findByRole("button", { name: "▶ Start Recording" })).toBeDisabled();
    expect(
      screen.getByText(/not connected to a Discord server/)
    ).toBeInTheDocument();
  });

  it("leaves Start alone when the campaign could not be loaded", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });

    // "We don't know" is not "there is no server" — nothing is disabled on a
    // guess.
    await renderPanel({ campaign: null });

    expect(await screen.findByRole("button", { name: "▶ Start Recording" })).toBeEnabled();
  });

  // The live status is per Discord guild, not per session. On a page a GM
  // opened deliberately that distinction did not matter; on every session page
  // of a campaign it does, or tonight's recording lights up last March's
  // session as "Recording in progress".
  it("does not claim a recording of another session as this one", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      session_id: "session-2",
      session_title: "Some Other Night",
    });

    await renderPanel();

    expect(await screen.findByText("No active recording")).toBeInTheDocument();
    expect(screen.getByText(/The bot is recording Some Other Night\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "▶ Start Recording" })).toBeDisabled();
    expect(screen.queryByText("Speaking Player")).not.toBeInTheDocument();
  });
});

// ── Stopping ────────────────────────────────────────────────────────────────
describe("RecordingPanel — stopping", () => {
  it("stops the recording and leaves the session running by default", async () => {
    sessionsApi.stopRecording.mockResolvedValue({ stopped: true });
    const onSessionChange = vi.fn();

    await renderPanel({ onSessionChange });

    await act(async () => {
      await userEvent.click(screen.getByRole("button", { name: "⏹ Stop Recording" }));
    });

    expect(sessionsApi.stopRecording).toHaveBeenCalledWith("session-1");
    expect(sessionsApi.completeSession).not.toHaveBeenCalled();
    expect(onSessionChange).toHaveBeenCalled();
  });

  it("ends the session too when asked to", async () => {
    sessionsApi.stopRecording.mockResolvedValue({ stopped: true });
    sessionsApi.completeSession.mockResolvedValue({ ...SESSION, status: "completed" });

    await renderPanel();

    await act(async () => {
      await userEvent.click(
        screen.getByLabelText("End session when stopping recording")
      );
      await userEvent.click(screen.getByRole("button", { name: "⏹ Stop Recording" }));
    });

    expect(sessionsApi.completeSession).toHaveBeenCalledWith("session-1");
  });

  it("says what went wrong when the bot refuses", async () => {
    sessionsApi.stopRecording.mockRejectedValue(new Error("No active recording."));

    await renderPanel();

    await act(async () => {
      await userEvent.click(screen.getByRole("button", { name: "⏹ Stop Recording" }));
    });

    expect(screen.getByText("No active recording.")).toBeInTheDocument();
  });
});

// ── A failed read is not "not recording" (#377) ──────────────────────────────
//
// The worst of the swallowed failures: `fetchRecordingLive` rejecting used to
// set `{ active: false }`, so a dropped connection mid-session redrew the panel
// as idle, with a Start button, while the bot was still recording.
describe("RecordingPanel — losing the connection mid-session (#377)", () => {
  /** The stream drops, and the fallback read fails too. */
  async function dropConnection() {
    sessionsApi.fetchRecordingLive.mockRejectedValueOnce(new Error("network down"));
    await act(async () => {
      eventSources[eventSources.length - 1].onerror();
    });
  }

  it("keeps the last known live state and says the connection is lost", async () => {
    await renderPanel();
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
    await renderPanel();
    await screen.findByText("Recording in progress");

    await dropConnection();

    expect(screen.getByRole("status")).toHaveTextContent(
      /Showing the last reading, from .* ago\./
    );
  });

  it("clears the indicator as soon as a read succeeds again", async () => {
    await renderPanel();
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

    await renderPanel();

    expect(await screen.findByText("Recording status unknown")).toBeInTheDocument();
    expect(screen.getByText("Unknown")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Nothing has been heard from the recorder yet."
    );
    expect(screen.queryByText("No active recording")).not.toBeInTheDocument();
  });
});
