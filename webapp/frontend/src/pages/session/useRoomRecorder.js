/**
 * Recording the room from this device's microphone (#1541, D392; the drawing's
 * `micPanel`).
 *
 * The browser records and sends the audio to Quest Board **in pieces as it
 * goes**, so a closed page, a sleeping screen or a lost connection costs
 * minutes, not the evening:
 *
 * - `MediaRecorder` gives a chunk every 5 seconds. Chunks wait in memory and go
 *   up **strictly in order** (`PUT …/parts/{seq}?offset=&seconds=`); the server
 *   appends only at the offset it expects.
 * - A 409 says how many bytes the server has: the client resumes from there
 *   (it drops what the server already has, or sends the rest of a chunk).
 * - No answer, or a busy server: keep recording, say so, retry with backoff.
 * - Stop closes the part, waits for the queue, then finishes the recording with
 *   the panel's "End the session when I stop".
 * - A level meter, from an AnalyserNode, and "very quiet" after about 20 s of it.
 * - A Screen Wake Lock while it records, taken again when the page comes back
 *   (skipped where the browser has none); and a warning before the page is
 *   closed while pieces are unsent.
 *
 * Everything the browser provides is read when Start is pressed, so tests
 * stand in for it.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  closeRoomPart,
  createRoomPart,
  fetchRoomRecording,
  finishRoomRecording,
  putRoomPart,
} from "../../api/roomRecording.js";
import {
  QUIET_AFTER_MS,
  QUIET_BARS,
  backoff,
  baseType,
  levelBars,
  pickMimeType,
  serverBytes,
  transient,
} from "./roomRecording.js";

const TIMESLICE_MS = 5000;
const DEFAULT_CHUNK = 8 * 1024 * 1024;

export const INITIAL = {
  status: "idle", // idle | starting | recording | stopping | done | blocked
  offline: false,
  elapsed: 0,
  sentSeconds: 0,
  level: 0,
  quiet: false,
  progress: null,
  problem: null,
};

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const refusal = (title, e) => ({ title, text: e?.message || "Try again." });

export function useRoomRecorder(sessionId, { onChanged, onSettled } = {}) {
  const [view, setView] = useState(INITIAL);
  const run = useRef(null);
  const handlers = useRef({});
  useEffect(() => {
    handlers.current = { onChanged, onSettled };
  });

  /** Everything the page holds for a recording: devices, timers, listeners. */
  const release = useCallback(() => {
    const r = run.current;
    if (!r) return;
    r.dead = true;
    clearInterval(r.timer);
    try {
      if (r.recorder && r.recorder.state !== "inactive") r.recorder.stop();
    } catch {
      /* already stopped */
    }
    r.stream?.getTracks?.().forEach((t) => t.stop());
    try {
      r.ctx?.close?.();
    } catch {
      /* closed */
    }
    r.wake?.release?.().catch?.(() => {});
    document.removeEventListener("visibilitychange", r.onVisible);
    window.removeEventListener("beforeunload", r.onUnload);
    run.current = null;
  }, []);

  useEffect(() => release, [release]);

  const publish = useCallback((patch = {}) => {
    const r = run.current;
    if (!r) return;
    const elapsed = r.base + (r.stoppedAtMs ?? Date.now()) / 1000 - r.startedAt / 1000;
    setView((v) => ({
      ...v,
      status: r.status,
      offline: r.offline,
      elapsed,
      sentSeconds: r.base + r.sentSeconds,
      progress: r.status === "stopping" && r.queuedBytes > 0 ? r.sentBytes / r.queuedBytes : null,
      ...patch,
    }));
  }, []);

  /** The pieces, in order. One loop at a time; it ends when the queue is empty or something is refused. */
  const pump = useCallback(() => {
    const r = run.current;
    if (!r || r.pumping) return r?.pumping;
    r.pumping = (async () => {
      let attempt = 0;
      while (r.queue.length && !r.dead && !r.fatal) {
        const item = r.queue[0];
        try {
          await putRoomPart(sessionId, r.seq, item.blob, { offset: item.offset, seconds: item.seconds });
          r.queue.shift();
          r.sentBytes += item.size;
          r.sentSeconds = item.seconds;
          attempt = 0;
          r.offline = false;
          publish();
        } catch (e) {
          const have = e?.status === 409 ? serverBytes(e) : null;
          if (have != null && have > item.offset) {
            // The server has more than we thought: a repeat of a piece it already holds.
            const end = item.offset + item.size;
            if (have >= end) {
              r.queue.shift();
              r.sentBytes += item.size;
              r.sentSeconds = item.seconds;
            } else {
              item.blob = item.blob.slice(have - item.offset);
              r.sentBytes += have - item.offset;
              item.size = end - have;
              item.offset = have;
            }
            publish();
          } else if (transient(e)) {
            r.offline = true;
            publish();
            await sleep(backoff(attempt++));
          } else {
            r.fatal = refusal("Quest Board couldn’t save the recording", e);
            publish({ problem: r.fatal });
          }
        }
      }
      r.pumping = null;
    })();
    return r.pumping;
  }, [sessionId, publish]);

  const enqueue = useCallback(
    (blob) => {
      const r = run.current;
      if (!r || !blob?.size) return;
      const seconds = (Date.now() - r.startedAt) / 1000;
      for (let at = 0; at < blob.size; at += r.chunkBytes) {
        const piece = blob.slice(at, at + r.chunkBytes);
        r.queue.push({ blob: piece, offset: r.queuedBytes, size: piece.size, seconds });
        r.queuedBytes += piece.size;
      }
      pump();
    },
    [pump],
  );

  /** A call that is tried again while Quest Board can't be reached. */
  const persistently = useCallback(
    async (fn) => {
      let attempt = 0;
      for (;;) {
        const r = run.current;
        try {
          const out = await fn();
          if (r) {
            r.offline = false;
            publish();
          }
          return out;
        } catch (e) {
          if (!transient(e) || !r || r.dead) throw e;
          r.offline = true;
          publish();
          await sleep(backoff(attempt++));
        }
      }
    },
    [publish],
  );

  /** Wait for the queue, close the part, finish. What Stop does, and what Try again does. */
  const wrapUp = useCallback(async () => {
    const r = run.current;
    if (!r) return;
    r.status = "stopping";
    r.fatal = null;
    publish({ problem: null });
    try {
      while (r.queue.length && !r.dead) {
        await pump();
        if (r.fatal) throw Object.assign(new Error(r.fatal.text), { shown: true });
      }
      await persistently(() => closeRoomPart(sessionId, r.seq));
      if (r.interrupted) {
        release();
        setView({ ...INITIAL });
        handlers.current.onSettled?.();
        return;
      }
      await persistently(() => finishRoomRecording(sessionId, { endSession: r.endSession }));
    } catch (e) {
      if (!e?.shown && run.current) publish({ problem: refusal("Quest Board couldn’t finish the recording", e) });
      return;
    }
    release();
    setView({ ...INITIAL, status: "done" });
    handlers.current.onChanged?.();
    handlers.current.onSettled?.();
  }, [persistently, pump, publish, release, sessionId]);

  const start = useCallback(async () => {
    if (run.current) return;
    const mime = pickMimeType();
    const media = globalThis.navigator?.mediaDevices;
    if (!media?.getUserMedia || !globalThis.MediaRecorder || !mime) {
      setView({
        ...INITIAL,
        problem: {
          title: "This browser can’t record",
          text: "Quest Board needs a browser that can record from the microphone. Record from Discord or upload a file instead.",
        },
      });
      return;
    }
    setView({ ...INITIAL, status: "starting" });
    let stream;
    try {
      stream = await media.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true },
      });
    } catch (e) {
      if (["NotAllowedError", "SecurityError", "PermissionDeniedError"].includes(e?.name)) {
        setView({ ...INITIAL, status: "blocked" });
      } else {
        setView({
          ...INITIAL,
          problem: { title: "Quest Board can’t find a microphone", text: "Connect a microphone, then start recording." },
        });
      }
      return;
    }

    // The server's side: close a part an earlier page left open, then open a new one.
    let room;
    let part;
    try {
      room = await fetchRoomRecording(sessionId);
      if (room.open_seq != null) await closeRoomPart(sessionId, room.open_seq);
      part = await createRoomPart(sessionId, { kind: "mic", content_type: baseType(mime) });
    } catch (e) {
      stream.getTracks().forEach((t) => t.stop());
      setView({ ...INITIAL, problem: refusal("Quest Board couldn’t start the recording", e) });
      return;
    }

    const r = {
      status: "recording",
      stream,
      seq: part.seq,
      chunkBytes: room.chunk_bytes || DEFAULT_CHUNK,
      base: room.total_seconds ?? 0,
      startedAt: Date.now(),
      queue: [],
      queuedBytes: 0,
      sentBytes: 0,
      sentSeconds: 0,
      offline: false,
      endSession: false,
      lowSince: null,
      onUnload: (ev) => {
        if (run.current?.queue.length) {
          ev.preventDefault();
          ev.returnValue = "";
        }
      },
      onVisible: () => {
        if (document.visibilityState === "visible" && run.current?.status === "recording") acquireWake(run.current);
      },
    };
    run.current = r;

    // The level: an analyser beside the recorder.
    try {
      const AC = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (AC) {
        r.ctx = new AC();
        const analyser = r.ctx.createAnalyser();
        analyser.fftSize = 1024;
        r.ctx.createMediaStreamSource(stream).connect(analyser);
        r.analyser = analyser;
        r.samples = new Uint8Array(analyser.fftSize);
      }
    } catch {
      r.analyser = null;
    }

    const recorder = new globalThis.MediaRecorder(stream, { mimeType: mime });
    r.recorder = recorder;
    recorder.ondataavailable = (ev) => enqueue(ev.data);
    recorder.onstop = () => {
      const cur = run.current;
      if (!cur || cur !== r || r.userStop) return;
      // Stopped under us: the device went to sleep, or the microphone went away.
      r.interrupted = true;
      r.stoppedAtMs = Date.now();
      wrapUp();
    };
    recorder.onerror = () => {
      try {
        if (recorder.state !== "inactive") recorder.stop();
      } catch {
        /* gone */
      }
    };
    stream.getTracks().forEach((t) => {
      t.onended = () => {
        if (run.current === r && !r.userStop && recorder.state !== "inactive") recorder.stop();
      };
    });

    window.addEventListener("beforeunload", r.onUnload);
    document.addEventListener("visibilitychange", r.onVisible);
    acquireWake(r);

    r.timer = setInterval(() => {
      if (r.dead || r.status !== "recording") return;
      let level = 0;
      if (r.analyser) {
        r.analyser.getByteTimeDomainData(r.samples);
        let sum = 0;
        for (const v of r.samples) sum += ((v - 128) / 128) ** 2;
        level = levelBars(Math.sqrt(sum / r.samples.length));
      }
      const now = Date.now();
      if (level <= QUIET_BARS) r.lowSince ??= now;
      else r.lowSince = null;
      publish({ level, quiet: r.lowSince != null && now - r.lowSince >= QUIET_AFTER_MS });
    }, 250);

    recorder.start(TIMESLICE_MS);
    publish();
  }, [enqueue, publish, sessionId, wrapUp]);

  const stop = useCallback(
    async ({ end = false } = {}) => {
      const r = run.current;
      if (!r || r.status !== "recording") return;
      r.userStop = true;
      r.endSession = end;
      r.stoppedAtMs = Date.now();
      clearInterval(r.timer);
      const stopped = new Promise((resolve) => {
        r.recorder.onstop = resolve;
      });
      try {
        if (r.recorder.state !== "inactive") r.recorder.stop();
      } catch {
        /* already stopped */
      }
      r.stream.getTracks().forEach((t) => t.stop());
      r.wake?.release?.().catch?.(() => {});
      r.status = "stopping";
      publish({ level: 0, quiet: false });
      await Promise.race([stopped, sleep(3000)]);
      await wrapUp();
    },
    [publish, wrapUp],
  );

  const retry = useCallback(() => wrapUp(), [wrapUp]);

  const dismiss = useCallback(() => {
    if (run.current?.status === "stopping") return;
    setView((v) => (v.status === "blocked" || v.status === "done" || v.problem ? { ...INITIAL } : v));
  }, []);

  return { ...view, start, stop, retry, dismiss, active: view.status === "recording" || view.status === "stopping" };
}

/** Keep the screen on while it records, where the browser lets us; silently not, where it doesn't. */
async function acquireWake(r) {
  try {
    if (!globalThis.navigator?.wakeLock?.request) return;
    r.wake = await globalThis.navigator.wakeLock.request("screen");
  } catch {
    /* refused (low battery, a hidden page): the recording goes on */
  }
}
