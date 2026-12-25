/**
 * The two things an email lets you do signed out (lane 10 PR 7b, #736,
 * D154/D155). Both `/email/stop` and `/email/answer` are opened by a token in
 * a mail's link or button, never by anyone who has a Wayside Table session in
 * this browser — `auth: false` keeps the cookie off every call here, and
 * `handleUnauthorized: false` keeps a 401 (there is none: an unknown token is
 * always a 404, see the backend's `email.py`) from bouncing an anonymous
 * visitor to `/login`.
 *
 * A GET never acts — it only describes what the token would do — matching
 * `app/routers/email.py`'s own rule that mail scanners must not be able to
 * unsubscribe or answer anybody by opening a link.
 */

import { request } from "./client.js";

const OPTS = { auth: false, handleUnauthorized: false };

/** `{ what }` — the label of the email kind this token would stop. */
export const describeStop = (t, options = {}) =>
  request(`/api/email/stop?t=${encodeURIComponent(t)}`, { ...options, ...OPTS });

/** Stops the kind the token names. `{ what }`. */
export const stopEmail = (t, options = {}) =>
  request("/api/email/stop", {
    ...options,
    ...OPTS,
    method: "POST",
    body: JSON.stringify({ t }),
  });

/** Puts it back. `{ what }`. */
export const undoStopEmail = (t, options = {}) =>
  request("/api/email/stop/undo", {
    ...options,
    ...OPTS,
    method: "POST",
    body: JSON.stringify({ t }),
  });

/** What this token names: the session (id, number, title, campaign, when, state, and who cancelled it and why), and the reader's current answer. */
export const describeAnswer = (t, options = {}) =>
  request(`/api/email/answer?t=${encodeURIComponent(t)}`, { ...options, ...OPTS });

/** Records the RSVP. `{ session_number, rsvp }`. */
export const answerEmail = (t, rsvp, options = {}) =>
  request("/api/email/answer", {
    ...options,
    ...OPTS,
    method: "POST",
    body: JSON.stringify({ t, rsvp }),
  });
