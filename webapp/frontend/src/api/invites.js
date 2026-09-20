/**
 * Invites (#387, #643).
 *
 * `fetchInvite` is the one `/api` call that runs without a session, because
 * `/join/<code>` has to say what you have been invited to *before* you sign
 * in. `auth: false` keeps the cookie off it, and `handleUnauthorized: false`
 * keeps a 401 from bouncing an anonymous visitor to /login — the whole point
 * of the page is that it works while logged out.
 *
 * The rest is the GM's side (#643): the invite list, the approval toggle and
 * the join requests waiting on it. The backend decides who may call these
 * ("GM or owner", one helper); the UI only decides who is shown them.
 */

import { request } from "./client.js";

const BASE = "/api/campaigns";

/**
 * Resolve an invite code to `{ campaign_id, campaign_name, gm_display_name,
 * member_count }`. Throws an ApiError with `.status === 404` when the code
 * does not open anything — and says nothing about why, by design.
 */
export const fetchInvite = (code, options = {}) =>
  request(`/api/invites/${encodeURIComponent(code)}`, {
    ...options,
    auth: false,
    handleUnauthorized: false,
    errorMessage: "This invite link is not valid.",
  });

/** Every invite not revoked, newest first, each with `is_live`. */
export const listCampaignInvites = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/invites`, options);

/** `{ expires_in_days, max_uses (null = unlimited), label }`. */
export const createCampaignInvite = (campaignId, body) =>
  request(`${BASE}/${campaignId}/invites`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const revokeCampaignInvite = (campaignId, inviteId) =>
  request(`${BASE}/${campaignId}/invites/${inviteId}`, { method: "DELETE" });

/** Returns the updated campaign. */
export const setJoinApproval = (campaignId, joinRequiresApproval) =>
  request(`${BASE}/${campaignId}/join-approval`, {
    method: "PUT",
    body: JSON.stringify({ join_requires_approval: joinRequiresApproval }),
  });

export const listJoinRequests = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/join-requests`, options);

export const approveJoinRequest = (campaignId, requestId) =>
  request(`${BASE}/${campaignId}/join-requests/${requestId}/approve`, {
    method: "POST",
  });

export const declineJoinRequest = (campaignId, requestId) =>
  request(`${BASE}/${campaignId}/join-requests/${requestId}/decline`, {
    method: "POST",
  });

/**
 * Pull an invite code out of whatever a player pasted: the bare code, or the
 * whole `/join/<code>` link a GM copies from the invite list. Anything that is
 * not recognisably a link is returned trimmed, for the backend to judge.
 */
export function inviteCodeFrom(text) {
  const trimmed = (text ?? "").trim();
  const match = trimmed.match(/\/join\/([A-Za-z0-9_-]{1,64})(?:[?#].*)?$/);
  return match ? match[1] : trimmed;
}
