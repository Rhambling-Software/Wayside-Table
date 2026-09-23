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

/**
 * Which sessions a series has made, newest first (#765, `IS-368`).
 *
 * Member-readable, like the rule itself: the Sessions list marks every row a
 * series made, and a player reads that list. Each item carries `rescheduled`
 * — the occurrence whose time no longer matches the rule, which is the one
 * `scope=future_all` deliberately will not touch, and therefore the whole of
 * what CAMP-4's "Change which sessions?" has to say.
 */
export const fetchSeriesSessions = (seriesId, options = {}) =>
  request(`/api/series/${seriesId}/sessions`, options);

export const detachSeriesFromSession = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/detach-series`, {
    ...options,
    method: "POST",
  });
