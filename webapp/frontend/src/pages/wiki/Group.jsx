/**
 * Group — a group of the wiki, browsed A to Z (WIKI-2, lane 8 PR P1, #734).
 *
 * All six groups are chapters of the Contents (Events and Lore joined People,
 * Places, Groups and Things with #1020) as well as rows of the front page's
 * Browse by group. Each group is one list, with a type chip to narrow it
 * when it holds more than one built type (`entryGroups.js`'s
 * `typesInGroup`).
 *
 * **The list is the group's own types, fetched and merged, not one request.**
 * `GET /lore` filters by exactly one `entry_type` (lane 8 PR 2a's server; PR
 * P1 makes no backend change), so a group with more than one type — every
 * one of them but Things — is as many requests as it has types, merged and
 * sorted here. Real campaigns hold a page count the drawing itself uses as
 * its yardstick (a few dozen an entry type, at most), so this is one round
 * trip's worth of small requests, not a scaling risk; a `types=` list filter
 * would remove even that, and is worth asking for once a campaign is large
 * enough to feel it.
 *
 * "Load more" is client-side paging over that merged list, not a further
 * fetch — the whole group is already in hand once the requests above
 * answer, so revealing the next twenty costs nothing on the wire. It resets
 * to the first twenty whenever the type chip changes.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { Banner, Busy, Button, ChipButton, Doc, Icon, List, useAsync } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchLoreEntriesPage } from "../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { GROUP_LEAD, GROUP_SINGULAR, isWikiGroup, typesInGroup } from "../../wiki/entryGroups.js";
import { PreviewCard, displayTitle } from "../../wiki/PreviewCard.jsx";
import { plural } from "../../utils/when.js";

const PAGE = 20;

export default function Group() {
  const { id: campaignId, group } = useParams();
  const { gm } = useIsGm(campaignId);
  const types = useMemo(() => typesInGroup(group), [group]);

  const load = useAsync(async () => {
    const pages = await Promise.all(types.map((t) => fetchLoreEntriesPage(campaignId, { entryType: t, limit: 200 })));
    return pages.flatMap((p) => p.items);
  });
  const { run } = load;
  useEffect(() => {
    if (isWikiGroup(group)) run();
  }, [run, campaignId, group]);

  // Reset to "All" and the first page when the address moves to a different
  // group — adjusted during render, React's own way to key state off a prop
  // without the cascading extra render an effect's setState would cost
  // (react-hooks/set-state-in-effect).
  const [activeType, setActiveType] = useState("All");
  const [shown, setShown] = useState(PAGE);
  const [shownFor, setShownFor] = useState(group);
  if (group !== shownFor) {
    setShownFor(group);
    setActiveType("All");
    setShown(PAGE);
  }

  if (!isWikiGroup(group)) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title="No such group">
        <p className="muted">The wiki has no “{group}” group.</p>
        <div className="row-wrap" style={{ marginTop: "var(--sp-4)" }}>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </div>
      </Doc>
    );
  }

  if (load.status === "idle" || load.busy) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title={group}>
        <Busy>Loading…</Busy>
      </Doc>
    );
  }

  if (load.failed) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title={group}>
        <Banner kind="warn" title={`Quest Board couldn’t load ${group}`} actions={<Button onClick={load.retry}>Try again</Button>}>
          Something went wrong on our side, and nothing in the wiki is lost.
        </Banner>
      </Doc>
    );
  }

  const all = load.result ?? [];
  const presentTypes = types.filter((t) => all.some((e) => e.entry_type === t));
  const filtered = activeType === "All" ? all : all.filter((e) => e.entry_type === activeType);
  const sorted = [...filtered].sort((a, b) => displayTitle(a).localeCompare(displayTitle(b)));
  const page = sorted.slice(0, shown);

  return (
    <Doc
      className="qb qb-wiki"
      label={`The wiki · ${plural(all.length, "page")}`}
      title={group}
      lead={GROUP_LEAD[group]}
      meta={
        gm && (
          <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/new`}>
            <Icon name="add" /> New {GROUP_SINGULAR[group]}
          </Link>
        )
      }
    >
      {all.length === 0 ? (
        <p className="muted">
          {gm
            ? `No ${group.toLowerCase()} yet. A page lands here when you write one, or approve one the recording suggests.`
            : group === "Lore"
              ? "Nothing here yet. Lore appears as the GMs write it."
              : `Nothing here yet. ${group} appear as the GMs write them.`}
        </p>
      ) : (
        <>
          {presentTypes.length > 1 && (
            <div className="row-wrap" role="group" aria-label={`Narrow ${group} by type`} style={{ margin: "var(--sp-4) 0" }}>
              <ChipButton pressed={activeType === "All"} onClick={() => { setActiveType("All"); setShown(PAGE); }}>
                All
              </ChipButton>
              {presentTypes.map((t) => (
                <ChipButton
                  key={t}
                  pressed={activeType === t}
                  onClick={() => {
                    setActiveType(t);
                    setShown(PAGE);
                  }}
                >
                  {ENTRY_TYPE_LABELS[t] ?? t}
                </ChipButton>
              ))}
            </div>
          )}
          <List>
            {page.map((entry) => (
              <PreviewCard key={entry.id} entry={entry} campaignId={campaignId} />
            ))}
          </List>
          {sorted.length > page.length && (
            <div className="spread" style={{ marginTop: "var(--sp-3)", alignItems: "center" }}>
              <span className="faint">
                Showing {page.length} of {sorted.length}
              </span>
              <Button size="sm" onClick={() => setShown((n) => n + PAGE)}>
                Show {Math.min(PAGE, sorted.length - page.length)} more
              </Button>
            </div>
          )}
        </>
      )}
    </Doc>
  );
}
