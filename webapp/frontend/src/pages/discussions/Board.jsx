/**
 * Discussions — the campaign's board (CAMP-19, #654; lane 7, #733).
 *
 * One list for the campaign: each thread's kind on the front, what it is
 * about beside it, and — when it is narrower than the party — who can see it.
 * The server decides which threads a reader gets; a thread they cannot see is
 * simply not in the list (and a 404 if they follow a link to it).
 *
 * **T12(a): the opening sentence only while the board is empty.** The board is
 * opened often, and D20 says a frequent page does not explain itself; once
 * there are threads the list speaks for itself. While there are none, the
 * sentence and the drawn empty line say what the page is for — the player's
 * version saying who will see a first thread, which is the thing that decides
 * whether they write one.
 *
 * The filters are the address (`?kind=&state=`), so a Needs you row can send a
 * GM straight to the rumours still to decide, and Back returns to the filter
 * the reader was on.
 */

import { useLocation, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, ChipButton, Doc, Icon } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { DISCUSSIONS } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import { ThreadList } from "./ThreadList.jsx";
import { FILTERS, boardHref, filterOf, newThreadHref, queryOf } from "./talk.js";
import { gmNames, useRoster, useThreads } from "./useTalk.js";
import "./Discussions.css";

/** T12(a)'s sentence: the drawing's lead, said only while there is nothing. */
export const BOARD_LEAD =
  "Questions for the table, rumours about quests, and anything worth keeping out of the Discord scroll. Threads about one article or one session are here too, and on its Talk tab.";

export default function Board() {
  const { id: campaignId } = useParams();
  const { search } = useLocation();
  const navigate = useNavigate();
  const routed = useRouted();
  const { user } = useAuth();
  const me = user?.id ?? null;
  const { gm, known } = useIsGm(campaignId);
  const filter = filterOf(search);
  const query = queryOf(search);
  const list = useThreads(campaignId, query);
  const everything = filter === "all" && !query.state;
  const empty = list.status === "ready" && list.threads.length === 0;
  const boardEmpty = empty && everything;
  // Only the player's empty line names anybody, so only then is the roster read.
  const roster = useRoster(boardEmpty && known && !gm ? campaignId : null, me);

  const choose = (f) => {
    const params = new URLSearchParams(f.query).toString();
    navigate(`${boardHref(campaignId)}${params ? `?${params}` : ""}`, { replace: true });
  };

  return (
    <Doc className="qb qb-talk" label={DISCUSSIONS}>
      <div className="talk-head">
        <h1>{DISCUSSIONS}</h1>
        <Button variant="primary" {...routed(newThreadHref(campaignId))}>
          <Icon name="add" /> Start a thread
        </Button>
      </div>
      {boardEmpty && <p className="doc__lead">{BOARD_LEAD}</p>}

      <div className="talk-filters" role="group" aria-label="Show">
        {FILTERS.map((f) => (
          <ChipButton key={f.id} pressed={f.id === filter} onClick={() => choose(f)}>
            {f.label}
          </ChipButton>
        ))}
      </div>

      {list.status === "loading" && <Busy>Loading the discussions…</Busy>}
      {list.status === "failed" && (
        <Banner
          kind="warn"
          title="The discussions could not be loaded"
          actions={
            <Button size="sm" onClick={list.retry}>
              Try again
            </Button>
          }
        >
          Nothing in them has changed.
        </Banner>
      )}
      {boardEmpty && known && (
        <p className="talk-empty">
          {gm
            ? "Nothing yet. Ask the table something, or start a rumour on a quest."
            : `Nothing yet. Ask ${gmNames(roster)} something — only ${
                (roster?.gms?.length ?? 1) === 1 ? "the two of you" : "you and them"
              } will see it unless you say otherwise.`}
        </p>
      )}
      {empty && !everything && <p className="talk-empty">Nothing here yet.</p>}
      {list.threads.length > 0 && (
        <>
          <ThreadList threads={list.threads} campaignId={campaignId} me={me} routed={routed} />
          {list.next && (
            <div className="talk-more">
              <Button size="sm" busy={list.loadingMore} onClick={list.loadMore}>
                Show older threads
              </Button>
            </div>
          )}
        </>
      )}
    </Doc>
  );
}
