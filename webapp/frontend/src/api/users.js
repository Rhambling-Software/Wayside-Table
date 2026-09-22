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

export const sendTestNotify = (guildId, channelId) =>
  request("/api/admin/settings/bot/test-notify", {
    method: "POST",
    body: JSON.stringify({ guild_id: guildId, channel_id: channelId }),
  });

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

export const testLlm = () =>
  request("/api/admin/settings/llm/test", { method: "POST" });

export const testWhisper = () =>
  request("/api/admin/settings/whisper/test", { method: "POST" });
