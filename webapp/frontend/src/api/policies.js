/**
 * What this server's settings say, for the privacy and licences pages
 * (PUB-12, PUB-6; D63, `IS-387`, `IS-388`).
 *
 *   GET /public/policies → {
 *     operator_name, contact_email, contact_url, privacy_words, privacy_url,
 *     retention: {
 *       audio_mode, audio_days, transcript_mode, transcript_months,
 *       max_audio_mode, max_audio_days, max_transcript_mode, max_transcript_months
 *     },
 *     notice_contact: null | { name, email, url, postal_address, instructions }
 *   }
 *
 * `retention` is the reason this endpoint exists. The privacy page's "for how
 * long" lines are **read from the server's settings rather than typed**
 * (`IS-387`), so the day an administrator changes Recording & retention the
 * page changes with it and cannot go on describing a policy this server
 * stopped following. A page that says audio is binned after processing on a
 * server keeping it for thirty days is not a small error; it is the page
 * lying about the most sensitive thing here.
 *
 * The `max_*` four are the instance's absolute cap (D24, `IS-311`) — the
 * longest any campaign on this server may keep either thing. They decide
 * whether the page may print the guarantee that nobody can keep more than the
 * lines above, which is true only where the cap is the default. An absent cap
 * reads as `retain_indefinitely`: no cap.
 *
 * Public in the strong sense — `auth: false` keeps the cookie off it and
 * `handleUnauthorized: false` keeps a 401 from bouncing a reader with no
 * account to a sign-in page. A privacy policy that can only be read by
 * somebody who has already signed up is not a privacy policy.
 *
 * Every string is `null` rather than `""` when unset, and `notice_contact` is
 * `null` until an operator publishes one, which is the state `IS-388` is
 * about: the licences page falls back to whoever runs the server, and the
 * privacy page says nobody has said. The two word it differently, so the
 * endpoint does not choose for them.
 */

import { request } from "./client.js";

export const fetchPublicPolicies = (options = {}) =>
  request("/public/policies", { ...options, auth: false, handleUnauthorized: false });
