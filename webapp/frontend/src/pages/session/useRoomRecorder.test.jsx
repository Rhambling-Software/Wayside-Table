/**
 * Recording from this device's microphone (#1541): the pieces go up in order,
 * a 409 resumes from the server's count, a lost connection is waited out while
 * it keeps recording, and Stop sends what is left before it finishes.
 */

import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client.js";
import * as api from "../../api/roomRecording.js";
import { useRoomRecorder } from "./useRoomRecorder.js";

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

  it("closes a part an earlier page left open before it opens a new one", async () => {
    api.fetchRoomRecording.mockResolvedValue({ open_seq: 1, total_seconds: 4360, chunk_bytes: 100, parts: [{ seq: 1 }] });
    api.createRoomPart.mockResolvedValue({ seq: 2 });
    await started();
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.createRoomPart).toHaveBeenCalled();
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
      new ApiError("Quest Board has 6 bytes of this part. Send from 6.", 409, { part: { bytes_received: 6 } }),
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
