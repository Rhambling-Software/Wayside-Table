/**
 * Test the bot (D124, #824): a campaign's recording pipeline, run on no
 * session. See `app.routers.recording_tests` for the shapes this reads and
 * writes.
 */

import { request } from "./client.js";

const base = (campaignId) => `/api/campaigns/${campaignId}/recording-tests`;

/** Start one. `keep` is D150's launch choice; false (the default) deletes the
 *  results once the page is closed. 202 with the test row, its `status`
 *  already `"recording"`. */
export const startRecordingTest = (campaignId, keep) =>
  request(base(campaignId), { method: "POST", body: JSON.stringify({ keep }) });

/** The kept runs, plus any still running, newest first. */
export const fetchRecordingTests = (campaignId, options = {}) =>
  request(base(campaignId), { ...options, cache: false });

/** One run, polled every two seconds while it records — `live` carries what
 *  the bot is saying right now. */
export const fetchRecordingTest = (campaignId, testId, options = {}) =>
  request(`${base(campaignId)}/${testId}`, { ...options, cache: false });

/** Stop early (D221): what was heard so far is still transcribed and summarised. */
export const stopRecordingTest = (campaignId, testId) =>
  request(`${base(campaignId)}/${testId}/stop`, { method: "POST" });

/** Close the results (an unkept run) or delete a kept one. Irreversible. */
export const deleteRecordingTest = (campaignId, testId) =>
  request(`${base(campaignId)}/${testId}`, { method: "DELETE" });
