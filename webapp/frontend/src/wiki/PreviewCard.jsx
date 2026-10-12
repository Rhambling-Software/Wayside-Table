/**
 * PreviewCard — a page's identity at a glance: its group icon, title (an
 * unidentified item's apparent name, never its true one), pronouns, and
 * one-line summary (lane 8 PR P1).
 *
 * It is the one row both WIKI-1's "People you've met" and WIKI-2's group
 * lists are built from, and it is written to be dropped into a hover
 * preview or a hit's card unchanged later — P2 and P3's job, not this one's.
 * `meta` is a caller's own trailing content: WIKI-1 uses it for "Last seen
 * Session 13", and WIKI-2 leaves it out.
 */

import { Link } from "react-router";
import { cx } from "../ui/cx.js";
import { Chip, Icon, ListRow } from "../ui/index.js";
import { ENTRY_TYPE_LABELS } from "../entryTypes.js";
import { GROUP_COLOURS, GROUP_ICON, groupOfType } from "./entryGroups.js";
import { plainWikiText } from "./plainWikiText.js";

/** The title this reader reads: an unidentified item's apparent name, never
 * its true one (IS-122) — the same rule `wiki_audience.title_for` applies
 * server-side, read here off the fields `_lore_response` already sends. */
export function displayTitle(entry) {
  return entry.unidentified ? entry.player_title || entry.title : entry.title;
}

export function PreviewCard({ entry, campaignId, meta, className }) {
  const group = groupOfType(entry.entry_type);
  const title = displayTitle(entry);
  const typeLabel = ENTRY_TYPE_LABELS[entry.entry_type] ?? entry.entry_type;
  return (
    <ListRow
      className={className}
      leading={<Icon name={GROUP_ICON[group] ?? "wiki"} />}
      title={
        <Link to={`/campaigns/${campaignId}/wiki/${entry.id}`} className="linkish">
          {title}
        </Link>
      }
      sub={
        <span className={cx("row-wrap", "wiki-card__sub")}>
          <Chip className={GROUP_COLOURS[group]}>{typeLabel}</Chip>
          {entry.pronouns && <span className="faint">{entry.pronouns}</span>}
          {entry.summary && <span>{plainWikiText(entry.summary)}</span>}
        </span>
      }
      end={meta}
    />
  );
}
