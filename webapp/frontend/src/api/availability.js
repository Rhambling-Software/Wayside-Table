/**
 * Standing availability, absences, and campaign availability-grid API client (#104).
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an ApiError whose message comes from the backend's
 * `detail` field, making it safe to display directly in the UI.
 */

import { request } from "./client.js";

// ── My standing weekly availability ──────────────────────────────────────────

export const fetchMyAvailability = (options = {}) =>
  request("/api/me/availability", options);

export const replaceMyAvailability = (windows, options = {}) =>
  request("/api/me/availability", {
    ...options,
    method: "PUT",
    body: JSON.stringify({ windows }),
  });

// ── My absences ───────────────────────────────────────────────────────────────

export const fetchMyAbsences = (options = {}) =>
  request("/api/me/absences", options);

export const createMyAbsence = (data, options = {}) =>
  request("/api/me/absences", {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const deleteMyAbsence = (id, options = {}) =>
  request(`/api/me/absences/${id}`, { ...options, method: "DELETE" });

// ── Campaign availability grid ───────────────────────────────────────────────

/**
 * Per-member availability verdicts for a set of candidate absolute-instant
 * times (ISO-8601 UTC). Builds repeated `times=` query params, matching the
 * backend's `list[datetime] = Query(...)` binding.
 */
export const fetchCampaignAvailability = (campaignId, times, options = {}) => {
  const qs = times.map((t) => `times=${encodeURIComponent(t)}`).join("&");
  return request(`/api/campaigns/${campaignId}/availability?${qs}`, options);
};
