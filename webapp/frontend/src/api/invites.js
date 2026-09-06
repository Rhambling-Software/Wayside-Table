/**
 * Invite landing API (#387).
 *
 * The one `/api` call that runs without a session, because `/join/<code>` has
 * to say what you have been invited to *before* you sign in. `auth: false`
 * keeps the cookie off it, and `handleUnauthorized: false` keeps a 401 from
 * bouncing an anonymous visitor to /login — the whole point of the page is
 * that it works while logged out.
 */

import { request } from "./client.js";

/**
 * Resolve an invite code to `{ campaign_id, campaign_name, gm_display_name,
 * member_count, archived }`. Throws an ApiError with `.status === 404` when
 * the code does not open anything.
 */
export const fetchInvite = (code, options = {}) =>
  request(`/api/invites/${encodeURIComponent(code)}`, {
    ...options,
    auth: false,
    handleUnauthorized: false,
    errorMessage: "This invite link is not valid.",
  });
