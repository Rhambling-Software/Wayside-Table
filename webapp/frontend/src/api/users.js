/**
 * User-related API calls (platform links, bot settings).
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error with the backend's `detail` message.
 */

import { request } from "./client.js";

// ── Platform links ─────────────────────────────────────────────────────────────

export const fetchPlatformLinks = (options = {}) =>
  request("/api/me/platform-links", options);

export const addPlatformLink = (platform, platformUserId) =>
  request("/api/me/platform-links", {
    method: "POST",
    body: JSON.stringify({ platform, platform_user_id: platformUserId }),
  });

export const removePlatformLink = (platform) =>
  request(`/api/me/platform-links/${platform}`, { method: "DELETE" });

// ── "Needs you" (#368) ────────────────────────────────────────────────────────
//
// One aggregate rather than a call per campaign per kind: the dashboard has to
// know whether *anything* is pending before it can decide to render a section
// at all, and asking five questions per campaign to find out is how a landing
// page ends up making twenty requests to display nothing.

export const fetchAttention = (options = {}) =>
  request("/api/me/attention", options);

/**
 * The writes that can change what `fetchAttention` answers (R1-1, #727).
 *
 * Every row in Needs you is answered somewhere else — a vote on the session
 * page, "Are you in?", "Does this look right?", approving on Review, a wiki
 * suggestion taken or dismissed, a join request settled — and the count beside
 * "Needs you" lives in the frame, which outlives every one of those pages. So
 * the frame reads the list again after any of these writes, through the same
 * `onApiWrite` announcement the campaign list uses (B11).
 *
 * - **Any write to a session but its notes.** Four of the five kinds are about
 *   a session, and the ways to answer them are spread across a dozen routes
 *   (vote, rsvp, attendance, attendance-proposals, approve, confirm, cancel,
 *   complete…). Naming each would be a list that goes stale the first time a
 *   lane adds one. The notes are left out because they autosave as you type.
 * - **A session made** (it can open a vote or ask who is in).
 * - **A wiki entry approved, edited or deleted**, which is how a suggestion is
 *   taken or dismissed; and a join request approved or declined.
 *
 * Anything that changes the campaign list — archiving, leaving, joining,
 * restoring — changes this too, since Needs you is drawn from the campaigns
 * you are in. That rule is `changesCampaignList`, and a reader asks both.
 */
const ATTENTION_WRITES = [
  /^\/api\/sessions\/[^/?]+(?:\/(?!notes(?:[/?]|$))[^?]*)?(?:\?.*)?$/,
  /^\/api\/campaigns\/[^/?]+\/sessions(?:\?.*)?$/,
  /^\/api\/campaigns\/[^/?]+\/lore\/[^/?]+(?:\/approve)?(?:\?.*)?$/,
  /^\/api\/campaigns\/[^/?]+\/join-requests\/[^/?]+\/(?:approve|decline)(?:\?.*)?$/,
  // Discussions (lane 7): a reply answers "a question for you", a verdict
  // decides a rumour, and a new or deleted thread adds or takes away a row.
  /^\/api\/campaigns\/[^/?]+\/archive-suggestion\/dismiss(?:\?.*)?$/,
  /^\/api\/(?:discussions|discussion-posts)\//,
  /^\/api\/campaigns\/[^/?]+\/discussions(?:\?.*)?$/,
];

/** Whether a successful write to `path` can have changed what needs you. */
export const changesAttention = (path) => ATTENTION_WRITES.some((re) => re.test(path));

// ── Home's campaigns (#727, HOME-1 and HOME-4) ────────────────────────────────
//
// One read for the whole page: a card per active campaign with what is
// happening this week and what happened last time, the archived ones, and the
// bin. It replaces the campaign list plus a next-session request per campaign
// plus the trash — N+2 round trips that still could not say "being played now"
// or "voting on a time", because next-session only answers about confirmed
// sessions.
//
// Three empty lists is what somebody who has just signed up gets, and is the
// state Home's "You are not in a campaign yet" is for.

export const fetchHome = (options = {}) => request("/api/me/home", options);

// ── Instance switches any signed-in user may read (#128) ───────────────────────
//
// Not the admin settings endpoint with a looser guard: everything here is a
// capability ("may this instance do X"), never a secret, an endpoint URL, or a
// value only an operator should see.

