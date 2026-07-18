/**
 * Session highlights and campaign quote board API client (#116).
 *
 * Session-scoped highlights (`quote` | `moment`) are GM-authored notes about
 * a session; the backend gates visibility server-side — a GM receives every
 * row (approved + draft), a non-GM member receives only `approved: true`
 * rows — so callers should render whatever comes back rather than filtering
 * by `approved` themselves.
 *
 * The campaign quote board is a read-only, campaign-scoped view of approved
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

// ── Campaign quote board (read-only, any member) ───────────────────────────

export const fetchCampaignQuotes = (campaignId, { speaker } = {}, options = {}) => {
  const query = speaker ? `?speaker=${encodeURIComponent(speaker)}` : "";
  return request(`/api/campaigns/${campaignId}/highlights${query}`, options);
};
