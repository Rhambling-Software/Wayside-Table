/**
 * One live stream per session per tab (#1247): two views of a session share an
 * EventSource, which closes with the last of them.
 */

import { StrictMode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import * as sessionsApi from "../../api/sessions.js";
import { useRecording } from "./recording.js";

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

const LIVE = { active: true, session_id: "s-1", elapsed_seconds: 10, speakers: [] };
const open = () => eventSources.filter((s) => !s.close.mock.calls.length);

beforeEach(() => {
  eventSources.length = 0;
  global.EventSource = MockEventSource;
  sessionsApi.fetchRecordingLive.mockResolvedValue(LIVE);
});

afterEach(() => {
  vi.clearAllMocks();
  delete global.EventSource;
});

describe("the shared recording stream", () => {
  it("opens one EventSource for two hooks on the same session", async () => {
    renderHook(() => useRecording("s-1"));
    renderHook(() => useRecording("s-1"));
    await waitFor(() => expect(eventSources).toHaveLength(1));
    expect(eventSources[0].url).toBe("/api/sessions/s-1/record/stream");
  });

  it("keeps it open until the last hook unmounts", async () => {
    const a = renderHook(() => useRecording("s-1"));
    const b = renderHook(() => useRecording("s-1"));
    await waitFor(() => expect(eventSources).toHaveLength(1));
    a.unmount();
    expect(open()).toHaveLength(1);
    b.unmount();
    expect(open()).toHaveLength(0);
    expect(eventSources[0].close).toHaveBeenCalled();
  });

  it("leaves exactly one open after a StrictMode double mount", async () => {
    const view = renderHook(() => useRecording("s-1"), { wrapper: StrictMode });
    await waitFor(() => expect(open()).toHaveLength(1));
    await act(async () => {});
    expect(open()).toHaveLength(1);
    view.unmount();
    expect(open()).toHaveLength(0);
  });

  it("gives different sessions their own streams", async () => {
    const a = renderHook(() => useRecording("s-1"));
    renderHook(() => useRecording("s-2"));
    await waitFor(() => expect(eventSources).toHaveLength(2));
    expect(eventSources.map((s) => s.url).sort()).toEqual([
      "/api/sessions/s-1/record/stream",
      "/api/sessions/s-2/record/stream",
    ]);
    a.unmount();
    expect(open()).toHaveLength(1);
    expect(open()[0].url).toBe("/api/sessions/s-2/record/stream");
  });

  it("delivers each event to every subscriber", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    const a = renderHook(() => useRecording("s-1"));
    const b = renderHook(() => useRecording("s-1"));
    await waitFor(() => expect(eventSources).toHaveLength(1));
    await waitFor(() => expect(a.result.current.known).toBe(true));
    act(() => eventSources[0].emit("recording", LIVE));
    expect(a.result.current.isLive).toBe(true);
    expect(b.result.current.isLive).toBe(true);
    expect(b.result.current.elapsed).toBe(10);
  });

  // A campaign with no Discord server: its stream says "not recording" and ends.
  const drops = async (source, live) => {
    sessionsApi.fetchRecordingLive.mockResolvedValue(live);
    await act(async () => {
      source.emit("recording", live);
      source.onerror();
    });
  };

  it("asks less and less often while nothing is recording", async () => {
    vi.useFakeTimers();
    try {
      sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
      renderHook(() => useRecording("s-1"));
      await act(async () => {});
      for (const wait of [2000, 4000, 8000, 16000, 32000, 60000, 60000]) {
        const had = eventSources.length;
        await drops(eventSources.at(-1), { active: false });
        await act(async () => vi.advanceTimersByTime(wait - 1));
        expect(eventSources).toHaveLength(had);
        await act(async () => vi.advanceTimersByTime(1));
        expect(eventSources).toHaveLength(had + 1);
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it("comes back in two seconds after a drop while recording, or after a long stream", async () => {
    vi.useFakeTimers();
    try {
      sessionsApi.fetchRecordingLive.mockResolvedValue(LIVE);
      renderHook(() => useRecording("s-1"));
      await act(async () => {});
      for (const n of [2, 3, 4]) {
        await drops(eventSources.at(-1), LIVE);
        await act(async () => vi.advanceTimersByTime(2000));
        expect(eventSources).toHaveLength(n);
      }
      await drops(eventSources.at(-1), { active: false });
      await act(async () => vi.advanceTimersByTime(4000));
      expect(eventSources).toHaveLength(5);
      await act(async () => vi.advanceTimersByTime(20000));
      await drops(eventSources.at(-1), { active: false });
      await act(async () => vi.advanceTimersByTime(2000));
      expect(eventSources).toHaveLength(6);
    } finally {
      vi.useRealTimers();
    }
  });

  it("hands a late subscriber the last reading, and tells flips to the earlier one", async () => {
    sessionsApi.fetchRecordingLive.mockResolvedValue({ active: false });
    const onFlip = vi.fn();
    const a = renderHook(() => useRecording("s-1", { onFlip }));
    await waitFor(() => expect(eventSources).toHaveLength(1));
    await waitFor(() => expect(a.result.current.known).toBe(true));
    act(() => eventSources[0].emit("recording", LIVE));
    expect(onFlip).toHaveBeenCalledTimes(1);
    const late = renderHook(() => useRecording("s-1"));
    expect(late.result.current.isLive).toBe(true);
    expect(eventSources).toHaveLength(1);
  });
});
