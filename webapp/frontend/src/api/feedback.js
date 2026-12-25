/**
 * One star, one wish (#727, IS-213).
 *
 * The prompt Home shows the day after a session: "a line each, for Dana. Not
 * required, and gone from here tomorrow either way." Three calls, because the
 * three things a person can do with it are read it, answer it, and wave it
 * away — and the last of those is a record, not a forgetting: without it the
 * prompt would be back on the next page load (IS-216).
 *
 * The prompt is asked for by the person (`/api/me/star-wish`) and answered
 * against the session, which is why this module spans both. It is its own file
 * rather than a corner of `sessions.js` because nothing else here is about a
 * session and everything here is about one small promise the prompt makes.
 */

import { request } from "./client.js";

/**
 * The sessions to ask about: `{ prompts, prompt }`, newest first, `prompt`
 * being the first. None (`prompt: null`) is the ordinary answer, and is not an
 * error. Home draws nothing at all rather than an empty card.
 */
export const fetchStarWish = (options = {}) => request("/api/me/star-wish", options);

/**
 * Answer it. At least one of `star` and `wish` has to say something; `signed`
 * defaults to false, which is the promise ("without names, unless you put
 * yours in"), so a caller that omits it has not opted in on anybody's behalf.
 *
 * Rejects with a 409 once the window has closed or the person has already
 * answered — both of which read as "the card is done with", not as a fault.
 */
export const sendStarWish = (sessionId, { star, wish, signed = false } = {}) =>
  request(`/api/sessions/${sessionId}/feedback`, {
    method: "POST",
    body: JSON.stringify({ star: star || null, wish: wish || null, signed }),
  });

/**
 * Every star and wish a session was given, for the GM who ran it. A line
 * carries `signed_by` only where its author signed it; the server leaves the
 * name out of the rest, so nothing here has to hide it. Players get a 403.
 */
export const fetchSessionFeedback = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/feedback`, options);

/** "Not this time." Idempotent, and never refused — saying no is not an error. */
export const dismissStarWish = (sessionId) =>
  request(`/api/sessions/${sessionId}/feedback/dismiss`, { method: "POST" });
