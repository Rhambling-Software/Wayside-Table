/**
 * Adding a file (#1541): checked before anything is sent, sent in
 * `chunk_bytes` slices at their offsets, resumed from the server's count after
 * a failure, cancelled by deleting its own part, finished without ending the session.
 */

import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client.js";
import * as api from "../../api/roomRecording.js";
import { useFileUpload } from "./useFileUpload.js";
import { isAudioFile, levelBars, uploadLine, wrongFile } from "./roomRecording.js";

vi.mock("../../api/roomRecording.js", () => ({
  fetchRoomRecording: vi.fn(),
  createRoomPart: vi.fn(),
  putRoomPart: vi.fn(),
  closeRoomPart: vi.fn(),
  finishRoomRecording: vi.fn(),
  deleteRoomPart: vi.fn(),
}));

const file = (name, bytes) => new File([new Uint8Array(bytes)], name, { type: "audio/mp4" });

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchRoomRecording.mockResolvedValue({ open_seq: null, chunk_bytes: 10, parts: [] });
  api.createRoomPart.mockResolvedValue({ seq: 1 });
  api.closeRoomPart.mockResolvedValue({});
  api.finishRoomRecording.mockResolvedValue({ status: "processing" });
  api.deleteRoomPart.mockResolvedValue(null);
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

  it("adds nothing while another device is recording the session (#1728)", async () => {
    api.fetchRoomRecording.mockResolvedValue({ open_seq: 1, live: true, chunk_bytes: 10, parts: [{ seq: 1, kind: "mic" }] });
    const onSettled = vi.fn();
    const { result } = renderHook(() => useFileUpload("s-1", { onSettled }));
    await act(async () => result.current.choose(file("phone.m4a", 5)));
    expect(api.closeRoomPart).not.toHaveBeenCalled();
    expect(api.createRoomPart).not.toHaveBeenCalled();
    expect(result.current.problem.title).toBe("This session is being recorded");
    expect(onSettled).toHaveBeenCalled();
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

  it("cancels by deleting this file's part", async () => {
    const { result } = renderHook(() => useFileUpload("s-1"));
    api.putRoomPart.mockRejectedValue(new TypeError("Failed to fetch"));
    await act(async () => result.current.choose(file("a.wav", 5)));
    await act(async () => result.current.cancel());
    expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(result.current.status).toBe("idle");
  });
});

