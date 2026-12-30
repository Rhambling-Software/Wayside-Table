/**
 * The recording panel on the session page (TABLE-4, lane 5): its states as
 * drawn, Start and Stop, D123's start window, D116's "starting starts it",
 * and the words shared with Table mode's bar (`recording.js`).
 */

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RecordingPanel from "./RecordingPanel.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as roomApi from "../../api/roomRecording.js";
import { INITIAL } from "./useRoomRecorder.js";
import { RecorderContext } from "./recorderContext.js";
import { writeMark } from "./recordingMark.js";
import { ApiError } from "../../api/client.js";
import {
  behindBy,
  describe as describeLive,
  hereLine,
  opensAt,
  otherSentence,
  speech,
  startProblem,
  tracksOf,
} from "./recording.js";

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

vi.mock("../../api/sessions.js", () => ({
  completeSession: vi.fn(),
  fetchRecordingLive: vi.fn(),
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchCampaign: vi.fn() }));
vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
  deleteRoomPart: vi.fn(),
}));

const SESSION = { id: "s-14", campaign_id: "camp-1", number: 14, title: "The coast road", status: "in_progress" };
const CAMPAIGN = { id: "camp-1", name: "The Amberwake Accord", guild_id: "g-1", recording_start_window_minutes: 30 };

const LIVE = {
  active: true,
  session_id: "s-14",
  session_title: "The coast road",
  elapsed_seconds: 42 * 60,
  speakers: [
    { user_id: "1", display_name: "Dana", seconds_captured: 41 * 60, track_seconds: 42 * 60, in_channel: true },
    { user_id: "2", display_name: "Priya", seconds_captured: 28 * 60, track_seconds: 42 * 60, in_channel: true },
  ],
  uncaptured_members: [{ user_id: "5", display_name: "Ines" }],
  here: { players_present: 3, players_total: 4 },
};

function renderPanel({ session = SESSION, onChanged = vi.fn(), routed, needs } = {}) {
  render(<RecordingPanel session={session} onChanged={onChanged} routed={routed} needs={needs} />);
  return { onChanged };
}

beforeEach(() => {
  eventSources.length = 0;
  localStorage.clear();
  global.EventSource = MockEventSource;
  sessionsApi.fetchRecordingLive.mockResolvedValue(LIVE);
  campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
  roomApi.fetchRoomRecording.mockResolvedValue({ parts: [], open_seq: null, total_bytes: 0, total_seconds: 0, chunk_bytes: 100 });
});

afterEach(() => {
  vi.clearAllMocks();
  delete global.EventSource;
});

