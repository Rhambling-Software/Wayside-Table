/**
 * What a real-browser test of room recording found on dev (#1541): the words
 * for short times and short voices, an upload offered on a played session, an
 * upload that ends the evening, and a microphone the rest of the app can see.
 */

import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/roomRecording.js";
import { LiveBar } from "../../ui/LiveBar/index.jsx";
import { checklistRows } from "./checklist.js";
import { transcriptState } from "./read.js";
import { leftWords, uploadLine, waitingLine } from "./roomRecording.js";
import { talkTime } from "./voices.js";
import { micIsOpen } from "./useMicRecording.js";
import { INITIAL } from "./useRoomRecorder.js";
import { RecorderContext } from "./recorderContext.js";
import { useFileUpload } from "./useFileUpload.js";
import { RecWord } from "./RecWord.jsx";
import RecordingSection from "./RecordingSection.jsx";
import RecordingUpload, { canAddRecording } from "./RecordingUpload.jsx";
import ReviewVoices from "./ReviewVoices.jsx";

vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
  cancelRoomRecording: vi.fn(),
  fetchVoices: vi.fn(),
  saveVoices: vi.fn(),
  writeSummaryFromVoices: vi.fn(),
  fetchVoiceSegments: vi.fn(),
  nameSegment: vi.fn(),
  voiceClipUrl: (s, n, i) => `/clips/${s}/${n}/${i}`,
}));

let busy = false;
vi.mock("./RecordingPanel.jsx", async () => {
  const React = await import("react");
  return {
    default: function Panel({ onRoomBusy }) {
      React.useEffect(() => onRoomBusy?.(busy), [onRoomBusy]);
      return <div>panel</div>;
    },
  };
});

const file = (name, bytes) => new File([new Uint8Array(bytes)], name, { type: "audio/mp4" });

beforeEach(() => {
  vi.clearAllMocks();
  busy = false;
  api.fetchRoomRecording.mockResolvedValue({ open_seq: null, chunk_bytes: 10, parts: [] });
  api.createRoomPart.mockResolvedValue({ seq: 1 });
  api.closeRoomPart.mockResolvedValue({});
  api.finishRoomRecording.mockResolvedValue({ status: "processing" });
  let got = 0;
  api.putRoomPart.mockImplementation(async (_s, _q, blob) => ({ bytes_received: (got += blob.size) }));
});

describe("talk time", () => {
  it("is in seconds under a minute, minutes after, and hours and minutes for long", () => {
    expect(talkTime(4)).toBe("4 s");
    expect(talkTime(37)).toBe("37 s");
    expect(talkTime(0)).toBe("0 s");
    expect(talkTime(60)).toBe("1 m");
    expect(talkTime(2040)).toBe("34 m");
    expect(talkTime(4680)).toBe("1 h 18 m");
  });
});

describe("what is left to send, and what waits on the device", () => {
  it("counts seconds under a minute, with the right plural", () => {
    expect(leftWords(2)).toBe("2 seconds");
    expect(leftWords(0.4)).toBe("1 second");
    expect(leftWords(59)).toBe("59 seconds");
    expect(leftWords(60)).toBe("1 minute");
    expect(leftWords(61)).toBe("2 minutes");
    expect(uploadLine(1048576, 2 * 1048576, 1048576 / 2)).toBe("1 of 2 MB · 2 seconds left");
    expect(waitingLine(100, 112)).toBe("Sent up to 0:01:40. 12 seconds are waiting on this device.");
    expect(waitingLine(100, 101)).toBe("Sent up to 0:01:40. 1 second is waiting on this device.");
    expect(waitingLine(0, 60)).toBe("Sent up to 0:00:00. 1 minute is waiting on this device.");
    expect(waitingLine(0, 660)).toBe("Sent up to 0:00:00. 11 minutes are waiting on this device.");
  });
});

describe("writing the summary", () => {
  const named = {
    id: "s-1",
    recording_source: "room",
    audio_processing_status: "processing",
    voices_named_at: "2026-12-15T07:00:00Z",
    summary: "",
  };
  it("is said once the voices are named, in the state and the checklist", () => {
    const state = transcriptState(named, { isGm: true, members: [], now: Date.now() });
    expect(state.busy.text).toBe("Writing the summary");
    expect(checklistRows(named, { now: Date.now() }).find((r) => r.id === "summary").note).toBe("Writing the summary");
  });
  it("is still transcribing before that", () => {
    const s = { ...named, voices_named_at: null };
    expect(transcriptState(s, { isGm: true, members: [], now: Date.now() }).busy.text).toBe(
      "Transcribing and summarizing",
    );
    expect(checklistRows(s, { now: Date.now() }).find((r) => r.id === "summary").note).toBe(
      "Transcribing and summarizing",
    );
  });
});

