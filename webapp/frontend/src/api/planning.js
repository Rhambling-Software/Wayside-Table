import { request } from "./client.js";

// ── Name generator ────────────────────────────────────────────────────────────

export const triggerNamePrefetch = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/prefetch-names`, { method: "POST" });

// A ready-made set is a `names` run too (#693): `result_id` names it, and
// `sessionId` is the sheet it was made for. Never from the cache, so each
// press is its own run.
export const getCachedNameOptions = (campaignId, category, sessionId = null) =>
  request(
    `/api/campaigns/${campaignId}/planning/names/${category}${
      sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ""
    }`,
    { cache: false },
  );

export const saveCanonicalName = (sessionId, data) =>
  request(`/api/sessions/${sessionId}/canonical-names`, {
    method: "POST",
    body: JSON.stringify(data),
  });

// ── Planning (PREP-4, lane 6) ─────────────────────────────────────────────────

/** The page in one read: sessions ahead, pins, scenes, arcs, quests, For later. */
export const fetchPlanning = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning`, { cache: false });

/** P8(a): stops at the last session played. Answers `{ stopped_at, pin }`. */
export const unpinFromPlanning = (campaignId, pinId) =>
  request(`/api/campaigns/${campaignId}/pins/${pinId}/unpin`, { method: "POST" });

/** Its undo: the same pin, carried forward again. */
export const pinAgainFromPlanning = (campaignId, pinId) =>
  request(`/api/campaigns/${campaignId}/pins/${pinId}/pin-again`, { method: "POST" });

/** Put the arcs in this order, either way (PR-053, IS-351). */
export const reorderArcs = (campaignId, ids) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/order`, {
    method: "PUT",
    body: JSON.stringify({ ids }),
  });

/** Delete's undo: the arc comes back where it was, with its notes. */
export const restoreArc = (campaignId, arcId) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/${arcId}/restore`, { method: "POST" });

// ── Arc board ─────────────────────────────────────────────────────────────────

export const fetchArcs = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/arcs`);

export const createArc = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/planning/arcs`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateArc = (campaignId, arcId, data) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/${arcId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteArc = (campaignId, arcId) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/${arcId}`, { method: "DELETE" });

// ── Beat notes ────────────────────────────────────────────────────────────────

// The read half of the pair (#303), GM-only and campaign-scoped exactly like
// the PATCH below. `cache: false` is load-bearing, not cosmetic: the shared
// client caches GETs for 15s, and every caller here is reading the *current*
// value in order to compose a full-replace write from it. A cached body would
// reintroduce the bug this endpoint exists to close — composing an append
// against notes that have since moved on. Same reasoning as `fetchWorkbenchResult`.
export const fetchBeatNotes = (campaignId, sessionId) =>
  request(`/api/campaigns/${campaignId}/planning/sessions/${sessionId}/beat-notes`, {
    cache: false,
  });

// expectedUpdatedAt is optional (#403) — the session version the caller last
// loaded. Omitted, the write proceeds unconditionally (JSON.stringify drops
// an undefined value); the response is `{ beat_notes, updated_at }`.
export const updateBeatNotes = (campaignId, sessionId, beat_notes, expectedUpdatedAt) =>
  request(`/api/campaigns/${campaignId}/planning/sessions/${sessionId}/beat-notes`, {
    method: "PATCH",
    body: JSON.stringify({ beat_notes, expected_updated_at: expectedUpdatedAt }),
  });

// ── Plot threads ──────────────────────────────────────────────────────────────

export const fetchThreads = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/threads`);

export const createThread = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/planning/threads`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateThread = (campaignId, threadId, data) =>
  request(`/api/campaigns/${campaignId}/planning/threads/${threadId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteThread = (campaignId, threadId) =>
  request(`/api/campaigns/${campaignId}/planning/threads/${threadId}`, { method: "DELETE" });

// ── Player-visible quest log ─────────────────────────────────────────────────

export const fetchQuests = (campaignId) =>
  request(`/api/campaigns/${campaignId}/quests`);