describe("while it records", () => {
  it("says so in a word, with the clock, who is speaking and who has said nothing yet", async () => {
    renderPanel();
    expect(await screen.findByText("Recording")).toBeInTheDocument();
    expect(screen.getByText(/^0:4[12]:\d\d$/)).toBeInTheDocument();
    const who = screen.getByRole("list", { name: "Who is being recorded" });
    expect(who).toHaveTextContent("Dana");
    expect(who).toHaveTextContent("41m of speech");
    expect(who).toHaveTextContent("Priya");
    expect(who).toHaveTextContent("Ines");
    expect(who).toHaveTextContent("in the channel, nothing heard yet");
    expect(screen.getByRole("button", { name: /Stop/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Start recording/ })).not.toBeInTheDocument();
  });

  it("ends the session when it stops, by default (SE-040)", async () => {
    sessionsApi.stopRecording.mockResolvedValue({ stopped: true });
    sessionsApi.completeSession.mockResolvedValue({});
    const { onChanged } = renderPanel();
    expect(screen.getByRole("switch", { name: "End the session when I stop" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(sessionsApi.completeSession).toHaveBeenCalledWith("s-14"));
    expect(sessionsApi.stopRecording).toHaveBeenCalledWith("s-14");
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("only stops, with the switch turned off", async () => {
    sessionsApi.stopRecording.mockResolvedValue({ stopped: true });
    renderPanel();
    await userEvent.click(screen.getByRole("switch", { name: "End the session when I stop" }));
    await userEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(sessionsApi.stopRecording).toHaveBeenCalled());
    expect(sessionsApi.completeSession).not.toHaveBeenCalled();
  });

  it("says nothing has been heard when nobody has spoken (SE-038)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ ...LIVE, speakers: [], uncaptured_members: [] });
    renderPanel();
    expect(await screen.findByText("No audio captured yet. The bot is waiting for speakers.")).toBeInTheDocument();
  });

  it("names a track falling behind (SE-035)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      speakers: [
        ...LIVE.speakers,
        { user_id: "3", display_name: "Marcus", seconds_captured: 1100, track_seconds: 42 * 60 - 80, in_channel: true },
      ],
    });
    renderPanel();
    expect(await screen.findByText("Marcus’s track is falling behind")).toBeInTheDocument();
    expect(screen.getByText(/About 80 seconds behind the others/)).toBeInTheDocument();
    expect(screen.getByText("behind")).toBeInTheDocument();
  });

  it("keeps the last reading when the connection drops, and says so (SE-032)", async () => {
    renderPanel();
    await screen.findByText("Recording");
    sessionsApi.fetchRecordingLive.mockRejectedValue(new ApiError("down", 502));
    await act(async () => {
      eventSources[0].onerror();
    });
    expect(await screen.findByText("Wayside Table lost the connection and is retrying")).toBeInTheDocument();
    expect(screen.getByText(/Showing the last reading, from less than 1 minute ago/)).toBeInTheDocument();
    // Still recording, as far as anyone knows.
    expect(screen.getByText("Recording")).toBeInTheDocument();
  });

  it("warns when nobody could be told the recording had started (D171)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ ...LIVE, announced_in: null });
    renderPanel();
    expect(await screen.findByText("Recording, but the bot couldn’t post the announcement")).toBeInTheDocument();
    expect(screen.getByText("Tell the table it’s being recorded.")).toBeInTheDocument();
  });

  it("warns when the audio isn't decoding (#1492)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      audio_health: { damaged: true, undecodable_ratio: 0.4 },
    });
    renderPanel();
    expect(await screen.findByText("The audio isn’t coming through clearly")).toBeInTheDocument();
    expect(screen.getByText(/run Test the bot before starting again/)).toBeInTheDocument();
  });

  it("warns when the audio can't be written to disk (#1614)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ ...LIVE, not_saving: true });
    renderPanel();
    expect(await screen.findByText("The recording isn’t being saved")).toBeInTheDocument();
    expect(describeLive(LIVE, "s-14").notSaving).toBe(false);
  });

  it("says when the bot is getting back into the voice channel (#1614)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ ...LIVE, reconnecting: true });
    renderPanel();
    expect(await screen.findByText("The bot lost the voice channel")).toBeInTheDocument();
    expect(describeLive(LIVE, "s-14").reconnecting).toBe(false);
  });

  it("says nothing about the audio when it decodes or the bot doesn't check (#1492)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      ...LIVE,
      audio_health: { damaged: false, undecodable_ratio: 0 },
    });
    renderPanel();
    await screen.findByText("Recording");
    expect(screen.queryByText(/isn’t coming through clearly/)).not.toBeInTheDocument();
    expect(describeLive(LIVE, "s-14").garbled).toBe(false);
  });

  it("says nothing about the announcement when an older bot never mentioned it (D171)", async () => {
    renderPanel();
    await screen.findByText("Recording");
    expect(screen.queryByText(/couldn’t post the announcement/)).not.toBeInTheDocument();
  });

  it("asks the page to re-read the session when the recording stops under it", async () => {
    const { onChanged } = renderPanel();
    await screen.findByText("Recording");
    await waitFor(() => expect(eventSources).toHaveLength(1));
    act(() => eventSources[0].emit("recording", { active: false }));
    expect(await screen.findByText("Not recording")).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });
});

