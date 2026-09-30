/**
 * The sheet's API client (lane 11 PR 9, #737). `webapp/backend/app/routers/sheets.py`
 * is the contract; the routes are numbered as in the build contract §3.8.
 */

import { request } from "./client.js";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}`;

/** Route #3: the sheet of a page, filtered for this reader. 404 = the page has none. */
export const fetchSheet = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet`, { cache: false, ...options });

/**
 * Route #1: a definition. It is immutable for its digest (`?v=` is the cache
 * key the server's ETag answers to), so it is kept for the life of the page
 * rather than the client's 15 s window.
 */
const DAY = 24 * 60 * 60 * 1000;
export const fetchSheetDefinition = (definitionId, digest, options = {}) =>
  request(`/api/sheet-definitions/${definitionId}${digest ? `?v=${encodeURIComponent(digest)}` : ""}`, {
    cacheTtlMs: DAY,
    ...options,
  });

/** Route #8: the hot half (resources) of a sheet, for a table that polls it. */
export const fetchSheetResources = (campaignId, sheetId, { sinceRev, ...options } = {}) =>
  request(
    `${campaignBase(campaignId)}/sheets/${sheetId}/resources${sinceRev != null ? `?since_rev=${sinceRev}` : ""}`,
    { cache: false, ...options },
  );

/** Route #11: where the Quest Board JSON export is (an attachment, so a plain link). */
export const sheetExportUrl = (campaignId, sheetId) =>
  `${campaignBase(campaignId)}/sheets/${sheetId}/export?format=questboard`;
