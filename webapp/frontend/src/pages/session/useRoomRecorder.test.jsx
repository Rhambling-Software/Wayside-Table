/**
 * Recording from this device's microphone (#1541): the pieces go up in order,
 * a 409 resumes from the server's count, a lost connection is waited out while
 * it keeps recording, and Stop sends what is left before it finishes.
 */

import { act, cleanup, render, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client.js";
import * as api from "../../api/roomRecording.js";
import { RoomRecorderProvider } from "./RoomRecorderProvider.jsx";
import { useRecorderStatus } from "./recorderContext.js";
import { useRoomRecorder } from "./useRoomRecorder.js";

const auth = vi.hoisted(() => ({ user: { id: "u-1" } }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
}));

let recorder;
class FakeRecorder {
  static isTypeSupported = (t) => t === "audio/webm;codecs=opus";
  constructor(stream, opts) {
    this.stream = stream;
    this.opts = opts;
    this.state = "inactive";
    this.final = null;
    recorder = this;
  }
  start(slice) {
    this.state = "recording";
    this.slice = slice;
  }
  stop() {
    this.state = "inactive";
    if (this.final) this.ondataavailable?.({ data: this.final });
    this.onstop?.();
  }
  emit(bytes) {
    this.ondataavailable?.({ data: new Blob([new Uint8Array(bytes)]) });
  }
}

const track = { stop: vi.fn() };
const flush = () => act(async () => vi.advanceTimersByTimeAsync(0));

beforeEach(() => {
  auth.user = { id: "u-1" };
  recorder = null;
  localStorage.clear();
  Object.assign(track, { muted: false, onmute: null, onunmute: null });
  track.stop.mockClear();
  vi.useFakeTimers();
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  Object.defineProperty(globalThis.navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [track] }) },
  });
  api.fetchRoomRecording.mockResolvedValue({ open_seq: null, total_seconds: 0, chunk_bytes: 8 * 1024 * 1024, parts: [] });
  api.createRoomPart.mockResolvedValue({ seq: 1 });
  api.putRoomPart.mockResolvedValue({ seq: 1 });
  api.closeRoomPart.mockResolvedValue({});
  api.finishRoomRecording.mockResolvedValue({ status: "processing" });
});