export const fetchInstanceSettings = (options = {}) =>
  request("/api/settings/instance", options);

// ── Admin: bot settings ────────────────────────────────────────────────────────

export const fetchBotSettings = () =>
  request("/api/admin/settings/bot");

export const saveBotSettings = (data) =>
  request("/api/admin/settings/bot", {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const regenerateBotApiKey = () =>
  request("/api/admin/settings/bot/regenerate-key", { method: "POST" });

export const pingBot = () =>
  request("/api/admin/settings/bot/ping");

/**
 * Whether the bot is actually signed in to Discord (IS-394), not just
 * answering HTTP. `pingBot`'s "Connected" only proves the bot's unauthenticated
 * `/health` responds; this calls through to the bot's authenticated
 * `/identity` and can tell "reachable but the wrong key" and "an older bot
 * with no `/identity` route" apart from "actually ready".
 *
 * `{reachable, key_ok, discord, user, guild_count, detail}`. No UI reads this
 * yet — lane 9's page draws it.
 */
export const getBotIdentity = () =>
  request("/api/admin/settings/bot/identity");

/**
 * Which encrypted settings are readable at rest (#428, #430).
 *
 * `{ encrypted, plaintext, undecryptable, needs_attention }` — three lists of
 * setting keys and a flag. Read-only: it never re-encrypts, so asking cannot
 * change anything. It is how the setup wizard's key step confirms that the
 * `SECRET_KEY` this server is running with can still read what was stored
 * under it, without ever showing the key itself.
 */
export const fetchSecretsHealth = () =>
  request("/api/admin/settings/secrets-health");

// What the configured ASR and LLM providers can and cannot do (#358).
// Describes configuration, so an unconfigured side comes back as data
// (`configured: false` with a reason) rather than as an error.
export const fetchAiCapabilities = () =>
  request("/api/admin/ai/capabilities");

// What the AI pipeline actually consumed, per session / campaign / month (#357).
// Every dollar figure in the response is a list-rate estimate — the rows carry
// `cost_is_estimate` and `pricing_as_of` so the UI can say so — and a
// self-hosted run carries `est_cost_usd: null` with `compute_seconds` instead.
export const fetchAiUsage = (days = 30) =>
  request(`/api/admin/ai/usage?days=${encodeURIComponent(days)}`);

// How fast this deployment's AI hardware actually is (#353, #354).
//
// The POST measures — a /health round trip and one 128-token generation — and
// stores the result; the GET reads back the last one. Two calls rather than a
// GET that measures on demand, because the measurement is slow on exactly the
// hardware it exists to describe, and nobody should pay for it just by opening
// the Admin page.
export const runAiPreflight = () =>
  request("/api/admin/ai/preflight", { method: "POST" });

export const fetchAiPreflight = () =>
  request("/api/admin/ai/preflight");

export const fetchCampaignAiUsage = (campaignId, days = 30) =>
  request(
    `/api/admin/ai/usage/campaigns/${campaignId}?days=${encodeURIComponent(days)}`,
  );

/**
 * Probe the LLM (admin only). With `typed`, probes exactly what is in the
 * form now — saved or not (A10, D147, lane 9 page 4c). Without it, probes
 * the stored config, as before. `typed` is `{endpoint_url, provider, model,
 * api_key}`; any field may be blank.
 */
export const testLlm = (typed) =>
  request("/api/admin/settings/llm/test", {
    method: "POST",
    ...(typed ? { body: JSON.stringify(typed) } : {}),
  });

/** The same shape, for the transcriber. */
export const testWhisper = (typed) =>
  request("/api/admin/settings/whisper/test", {
    method: "POST",
    ...(typed ? { body: JSON.stringify(typed) } : {}),
  });

// ── AI queue and modes (ADMIN-4, ADMIN-14, lane 9 page 4c) ──────────────────

/** What is running against each AI endpoint right now, and the server's own
 *  free/busy/stuck verdict (#356, #859). Reads Redis only. */
export const fetchAiQueue = (options = {}) =>
  request("/api/admin/ai/queue", { ...options, cache: false });

export const fetchSummarisationMode = () =>
  request("/api/admin/settings/summarisation");

export const saveSummarisationMode = (mode) =>
  request("/api/admin/settings/summarisation", {
    method: "PUT",
    body: JSON.stringify({ mode }),
  });
