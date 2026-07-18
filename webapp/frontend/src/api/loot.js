/**
 * Party loot ledger, XP, and gold tracking API client (#112).
 *
 * Campaign-scoped CRUD for loot entries, XP awards, and gold ledger entries,
 * plus a combined totals endpoint (`loot-totals`) and read-only
 * session-scoped views used on the session detail page.
 *
 * Gold amounts are JSON **strings** on the wire — the backend stores them as
 * `Decimal` for precision — on both individual entries and every total in
 * `LedgerTotals.gold`. This module passes them through unchanged rather than
 * coercing to `Number`; callers should do the same and let the backend own
 * the arithmetic (the totals endpoint), or format-only client-side.
 */

import { request } from "./client.js";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}`;

// ── Loot ──────────────────────────────────────────────────────────────────

export const fetchLoot = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/loot`, options);

export const createLoot = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/loot`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateLoot = (campaignId, lootId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/loot/${lootId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

/** `holderUserId` null moves the entry back to the party pool. */
export const transferLoot = (campaignId, lootId, holderUserId, options = {}) =>
  request(`${campaignBase(campaignId)}/loot/${lootId}/transfer`, {
    ...options,
    method: "POST",
    body: JSON.stringify({ holder_user_id: holderUserId }),
  });

export const deleteLoot = (campaignId, lootId, options = {}) =>
  request(`${campaignBase(campaignId)}/loot/${lootId}`, {
    ...options,
    method: "DELETE",
  });

// ── XP ────────────────────────────────────────────────────────────────────

export const fetchXp = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/xp`, options);

export const createXp = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/xp`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const deleteXp = (campaignId, xpId, options = {}) =>
  request(`${campaignBase(campaignId)}/xp/${xpId}`, {
    ...options,
    method: "DELETE",
  });

// ── Gold ──────────────────────────────────────────────────────────────────

export const fetchGold = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/gold`, options);

export const createGold = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/gold`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const deleteGold = (campaignId, goldId, options = {}) =>
  request(`${campaignBase(campaignId)}/gold/${goldId}`, {
    ...options,
    method: "DELETE",
  });

// ── Totals ────────────────────────────────────────────────────────────────

export const fetchLedgerTotals = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/loot-totals`, options);

// ── Session-scoped reads (read-only — session detail page) ────────────────

export const fetchSessionLoot = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/loot`, options);

export const fetchSessionXp = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/xp`, options);

export const fetchSessionGold = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/gold`, options);
