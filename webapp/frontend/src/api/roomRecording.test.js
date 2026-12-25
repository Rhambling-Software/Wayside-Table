/** A call that hangs is given up on, so the recorder can try again (#1728). */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { finishRoomRecording, putRoomPart } from "./roomRecording.js";

const hangs = () =>
  vi.fn(
    (_url, { signal }) =>
      new Promise((_, no) => signal.addEventListener("abort", () => no(new DOMException("Aborted", "AbortError")))),
  );

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", hangs());
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const settled = (promise) => promise.then(() => null, (e) => e);

describe("roomRecording", () => {
  it("fails a piece with no answer like a lost connection, with no status", async () => {
    const failed = settled(putRoomPart("s-1", 1, new Blob(["x"]), { offset: 0, seconds: 5 }));
    await vi.advanceTimersByTimeAsync(21_000);
    const e = await failed;
    expect(e.message).toBe("Wayside Table took too long to answer.");
    expect(e.status).toBeUndefined();
  });

  it("gives a bigger piece longer", async () => {
    let done = false;
    const failed = settled(putRoomPart("s-1", 1, new Blob([new Uint8Array(1_600_000)]), { offset: 0 })).then((e) => {
      done = true;
      return e;
    });
    await vi.advanceTimersByTimeAsync(100_000);
    expect(done).toBe(false);
    await vi.advanceTimersByTimeAsync(21_000);
    expect((await failed).message).toMatch(/too long/);
  });

  it("keeps the caller's own abort an abort", async () => {
    const stop = new AbortController();
    const failed = settled(putRoomPart("s-1", 1, new Blob(["x"]), { offset: 0, signal: stop.signal }));
    stop.abort();
    expect((await failed).name).toBe("AbortError");
  });

  it("gives up on a finish that hangs", async () => {
    const failed = settled(finishRoomRecording("s-1", { endSession: true }));
    await vi.advanceTimersByTimeAsync(31_000);
    expect(await failed).toBeInstanceOf(Error);
  });
});
