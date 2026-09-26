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
