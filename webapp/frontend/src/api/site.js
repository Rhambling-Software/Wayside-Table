/**
 * What this server says about itself, for the front door (PUB-11, D62).
 *
 *   GET /public/site → {
 *     server_name, operator_name, blurb, contact_email, contact_url,
 *     numbers: { campaigns_running, sessions_played, running_since } | null
 *   }
 *
 * `blurb` is the administrator's own line about their server — "for a few
 * groups of friends" — written in About this server (ADMIN-15). It is the
 * clause in the middle of "Amberwake is run by Dana, …", and it is a field
 * rather than copy precisely because it is a fact about one server and not
 * about anybody else's.
 *
 * Public in the strong sense — `auth: false` keeps the cookie off it and
 * `handleUnauthorized: false` keeps a 401 from bouncing a visitor who has no
 * account to a sign-in page. The whole point of the page is that it works
 * while logged out.
 *
 * Everything in it is optional and every field can be null: `numbers: null`
 * is an administrator who turned the numbers off (IS-385), and a null string
 * is a thing About this server has not been told yet (IS-388). A failure —
 * including the 404 from an instance whose backend does not serve this yet —
 * is not an error to show: the front door simply does not draw those two
 * sections.
 */

import { request } from "./client.js";

export const fetchPublicSite = (options = {}) =>
  request("/public/site", { ...options, auth: false, handleUnauthorized: false });
