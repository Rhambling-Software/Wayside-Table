/**
 * The app bar's search (#667, SH-9), and its results page (#1033).
 *
 *   GET /api/campaigns/{id}/search-all?q=…[&kinds=session,wiki][&transcripts=1]
 *       [&full=1][&limit=40]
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
 * that, not this module, and refuses a player who asks (403). A caller that
 * is not a GM's does not send it.
 *
 * `full` is the results page's: every match of each kind, up to the server's
 * bound of 200 a kind, where the panel gets ten. `by_kind` is how many there
 * are either way, so the panel can say "All 14 in Wiki" and the page "the
 * first 200 of 340".
 *
 * `limit` is the cap on the whole list (the server's default is 20, its most
 * 50). The app bar asks for 40 — ten of each of four kinds — so that a kind
 * late in the order is not cut off by two full ones before it.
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

export const searchCampaign = (campaignId, q, { kinds, transcripts = false, full = false, limit, signal } = {}) => {
  const params = new URLSearchParams({ q });
  if (kinds?.length) params.set("kinds", kinds.join(","));
  if (transcripts) params.set("transcripts", "1");
  if (full) params.set("full", "1");
  if (limit) params.set("limit", String(limit));
  return request(`/api/campaigns/${campaignId}/search-all?${params.toString()}`, {
    signal,
    cache: false,
  });
};

/**
 * Where the results page is (#1033): `/campaigns/{id}/search?q=…`, with
 * `kind` (one kind, or several with commas — the wiki's own box searches the
 * wiki and the rules) and `transcripts=1` (D16's switch, a GM's) when given.
 * One function, so the panel's links, Enter in the box and the page's own
 * filter cannot disagree about the address.
 */
export const searchPagePath = (campaignId, q, { kinds, transcripts = false } = {}) => {
  const params = new URLSearchParams({ q: String(q ?? "").trim() });
  if (kinds?.length) params.set("kind", kinds.join(","));
  if (transcripts) params.set("transcripts", "1");
  return `/campaigns/${campaignId}/search?${params.toString()}`;
};
