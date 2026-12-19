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
import { Banner, Busy, Button, ChipButton, Doc, List, useAsync } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchMembers, fetchWikiRecent } from "../../api/campaigns.js";
import { WIKI } from "../../vocabulary.js";
import { agoText } from "../discussions/talk.js";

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

  const load = useAsync(() => fetchWikiRecent(campaignId, { filter: filter === "all" ? undefined : filter, limit: 50 }));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, filter]);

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

      {load.status === "idle" || load.busy ? (
        <Busy>Loading…</Busy>
      ) : load.failed ? (
        <Banner kind="warn" title="Quest Board couldn’t load recent changes" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing in the wiki has been lost.
        </Banner>
      ) : (load.result?.items ?? []).length === 0 ? (
        <p className="muted">
          Nothing has changed yet. The first page anyone writes{gm ? ", or you reveal," : ", or the GMs reveal,"} appears here.
        </p>
      ) : (
        <List>
          {load.result.items.map((c) => (
            <li key={c.id} className={c.is_gm_only ? "wiki-recent--gm" : undefined}>
              <div className="list__main">
                <div className="list__title">
                  {c.kind === "deleted" ? (
                    <span>{c.title}</span>
                  ) : (
                    <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${c.lore_entry_id}`}>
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
      )}
    </Doc>
  );
}
