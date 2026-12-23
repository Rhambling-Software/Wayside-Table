/**
 * Recording the room (#1541, D392 to D396): the browser's microphone or a file,
 * sent in pieces, and the voices the GM names afterwards. The contract is
 * `docs/design/room-recording.md`; every call is the GM's.
 */

import { ApiError, request } from "./client.js";

const base = (sessionId) => `/api/sessions/${sessionId}/room-recording`;

/** `{parts, open_seq, total_bytes, total_seconds, max_bytes, chunk_bytes}`; never cached, it is read to resume. */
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
 * the server's count.
 */
export async function putRoomPart(sessionId, seq, blob, { offset, seconds, signal } = {}) {
  const query = new URLSearchParams({ offset: String(offset) });
  if (seconds != null) query.set("seconds", String(Math.round(seconds * 10) / 10));
  const response = await fetch(`${base(sessionId)}/parts/${seq}?${query}`, {
    method: "PUT",
    credentials: "include",
    headers: { "Content-Type": "application/octet-stream" },
    body: blob,
    signal,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(body.detail ?? `Request failed: ${response.status}`, response.status, body);
  }
  return response.json();
}

export const closeRoomPart = (sessionId, seq) =>
  request(`${base(sessionId)}/parts/${seq}/close`, { method: "POST" });

/** Join the parts and start the transcript; `endSession` marks the session played. */
export const finishRoomRecording = (sessionId, { endSession = false } = {}) =>
  request(`${base(sessionId)}/finish`, { method: "POST", body: JSON.stringify({ end_session: endSession }) });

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
