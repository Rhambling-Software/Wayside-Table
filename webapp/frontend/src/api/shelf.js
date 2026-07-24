import { request } from "./client.js";

// ── Session Reference Shelf (#239) ─────────────────────────────────────────────
//
// A per-session, GM-only board of reference cards (generated content or pinned
// wiki entries). Each card carries a server-captured `snapshot`, a board
// `position`, `tonight_notes`, and a `scene` tag.

export const fetchShelf = (sessionId) =>
  request(`/api/sessions/${sessionId}/shelf`, { cache: false });

export const addShelfCard = (sessionId, payload) =>
  request(`/api/sessions/${sessionId}/shelf`, {
    method: "POST",
    body: JSON.stringify(payload),
  });

export const updateShelfCard = (sessionId, cardId, patch) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });

export const deleteShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}`, { method: "DELETE" });

// ── Carry-forward pins (#254) ────────────────────────────────────────────────
//
// Pinning a card keeps it on the shelf across sessions; `pin_origin_session_id`
// on the returned card tracks which session it was originally pinned from.

export const pinShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/pin`, { method: "POST" });

export const unpinShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/unpin`, { method: "POST" });

// ── Copy from another session (#254 PR 2) ────────────────────────────────────
//
// Copies a source session's cards onto this one as one-off cards (respecting
// one-wiki-card-per-session), returning this session's full merged shelf.

export const copyShelfFrom = (sessionId, sourceId) =>
  request(`/api/sessions/${sessionId}/shelf/copy-from/${sourceId}`, {
    method: "POST",
  });

// ── End-of-session sweep (#247) ──────────────────────────────────────────────
//
// Promotes a shelf card to the campaign wiki, creating/targeting an entry and
// starting an AI clean-up draft on it. Returns `{ entry_id, draft_id }` — the
// caller links to the draft review page. 404 if the card isn't on this
// session's shelf; 422 if that entry already has an open draft.

export const promoteShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/promote`, { method: "POST" });
