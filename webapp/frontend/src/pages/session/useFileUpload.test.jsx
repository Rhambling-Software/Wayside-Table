/**
 * Adding a file (#1541): checked before anything is sent, sent in
 * `chunk_bytes` slices at their offsets, resumed from the server's count after
 * a failure, cancelled with DELETE, finished without ending the session.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/roomRecording.js";
import { useFileUpload } from "./useFileUpload.js";
import { isAudioFile, levelBars, uploadLine, wrongFile } from "./roomRecording.js";

vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
  cancelRoomRecording: vi.fn(),
}));

const file = (name, bytes) => new File([new Uint8Array(bytes)], name, { type: "audio/mp4" });

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRoomRecording.mockResolvedValue({ open_seq: null, chunk_bytes: 10, parts: [] });
  api.createRoomPart.mockResolvedValue({ seq: 1 });
  api.closeRoomPart.mockResolvedValue({});
  api.finishRoomRecording.mockResolvedValue({ status: "processing" });
  api.cancelRoomRecording.mockResolvedValue(null);
  let got = 0;
  api.putRoomPart.mockImplementation(async (_s, _q, blob) => ({ bytes_received: (got += blob.size) }));
});

describe("useFileUpload", () => {
  it("refuses a file that is not audio before anything is sent", async () => {
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("notes.pdf", 5)));
    expect(result.current.status).toBe("wrong");
    expect(result.current.problem).toEqual(wrongFile("notes.pdf"));
    expect(result.current.problem.text).toBe("notes.pdf isn’t audio. Choose an .mp3, .m4a, .wav or .opus file.");
    expect(api.createRoomPart).not.toHaveBeenCalled();
  });

  it("sends in chunk_bytes slices at their offsets, then closes and finishes without ending the session", async () => {
    const onChanged = vi.fn();
    const { result } = renderHook(() => useFileUpload("s-1", { onChanged }));
    await act(async () => result.current.choose(file("heist-night.m4a", 25)));
    expect(api.createRoomPart).toHaveBeenCalledWith("s-1", {
      kind: "file",
      content_type: "audio/mp4",
      filename: "heist-night.m4a",
      size: 25,
    });
    expect(api.putRoomPart.mock.calls.map((c) => [c[3].offset, c[2].size])).toEqual([
      [0, 10],
      [10, 10],
      [20, 5],
    ]);
    expect(api.closeRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.finishRoomRecording).toHaveBeenCalledWith("s-1", { endSession: false });
    expect(result.current.status).toBe("done");
    expect(onChanged).toHaveBeenCalled();
  });

  it("stops at a lost connection and resumes from the server's count", async () => {
    const { result } = renderHook(() => useFileUpload("s-1"));
    let n = 0;
    api.putRoomPart.mockImplementation(async (_s, _q, blob) => {
      n += 1;
      if (n === 2) throw new TypeError("Failed to fetch");
      return { bytes_received: n === 1 ? 10 : 10 + blob.size * (n - 2) + 10 };
    });
    await act(async () => result.current.choose(file("a.mp3", 25)));
    expect(result.current.status).toBe("paused");
    expect(result.current.sent).toBe(10);
    expect(api.finishRoomRecording).not.toHaveBeenCalled();

    api.fetchRoomRecording.mockResolvedValue({ open_seq: 1, chunk_bytes: 10, parts: [{ seq: 1, bytes_received: 12 }] });
    api.putRoomPart.mockClear();
    api.putRoomPart.mockImplementation(async (_s, _q, blob, { offset }) => ({ bytes_received: offset + blob.size }));
    await act(async () => result.current.resume());
    expect(api.putRoomPart.mock.calls[0][3].offset).toBe(12);
    expect(result.current.status).toBe("done");
  });

  it("cancels with DELETE", async () => {
    const { result } = renderHook(() => useFileUpload("s-1"));
    api.putRoomPart.mockRejectedValue(new TypeError("Failed to fetch"));
    await act(async () => result.current.choose(file("a.wav", 5)));
    await act(async () => result.current.cancel());
    expect(api.cancelRoomRecording).toHaveBeenCalledWith("s-1");
    expect(result.current.status).toBe("idle");
  });
});

describe("roomRecording words", () => {
  it("knows the audio extensions, and the line", () => {
    expect(isAudioFile({ name: "a.OPUS" })).toBe(true);
    expect(isAudioFile({ name: "a.pdf" })).toBe(false);
    expect(uploadLine(212 * 1048576, 480 * 1048576, 1048576)).toBe("212 of 480 MB · about 5 minutes left");
    expect(levelBars(0)).toBe(0);
    expect(levelBars(1)).toBe(12);
  });
});