describe("before it starts", () => {
  it("does not know until the recorder answers, and Start waits (SE-031)", async () => {
    sessionsApi.fetchRecordingLive.mockReturnValue(new Promise(() => {}));
    renderPanel();
    expect(screen.getByText("Status unknown")).toBeInTheDocument();
    expect(screen.getByText(/Wayside Table hasn’t heard from the recorder yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start recording/ })).toBeDisabled();
  });

  it("starts, and tells the page the session has moved on (D116)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    sessionsApi.startRecording.mockResolvedValue({ started: true, session: { status: "in_progress" } });
    const { onChanged } = renderPanel({ session: { ...SESSION, status: "confirmed", confirmed_time: new Date().toISOString() } });
    expect(await screen.findByText("Not recording")).toBeInTheDocument();
    expect(screen.getByText(/Join a voice channel in Discord first/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: /Start recording/ })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: /Start recording/ }));
    await waitFor(() => expect(sessionsApi.startRecording).toHaveBeenCalledWith("s-14"));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ started: true })));
  });

  it("holds Start until the start window opens, and says when (D123)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    const later = new Date(Date.now() + 3 * 3600_000);
    renderPanel({ session: { ...SESSION, status: "confirmed", confirmed_time: later.toISOString() } });
    // The campaign's window arrives after the first draw, and the button is
    // redrawn with its reason beside it: ask for it afresh each time.
    const start = () => screen.getByRole("button", { name: /Start recording/ });
    await waitFor(() => expect(start()).toHaveAttribute("aria-disabled", "true"));
    expect(screen.getByText(/^Recording opens at /)).toBeInTheDocument();
    expect(start()).toHaveAccessibleDescription(/Recording opens at/);
    // No `routed` given: the D149 link is simply absent, not a crash.
    expect(screen.queryByRole("link", { name: /Test the bot/ })).not.toBeInTheDocument();
  });

  it("offers Test the bot while the window is shut (D149, D222)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    const later = new Date(Date.now() + 3 * 3600_000);
    const routed = vi.fn((href) => ({ href, onClick: vi.fn() }));
    renderPanel({
      session: { ...SESSION, status: "confirmed", confirmed_time: later.toISOString() },
      routed,
    });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Start recording/ })).toHaveAttribute("aria-disabled", "true"),
    );
    const link = screen.getByRole("link", { name: /Test the bot/ });
    expect(link).toHaveAttribute("href", "/campaigns/camp-1/settings/recording#testbot");
  });

  it("shows the server's sentence when a start is refused anyway", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    sessionsApi.startRecording.mockRejectedValue(
      new ApiError("Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT.", 409, {
        detail: "x",
        opens_at: "2026-09-26T23:30:00Z",
      }),
    );
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: /Start recording/ }));
    expect(await screen.findByText("The bot didn’t start recording")).toBeInTheDocument();
    expect(screen.getByText("Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT.")).toBeInTheDocument();
    // A refusal is not something another press would change.
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("says the bot did not answer, with Try again (SE-039)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    sessionsApi.startRecording.mockRejectedValue(new ApiError("Wayside Table couldn't reach the bot. Check that the bot is running.", 503));
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: /Start recording/ }));
    expect(await screen.findByText("The bot didn’t answer. Nothing is being recorded.")).toBeInTheDocument();
    sessionsApi.startRecording.mockResolvedValue({ started: true });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sessionsApi.startRecording).toHaveBeenCalledTimes(2));
  });

  it("names the other session the bot is busy with, and holds Start (SE-033)", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({
      active: true,
      session_id: "s-other",
      session_title: "Hollow & Ash",
      other: { number: 9, title: "Hollow & Ash", campaign_name: "The Lantern Road", owner_name: "Tomás" },
    });
    renderPanel({ session: { ...SESSION, status: "confirmed", confirmed_time: new Date().toISOString() } });
    expect(await screen.findByText("The bot is recording Session 9 for Tomás’s campaign")).toBeInTheDocument();
    expect(screen.getByText("The bot can record only 1 session at a time.")).toBeInTheDocument();
    expect(screen.getByText("Not recording")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start recording/ })).toBeDisabled();
  });

  it("says why Discord is off when there is no Discord server, and offers the other two", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    campaignsApi.fetchCampaign.mockResolvedValue({ ...CAMPAIGN, guild_id: null });
    renderPanel();
    expect(await screen.findByText("No Discord server is set up for this campaign.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Discord voice/ })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /This device’s microphone/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /A recording you already have/ })).toBeEnabled();
    expect(screen.queryByText(/Join a voice channel/)).not.toBeInTheDocument();
  });
});

