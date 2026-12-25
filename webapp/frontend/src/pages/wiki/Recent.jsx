/**
 * Recent — every page written, changed or revealed, newest first (WIKI-17,
 * lane 8 PR P2, #734, 6b:1019-1067). `GET /wiki/recent` already filters per
 * reader — "nobody learns that something they cannot see has changed" — and
 * a `deleted` event is a GM's only, which the server drops for everyone
 * else, so the Deleted filter simply has nothing to show a player rather
 * than needing to be hidden here.
 *
 * This is also where P1's front page sends "All recent changes" (D60: the
 * front page's own "Recently revealed or updated" is this feed's top six).
 */

import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { Banner, Busy, Button, ChipButton, Doc, InlineError, List, useAsync } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchMembers, fetchWikiRecent } from "../../api/campaigns.js";
import { WIKI } from "../../vocabulary.js";
import { agoText } from "../discussions/talk.js";
import { focusSoon } from "../../utils/focusSoon.js";

const FILTERS = [
  { id: "all", label: "All" },
  { id: "revealed", label: "Revealed" },
  { id: "new", label: "New pages" },
  { id: "updated", label: "Updated" },
];

// "Dana started it", never "Dana new page it": each kind as a verb.
const VERB = { created: "started", updated: "updated", renamed: "renamed", merged: "merged", revealed: "revealed", deleted: "deleted" };

export default function Recent() {
  const { id: campaignId } = useParams();
  const { gm } = useIsGm(campaignId);
  const [filter, setFilter] = useState("all");
  const [members, setMembers] = useState([]);

  useEffect(() => {
    fetchMembers(campaignId)
      .then(setMembers)
      .catch(() => {});
  }, [campaignId]);

  const nameOf = (userId) => members.find((m) => m.user_id === userId)?.display_name ?? "Someone";
  const filters = gm ? [...FILTERS, { id: "deleted", label: "Deleted" }] : FILTERS;

  return (
    <Doc
      className="qb qb-wiki"
      label={WIKI}
      title="Recent changes"
      lead={`Every page written, changed or revealed, newest first${gm ? "" : ", as far as you can see"}.`}
    >
      <div className="row-wrap" style={{ margin: "var(--sp-4) 0" }} role="group" aria-label="Filter recent changes">
        {filters.map((f) => (
          <ChipButton key={f.id} pressed={filter === f.id} onClick={() => setFilter(f.id)}>
            {f.label}
          </ChipButton>
        ))}
      </div>

      <Changes key={filter} campaignId={campaignId} filter={filter} gm={gm} nameOf={nameOf} />
    </Doc>
  );
}

/** One filter's changes, 50 at a time (#1651). */
function Changes({ campaignId, filter, gm, nameOf }) {
  const read = (cursor) => fetchWikiRecent(campaignId, { filter: filter === "all" ? undefined : filter, cursor, limit: 50 });
  const load = useAsync(() => read(), { immediate: true });
  const [older, setOlder] = useState(null);
  const more = useAsync(async (cursor) => {
    const page = await read(cursor);
    setOlder((now) => ({ items: [...(now?.items ?? []), ...page.items], next_cursor: page.next_cursor }));
    // The button moves down or goes: the first change it brought takes the focus.
    if (page.items.length > 0) focusSoon(`recent-${page.items[0].id}`);
  });

  if (load.failed) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t load recent changes" actions={<Button onClick={load.retry}>Try again</Button>}>
        Nothing in the wiki has been lost.
      </Banner>
    );
  }
  if (!load.result) return <Busy>Loading…</Busy>;

  const items = [...load.result.items, ...(older?.items ?? [])];
  const next = older ? older.next_cursor : load.result.next_cursor;
  return (
    <>
      {items.length > 0 ? (
        <List>
          {items.map((c) => (
            <li key={c.id} className={c.is_gm_only ? "wiki-recent--gm" : undefined}>
              <div className="list__main">
                <div className="list__title">
                  {c.kind === "deleted" ? (
                    <span id={`recent-${c.id}`} tabIndex={-1}>
                      {c.title}
                    </span>
                  ) : (
                    <Link id={`recent-${c.id}`} className="linkish" to={`/campaigns/${campaignId}/wiki/${c.lore_entry_id}`}>
                      {c.title}
                    </Link>
                  )}
                </div>
                <div className="list__sub">
                  {nameOf(c.actor_id)} {VERB[c.kind] ?? "changed"} it · {agoText(c.created_at)}
                  {c.is_gm_only && <span className="chip chip--gm"> GMs only</span>}
                </div>
              </div>
              {c.kind === "deleted" && (
                <span className="list__end">
                  <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/deleted`}>
                    Deleted articles
                  </Link>
                </span>
              )}
            </li>
          ))}
        </List>
      ) : (
        !next && (
          <p className="muted">
            Nothing has changed yet. The first page anyone writes{gm ? ", or you reveal," : ", or the GMs reveal,"} appears here.
          </p>
        )
      )}
      {next && (
        <div style={{ marginTop: "var(--sp-4)" }}>
          {more.failed && <InlineError>Wayside Table couldn’t load the older changes. Select Show older to try again.</InlineError>}
          <Button size="sm" busy={more.busy} onClick={() => more.run(next)}>
            Show older
          </Button>
        </div>
      )}
    </>
  );
}
