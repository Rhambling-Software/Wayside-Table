/**
 * Foundry connection API client (#5, #6): the status of the world a campaign
 * is paired with, the one-time pairing code, and taking a pairing away.
 *
 * The wire shapes are `docs/design/foundry-connection.md`, "HTTP". No token is
 * ever in a body; errors are `{detail}`.
 */

import { request } from "./client.js";

const base = (campaignId) => `/api/campaigns/${campaignId}/foundry`;

/** `{world, link, gms, module, can_unpair}`. GM only. */
export const fetchFoundry = (campaignId, options = {}) => request(base(campaignId), options);

/** `{code: "ABCD-EFGH", expires_at}`: valid ten minutes, used once. */
export const makePairingCode = (campaignId, options = {}) =>
  request(`${base(campaignId)}/pairing-code`, { ...options, method: "POST" });

/** Revoke one Foundry GM's pairing. The owner, or whoever paired that GM. */
export const removeFoundryGm = (campaignId, tokenId, options = {}) =>
  request(`${base(campaignId)}/gms/${tokenId}`, { ...options, method: "DELETE" });

/** Unpair the world: every GM's pairing goes. Owner only. */
export const unpairFoundry = (campaignId, options = {}) =>
  request(base(campaignId), { ...options, method: "DELETE" });

/* ── Sending things to Foundry (#9) ──────────────────────────────────────── */

/**
 * Send one thing as an actor: `{source_type, source_id, source_index?, force?}`.
 * 202 or 200: `{command, delivery: "now" | "waiting" | "unchanged", warning?}`.
 */
export const pushToFoundry = (campaignId, body, options = {}) =>
  request(`${base(campaignId)}/push`, { ...options, method: "POST", body: JSON.stringify(body) });

/**
 * Where a source stands, for the button after a reload and while it is being
 * sent: `{linked, last_pushed_at, command}`. Never cached: it is polled.
 */
export const fetchPushStatus = (campaignId, { sourceType, sourceId, sourceIndex = 0 }, options = {}) => {
  const q = new URLSearchParams({
    source_type: sourceType,
    source_id: sourceId,
    source_index: String(sourceIndex),
  });
  return request(`${base(campaignId)}/push-status?${q}`, { ...options, cache: false });
};

/** `status` is `waiting` (queued or sent) or `recent` (the last 20): `{commands: [...]}`. */
export const fetchFoundryCommands = (campaignId, status, options = {}) =>
  request(`${base(campaignId)}/commands?status=${status}`, { ...options, cache: false });

/** Cancel a command that is still queued. 204; 409 once it has been sent. */
export const cancelFoundryCommand = (campaignId, commandId, options = {}) =>
  request(`${base(campaignId)}/commands/${commandId}`, { ...options, method: "DELETE" });

/* ── Members: the world's characters (#8) ────────────────────────────────── */

/**
 * `{synced_at, connected, supported, actors: [{document_id, name, owners,
 * summary, character_id}]}`. GM only; 404 when the campaign has no world.
 */
export const fetchFoundryActors = (campaignId, options = {}) =>
  request(`${base(campaignId)}/actors`, { ...options, cache: false });

/** Ask the world to send its characters again. 202; 409 when it is not open. */
export const refreshFoundryActors = (campaignId, options = {}) =>
  request(`${base(campaignId)}/actors/refresh`, { ...options, method: "POST" });

/** Say which member a Foundry user is, or (`memberId` null) that none is. GM only. */
export const linkFoundryUser = (campaignId, foundryUserId, memberId, options = {}) =>
  request(`${base(campaignId)}/users/${encodeURIComponent(foundryUserId)}`, {
    ...options,
    method: "PUT",
    body: JSON.stringify({ member_id: memberId }),
  });

/** Link a character to an actor, or unlink it with `documentId` null. GM only. */
export const linkFoundryActor = (campaignId, characterId, documentId, options = {}) =>
  request(`/api/campaigns/${campaignId}/characters/${characterId}/foundry`, {
    ...options,
    method: "PUT",
    body: JSON.stringify({ document_id: documentId }),
  });

/* ── A linked character's sheet (#1249) ──────────────────────────────────── */

const sheetBase = (campaignId, characterId) =>
  `/api/campaigns/${campaignId}/characters/${characterId}/foundry`;

/**
 * Where a character's sheet stands with Foundry, read from its page (the sheet
 * page knows its page): `{available, character_id, state, ...}`. `state` is
 * `none`, `pending`, `linked` or `differs`. Never cached: it is polled.
 */
export const fetchPageFoundrySheet = (campaignId, entryId, options = {}) =>
  request(`/api/campaigns/${campaignId}/lore/${entryId}/foundry-sheet`, { ...options, cache: false });

/** Send to Foundry: `{command, delivery}`. 409 says why not (`detail`). */
export const sendCharacter = (campaignId, characterId, body = {}, options = {}) =>
  request(`${sheetBase(campaignId, characterId)}/send`, { ...options, method: "POST", body: JSON.stringify(body) });

/**
 * The one-time choice. `confirm: false` is the preview (what would change);
 * `true` makes it. `choice`: `quest_board` or `foundry`.
 */
export const chooseCharacterSource = (campaignId, characterId, body, options = {}) =>
  request(`${sheetBase(campaignId, characterId)}/choose`, { ...options, method: "POST", body: JSON.stringify(body) });

/** What differs between the build at the last sync and Foundry's now. */
export const fetchCharacterDiff = (campaignId, characterId, options = {}) =>
  request(`${sheetBase(campaignId, characterId)}/diff`, { ...options, cache: false });

/** Update from Foundry: a new version of the sheet. `{confirm, expected_version, expected_hash}`. */
export const updateFromFoundry = (campaignId, characterId, body, options = {}) =>
  request(`${sheetBase(campaignId, characterId)}/update`, { ...options, method: "POST", body: JSON.stringify(body) });

/* ── The party ledger and Foundry (#1464, D373, D374) ────────────────────── */

/**
 * What Foundry shows that the party ledger doesn't: `[{id, kind, character_id,
 * character_name, from_character_id, from_character_name, name, qty}]`.
 * `kind` is `gained`, `removed` or `moved`. GM only.
 */
export const fetchFoundrySuggestions = (campaignId, options = {}) =>
  request(`${base(campaignId)}/suggestions`, { ...options, cache: false });

/** One character's suggestions, from their page: `{suggestions, problem}`. GM only. */
export const fetchPageFoundrySuggestions = (campaignId, entryId, options = {}) =>
  request(`/api/campaigns/${campaignId}/lore/${entryId}/foundry-suggestions`, { ...options, cache: false });

/** Take a suggestion: the ledger changes. `action` `remove` or `pool` for an item Foundry no longer has. */
export const acceptFoundrySuggestion = (campaignId, suggestionId, action = null, options = {}) =>
  request(`${base(campaignId)}/suggestions/${suggestionId}/accept`, {
    ...options,
    method: "POST",
    body: JSON.stringify(action ? { action } : {}),
  });

/** "Not treasure": not offered again for that item. */
export const dismissFoundrySuggestion = (campaignId, suggestionId, options = {}) =>
  request(`${base(campaignId)}/suggestions/${suggestionId}/dismiss`, { ...options, method: "POST" });

/** The party ledger's lines a character holds, from their page: `[{id, name, qty, page}]`. */
export const fetchPageLedgerItems = (campaignId, entryId, options = {}) =>
  request(`/api/campaigns/${campaignId}/lore/${entryId}/ledger-items`, { ...options, cache: false });
