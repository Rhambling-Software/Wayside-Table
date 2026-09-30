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

// Taking a card off is a soft delete (lane 5, #731): the card keeps its place,
// notes, scene, pin and reveal, and `restore` puts it back — D12's undo, for
// removal and for the sweep's "let it go". A removed card no longer comes
// back on the next read of the shelf.
export const deleteShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}`, { method: "DELETE" });

export const restoreShelfCard = (sessionId, cardId) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/restore`, { method: "POST" });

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

// ── Warm cold-open (#248) ────────────────────────────────────────────────────
//
// What makes session N+1 start warm: the previous session's recap, the loops
// still open, and how many cards rode in from earlier. All derived server-side
// on read, so it never goes stale against the campaign.

export const fetchShelfColdOpen = (sessionId) =>
  request(`/api/sessions/${sessionId}/shelf/cold-open`, { cache: false });

// ── Reveal to table (#245) ───────────────────────────────────────────────────
//
// A card is GM-only until revealed. Revealing shows its *player-safe layer*
// (`player_text`) on the chosen surfaces and records what was shown, frozen at
// that moment. `targets` is a list of surface names — currently "players" (the
// logged-in table view) and "discord"; the backend registry is what decides the
// full set, so a future surface needs no change here beyond passing its name.
//
// 422 if the card has no player-safe text yet, or a target can't be dispatched
// to (e.g. Discord without a channel configured) — dispatch is all-or-nothing.

export const revealShelfCard = (sessionId, cardId, { playerText, targets }) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/reveal`, {
    method: "POST",
    body: JSON.stringify({ player_text: playerText ?? null, targets }),
  });

// Readable by every campaign member — this is the players' surface, not the GM's.
export const fetchSessionReveals = (sessionId) =>
  request(`/api/sessions/${sessionId}/revealed`, { cache: false });

export const revokeSessionReveal = (sessionId, revealId) =>
  request(`/api/sessions/${sessionId}/revealed/${revealId}/revoke`, {
    method: "POST",
  });

// A rules card's own hit points and conditions (D207; lane 11 route #19): the
// ops a sheet's hot half takes — `{path: "hp", op, value, part?}` and
// `{path: "conditions.<slug>", op, value}`. → `{resources, hp_max}`.
export const postShelfCardResources = (sessionId, cardId, ops) =>
  request(`/api/sessions/${sessionId}/shelf/${cardId}/resources`, {
    method: "POST",
    body: JSON.stringify({ ops }),
  });
