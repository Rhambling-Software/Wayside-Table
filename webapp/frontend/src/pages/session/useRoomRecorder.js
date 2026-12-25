/**
 * Recording the room from this device's microphone (#1541, D392; the drawing's
 * `micPanel`).
 *
 * The browser records and sends the audio to Wayside Table **in pieces as it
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
 * - A muted microphone (a phone call, another app) is said, not called quiet.
 * - **One device records at a time (#1728, D407).** Start on a session another
 *   device is recording does nothing until the GM chooses "Take over", which
 *   closes that device's part. The other device hears of it on its next piece,
 *   stops, and says what it hadn't sent.
 * - A Screen Wake Lock while it records, taken again when the page comes back
 *   (skipped where the browser has none); and a warning before Wayside Table is
 *   closed or reloaded while it records or is still sending.
 *
 * **It belongs to the app, not to the page (#1726).** `RoomRecorderProvider`
 * holds one recorder above the routes, so opening another page of Wayside Table
 * leaves it running; the panel attaches to it and lets go again. A recorder is
 * for the session it was started on, whichever page is open. With no provider
 * above it (a test of the panel alone) the hook keeps a recorder of its own,
 * which goes when the component does.
 *
 * Once a recorder is let go (`dead`) it does nothing more on the server: what
 * was sent is saved, and the GM decides whether to add the rest or end it there.
 *
 * Everything the browser provides is read when Start is pressed, so tests
 * stand in for it.
 */

import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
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
  takenOverText,
  transient,
} from "./roomRecording.js";
import { holderOf, isElsewhere, writeMark } from "./recordingMark.js";
import { RecorderContext } from "./recorderContext.js";

const TIMESLICE_MS = 5000;
const DEFAULT_CHUNK = 8 * 1024 * 1024;

export const INITIAL = {
  sessionId: null, // whose recording this is, and what to call it
  label: null,
  since: null, // when a clock that reads `elapsed` would have started, while it records
  stopped: false, // the microphone stopped by itself, with nobody on the panel to see it
  status: "idle", // idle | starting | recording | stopping | done | blocked
  offline: false,
  elapsed: 0,
  sentSeconds: 0,
  level: 0,
  quiet: false,
  muted: false,
  progress: null,
  problem: null,
};

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const refusal = (title, e) => ({ title, text: e?.message || "Try again." });

/** Someone would lose something if this went away now. */
export const isBusy = (status) => status === "starting" || status === "recording" || status === "stopping";

