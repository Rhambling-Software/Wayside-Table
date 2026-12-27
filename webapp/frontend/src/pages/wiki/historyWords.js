/**
 * What History says about a version (#1825, lane 6m): when and by whom, and
 * what its save changed. The numbers are the server's, counted from what this
 * reader may see.
 */

import { slotName } from "../session/sessionText.js";
import { plural } from "../../utils/when.js";

/** "Mon, Aug 25, 10:30 PM EDT", or words for a version whose date isn't this reader's to know. */
export const versionWhen = (v) => (v.saved_at ? slotName(v.saved_at) : "An earlier version");

/** The same with its author, for a list to choose from. */
export function versionName(v) {
  const said = v.saved_by ? `${versionWhen(v)}, ${v.saved_by}` : versionWhen(v);
  return v.is_now ? `Now: ${said}` : said;
}

/** "the version from Mon, Aug 25, 10:30 PM EDT" */
export const theVersionFrom = (v) => (v.saved_at ? `the version from ${slotName(v.saved_at)}` : "an earlier version");

/** The list's line: what one save changed. */
export function whatChanged(v) {
  if (v.is_first) return "First version";
  if (v.is_shared) return "First shared with you";
  if (v.same_as) return `Restored ${theVersionFrom(v.same_as)}`;
  const c = v.changes ?? {};
  const said = [];
  if (c.renamed_from) said.push(`Renamed from “${c.renamed_from}”`);
  if (c.kind) said.push("Kind of page changed");
  if (c.pronouns) said.push("Pronouns changed");
  if (c.paragraphs_added) said.push(`${plural(c.paragraphs_added, "paragraph")} added`);
  if (c.paragraphs_removed) said.push(`${plural(c.paragraphs_removed, "paragraph")} removed`);
  if (c.paragraphs_changed) said.push(`${plural(c.paragraphs_changed, "paragraph")} changed`);
  if (c.facts) said.push(`${plural(c.facts, "fact")} changed`);
  if (c.timeline) said.push(`${plural(c.timeline, "timeline event")} changed`);
  if (c.stats) said.push("Stat block changed");
  if (c.reordered) said.push("Order changed");
  if (c.spacing) said.push("Spacing changed");
  return said.join(" · ");
}

export const historyHref = (campaignId, entryId) => `/campaigns/${campaignId}/wiki/${entryId}/history`;
export const versionHref = (campaignId, entryId, v) => `${historyHref(campaignId, entryId)}/${v}`;
export const compareHref = (campaignId, entryId, from, to = "now") =>
  `${historyHref(campaignId, entryId)}/compare?${new URLSearchParams({ from, to })}`;