describe("recording the room (#1541)", () => {
  beforeEach(() => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
  });

  it("asks where to record from, with Discord chosen when the campaign has a server", async () => {
    renderPanel();
    expect(await screen.findByRole("group", { name: "Record from" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Discord voice/ })).toBeChecked();
    expect(screen.getByText("Join a voice channel in Discord first; the bot follows you in.", { exact: false })).toBeInTheDocument();
  });

  it("switches to the file's panel and refuses a file that is not audio, before sending anything", async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole("radio", { name: /A recording you already have/ }));
    expect(screen.getByRole("button", { name: /Choose a file/ })).toBeInTheDocument();
    const user = userEvent.setup({ applyAccept: false });
    await user.upload(screen.getByLabelText("Choose a recording"), new File(["x"], "notes.pdf", { type: "application/pdf" }));
    expect(await screen.findByText("Wayside Table can’t use this file")).toBeInTheDocument();
    expect(screen.getByText("notes.pdf isn’t audio. Choose an .mp3, .m4a, .wav or .opus file.")).toBeInTheDocument();
    expect(roomApi.createRoomPart).not.toHaveBeenCalled();
  });

  it("says where a recording on this device stopped, and lets the GM end it there", async () => {
    roomApi.fetchRoomRecording.mockResolvedValue({
      parts: [{ seq: 1, kind: "mic", bytes_received: 5000, closed_at: null }],
      open_seq: 1,
      total_seconds: 4360,
      chunk_bytes: 100,
    });
    roomApi.closeRoomPart.mockResolvedValue({});
    roomApi.finishRoomRecording.mockResolvedValue({ status: "processing" });
    writeMark("s-14", 1, false);
    const { onChanged } = renderPanel();
    expect(await screen.findByText("The recording on this device stopped at 1:12:40")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Record the rest/ })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Record from" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "End the recording here" }));
    await waitFor(() => expect(roomApi.finishRoomRecording).toHaveBeenCalledWith("s-14", { endSession: true }));
    expect(roomApi.closeRoomPart).toHaveBeenCalledWith("s-14", 1);
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  const OPEN = {
    parts: [{ seq: 1, kind: "mic", bytes_received: 5000, closed_at: null }],
    open_seq: 1,
    total_seconds: 4360,
    chunk_bytes: 100,
  };

  it("says a recording is running on another device, and offers only to take it over (#1728)", async () => {
    roomApi.fetchRoomRecording.mockResolvedValue({ ...OPEN, live: true });
    renderPanel();
    expect(await screen.findByText("Recording on another device")).toBeInTheDocument();
    expect(screen.getByText("Taking over stops the other device")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take over" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "End the recording here" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Record the rest/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/stopped at/)).not.toBeInTheDocument();
  });

  it("knows another tab of this browser from another device", async () => {
    writeMark("s-14", 1, true);
    roomApi.fetchRoomRecording.mockResolvedValue({ ...OPEN, live: true });
    renderPanel();
    expect(await screen.findByText("Recording in another tab")).toBeInTheDocument();
    expect(screen.getByText("Taking over stops the other tab")).toBeInTheDocument();
  });

  it("doesn't call it this device's when another one went quiet", async () => {
    roomApi.fetchRoomRecording.mockResolvedValue({ ...OPEN, live: false });
    renderPanel();
    expect(await screen.findByText("The recording stopped at 1:12:40")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Record the rest/ })).toBeInTheDocument();
  });

  /* One device, one microphone (#1726). */
  const onDevice = (view, session = SESSION) => {
    const engine = { view: { ...INITIAL, ...view }, start: vi.fn(), stop: vi.fn(), retry: vi.fn(), attach: () => () => {} };
    const routed = (href) => ({ href });
    render(
      <RecorderContext.Provider value={engine}>
        <RecordingPanel session={session} onChanged={vi.fn()} routed={routed} />
      </RecorderContext.Provider>,
    );
    return engine;
  };

  it.each([
    ["The microphone is muted", { status: "recording", muted: true }],
    ["Wayside Table can’t reach the server", { status: "stopping", offline: true }],
  ])("says %s", async (words, view) => {
    onDevice({ sessionId: "s-14", ...view });
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it("offers Try again for a piece refused while it still records", async () => {
    const engine = onDevice({ sessionId: "s-14", status: "recording", problem: { title: "Wayside Table can’t save it", text: "The disk is full." } });
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(engine.retry).toHaveBeenCalled();
  });

  it("offers no second recording while this device records another session, and leads to it", async () => {
    onDevice({ sessionId: "s-13", label: "Session 13", status: "recording" });
    await userEvent.click(await screen.findByRole("radio", { name: /This device’s microphone/ }));
    expect(screen.getByText("This device is recording Session 13")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Start recording/ })).not.toBeInTheDocument();
    expect(screen.getByText("Open the recording").closest("a")).toHaveAttribute("href", "/sessions/s-13#recording");
  });

  it("takes up a recording that ran on while the page was away", async () => {
    const engine = onDevice({ sessionId: "s-14", label: "Session 14", status: "recording", elapsed: 90, sentSeconds: 85 });
    expect(await screen.findByText(/You can use its other pages, and the screen stays on/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Stop/ }));
    expect(engine.stop).toHaveBeenCalled();
  });

  it("says the recording is sent once it has been finished", async () => {
    renderPanel({ session: { ...SESSION, recording_source: "room", audio_processing_status: "processing" } });
    expect(await screen.findByText("The recording is sent")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Record from" })).not.toBeInTheDocument();
  });

  it("says the browser blocked the microphone", async () => {
    Object.defineProperty(globalThis.navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn().mockRejectedValue(Object.assign(new Error("no"), { name: "NotAllowedError" })) },
    });
    vi.stubGlobal("MediaRecorder", class { static isTypeSupported() { return true; } });
    renderPanel();
    await userEvent.click(await screen.findByRole("radio", { name: /This device’s microphone/ }));
    await userEvent.click(screen.getByRole("button", { name: /Start recording/ }));
    expect(await screen.findByText("The browser blocked the microphone")).toBeInTheDocument();
    // The other ways to record are still there to choose (#1820).
    await userEvent.click(screen.getByRole("radio", { name: /file/i }));
    expect(screen.queryByText("The browser blocked the microphone")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Choose a recording")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

describe("the words (recording.js)", () => {
  it("names the other session as well as the server could", () => {
    expect(otherSentence({ number: 9, owner_name: "Tomás" })).toBe("The bot is recording Session 9 for Tomás’s campaign");
    expect(otherSentence({ title: "Hollow & Ash" })).toBe("The bot is recording Hollow & Ash");
    expect(otherSentence({ number: 13, campaign_name: "Amber", owner_name: "Dana" }, "Amber")).toBe(
      "The bot is recording Session 13 of this campaign",
    );
    expect(otherSentence(null)).toBe("The bot is recording another session");
  });

  it("says who is here only when the server did (D120)", () => {
    expect(hereLine({ players_present: 4, players_total: 5 })).toBe("4 of 5 here");
    expect(hereLine(null)).toBeNull();
    expect(hereLine({ players_present: 0, players_total: 0 })).toBeNull();
  });

  it("works out when the start window opens (D123)", () => {
    const now = Date.parse("2026-09-26T20:00:00Z");
    const s = { status: "confirmed", confirmed_time: "2026-09-27T00:00:00Z" };
    expect(opensAt(s, { recording_start_window_minutes: 30 }, now)).toBe(Date.parse("2026-09-26T23:30:00Z"));
    expect(opensAt(s, { recording_start_window_minutes: 1440 }, now)).toBeNull();
    expect(opensAt({ ...s, status: "in_progress" }, {}, now)).toBeNull();
    // Without the campaign nothing is held on a guess.
    expect(opensAt(s, null, now)).toBeNull();
  });

  it("reads a reading", () => {
    const r = describeLive(LIVE, "s-14", 1_000_000);
    expect(r.isLive).toBe(true);
    expect(r.since).toBe(1_000_000 - 42 * 60 * 1000);
    expect(describeLive(null, "s-14").known).toBe(false);
    expect(describeLive({ active: true, session_id: "x" }, "s-14").other).toEqual({ title: null });
  });

  it("never reads a test of the bot as this session (D124)", () => {
    const test = {
      active: true,
      test_id: "t-1",
      elapsed_seconds: 12,
      speakers: [{ user_id: "1", display_name: "Dana", seconds_captured: 9 }],
      other: { test: { started_by: "Dana", campaign_name: "The Amberwake Accord" } },
    };
    const r = describeLive(test, "s-14", 1_000_000);
    expect(r.isLive).toBe(false);
    expect(r.speakers).toEqual([]);
    expect(otherSentence(r.other)).toBe("Dana is testing the bot for The Amberwake Accord");
    expect(otherSentence(r.other, "The Amberwake Accord")).toBe("Dana is testing the bot for this campaign");
    expect(otherSentence({ test: {} })).toBe("Someone is testing the bot");
  });

  it("knows the announcement failed only when the bot says so plainly (D171)", () => {
    expect(describeLive({ ...LIVE, announced_in: null }, "s-14").unannounced).toBe(true);
    expect(describeLive({ ...LIVE, announced_in: "voice_chat" }, "s-14").unannounced).toBe(false);
    // No key at all — an older bot, which said nothing about this either way.
    expect(describeLive(LIVE, "s-14").unannounced).toBe(false);
  });

  it("says amounts in words", () => {
    expect(speech(41 * 60 + 5)).toBe("41m of speech");
    expect(speech(40)).toBe("40s of speech");
    expect(speech(3700)).toBe("1h 01m of speech");
    expect(behindBy(42)).toBe("40 seconds");
    expect(behindBy(200)).toBe("3 minutes");
    expect(tracksOf([{ display_name: "Marcus" }, { display_name: "Ines" }])).toBe("Marcus’s and Ines’s tracks");
    expect(startProblem(new TypeError("fetch failed")).text).toMatch(/This page couldn’t reach Wayside Table/);
  });
});

describe("when recording can't be used now (#1857)", () => {
  const needs = { title: "Recording needs something", text: "Ask Dana.", action: null };

  it("grays out Start and always says why", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ status: "idle" });
    renderPanel({ needs });
    expect(await screen.findByText(/Recording needs something\. Ask Dana\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start recording" })).toBeDisabled();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("lets one that has begun go on and be stopped", async () => {
    renderPanel({ needs });
    expect(await screen.findByRole("button", { name: /Stop/ })).toBeEnabled();
    expect(screen.queryByText(/Recording needs something/)).toBeNull();
  });
});
