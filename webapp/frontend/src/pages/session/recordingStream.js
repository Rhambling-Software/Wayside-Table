/**
 * One live recording stream per session per tab (#1247).
 *
 * The session page's panel and Table mode's bar both want the same
 * `/record/stream`. Each used to open its own; this registry opens one
 * EventSource on the first subscriber and closes it when the last one leaves,
 * fanning every reading out to all of them. The reconnect behaviour is the
 * one the hook always had: a read first, then the stream; when the stream
 * drops, read again and reconnect after two seconds. A campaign with no Discord
 * server has nothing to stream, so its stream ends at once every time: while
 * nothing is recording, each short-lived stream doubles the wait (#1152).
 *
 * A subscriber that arrives while a stream is already open is handed the last
 * reading (or the last failure) straight away, so it need not wait for the
 * next event.
 */

import { fetchRecordingLive } from "../../api/sessions.js";

/** How long a dropped stream waits before it tries again. */
export const RECONNECT_MS = 2000;
/** The longest wait, while nothing is recording. */
export const RECONNECT_MAX_MS = 60_000;
/** A stream that stayed open this long was a real one. */
const LASTED_MS = 10_000;

/** @type {Map<string, object>} */
const streams = new Map();

function openStream(sessionId) {
  const entry = {
    subscribers: new Set(),
    source: null,
    timer: null,
    gone: false,
    wait: RECONNECT_MS,
    // The last thing heard: { live } or { lost: true }; null until something is.
    last: null,
  };

  const emit = (message) => {
    if (entry.gone) return;
    entry.last = message;
    for (const sub of [...entry.subscribers]) {
      if (message.lost) sub.onLost?.();
      else sub.onLive?.(message.live);
    }
  };

  const read = () =>
    fetchRecordingLive(sessionId)
      .then((live) => emit({ live }))
      // A read we could not make says nothing about whether the bot is
      // recording: subscribers keep the last reading, marked as old.
      .catch(() => emit({ lost: true }));

  const close = () => {
    if (entry.source) {
      entry.source.close();
      entry.source = null;
    }
  };

  const connect = () => {
    if (entry.gone || typeof EventSource === "undefined") return;
    close();
    const source = new EventSource(`/api/sessions/${sessionId}/record/stream`);
    entry.source = source;
    const opened = Date.now();
    source.addEventListener("recording", (event) => {
      try {
        emit({ live: JSON.parse(event.data) });
      } catch {
        // A malformed event is skipped; the next one will do.
      }
    });
    source.onerror = () => {
      close();
      if (entry.gone) return;
      read();
      clearTimeout(entry.timer);
      const idle = entry.last?.live && !entry.last.live.active;
      if (!idle || Date.now() - opened >= LASTED_MS) entry.wait = RECONNECT_MS;
      entry.timer = setTimeout(connect, entry.wait);
      entry.wait = Math.min(entry.wait * 2, RECONNECT_MAX_MS);
    };
  };

  entry.stop = () => {
    entry.gone = true;
    clearTimeout(entry.timer);
    close();
  };

  read().finally(connect);
  return entry;
}

/**
 * Listen to a session's stream. `onLive(live)` gets each reading, `onLost()`
 * each failed read. Returns the unsubscribe function.
 */
export function subscribeRecording(sessionId, subscriber) {
  const key = String(sessionId);
  let entry = streams.get(key);
  const fresh = !entry;
  if (!entry) {
    entry = openStream(sessionId);
    streams.set(key, entry);
  }
  entry.subscribers.add(subscriber);
  if (!fresh && entry.last) {
    if (entry.last.lost) subscriber.onLost?.();
    else subscriber.onLive?.(entry.last.live);
  }
  const mine = entry;
  return () => {
    if (!mine.subscribers.delete(subscriber)) return;
    if (mine.subscribers.size === 0) {
      mine.stop();
      if (streams.get(key) === mine) streams.delete(key);
    }
  };
}
