/**
 * Recurring session series API client (#98).
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an ApiError whose message comes from the backend's
 * `detail` field, making it safe to display directly in the UI.
 */

import { request } from "./client.js";

export const fetchCampaignSeries = (campaignId, options = {}) =>
  request(`/api/campaigns/${campaignId}/series`, options);

export const createSeries = (campaignId, data, options = {}) =>
  request(`/api/campaigns/${campaignId}/series`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateSeries = (seriesId, data, options = {}) =>
  request(`/api/series/${seriesId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deactivateSeries = (seriesId, cancelFuture, options = {}) =>
  request(`/api/series/${seriesId}?cancel_future=${cancelFuture ? "true" : "false"}`, {
    ...options,
    method: "DELETE",
  });

export const detachSeriesFromSession = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/detach-series`, {
    ...options,
    method: "POST",
  });