/** The recorder itself: one at a time, for the session it was started on. */
export function useRecorderEngine() {
  const [view, setView] = useState(INITIAL);
  // The session whose panel is on screen; null while the GM is on another page.
  const [watched, setWatched] = useState(null);
  const run = useRef(null);
  const starting = useRef(null);
  const watcher = useRef(null);

  /** The panel's callbacks, while the panel for this session is on screen. */
  const watcherOf = (id) => (watcher.current?.sessionId === id ? watcher.current : null);

  /** Everything the page holds for a recording: devices, timers, listeners. */
  const release = useCallback(() => {
    if (starting.current) starting.current.dead = true;
    starting.current = null;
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
    window.removeEventListener("pagehide", r.onHide);
    writeMark(r.sessionId, r.seq, false);
    run.current = null;
  }, []);

  useEffect(() => release, [release]);

  const publish = useCallback((patch = {}) => {
    const r = run.current;
    if (!r) return;
    const elapsed = r.base + (r.stoppedAtMs ?? Date.now()) / 1000 - r.startedAt / 1000;
    setView((v) => ({
      ...v,
      sessionId: r.sessionId,
      label: r.label,
      since: r.startedAt - r.base * 1000,
      stopped: Boolean(r.interrupted),
      status: r.status,
      offline: r.offline,
      elapsed,
      sentSeconds: r.base + r.sentSeconds,
      muted: r.muted && r.status === "recording",
      progress: r.status === "stopping" && r.queuedBytes > 0 ? r.sentBytes / r.queuedBytes : null,
      ...patch,
    }));
  }, []);

  /** Another device or tab closed this recording's part, to carry on itself or to end it (#1728). */
  const takenOver = useCallback(
    (r) => {
      r.userStop = true;
      const saved = r.base + r.sentSeconds;
      const lost = ((r.stoppedAtMs ?? Date.now()) - r.startedAt) / 1000 - r.sentSeconds;
      release();
      const panel = watcherOf(r.sessionId);
      setView({
        ...INITIAL,
        sessionId: r.sessionId,
        label: r.label,
        stopped: !panel, // with no panel on screen, the bar has to say it
        problem: { title: "This recording was stopped from another device", text: takenOverText(saved, lost) },
      });
      panel?.handlers.current.onChanged?.();
      panel?.handlers.current.onSettled?.();
    },
    [release],
  );

  /** The pieces, in order. One loop at a time; it ends when the queue is empty or something is refused. */
  const pump = useCallback(() => {
    const r = run.current;
    if (!r || r.pumping) return r?.pumping;
    r.pumping = (async () => {
      let attempt = 0;
      while (r.queue.length && !r.dead && !r.fatal) {
        const item = r.queue[0];
        try {
          await putRoomPart(r.sessionId, r.seq, item.blob, { offset: item.offset, seconds: item.seconds });
          r.queue.shift();
          r.sentBytes += item.size;
          r.sentSeconds = item.seconds;
          attempt = 0;
          r.offline = false;
          publish();
        } catch (e) {
          if (r.dead) break;
          const have = e?.status === 409 ? serverBytes(e) : null;
          if (have != null && e.body.part.closed_at) {
            for (const q of r.queue) if (q.offset + q.size <= have) r.sentSeconds = q.seconds;
            takenOver(r);
          } else if (have != null && have > item.offset) {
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
            r.fatal = refusal("Wayside Table couldn’t save the recording", e);
            publish({ problem: r.fatal });
          }
        }
      }
      r.pumping = null;
    })();
    return r.pumping;
  }, [publish, takenOver]);

  const enqueue = useCallback(
    (blob) => {
      const r = run.current;
      if (!r || !blob?.size) return;
      writeMark(r.sessionId, r.seq, true);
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

  /** A call that is tried again while Wayside Table can't be reached. */
  const persistently = useCallback(
    async (r, fn) => {
      let attempt = 0;
      for (;;) {
        // Let go while this waited: finishing now would end the evening on a
        // recording whose last minutes were never sent.
        if (r.dead) throw new Error("The recorder was let go.");
        try {
          const out = await fn();
          r.offline = false;
          publish();
          return out;
        } catch (e) {
          if (!transient(e) || r.dead) throw e;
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
    if (!r || r.wrapping) return;
    r.wrapping = true;
    r.status = "stopping";
    r.fatal = null;
    publish({ problem: null });
    try {
      while (r.queue.length && !r.dead) {
        await pump();
        if (r.fatal) throw Object.assign(new Error(r.fatal.text), { shown: true });
      }
      await persistently(r, () => closeRoomPart(r.sessionId, r.seq));
      if (!r.interrupted) {
        // Another device went on with it while this one was out of reach: the recording is that one's to end.
        const room = await persistently(r, () => fetchRoomRecording(r.sessionId));
        if (room.open_seq != null && room.open_seq !== r.seq) {
          takenOver(r);
          return;
        }
        await persistently(r, () => finishRoomRecording(r.sessionId, { endSession: r.endSession }));
      }
    } catch (e) {
      if (!r.dead && !e?.shown) publish({ problem: refusal("Wayside Table couldn’t finish the recording", e) });
      return;
    } finally {
      r.wrapping = false;
    }
    if (r.dead) return;
    release();
    const panel = watcherOf(r.sessionId);
    if (r.interrupted) {
      // The panel reads what was kept and says where it stopped. With no panel
      // on screen, the bar has to say it (#1726).
      setView(panel ? INITIAL : { ...INITIAL, sessionId: r.sessionId, label: r.label, stopped: true });
    } else {
      setView(panel ? { ...INITIAL, sessionId: r.sessionId, label: r.label, status: "done" } : INITIAL);
      panel?.handlers.current.onChanged?.();
    }
    panel?.handlers.current.onSettled?.();
  }, [persistently, pump, publish, release, takenOver]);

  /** Start on *sessionId*. `takeOver` stops the device that is recording it now; without it, that one is left alone. */
  const start = useCallback(async (sessionId, label = null, { takeOver = false } = {}) => {
    if (run.current || starting.current) return;
    const mine = { ...INITIAL, sessionId, label };
    const mime = pickMimeType();
    const media = globalThis.navigator?.mediaDevices;
    if (!media?.getUserMedia || !globalThis.MediaRecorder || !mime) {
      setView({
        ...mine,
        problem: {
          title: "This browser can’t record",
          text: "Wayside Table needs a browser that can record from the microphone. Record from Discord or upload a file instead.",
        },
      });
      return;
    }
    // Let go while the browser or the server is still answering (signed out):
    // nothing may start recording after that.
    const attempt = { dead: false };
    starting.current = attempt;
    setView({ ...mine, status: "starting" });
    let stream;
    try {
      stream = await media.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: true },
      });
    } catch (e) {
      if (attempt.dead) return;
      starting.current = null;
      if (["NotAllowedError", "SecurityError", "PermissionDeniedError"].includes(e?.name)) {
        setView({ ...mine, status: "blocked" });
      } else {
        setView({
          ...mine,
          problem: { title: "Wayside Table can’t find a microphone", text: "Connect a microphone, then start recording." },
        });
      }
      return;
    }
    const letGo = () => stream.getTracks().forEach((t) => t.stop());
    if (attempt.dead) return letGo();

    // The server's side: close a part an earlier page left open, then open a new one.
    let room;
    let part;
    try {
      room = await fetchRoomRecording(sessionId);
      if (attempt.dead) return letGo();
      if (!takeOver && isElsewhere(holderOf(sessionId, room))) {
        letGo();
        starting.current = null;
        setView(INITIAL);
        watcherOf(sessionId)?.handlers.current.onSettled?.();
        return;
      }
      if (room.open_seq != null) {
        await closeRoomPart(sessionId, room.open_seq);
        // What the other device sent up to the moment it was stopped counts too.
        room = await fetchRoomRecording(sessionId);
        if (attempt.dead) return letGo();
      }
      part = await createRoomPart(sessionId, { kind: "mic", content_type: baseType(mime) });
    } catch (e) {
      letGo();
      if (attempt.dead) return;
      starting.current = null;
      setView({ ...mine, problem: refusal("Wayside Table couldn’t start the recording", e) });
      return;
    }
    if (attempt.dead) {
      letGo();
      closeRoomPart(sessionId, part.seq).catch(() => {});
      return;
    }
    starting.current = null;

    const r = {
      sessionId,
      label,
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
      muted: false,
      onHide: () => writeMark(sessionId, part.seq, false),
      onUnload: (ev) => {
        // Always, not only with pieces unsent: closing it stops the recording.
        ev.preventDefault();
        ev.returnValue = "";
      },
      onVisible: () => {
        if (document.visibilityState !== "visible" || run.current?.status !== "recording") return;
        acquireWake(run.current);
        wakeMeter(run.current);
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
      // A phone call or another app has the microphone: silence that is not a quiet room.
      const muted = (is) => () => {
        r.muted = is;
        r.lowSince = null;
        if (!is) wakeMeter(r);
        if (run.current === r) publish({ quiet: false });
      };
      t.onmute = muted(true);
      t.onunmute = muted(false);
      if (t.muted) r.muted = true;
    });

    window.addEventListener("beforeunload", r.onUnload);
    window.addEventListener("pagehide", r.onHide);
    document.addEventListener("visibilitychange", r.onVisible);
    writeMark(sessionId, part.seq, true);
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
      if (level <= QUIET_BARS && !r.muted) r.lowSince ??= now;
      else r.lowSince = null;
      publish({ level, quiet: r.lowSince != null && now - r.lowSince >= QUIET_AFTER_MS });
    }, 250);

    recorder.start(TIMESLICE_MS);
    publish();
  }, [enqueue, publish, wrapUp]);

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

  /** After a refusal: go on sending while it records, or go on finishing once it stopped. */
  const retry = useCallback(() => {
    const r = run.current;
    if (r?.status !== "recording") return wrapUp();
    r.fatal = null;
    publish({ problem: null });
    return pump();
  }, [publish, pump, wrapUp]);

  /** Let go of everything, and forget it: signed out. What was sent is saved. */
  const reset = useCallback(() => {
    release();
    setView(INITIAL);
  }, [release]);

  /** A session's panel is on screen. Returns what to call when it leaves. */
  const attach = useCallback((sessionId, handlers) => {
    const me = { sessionId, handlers };
    watcher.current = me;
    setWatched(sessionId);
    // The panel says where it stopped, from what the server kept. What another device did to it, only this one knows.
    setView((v) =>
      v.stopped && v.status === "idle" && v.sessionId === sessionId
        ? { ...INITIAL, sessionId, label: v.label, problem: v.problem }
        : v,
    );
    return () => {
      if (watcher.current !== me) return;
      watcher.current = null;
      setWatched(null);
      // "Sent", "blocked" and a refused start are the panel's to say, once.
      setView((v) => (isBusy(v.status) || v.stopped ? v : INITIAL));
    };
  }, []);

  return useMemo(
    () => ({ view, watched, start, stop, retry, reset, attach }),
    [view, watched, start, stop, retry, reset, attach],
  );
}

