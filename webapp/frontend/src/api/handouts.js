/**
 * Handouts and the rules chapter (lane 8 page P6, WIKI-14 and WIKI-15, #734),
 * over lane 8 PR 5's server (§3.8).
 *
 * **A file is only ever read through the authorised files route**,
 * `/api/campaigns/{cid}/files/{id}` (W7): the server decides on every request
 * whether this reader may have it, and answers with an `X-Accel-Redirect` to
 * nginx's `internal` location. Nothing here builds a `/media/` address for an
 * attachment, and nothing must — `fileUrl` is the one way to name a file.
 */

import { request, requestUpload } from "./client.js";

const BASE = "/api/campaigns";

/** The one address a handout's file has (W7). Used as an `<img>`/`<iframe>`
 *  source and a download link; the session cookie goes with it. */
export const fileUrl = (campaignId, attachmentId) =>
  `${BASE}/${campaignId}/files/${attachmentId}`;

/** A page's attachments, metadata only (`[{id, kind, bytes, pages, …}]`). */
export const fetchAttachments = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/attachments`, options);

/** Attach a file (an image, a PDF or plain text) to a page. */
export const uploadAttachment = (campaignId, entryId, file) => {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(`${BASE}/${campaignId}/lore/${entryId}/attachments`, form, {
    errorMessage: "The file was not attached",
  });
};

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
  const params = new URLSearchParams({ campaign_id: campaignId, limit: String(limit) });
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
