import { request } from "./client.js";

// ── Name generator ────────────────────────────────────────────────────────────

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

// ── Quests as pages (lane 8 PR 4, #734) ──────────────────────────────────────
//
// A quest is a wiki page of kind `quest` now, not a `plot_threads` row: its
// own audience does what `player_visible` did. Replaces the removed
// `.../planning/threads` (GM CRUD) and `.../quests` (the player-facing list) —
// full editing (objectives, status, the giver) is the wiki lane's own page;
// these two are the quick add the old Quests drawer had, and the list every
// member's own audience filters.

/** Every quest this member's audience lets them see, open ones first. */
export const fetchQuestPages = (campaignId) =>
  request(`/api/campaigns/${campaignId}/lore/quests`);

/** The Quests drawer's quick add (GM-only). `audience_kind` is `"table"` or
 * `"gm"` — `"gm"` (the default) matches what the old drawer's quick add did
 * (`player_visible: false`). */
/** A quest page's own facts (#925, D242): status, main, giver, reward,
 * sessions, and the objectives this reader may see. */
export const fetchQuestDetails = (campaignId, entryId) =>
  request(`/api/campaigns/${campaignId}/lore/${entryId}/quest`, { cache: false });

/** Change a quest (GM only): any of its facts; `objectives` replaces the list. */
export const updateQuestDetails = (campaignId, entryId, data) =>
  request(`/api/campaigns/${campaignId}/lore/${entryId}/quest`, {
    method: "PATCH",
    body: JSON.stringify(data),
    cache: false,
  });

export const createQuestPage = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/lore/quests`, {
    method: "POST",
    body: JSON.stringify(data),
  });
