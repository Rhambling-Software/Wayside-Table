/**
 * What an add-on adds to the menus (#1143, docs/design/add-on-seam.md):
 * `{ pages: [{ slot: "account" | "admin", path, label }], script, style, notices }`.
 * No pages on a server without one.
 */

import { request } from "./client.js";

export const fetchAddon = (options = {}) => request("/api/addon", options);

/** What it says on one of the app's pages. See `useAddonNotices`. */
export const fetchAddonNotices = (place, options = {}) =>
  request(`/api/addon/notices/${place}`, options);

/** Why AI can't be used in a campaign now: `{ writing, recording }`, each a notice or null. */
export const fetchAiNotices = (campaignId, options = {}) =>
  request(`/api/addon/notices/campaign-ai/${campaignId}`, options);
