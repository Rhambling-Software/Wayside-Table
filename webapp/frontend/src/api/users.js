/**
 * User-related API calls (platform links, bot settings).
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error with the backend's `detail` message.
 */

import { request } from "./client.js";

// ── Platform links ─────────────────────────────────────────────────────────────

export const fetchPlatformLinks = () =>
  request("/api/me/platform-links");

export const addPlatformLink = (platform, platformUserId) =>
  request("/api/me/platform-links", {
    method: "POST",
    body: JSON.stringify({ platform, platform_user_id: platformUserId }),
  });

export const removePlatformLink = (platform) =>
  request(`/api/me/platform-links/${platform}`, { method: "DELETE" });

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

export const testLlm = () =>
  request("/api/admin/settings/llm/test", { method: "POST" });

export const testWhisper = () =>
  request("/api/admin/settings/whisper/test", { method: "POST" });
