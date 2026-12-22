/**
 * Handouts and the rules chapter (lane 8 page P6, WIKI-14 and WIKI-15, #734),
 * over lane 8 PR 5's server (§3.8).
 *
 * **A file is only ever read through the authorised files route**,
 * `/api/campaigns/{cid}/files/{id}` (W7): the server decides on every request
 * whether this reader may have it, and answers with an `X-Accel-Redirect` to
 * nginx's `internal` location. Nothing here builds a `/media/` address for an
 * attachment, and nothing must — `loreFileUrl` (`api/campaigns.js`) is the one
 * way to name a file.
 */

import { request } from "./client.js";

// Uploading a file and naming its address are `uploadLoreAttachment` and
// `loreFileUrl` in `api/campaigns.js` (shared with the editor's pasted
// pictures, lane 8 P3).

const BASE = "/api/campaigns";

/** A page's attachments, metadata only (`[{id, kind, bytes, pages, …}]`). */
export const fetchAttachments = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/attachments`, options);

/**
 * The handouts shown to the reader (#916): `[{session_id, session_number,
 * session_title, handouts: [{reveal_id, lore_entry_id, title, piece_label,
 * audience, revealed_at, files: [{id, kind, pages}]}]}]`, groups newest
 * first; a null `session_id` is "between sessions" (W8).
 */
export const fetchMyHandouts = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/handouts`, { cache: false, ...options });

/** Who a handout has been shown to (GM only): its live reveals, newest first. */
export const fetchHandoutReveals = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/reveals`, { cache: false, ...options });

/**
 * Show a handout (GM only). `{audience, discord, piece_label?, session_id?,
 * attachment_id?}` — `session_id` null is "between sessions" (W8).
 */
export const createHandoutReveal = (campaignId, entryId, body) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/reveals`, {
    method: "POST",
    body: JSON.stringify(body),
    errorMessage: "It was not shown",
  });

/** Take a reveal back (the Undo, §2.10). The server's own route; #896 makes
 *  it delete the Discord post and DMs as well — nothing here does that. */
export const revokeHandoutReveal = (campaignId, revealId) =>
  request(`${BASE}/${campaignId}/reveals/${revealId}/revoke`, {
    method: "POST",
    errorMessage: "It was not taken back",
  });

/** Settings → Wiki as any member reads it: `viewer_may_create` is what a new
 *  page from this reader does ("edit", "suggest" or null). */
export const fetchWikiSettings = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/settings`, options);

/* ── The rules (WIKI-15) ─────────────────────────────────────────────────── */

/** Search the campaign's loaded rules (`GET /game-systems/{key}/reference`). */
export const searchRules = (systemKey, campaignId, q, { limit = 25, signal } = {}) => {
  const params = new URLSearchParams({ limit: String(limit) });
  // No campaign is the library: the server's packs alone (#1241).
  if (campaignId) params.set("campaign_id", campaignId);
  if (q) params.set("q", q);
  return request(`/api/game-systems/${encodeURIComponent(systemKey)}/reference?${params}`, { signal });
};

/** "Make it ours" (IS-068): a new page that remembers its rules entry. GM only. */
export const makeRuleOurs = (referenceId, campaignId, title) =>
  request(`/api/reference/${referenceId}/make-ours`, {
    method: "POST",
    body: JSON.stringify({ campaign_id: campaignId, title }),
    errorMessage: "The page was not made",
  });

function printQuery({ reveal, card } = {}) {
  const q = new URLSearchParams();
  for (const id of reveal ?? []) q.append("reveal", id);
  if (card) q.set("card", card);
  const qs = q.toString();
  return qs ? `?${qs}` : "";
}

/** The print page's address: all of tonight's, or `{reveal: [ids]}`, or `{card: id}` (#1554). */
export const printHandoutsPath = (sessionId, which) => `/sessions/${sessionId}/print${printQuery(which)}`;

/** Open the print page in a new tab (#1554). */
export function openPrintHandouts(sessionId, which) {
  window.open(printHandoutsPath(sessionId, which), "_blank", "noopener");
}

/**
 * What prints (GM only, #1554): `{campaign_name, session_number, session_title,
 * handouts: [{id, kind, title, player_text}]}`. `which` is `{reveal: [ids]}`,
 * `{card: id}`, or nothing for every reveal not taken back.
 */
export const fetchPrintHandouts = (sessionId, which, options = {}) =>
  request(`/api/sessions/${sessionId}/handouts/print${printQuery(which)}`, { cache: false, ...options });
