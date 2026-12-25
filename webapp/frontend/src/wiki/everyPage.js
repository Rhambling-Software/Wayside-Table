/**
 * The whole of a list of wiki pages, however long (#1725). `GET /lore` answers
 * up to 200 at a time and says how many there are; the rest is asked for once
 * the first answer is in. A page that moved between two answers is kept once.
 */

import { fetchLoreEntriesPage } from "../api/campaigns.js";

const AT_ONCE = 200;

export async function fetchEveryPage(campaignId, { entryType } = {}, options = {}) {
  const ask = (offset) => fetchLoreEntriesPage(campaignId, { entryType, limit: AT_ONCE, offset }, options);
  const first = await ask(0);
  const offsets = [];
  for (let at = AT_ONCE; at < first.total; at += AT_ONCE) offsets.push(at);
  const rest = await Promise.all(offsets.map(ask));
  return [...new Map([first, ...rest].flatMap((p) => p.items).map((e) => [e.id, e])).values()];
}
