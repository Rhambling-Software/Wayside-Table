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
 * How people sign in to this server (#1148): `{ email, provider,
 * provider_name, passkeys }`. Asked by pages nobody is signed in to yet.
 */
export const fetchWays = (options = {}) =>
  request("/auth/ways", { ...options, handleUnauthorized: false });

/* The three steps of signing in with an emailed code. The code belongs to this
   browser: its cookie says which one is meant. */
const codeStep = (path, data) =>
  request(path, {
    method: "POST",
    body: JSON.stringify(data),
    handleUnauthorized: false,
  });

/** Email a code. `{ email, in_log }`. */
export const askForCode = (data) => codeStep("/auth/code", data);

/** `{ state: "signed_in" | "name" | "invite" | "provider", redirect, offer_passkey }`. */
export const checkCode = (code) => codeStep("/auth/code/check", { code });

/** Make the account for the address this browser has just confirmed. */
export const makeAccount = (name) => codeStep("/auth/code/account", { name });

/**
 * End the session (#1163). A POST: a GET that signs you out is one any link,
 * image or prefetch can follow. The server drops the session, clears the
 * cookie and answers `{ redirect }`, the page to land on.
 */
export const logout = () =>
  request("/auth/logout", {
    method: "POST",
    handleUnauthorized: false,
    cache: false,
    errorMessage: "Failed to sign out",
  });

/**
 * Sign out and leave with a full page load, as the old anchor did.
 *
 * Signed out means the server said so: the page is left only after a success
 * response. Any failure (offline, 403, 5xx) rejects and leaves the caller
 * where it was, still signed in, so the caller can say so. Never swallow it
 * here: on a shared computer a screen that looks signed out over a live
 * session is worse than an error. And never fall back to a GET.
 */
export async function signOutAndLeave() {
  const body = await logout();
  window.location.assign(body?.redirect || "/login");
}

/**
 * Admin: list all users, or only the first `limit` of them.
 */
export const fetchAdminUsers = ({ limit } = {}) =>
  request(`/api/admin/users${limit ? `?limit=${limit}` : ""}`, { errorMessage: "Not authorized" });

/**
 * Admin: only the administrators, for a page that picks one or names one.
 */
export const fetchAdministrators = () =>
  request("/api/admin/users?admins_only=true", { errorMessage: "Not authorized" });

/**
 * Admin: grant or revoke admin status.
 */
export const setAdminStatus = (userId, isAdmin) =>
  request(`/api/admin/users/${userId}/admin?is_admin=${isAdmin}`, {
    method: "PATCH",
    errorMessage: "Failed to update admin status",
  });

/**
 * Self-service account deletion (#117). Immediate and irreversible; local
 * only (the OIDC identity at the provider is untouched). 204 on success.
 *
 * `campaigns` are the ids of the campaigns they own that go with it (#1872).
 * 409 when they own one that isn't among them (#644) — the backend body is
 * `{ detail, campaigns: [{id, name, other_members, in_trash}], trash_days }`. The shared client attaches
 * the full parsed body to the thrown `ApiError` as `.body`, so callers can
 * read `err.body?.campaigns` to list the blocking campaigns instead of
 * parsing `err.message`.
 */
export const deleteMe = (campaigns = []) =>
  request(`/api/me${campaigns.length ? `?${new URLSearchParams(campaigns.map((id) => ["delete_campaign", id]))}` : ""}`, {
    method: "DELETE",
    responseType: "none",
    errorMessage: "Failed to delete account",
  });

/**
 * Admin: delete another user's account (#117). Same 409 campaign-owner contract as
 * `deleteMe` (see above). 404 if the user doesn't exist, 400 for the
 * reserved system/tombstone user.
 */
export const adminDeleteUser = (userId) =>
  request(`/api/admin/users/${userId}`, {
    method: "DELETE",
    responseType: "none",
    errorMessage: "Failed to delete user",
  });
