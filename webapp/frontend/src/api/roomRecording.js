/**
 * Recording the room (#1541, D392 to D396): the browser's microphone or a file,
 * sent in pieces, and the voices the GM names afterwards. The contract is
 * `docs/design/room-recording.md`; every call is the GM's.
 */

import { ApiError, request } from "./client.js";
import { refusalText } from "./refusal.js";

const base = (sessionId) => `/api/sessions/${sessionId}/room-recording`;

/** How long one call may take before it is tried again; a piece gets longer the bigger it is. */
const ANSWER_MS = 30_000;
const PIECE_MS = 20_000;
const SLOWEST_BYTES_PER_MS = 16;

/**
 * Give up on a call that hangs (#1728): a connection that died without saying so
 * would otherwise hold the queue for good. It fails like a lost connection does,
 * with no status, so the caller tries again; the caller's own abort stays an abort.
 */
async function within(ms, call, signal) {
  const own = new AbortController();
  let late = false;
  const timer = setTimeout(() => {
    late = true;
    own.abort();
  }, ms);
  const relay = () => own.abort();
  if (signal?.aborted) relay();
  signal?.addEventListener("abort", relay, { once: true });
  try {
    return await call(own.signal);
  } catch (e) {
    if (late) throw new Error("Wayside Table took too long to answer.", { cause: e });
    throw e;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", relay);
  }
}

/** `{parts, open_seq, live, total_bytes, total_seconds, max_bytes, chunk_bytes}`; never cached, it is read to resume. `live`: a microphone is feeding it now. */
export const fetchRoomRecording = (sessionId, options = {}) =>
  request(base(sessionId), { ...options, cache: false });

/** A new part: `{kind: "mic"|"file", content_type, filename?, size?}`. */
export const createRoomPart = (sessionId, body) =>
  request(`${base(sessionId)}/parts`, { method: "POST", body: JSON.stringify(body) });

/**
 * One piece, appended only when `offset` is where the server is. A direct
 * fetch rather than the shared client: a piece every few seconds would empty
 * the client's read cache and wake every listener of a write each time.
 * A 409 carries the part under `error.body.part`, so the caller resumes from
 * the server's count, or learns that the part was closed from elsewhere.
 */
export function putRoomPart(sessionId, seq, blob, { offset, seconds, signal } = {}) {
  const query = new URLSearchParams({ offset: String(offset) });
  if (seconds != null) query.set("seconds", String(Math.round(seconds * 10) / 10));
  const send = async (stop) => {
    const response = await fetch(`${base(sessionId)}/parts/${seq}?${query}`, {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/octet-stream" },
      body: blob,
      signal: stop,
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new ApiError(refusalText(body?.detail) ?? `Request failed: ${response.status}`, response.status, body);
    }
    return response.json();
  };
  return within(PIECE_MS + (blob?.size ?? 0) / SLOWEST_BYTES_PER_MS, send, signal);
}

export const closeRoomPart = (sessionId, seq) =>
  within(ANSWER_MS, (signal) => request(`${base(sessionId)}/parts/${seq}/close`, { method: "POST", signal }));

/** Join the parts and start the transcript; `endSession` marks the session played. Asking twice is safe. */
export const finishRoomRecording = (sessionId, { endSession = false } = {}) =>
  within(ANSWER_MS, (signal) =>
    request(`${base(sessionId)}/finish`, {
      method: "POST",
      body: JSON.stringify({ end_session: endSession }),
      signal,
    }),
  );

/** Throw away one part, before the recording is finished; the other parts are kept. */
export const deleteRoomPart = (sessionId, seq) =>
  request(`${base(sessionId)}/parts/${seq}`, { method: "DELETE" });

/* ── Naming the voices ─────────────────────────────────────────────────── */

/** `{voices: [{number, seconds, turns, may_be_several, clips, assignment, user_id}], named_at, can_write}` */
export const fetchVoices = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/voices`, { ...options, cache: false });

/** "Save for later": `voices` is `[{number, assignment, user_id}]`. */
export const saveVoices = (sessionId, voices) =>
  request(`/api/sessions/${sessionId}/voices`, { method: "PUT", body: JSON.stringify({ voices }) });

/** "Write the summary": the same body, then the summary stage runs. */
export const writeSummaryFromVoices = (sessionId, voices) =>
  request(`/api/sessions/${sessionId}/voices/write-summary`, { method: "POST", body: JSON.stringify({ voices }) });

/** The address of a voice's clip (`i` counts from 0), for an `<audio>` element. */
export const voiceClipUrl = (sessionId, number, i) => `/api/sessions/${sessionId}/voices/${number}/clips/${i}`;

/** The lines of a voice, with the seq the transcript's lines lack (a contract addition, see room-recording.md). */
export const fetchVoiceSegments = (sessionId, number, options = {}) =>
  request(`/api/sessions/${sessionId}/transcript-segments?voice=${number}`, { ...options, cache: false });

/** Name one line of a "More than one person" voice; `assignment` null puts it back to "Voice N". */
export const nameSegment = (sessionId, seq, { assignment, user_id = null }) =>
  request(`/api/sessions/${sessionId}/transcript-segments/${seq}`, {
    method: "PATCH",
    body: JSON.stringify({ assignment, user_id }),
  });
