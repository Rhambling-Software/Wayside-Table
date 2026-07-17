/**
 * Auth / account API.
 *
 * Goes through the shared client (#103) like every other api module; the only
 * special case is the `/api/me` probe below.
 */

import { request } from "./client.js";

/**
 * Fetch the currently authenticated user.
 *
 * Opts out of the global session-expiry handler: a 401 here means "nobody is
 * logged in", which is the normal answer for an anonymous visitor — treating it
 * as an expired session would redirect to /login in a loop. It also skips the
 * GET cache so auth state is never served stale.
 *
 * Throws if the response is not OK (e.g. 401 when not logged in).
 */
export const fetchMe = () =>
  request("/api/me", {
    handleUnauthorized: false,
    cache: false,
    errorMessage: "Not authenticated",
  });

/**
 * Update the current user's profile (display name override, timezone).
 */
export const updateMe = (data) =>
  request("/api/me", {
    method: "PATCH",
    body: JSON.stringify(data),
    errorMessage: "Failed to update profile",
  });

/**
 * Admin: list all users.
 */
export const fetchAdminUsers = () =>
  request("/api/admin/users", { errorMessage: "Not authorized" });

/**
 * Admin: grant or revoke admin status.
 */
export const setAdminStatus = (userId, isAdmin) =>
  request(`/api/admin/users/${userId}/admin?is_admin=${isAdmin}`, {
    method: "PATCH",
    errorMessage: "Failed to update admin status",
  });
