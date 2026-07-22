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
