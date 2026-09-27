import { request } from "./client.js";

// ── Scenes (#689, D33; lane 5, #731) ─────────────────────────────────────────
//
// A scene is the campaign's, not a word typed on a card: made once, it files
// cards on every session, can exist empty ("made in prep"), and is renamed in
// one place. The GM's alone. `card_count` is the given session's cards when
// `sessionId` is passed, and null otherwise.
//
// A taken name is a 409 whose body carries the scene that has it
// (`{ detail, scene }`, on the ApiError's `body`), so a page can file into
// that one instead of saying no.

const BASE = "/api/campaigns";

export const fetchScenes = (campaignId, { sessionId } = {}) =>
  request(
    `${BASE}/${campaignId}/scenes${sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ""}`,
    { cache: false },
  );

// `sessionId` is the session it is made for, when it is made on that
// session's prep sheet (lane 6): Planning reads it as "Made for Session 14".
export const createScene = (campaignId, { name, sort, sessionId } = {}) =>
  request(`${BASE}/${campaignId}/scenes`, {
    method: "POST",
    body: JSON.stringify({
      name,
      ...(sort == null ? {} : { sort }),
      ...(sessionId ? { session_id: sessionId } : {}),
    }),
  });

// Rename or reorder: `{ name?, sort? }`. A taken name is the same 409 as
// making one; a deleted scene is a 404.
export const updateScene = (campaignId, sceneId, changes) =>
  request(`${BASE}/${campaignId}/scenes/${sceneId}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });

// A soft delete (IS-318): its cards read as Unfiled but keep their pointer, so
// `restoreScene` files them back. Idempotent; answers the scene, deleted.
export const deleteScene = (campaignId, sceneId) =>
  request(`${BASE}/${campaignId}/scenes/${sceneId}`, { method: "DELETE" });

// D12's undo. A 409 when the name has been taken since.
export const restoreScene = (campaignId, sceneId) =>
  request(`${BASE}/${campaignId}/scenes/${sceneId}/restore`, { method: "POST" });
