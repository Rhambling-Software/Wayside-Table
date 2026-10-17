/**
 * Session highlights and campaign Highlights API client (#116).
 *
 * Session-scoped highlights (`quote` | `moment`) are GM-authored notes about
 * a session; the backend gates visibility server-side — a GM receives every
 * row (approved + draft), a non-GM member receives only `approved: true`
 * rows — so callers should render whatever comes back rather than filtering
 * by `approved` themselves.
 *
 * A campaign's Highlights is a read-only, campaign-scoped view of approved
 * quotes (moments excluded) across every session, open to any campaign
 * member.
 */

import { request } from "./client.js";

// ── Session-scoped highlights (GM write, member/GM read) ──────────────────

export const fetchSessionHighlights = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/highlights`, options);

export const createHighlight = (sessionId, data, options = {}) =>
  request(`/api/sessions/${sessionId}/highlights`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateHighlight = (sessionId, highlightId, data, options = {}) =>
  request(`/api/sessions/${sessionId}/highlights/${highlightId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteHighlight = (sessionId, highlightId, options = {}) =>
  request(`/api/sessions/${sessionId}/highlights/${highlightId}`, {
    ...options,
    method: "DELETE",
  });

// ── Campaign Highlights (read-only, any member) ───────────────────────────

export const fetchCampaignQuotes = (campaignId, { speaker, bestOnly } = {}, options = {}) => {
  const params = [];
  if (speaker) params.push(`speaker=${encodeURIComponent(speaker)}`);
  if (bestOnly) params.push("best_only=true");
  const query = params.length ? `?${params.join("&")}` : "";
  return request(`/api/campaigns/${campaignId}/highlights${query}`, options);
};

// ── The line of the night (#1191) ─────────────────────────────────────────

const lotn = (sessionId) => `/api/sessions/${sessionId}/line-of-the-night`;

export const fetchLineOfTheNight = (sessionId, options = {}) => request(lotn(sessionId), options);

/** The GM's pick; `null` clears it. */
export const pickLineOfTheNight = (sessionId, highlightId, options = {}) =>
  request(lotn(sessionId), {
    ...options,
    method: "PUT",
    body: JSON.stringify({ highlight_id: highlightId }),
  });

export const voteLineOfTheNight = (sessionId, highlightId, options = {}) =>
  request(`${lotn(sessionId)}/vote`, {
    ...options,
    method: "PUT",
    body: JSON.stringify({ highlight_id: highlightId }),
  });

export const withdrawLineOfTheNightVote = (sessionId, options = {}) =>
  request(`${lotn(sessionId)}/vote`, { ...options, method: "DELETE" });

export const closeLineOfTheNightVote = (sessionId, options = {}) =>
  request(`${lotn(sessionId)}/close`, { ...options, method: "POST" });
