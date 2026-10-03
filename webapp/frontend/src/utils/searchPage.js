/**
 * Where the page of search results is (SH-9, #1033):
 *
 *   /campaigns/{id}/search?q=…[&kind=wiki][&transcripts=1]
 *
 * `kind` is one kind, or several with commas — the wiki's own box searches
 * the wiki and the rules, and its "See all" means both. `transcripts=1` is
 * D16's switch, a GM's.
 *
 * One function, so the panel's links ("All 14 in Wiki", "See all"), Enter in
 * the box and the page's own filter cannot disagree about the address. It is
 * not in `api/search.js` because it asks the server for nothing: it is an
 * address in this app.
 */
export function searchPagePath(campaignId, q, { kinds, transcripts = false } = {}) {
  const params = new URLSearchParams({ q: String(q ?? "").trim() });
  if (kinds?.length) params.set("kind", kinds.join(","));
  if (transcripts) params.set("transcripts", "1");
  return `/campaigns/${campaignId}/search?${params.toString()}`;
}
