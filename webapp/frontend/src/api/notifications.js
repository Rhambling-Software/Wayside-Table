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
