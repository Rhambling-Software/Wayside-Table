/**
 * The Files pages (#1181): Settings → Files (a campaign's GMs) and Admin →
 * Files (admins). Every address here is authenticated; a thumbnail, a text
 * preview and a file at full size are read with the session cookie and are
 * never cacheable.
 */

import { request } from "./client.js";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}/stored-files`;

function query(filters) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    params.set(k, v === true ? "true" : String(v));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

/**
 * Every stored file of a campaign (GM only): `{items, orphans, total_bytes,
 * orphan_bytes, file_count, limit_bytes, who_can_add}`. `items` are in use,
 * `orphans` are not. Each carries `preview {kind: image|text|pdf|icon, …}`,
 * `view_url`, `page`, `used_on`, `source_url`, `added_by`, `added_at`,
 * `bytes`. Filters: `source`, `content`, `added_by`, `page`, `origin`
 * ("downloaded" | "uploaded"), `unused`, `handout`, `sort` ("size" | "date")
 * and `order`.
 */
export const fetchCampaignFiles = (campaignId, filters = {}, options = {}) =>
  request(`${campaignBase(campaignId)}${query(filters)}`, { ...options, cache: false });

/** One file with `excerpts: [{id, title, lines}]`, the lines of page text that point at it (GM only). */
export const fetchCampaignFile = (campaignId, fileId, options = {}) =>
  request(`${campaignBase(campaignId)}/${encodeURIComponent(fileId)}`, { ...options, cache: false });

/** The lines of a text file's preview (`preview.text_url`): `{lines}`. */
export const fetchTextPreview = (url, options = {}) => request(url, { ...options, cache: false });

/**
 * Remove a file (GM only). A file something still uses answers 409
 * `{detail, excerpts: [{id, title, lines}]}` until `confirm` is true; the
 * error carries that body as `err.body`.
 */
export const removeCampaignFile = (campaignId, fileId, { confirm = false } = {}) =>
  request(`${campaignBase(campaignId)}/${encodeURIComponent(fileId)}${confirm ? "?confirm=true" : ""}`, {
    method: "DELETE",
    responseType: "none",
  });

/**
 * Stored files across campaigns (admins): the list only. `{items, total,
 * total_bytes, notice}`; each item has the campaign, size, who added it, its
 * source address and whether anything uses it, and no preview.
 */
export const fetchAdminFiles = (filters = {}, options = {}) =>
  request(`/api/admin/files${query(filters)}`, { ...options, cache: false });

/**
 * Preview or open another campaign's file: a deliberate act, written to the
 * audit log. `mode` is "preview" (a thumbnail, or a text file's lines) or
 * "open" (the file at full size too). Answers `{notice, expires_in, mode,
 * content, thumbnail_url, text_url, content_url}`; the addresses stop working
 * after `expires_in` seconds.
 */
export const openAdminFile = (campaignId, fileId, mode) =>
  request(`/api/admin/files/${campaignId}/${encodeURIComponent(fileId)}/open`, {
    method: "POST",
    body: JSON.stringify({ mode }),
  });
