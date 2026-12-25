/**
 * Admin's new pieces (lane 9 page 4a): the index, the server's owner, About
 * this server, D56's search scope, and the instance's campaigns.
 *
 * Everything else Admin reads — users, retention, backups, packs, the bot,
 * the audit log — already has a home in `api/auth.js`, `api/sessions.js` and
 * `api/users.js`; this file adds only what page 4a's own sections need and
 * nothing already there is duplicated.
 */

import { request } from "./client.js";

/** The index's status lines, one request (`GET /api/admin/overview`, §2.1). */
export const fetchAdminOverview = (options = {}) =>
  request("/api/admin/overview", { ...options, cache: false, errorMessage: "This server's status could not be loaded" });

// ── The server's owner (D68, IS-397) ────────────────────────────────────────

export const fetchServerOwner = (options = {}) =>
  request("/api/admin/server-owner", { ...options, cache: false, errorMessage: "Could not read who owns this server" });

export const offerServerOwnership = (toUserId) =>
  request("/api/admin/server-owner/offers", {
    method: "POST",
    body: JSON.stringify({ to_user_id: toUserId }),
    errorMessage: "Could not offer the server",
  });

export const cancelServerOwnershipOffer = (offerId) =>
  request(`/api/admin/server-owner/offers/${offerId}`, {
    method: "DELETE",
    responseType: "none",
    errorMessage: "Could not withdraw the offer",
  });

export const acceptServerOwnershipOffer = (offerId) =>
  request(`/api/admin/server-owner/offers/${offerId}/accept`, {
    method: "POST",
    errorMessage: "Could not accept the server",
  });

export const declineServerOwnershipOffer = (offerId) =>
  request(`/api/admin/server-owner/offers/${offerId}/decline`, {
    method: "POST",
    responseType: "none",
    errorMessage: "Could not decline the server",
  });

// ── About this server (ADMIN-15, IS-389) ────────────────────────────────────

export const fetchSiteAbout = (options = {}) =>
  request("/api/admin/settings/about", { ...options, cache: false, errorMessage: "About this server could not be loaded" });

export const saveSiteAbout = (data) =>
  request("/api/admin/settings/about", {
    method: "PUT",
    body: JSON.stringify(data),
    errorMessage: "Could not save About this server",
  });

// ── Who a GM can find by name (D56, IS-382) ─────────────────────────────────

export const fetchMemberSearchScope = (options = {}) =>
  request("/api/admin/settings/member-search-scope", {
    ...options,
    cache: false,
    errorMessage: "Could not read the search setting",
  });

export const saveMemberSearchScope = (scope) =>
  request("/api/admin/settings/member-search-scope", {
    method: "PUT",
    body: JSON.stringify({ scope }),
    errorMessage: "Could not save the search setting",
  });

// ── The largest campaign import (#991 part 2, IS-486) ───────────────────────
//
// `{ mb, min_mb, max_mb, default_mb }`. The server holds a number outside the
// range to it and answers with what it stored.

export const fetchImportLimit = (options = {}) =>
  request("/api/admin/settings/import-limit", {
    ...options,
    cache: false,
    errorMessage: "Could not read the import limit",
  });

export const saveImportLimit = (mb) =>
  request("/api/admin/settings/import-limit", {
    method: "PUT",
    body: JSON.stringify({ mb }),
    errorMessage: "Could not save the import limit",
  });

// ── Foundry worlds on the administrator's network (#1428) ───────────────────
//
// `{ worlds: [{ id, world_title, campaign_name, origin, host, trusted }] }`.

export const fetchFoundryWorlds = (options = {}) =>
  request("/api/admin/foundry-worlds", {
    ...options,
    cache: false,
    errorMessage: "Could not read the Foundry worlds",
  });

// Trusting names the `origin` the list showed; the server answers 409 if the
// world has been paired again since.
export const setFoundryWorldTrust = (id, trusted, origin) =>
  request(`/api/admin/foundry-worlds/${id}/local-trust`, {
    method: "PUT",
    body: JSON.stringify(trusted ? { trusted, origin } : { trusted }),
    errorMessage: "Could not save that",
  });

// ── Campaigns, instance-wide (ADMIN-2, API-014/015) ─────────────────────────

// `includeDeleted` also lists the campaigns in the bin (they come back with
// `deleted_at` and `purge_at`); off by default, which is what the other
// callers (a picker of live campaigns) want.
export const fetchAdminCampaigns = ({ includeDeleted = false, limit, ...options } = {}) => {
  const query = new URLSearchParams();
  if (includeDeleted) query.set("include_deleted", "true");
  if (limit) query.set("limit", limit);
  return request(`/api/admin/campaigns${query.size ? `?${query}` : ""}`, {
    ...options,
    cache: false,
    errorMessage: "The campaigns would not load",
  });
};

export const fetchAdminCampaignMembers = (campaignId, options = {}) =>
  request(`/api/admin/campaigns/${campaignId}/members`, {
    ...options,
    cache: false,
    errorMessage: "This campaign's members could not be loaded",
  });

export const reassignAdminCampaignOwner = (campaignId, userId) =>
  request(`/api/admin/campaigns/${campaignId}/owner`, {
    method: "PUT",
    body: JSON.stringify({ user_id: userId }),
    errorMessage: "Could not hand the campaign on",
  });

// ── Plans & entitlements (ADMIN-12, hosted only, A7, D144, IS-398) ──────────

/** Answered on every instance, hosted or not — the read is never refused. */
export const fetchPlanPricing = (options = {}) =>
  request("/api/admin/settings/plan-pricing", { ...options, cache: false, errorMessage: "The prices could not be loaded" });

/** 501 on a self-hosted instance (`NotHostedError`); the page never sends this
 *  unless `fetchMyPlan` has already said this instance is hosted. */
export const savePlanPricing = (data) =>
  request("/api/admin/settings/plan-pricing", {
    method: "PUT",
    body: JSON.stringify(data),
    errorMessage: "Could not save the prices",
  });