describe("a voice too short for a clip", () => {
  it("says so, and a voice with clips does not", async () => {
    const voice = (number, clips) => ({
      number,
      seconds: 5,
      turns: 1,
      may_be_several: false,
      clips,
      assignment: null,
      user_id: null,
    });
    api.fetchVoices.mockResolvedValue({
      voices: [voice(1, []), voice(2, [{ start: 1, end: 2, text: "x" }])],
      named_at: null,
      can_write: true,
    });
    const session = { id: "s-1", recording_source: "room", audio_processing_status: "ready", transcript: "x", summary: "" };
    render(<ReviewVoices session={session} members={[]} onChanged={vi.fn()} />);
    expect(await screen.findByText("Voice 1")).toBeInTheDocument();
    expect(screen.getAllByText("Too short for a clip.")).toHaveLength(1);
    expect(screen.getByText("Voice 1").closest("li")).toHaveTextContent("5 s of talking");
  });
});

describe("a recording you already have, on a played session", () => {
  const played = { id: "s-9", status: "completed", transcript: null };
  it("is offered only when played with nothing recorded and no transcript", () => {
    expect(canAddRecording(played)).toBe(true);
    expect(canAddRecording({ ...played, status: "confirmed" })).toBe(false);
    expect(canAddRecording({ ...played, transcript: "[0:00:01] Dana: hi" })).toBe(false);
    expect(canAddRecording({ ...played, audio_processing_status: "processing" })).toBe(false);
    expect(canAddRecording({ ...played, recording_source: "room" })).toBe(false);
  });

  it("offers a file and nothing else, and leaves the session as it was", async () => {
    render(<RecordingUpload session={played} onChanged={vi.fn()} />);
    expect(screen.getByText("A recording you already have")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Choose a file/ })).toBeInTheDocument();
    expect(screen.queryByText(/microphone/i)).toBeNull();
    expect(screen.queryByText(/Discord/)).toBeNull();
    await waitFor(() => expect(api.fetchRoomRecording).toHaveBeenCalled());
  });
});

describe("a session marked played while this device records it (#1726)", () => {
  it("keeps the recording's Stop, and doesn't offer a file", () => {
    api.fetchRoomRecording.mockResolvedValue({ open_seq: 1, total_seconds: 60, parts: [{ seq: 1, kind: "mic" }] });
    const engine = {
      view: { ...INITIAL, sessionId: "s-1", status: "recording", elapsed: 60, sentSeconds: 55 },
      start: vi.fn(),
      stop: vi.fn(),
      retry: vi.fn(),
      attach: () => () => {},
    };
    render(
      <RecorderContext.Provider value={engine}>
        <RecordingUpload session={{ id: "s-1", number: 1, status: "completed" }} />
      </RecorderContext.Provider>,
    );
    expect(screen.getByRole("button", { name: /Stop/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Choose/ })).not.toBeInTheDocument();
  });
});

describe("a file's finish", () => {
  const up = async (options) => {
    const { result } = renderHook(() => useFileUpload("s-1", options));
    await act(async () => result.current.choose(file("night.m4a", 5)));
  };
  it("ends the session when the session is confirmed or in progress", async () => {
    await up({ endSession: true });
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: true });
  });
  it("leaves a played session as it is", async () => {
    await up({ endSession: false });
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: false });
  });
});

describe("Not recorded yet", () => {
  const session = { id: "s-1", status: "in_progress" };
  const routed = () => ({ href: "/x" });
  it("is said when nothing is happening", async () => {
    render(<RecordingSection session={session} routed={routed} />);
    expect(screen.getByText("Not recorded yet.")).toBeInTheDocument();
    expect(screen.getByText(/Open the table/)).toBeInTheDocument();
  });
  it("is not said over a microphone recording or an upload", async () => {
    busy = true;
    render(<RecordingSection session={session} routed={routed} />);
    await waitFor(() => expect(screen.queryByText("Not recorded yet.")).toBeNull());
    expect(screen.queryByText(/Open the table/)).toBeNull();
  });
});

describe("a microphone, seen from the table and the live bar", () => {
  it("is an open mic part", () => {
    expect(micIsOpen({ open_seq: 2, parts: [{ seq: 1, kind: "file" }, { seq: 2, kind: "mic" }] })).toBe(true);
    expect(micIsOpen({ open_seq: 1, parts: [{ seq: 1, kind: "file" }] })).toBe(false);
    expect(micIsOpen({ open_seq: null, parts: [{ seq: 1, kind: "mic" }] })).toBe(false);
    expect(micIsOpen(null)).toBe(false);
  });
  it("is said by the table's bar instead of 'Not recording'", () => {
    const rec = { isLive: false, known: true };
    const { rerender } = render(<RecWord rec={rec} />);
    expect(screen.getByText("Not recording")).toBeInTheDocument();
    rerender(<RecWord rec={rec} mic />);
    expect(screen.getByText("Recording from a microphone")).toBeInTheDocument();
    expect(screen.queryByText("Not recording")).toBeNull();
  });
  it("is said by the live bar, with no bot to start", () => {
    render(<LiveBar state="mic" session="Session 14" />);
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent("Session 14 · recording from a microphone");
    expect(bar).not.toHaveTextContent("not being recorded");
  });
});
