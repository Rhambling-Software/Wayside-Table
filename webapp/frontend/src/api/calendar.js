/**
 * Per-user calendar feed API calls (issue #107 Phase A).
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error with the backend's `detail` message.
 */

import { request } from "./client.js";

/** Returns `{ token, feed_url }`, both null if no feed has been generated yet. */
export const fetchMyCalendarFeed = (options = {}) =>
  request("/api/me/calendar-feed", options);

/** Generate (or rotate) the caller's calendar feed token. Rotating revokes the old URL. */
export const generateMyCalendarFeed = () =>
  request("/api/me/calendar-feed", { method: "POST" });

/** Revoke the caller's calendar feed — the subscribed URL stops working. */
export const revokeMyCalendarFeed = () =>
  request("/api/me/calendar-feed", { method: "DELETE" });
