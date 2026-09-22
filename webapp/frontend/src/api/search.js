/**
 * The app bar's search (#667, SH-9).
 *
 *   GET /api/campaigns/{id}/search-all?q=…[&kinds=session,wiki][&transcripts=1]
 *       → { q, items: [{ id, kind, title, line, href, gm, spoken }],
 *           total, by_kind }
 *
 * `search-all`, not `search`: `/api/campaigns/{id}/search` is the old campaign
 * page's session-memory search, which returns a bare array and is still what
 * that page calls. The two shapes cannot share a path, so this one is named
 * apart until lane 3 rebuilds that page and the old handler goes.
 *
 * One campaign, never across them: the box only exists inside a campaign, and
 * the scope is the whole of the scoping (settled 15 September).
 *
 * `transcripts` is D16's switch and is the GM's alone — the server decides
 * that, not this module; a player asking for it simply gets nothing back that
 * they could not already see.
 *
 * Two answers are not failures:
 *   - a 400 whose detail is "One more letter." is CA-095, which the `Search`
 *     component draws itself from the query's length. The shell does not call
 *     with one character, so this only arrives if the server's idea of "too
 *     short" is longer than ours.
 *   - an abort, which is every keystroke but the last.
 *
 * Uncached and abortable: the caller passes a signal and aborts the previous
 * request on the next keystroke, which the shared client only honours for a
 * request it is not sharing with anyone else.
 */

import { request } from "./client.js";

export const searchCampaign = (campaignId, q, { kinds, transcripts = false, signal } = {}) => {
  const params = new URLSearchParams({ q });
  if (kinds?.length) params.set("kinds", kinds.join(","));
  if (transcripts) params.set("transcripts", "1");
  return request(`/api/campaigns/${campaignId}/search-all?${params.toString()}`, {
    signal,
    cache: false,
  });
};
