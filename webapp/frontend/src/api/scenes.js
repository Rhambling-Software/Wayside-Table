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

export const createScene = (campaignId, { name, sort } = {}) =>
  request(`${BASE}/${campaignId}/scenes`, {
    method: "POST",
    body: JSON.stringify(sort == null ? { name } : { name, sort }),
  });
