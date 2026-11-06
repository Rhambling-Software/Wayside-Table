/**
 * The bell's API (#655, SH-5).
 *
 * Four calls against `/api/me/notifications`, the same family as
 * `/api/me/attention`. The backend lands in its own PR; until it does every
 * one of these answers 404, which is why the shell treats a failure as "no
 * badge" rather than as an error (a self-hoster mid-upgrade should see the app,
 * not a broken bell).
 *
 * The contract:
 *
 *   GET  /api/me/notifications?limit=20[&before=<cursor>]
 *        → { items: [{ id, kind, what, meta, href, unread, unavailable,
 *                      created_at, campaign_id }], unread, next_before }
 *   GET  /api/me/notifications/unread            → { unread }
 *   POST /api/me/notifications/{id}/read         → 204
 *   POST /api/me/notifications/read-all          → { marked }
 *
 * `unavailable` is a row about something that has since been deleted — the
 * campaign, the session, the entry. It keeps its place and says "No longer
 * available" rather than vanishing, because a notification that disappears
 * silently reads as a bug.
 */

import { request } from "./client.js";

const BASE = "/api/me/notifications";

/**
 * The list, newest first. `before` is the cursor from the previous page's
 * `next_before`.
 *
 * Uncached: the panel is opened *because* the reader wants to know what is
 * there now, and the shared client's 15-second GET cache would answer an open,
 * a mark-read and a re-open from one response.
 */
export const fetchNotifications = ({ limit = 20, before } = {}, options = {}) => {
  const params = new URLSearchParams({ limit: String(limit) });
  if (before) params.set("before", before);
  return request(`${BASE}?${params.toString()}`, { ...options, cache: false });
};

/** Just the number on the badge — what the shell polls for. */
export const fetchUnreadCount = (options = {}) =>
  request(`${BASE}/unread`, { ...options, cache: false });

/** One row (IS-160). 204, so this resolves to null. */
export const markRead = (id, options = {}) =>
  request(`${BASE}/${encodeURIComponent(id)}/read`, { ...options, method: "POST" });

/** The head's "Mark all read". Resolves to `{ marked }`. */
export const markAllRead = (options = {}) =>
  request(`${BASE}/read-all`, { ...options, method: "POST" });

// ── The settings grid (#655, D48, HOME-6) ────────────────────────────────────
//
//   GET /api/me/notification-settings
//     → { categories, channels: [{ id, available, why }],
//         grid: { <category>: { email, discord_dm } },
//         calendar_invites: { email } | null,
//         digest: { email } | null,
//         mutes: [{ campaign_id, campaign_name }] }
//   PUT /api/me/notification-settings  { grid, calendar_invites, digest }
//   PUT/DELETE /api/me/notification-settings/mutes/{campaign_id}  → 204
//
// `channels[].available` is the answer to "could this reach me at all" — mail
// configured on the instance, Discord linked *and* verified for this person —
// and is what decides whether a column is drawn at all (D36). `why` is the
// sentence to show instead. `calendar_invites` is null where there is no mail:
// it is email's alone (SH-133), so there is then no such choice to make.

const SETTINGS = "/api/me/notification-settings";

/** The whole page in one response. Uncached: it is read to be edited. */
export const fetchNotificationSettings = (options = {}) =>
  request(SETTINGS, { ...options, cache: false });

/**
 * Change part of the grid. Only the cells present are touched, so a page may
 * send just what it changed — and turning a channel *off* is always allowed,
 * even one this instance cannot use, so echoing the whole grid back is safe.
 */
export const saveNotificationSettings = (body, options = {}) =>
  request(SETTINGS, { ...options, method: "PUT", body: JSON.stringify(body) });

/** Go quiet on one campaign. Members only; idempotent. Resolves to null. */
export const muteCampaign = (campaignId, options = {}) =>
  request(`${SETTINGS}/mutes/${encodeURIComponent(campaignId)}`, {
    ...options,
    method: "PUT",
  });

/** Un-mute. Works even for a campaign you have left, on purpose. */
export const unmuteCampaign = (campaignId, options = {}) =>
  request(`${SETTINGS}/mutes/${encodeURIComponent(campaignId)}`, {
    ...options,
    method: "DELETE",
  });