/** The recorder, as one session's panel sees it. */
export function useRoomRecorder(sessionId, { onChanged, onSettled, label = null } = {}) {
  const shared = useContext(RecorderContext);
  const own = useRecorderEngine();
  const { view, attach, start, stop, retry } = shared ?? own;

  const handlers = useRef({});
  useEffect(() => {
    handlers.current = { onChanged, onSettled };
  });
  useEffect(() => attach(sessionId, handlers), [attach, sessionId]);

  const begin = useCallback(() => start(sessionId, label), [start, sessionId, label]);
  const takeOver = useCallback(() => start(sessionId, label, { takeOver: true }), [start, sessionId, label]);
  const other = view.sessionId !== sessionId;
  const seen = other ? INITIAL : view;
  return {
    ...seen,
    start: begin,
    takeOver,
    stop,
    retry,
    active: seen.status === "recording" || seen.status === "stopping",
    // This device is already recording another session, and has one microphone.
    elsewhere: other && isBusy(view.status) ? { sessionId: view.sessionId, label: view.label } : null,
  };
}

/** The level meter's clock, which a phone call or a hidden page can suspend; without it every room reads as silent. */
function wakeMeter(r) {
  if (r.ctx && r.ctx.state !== "running") r.ctx.resume?.()?.catch?.(() => {});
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