/* Going wrong (#1727). */
describe("useFileUpload, when it doesn't go to plan", () => {
  const LOST = new TypeError("Failed to fetch");
  const SENT = new ApiError("This session's recording has already been sent.", 409, {});
  const leftover = (part, open = true) =>
    api.fetchRoomRecording.mockResolvedValue({ open_seq: open ? part.seq : null, chunk_bytes: 10, parts: [part] });

  beforeEach(() => {
    api.putRoomPart.mockImplementation(async (_s, _q, blob, { offset }) => ({ bytes_received: offset + blob.size }));
  });

  it("does not send a different file into a half-sent one", async () => {
    const part = { seq: 1, kind: "file", filename: "heist.m4a", bytes_received: 30, size: 100 };
    leftover(part);
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("other-night.m4a", 100), part));
    expect(result.current.status).toBe("idle");
    expect(result.current.problem.text).toBe("Choose heist.m4a to continue, or cancel the upload and start again.");
    // The same name with another size is another file as well.
    await act(async () => result.current.choose(file("heist.m4a", 40), part));
    expect(result.current.problem.title).toBe("That isn’t the file you started");
    expect(api.putRoomPart).not.toHaveBeenCalled();
    expect(api.closeRoomPart).not.toHaveBeenCalled();
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
  });

  it("continues the same file from the server's count", async () => {
    const part = { seq: 1, kind: "file", filename: "heist.m4a", bytes_received: 12, size: 25 };
    leftover(part);
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("heist.m4a", 25), part));
    expect(api.putRoomPart.mock.calls[0][3].offset).toBe(12);
    expect(api.createRoomPart).not.toHaveBeenCalled();
    expect(result.current.status).toBe("done");
  });

  it("starts over when the half-sent part was closed, and only finishes when all of it is there", async () => {
    const part = { seq: 1, kind: "file", filename: "heist.m4a", bytes_received: 12, size: 25 };
    leftover(part, false);
    api.createRoomPart.mockResolvedValue({ seq: 2 });
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("heist.m4a", 25), part));
    expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.putRoomPart.mock.calls[0].slice(1, 2)).toEqual([2]);
    expect(result.current.status).toBe("done");

    vi.clearAllMocks();
    leftover({ ...part, bytes_received: 25 }, false);
    await act(async () => result.current.choose(file("heist.m4a", 25), part));
    expect(api.deleteRoomPart).not.toHaveBeenCalled();
    expect(api.putRoomPart).not.toHaveBeenCalled();
    expect(api.finishRoomRecording).toHaveBeenCalled();
  });

  it("replaces a part that holds nothing yet, whatever file it was for", async () => {
    leftover({ seq: 1, kind: "file", filename: "heist.m4a", bytes_received: 0, size: 100 });
    api.createRoomPart.mockResolvedValue({ seq: 2 });
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("other-night.m4a", 25)));
    expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.closeRoomPart.mock.calls).toEqual([["s-1", 2]]);
    expect(result.current.status).toBe("done");
  });

  it("stops when it is cancelled while it is starting, and removes the part made meanwhile", async () => {
    let go;
    api.createRoomPart.mockReturnValue(new Promise((r) => (go = r)));
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => void result.current.choose(file("a.m4a", 25)));
    expect(result.current.status).toBe("sending");
    await act(async () => result.current.cancel());
    expect(result.current.status).toBe("idle");
    await act(async () => go({ seq: 1 }));
    expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 1);
    expect(api.putRoomPart).not.toHaveBeenCalled();
    expect(api.finishRoomRecording).not.toHaveBeenCalled();
    expect(result.current.status).toBe("idle");
  });

  it("sends nothing more once the page is left", async () => {
    let go;
    api.createRoomPart.mockReturnValue(new Promise((r) => (go = r)));
    const { result, unmount } = renderHook(() => useFileUpload("s-1"));
    await act(async () => void result.current.choose(file("a.m4a", 25)));
    unmount();
    await act(async () => go({ seq: 1 }));
    expect(api.putRoomPart).not.toHaveBeenCalled();
    expect(api.deleteRoomPart).not.toHaveBeenCalled();
  });

  it("says when a cancel didn't reach the server, and the upload can still be resumed", async () => {
    api.putRoomPart.mockRejectedValueOnce(LOST);
    api.deleteRoomPart.mockRejectedValue(LOST);
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("a.wav", 5)));
    await act(async () => result.current.cancel());
    expect(result.current.status).toBe("paused");
    expect(result.current.problem.title).toBe("Wayside Table couldn’t cancel the upload");
    await act(async () => result.current.resume());
    expect(result.current.status).toBe("done");
  });

  it("counts a part that is already gone as cancelled", async () => {
    api.deleteRoomPart.mockRejectedValue(new ApiError("Not found", 404, {}));
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.cancel(3));
    expect(api.deleteRoomPart).toHaveBeenCalledWith("s-1", 3);
    expect(result.current.status).toBe("idle");
    expect(result.current.problem).toBeNull();
  });

  it("is done when only the finish's answer was lost", async () => {
    api.finishRoomRecording.mockRejectedValueOnce(LOST).mockRejectedValue(SENT);
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("a.wav", 5)));
    expect(result.current.status).toBe("paused");
    await act(async () => result.current.resume());
    expect(result.current.status).toBe("done");
  });

  it("does not call a refused finish done", async () => {
    api.finishRoomRecording.mockRejectedValue(new ApiError("This session already has a transcript.", 409, {}));
    const { result } = renderHook(() => useFileUpload("s-1"));
    await act(async () => result.current.choose(file("a.wav", 5)));
    await act(async () => result.current.resume());
    expect(result.current.status).toBe("paused");
    expect(result.current.problem.text).toBe("This session already has a transcript.");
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