afterEach(() => {
  // Unmounting stops the recorder, which closes its part: that call must not reach the next test's mocks (#1730).
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

async function started(opts) {
  const hook = renderHook(() => useRoomRecorder("s-1", opts));
  await act(async () => {
    hook.result.current.start();
    await vi.advanceTimersByTimeAsync(0);
  });
  return hook;
}

describe("useRoomRecorder", () => {
  it("asks for the microphone without echo cancellation or noise suppression, in 5 second pieces", async () => {
    const hook = await started();
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledWith({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true },
    });
    expect(recorder.opts.mimeType).toBe("audio/webm;codecs=opus");
    expect(recorder.slice).toBe(5000);
    expect(api.createRoomPart).toHaveBeenCalledWith("s-1", { kind: "mic", content_type: "audio/webm" });
    expect(hook.result.current.status).toBe("recording");
  });

  it("closes a part an earlier page left open before it opens a new one (#1730)", async () => {
    api.fetchRoomRecording.mockResolvedValue({ open_seq: 7, total_seconds: 4360, chunk_bytes: 100, parts: [{ seq: 7 }] });
    api.createRoomPart.mockResolvedValue({ seq: 8 });
    await started();
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 7);
    expect(api.closeRoomPart.mock.invocationCallOrder[0]).toBeLessThan(api.createRoomPart.mock.invocationCallOrder[0]);
  });

  it("counts the time and what is saved on from the earlier parts, on Record the rest (#1730)", async () => {
    api.fetchRoomRecording.mockResolvedValue({ open_seq: null, total_seconds: 4360, chunk_bytes: 100, parts: [{ seq: 1 }] });
    const hook = await started();
    expect(hook.result.current.elapsed).toBe(4360);
    expect(hook.result.current.sentSeconds).toBe(4360);
    await act(async () => vi.advanceTimersByTimeAsync(10_000));
    expect(hook.result.current.elapsed).toBe(4370);
  });

  it.each([
    ["the microphone's track ends", () => track.onended()],
    ["the device stops the recorder", () => recorder.stop()],
  ])("saves what it has when %s, without finishing the recording (#1730)", async (_, lose) => {
    const hook = await started();
    recorder.final = new Blob([new Uint8Array(8)]);
    await act(async () => {
      lose();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(recorder.state).toBe("inactive");
    expect(api.putRoomPart).toHaveBeenCalledTimes(1);
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(hook.result.current.status).toBe("idle");
    expect(track.stop).toHaveBeenCalled();
  });

  it("forgets an earlier refusal on Stop, and sends and finishes (#1730)", async () => {
    const hook = await started();
    api.putRoomPart.mockRejectedValueOnce(new ApiError("This recording is too large.", 413, {}));
    await act(async () => {
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(hook.result.current.problem).toBeTruthy();
    await act(async () => {
      hook.result.current.stop();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.putRoomPart).toHaveBeenCalledTimes(2);
    expect(api.finishRoomRecording).toHaveBeenCalled();
    expect(hook.result.current.problem).toBeNull();
    expect(hook.result.current.status).toBe("done");
  });

  it("switches the microphone off when the page is left (#1730)", async () => {
    const hook = await started();
    expect(track.stop).not.toHaveBeenCalled();
    hook.unmount();
    expect(track.stop).toHaveBeenCalled();
    expect(recorder.state).toBe("inactive");
  });

  it("sends the pieces strictly in order, each at its offset", async () => {
    await started();
    await act(async () => {
      recorder.emit(10);
      recorder.emit(7);
      await vi.advanceTimersByTimeAsync(0);
    });
    const calls = api.putRoomPart.mock.calls;
    expect(calls.map((c) => [c[1], c[3].offset])).toEqual([
      [1, 0],
      [1, 10],
    ]);
    expect(calls[0][2].size).toBe(10);
    expect(calls[1][2].size).toBe(7);
  });

  it("resumes from the server's count after a 409", async () => {
    await started();
    api.putRoomPart.mockRejectedValueOnce(
      new ApiError("Wayside Table has 6 bytes of this part. Send from 6.", 409, { part: { bytes_received: 6 } }),
    );
    await act(async () => {
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    const [first, second] = api.putRoomPart.mock.calls;
    expect(first[3].offset).toBe(0);
    expect(second[3].offset).toBe(6);
    expect(second[2].size).toBe(4);
  });

  it("drops a piece the server already has", async () => {
    await started();
    api.putRoomPart.mockRejectedValueOnce(new ApiError("Send from 10.", 409, { part: { bytes_received: 10 } }));
    await act(async () => {
      recorder.emit(10);
      recorder.emit(5);
      await vi.advanceTimersByTimeAsync(0);
    });
    const offsets = api.putRoomPart.mock.calls.map((c) => c[3].offset);
    expect(offsets).toEqual([0, 10]);
  });

  it("keeps recording while the server can't be reached, and retries with backoff", async () => {
    const hook = await started();
    api.putRoomPart.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await act(async () => {
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(hook.result.current.offline).toBe(true);
    expect(hook.result.current.status).toBe("recording");
    expect(api.putRoomPart).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(1000));
    expect(api.putRoomPart).toHaveBeenCalledTimes(2);
    expect(api.putRoomPart.mock.calls[1][3].offset).toBe(0);
    expect(hook.result.current.offline).toBe(false);
  });

  it("on Stop sends what is left, closes the part, then finishes with the toggle", async () => {
    const onChanged = vi.fn();
    const hook = await started({ onChanged });
    recorder.final = new Blob([new Uint8Array(8)]);
    const order = [];
    api.putRoomPart.mockImplementation(async () => order.push("put"));
    api.closeRoomPart.mockImplementation(async () => order.push("close"));
    api.finishRoomRecording.mockImplementation(async () => order.push("finish"));
    await act(async () => {
      hook.result.current.stop({ end: true });
      await vi.advanceTimersByTimeAsync(0);
    });
    await flush();
    expect(order).toEqual(["put", "close", "finish"]);
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: true });
    expect(hook.result.current.status).toBe("done");
    expect(onChanged).toHaveBeenCalled();
    expect(track.stop).toHaveBeenCalled();
  });

  it("says the microphone was blocked when the browser refuses", async () => {
    navigator.mediaDevices.getUserMedia.mockRejectedValue(Object.assign(new Error("no"), { name: "NotAllowedError" }));
    const hook = await started();
    expect(hook.result.current.status).toBe("blocked");
    expect(api.createRoomPart).not.toHaveBeenCalled();
  });

  it("warns before the page closes while pieces are unsent", async () => {
    await started();
    api.putRoomPart.mockReturnValue(new Promise(() => {}));
    await act(async () => {
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    const ev = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(true);
  });
});

/* The recorder belongs to the app, not to the page (#1726): `panel.id` is the
   session whose panel is on screen, or null on any other page of Wayside Table. */
describe("the app's recorder", () => {
  const seen = {};
  function Panel({ id, ...opts }) {
    seen.panel = useRoomRecorder(id, { label: `Session ${id}`, ...opts });
    return null;
  }
  function Bar() {
    seen.bar = useRecorderStatus();
    return null;
  }
  const app = (id, opts) => (
    <RoomRecorderProvider>
      <Bar />
      {id && <Panel id={id} {...opts} />}
    </RoomRecorderProvider>
  );
  const settle = (fn = () => {}) =>
    act(async () => {
      fn();
      await vi.advanceTimersByTimeAsync(0);
    });
  async function recording(id = "s-1", opts) {
    const page = render(app(id, opts));
    await settle(() => seen.panel.start());
    expect(seen.bar.status).toBe("recording");
    return page;
  }

  it("keeps recording and sending when its page is left, and is there on the way back", async () => {
    const page = await recording();
    expect(seen.bar.watched).toBe(true);
    page.rerender(app(null));
    await settle(() => recorder.emit(10));
    expect(track.stop).not.toHaveBeenCalled();
    expect(api.putRoomPart).toHaveBeenCalledWith("s-1", 1, expect.anything(), expect.objectContaining({ offset: 0 }));
    expect(seen.bar).toMatchObject({ sessionId: "s-1", label: "Session s-1", status: "recording", watched: false });

    page.rerender(app("s-1"));
    await settle();
    expect(seen.panel.status).toBe("recording");
    await settle(() => seen.panel.stop({ end: true }));
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: true });
    expect(seen.panel.status).toBe("done");
  });

  it("stays with the session it was started on when another session is opened", async () => {
    const page = await recording("s-1");
    const first = recorder;
    page.rerender(app("s-2"));
    await settle(() => first.emit(10));
    expect(api.putRoomPart.mock.calls.map((c) => c[0])).toEqual(["s-1"]);
    expect(seen.panel).toMatchObject({
      status: "idle",
      active: false,
      elsewhere: { sessionId: "s-1", label: "Session s-1" },
    });
    // One microphone: Start on the other session's panel changes nothing.
    await settle(() => seen.panel.start());
    expect(recorder).toBe(first);
    expect(api.createRoomPart).toHaveBeenCalledTimes(1);
  });

  it("lets go of the microphone when the person changes, and never finishes the recording", async () => {
    const page = await recording();
    api.putRoomPart.mockRejectedValue(new TypeError("Failed to fetch"));
    await settle(() => recorder.emit(10));
    await settle(() => seen.panel.stop({ end: true }));
    auth.user = null;
    page.rerender(app(null));
    api.putRoomPart.mockResolvedValue({ seq: 1 });
    await act(async () => vi.advanceTimersByTimeAsync(120_000));
    expect(track.stop).toHaveBeenCalled();
    expect(api.closeRoomPart).not.toHaveBeenCalled();
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(seen.bar).toMatchObject({ sessionId: null, status: "idle" });
  });

  it("records nothing when it was let go while the browser was still asking", async () => {
    let allow;
    navigator.mediaDevices.getUserMedia.mockReturnValue(new Promise((resolve) => (allow = resolve)));
    const page = render(app("s-1"));
    await settle(() => seen.panel.start());
    expect(seen.bar.status).toBe("starting");
    auth.user = null;
    page.rerender(app(null));
    await settle(() => allow({ getTracks: () => [track] }));
    expect(track.stop).toHaveBeenCalled();
    expect(recorder).toBeNull();
    expect(api.createRoomPart).not.toHaveBeenCalled();
  });

  it("says it stopped by itself while its page was away, until the page is opened", async () => {
    const page = await recording();
    page.rerender(app(null));
    await settle(() => recorder.stop());
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(seen.bar).toMatchObject({ sessionId: "s-1", status: "idle", stopped: true });
    page.rerender(app("s-1"));
    await settle();
    expect(seen.bar.stopped).toBe(false);
  });

  it("warns before Wayside Table closes while it records, with everything sent, and not after", async () => {
    const closing = () => {
      const ev = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(ev);
      return ev.defaultPrevented;
    };
    const page = await recording();
    page.rerender(app(null));
    expect(closing()).toBe(true);
    page.rerender(app("s-1"));
    await settle(() => seen.panel.stop());
    expect(closing()).toBe(false);
  });

  it("tells the page on screen, and only the page of its own session", async () => {
    const mine = vi.fn();
    const other = vi.fn();
    const page = await recording("s-1", { onChanged: mine });
    page.rerender(app("s-2", { onChanged: other }));
    page.rerender(app("s-1", { onChanged: mine }));
    await settle(() => seen.panel.stop());
    expect(mine).toHaveBeenCalledTimes(1);
    expect(other).not.toHaveBeenCalled();
  });
});

/* One recording, several devices (#1728). */
describe("useRoomRecorder and another device", () => {
  const theirs = { open_seq: 1, live: true, total_seconds: 60, chunk_bytes: 100, parts: [{ seq: 1, kind: "mic" }] };
  const closed = (bytes) =>
    new ApiError("This part of the recording is closed.", 409, { part: { bytes_received: bytes, closed_at: "2026-12-23T20:00:00Z" } });

  it("doesn't start over a recording that is running elsewhere", async () => {
    api.fetchRoomRecording.mockResolvedValue(theirs);
    const onSettled = vi.fn();
    const hook = await started({ onSettled });
    expect(api.closeRoomPart).not.toHaveBeenCalled();
    expect(api.createRoomPart).not.toHaveBeenCalled();
    expect(hook.result.current.status).toBe("idle");
    expect(track.stop).toHaveBeenCalled();
    expect(onSettled).toHaveBeenCalled();
  });

  it("takes it over when asked, from what the other device had sent", async () => {
    api.fetchRoomRecording.mockResolvedValueOnce(theirs).mockResolvedValue({ ...theirs, open_seq: null, total_seconds: 65 });
    api.createRoomPart.mockResolvedValue({ seq: 2 });
    const hook = renderHook(() => useRoomRecorder("s-1"));
    await act(async () => {
      hook.result.current.takeOver();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(hook.result.current.status).toBe("recording");
    expect(hook.result.current.sentSeconds).toBe(65);
  });

  it("stops when its part was closed from elsewhere, and says what wasn't sent", async () => {
    const onChanged = vi.fn();
    const hook = await started({ onChanged });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    api.putRoomPart.mockRejectedValueOnce(closed(10));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(hook.result.current.status).toBe("idle");
    expect(hook.result.current.problem.title).toBe("This recording was stopped from another device");
    expect(hook.result.current.problem.text).toMatch(/^Everything up to 0:00:05 is saved\. The last 5 seconds weren’t sent\.$/);
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(track.stop).toHaveBeenCalled();
    expect(onChanged).toHaveBeenCalled();
  });

  it("doesn't finish a recording another device went on with", async () => {
    const hook = await started();
    api.fetchRoomRecording.mockResolvedValue({ ...theirs, open_seq: 2 });
    await act(async () => {
      hook.result.current.stop({ end: true });
      await vi.advanceTimersByTimeAsync(0);
    });
    await flush();
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(hook.result.current.problem.title).toBe("This recording was stopped from another device");
  });

  it("goes on sending after a refused piece, on Try again, without stopping", async () => {
    const hook = await started();
    api.putRoomPart.mockRejectedValueOnce(new ApiError("This recording is too large.", 413, {}));
    await act(async () => {
      recorder.emit(10);
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(hook.result.current.problem).toBeTruthy();
    await act(async () => {
      hook.result.current.retry();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(api.putRoomPart).toHaveBeenCalledTimes(2);
    expect(hook.result.current.problem).toBeNull();
    expect(hook.result.current.status).toBe("recording");
    expect(api.closeRoomPart).not.toHaveBeenCalled();
  });

  it("says the microphone is muted for as long as it is", async () => {
    const hook = await started();
    await act(async () => track.onmute());
    expect(hook.result.current.muted).toBe(true);
    await act(async () => track.onunmute());
    expect(hook.result.current.muted).toBe(false);
  });
});
