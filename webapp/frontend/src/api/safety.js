/**
 * Table rules & safety (CAMP-18, #121; lane 7, #733): the campaign's lines and
 * veils, and the one queue of things sent to its GMs anonymously.
 *
 * `sendToTheGms` is the anonymous one. Its answer is `{ sent: true }` and
 * nothing else — not even the row's id — so nothing in the client could tie
 * what was sent back to the person who sent it, and nothing here tries to.
 */

import { request } from "./client.js";

const at = (campaignId, rest = "") => `/api/campaigns/${campaignId}/safety${rest}`;
const json = (method, data) => ({ method, body: JSON.stringify(data) });

/** The page: `{ lines, veils, can_edit, waiting }`; `waiting` is null for a player. */
export const fetchSafety = (campaignId, options = {}) =>
  request(at(campaignId), { cache: false, ...options });

/**
 * How many are waiting, and nothing else (`{ waiting: 2 }`): Table mode's
 * quiet count (T4) and the Contents'. A GM's; a player gets a 403. Never
 * cached, since it is polled to hear a flag arrive.
 */
export const fetchSafetyWaiting = (campaignId, options = {}) =>
  request(at(campaignId, "/waiting"), { cache: false, ...options });

export const addSafetyEntry = (campaignId, { kind, text }) =>
  request(at(campaignId, "/entries"), json("POST", { kind, text }));

export const updateSafetyEntry = (campaignId, entryId, changes) =>
  request(at(campaignId, `/entries/${entryId}`), json("PATCH", changes));

/** Removes it with an undo (D12): the answer is the entry, `removed_at` set. */
export const removeSafetyEntry = (campaignId, entryId) =>
  request(at(campaignId, `/entries/${entryId}`), { method: "DELETE" });

export const restoreSafetyEntry = (campaignId, entryId) =>
  request(at(campaignId, `/entries/${entryId}/restore`), { method: "POST" });

/**
 * Send something to the GMs, anonymously: `kind` is `line`, `veil`, `unsure`
 * or `concern`, and `sessionId` is only for a concern about one session.
 */
export const sendToTheGms = (campaignId, { kind, text, sessionId = null }) =>
  request(
    at(campaignId, "/submissions"),
    json("POST", { kind, text, ...(sessionId ? { session_id: sessionId } : {}) }),
  );

/** Add a waiting one to the lists, in the GM's wording; it leaves the queue. */
export const acceptSubmission = (campaignId, submissionId, { kind, text }) =>
  request(at(campaignId, `/submissions/${submissionId}/accept`), json("POST", { kind, text }));

/** Dismiss a waiting one: it is deleted, with no undo. */
export const dismissSubmission = (campaignId, submissionId) =>
  request(at(campaignId, `/submissions/${submissionId}`), { method: "DELETE" });

/** Whether a write can change how many are waiting (the Contents re-reads it). */
export const changesSafetyWaiting = (path) => /^\/api\/campaigns\/[^/]+\/safety\/submissions/.test(path);
