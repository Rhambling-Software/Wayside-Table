/**
 * Discussions — the campaign's board (CAMP-19, #654; lane 7, #733).
 *
 * One list for the campaign: each thread's kind on the front, what it is
 * about beside it, and — when it is narrower than the party — who can see it.
 * The server decides which threads a reader gets; a thread they cannot see is
 * simply not in the list (and a 404 if they follow a link to it).
 *
 * **T12(a), D176: the opening sentence only while the board is empty, in
 * place of the empty-state line.** The board is opened often, and D20 says a
 * frequent page does not explain itself; once there are threads the list
 * speaks for itself. While there are none, the one sentence says what the
 * page is for — there is no second, drawn empty line beside it any more.
 *
 * The filters are the address (`?kind=&state=`), so a Needs you row can send a
 * GM straight to the rumours still to decide, and Back returns to the filter
 * the reader was on.
 */

import { useLocation, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, ChipButton, Doc, Icon, InlineError } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { DISCUSSIONS } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import { ThreadList } from "./ThreadList.jsx";
import { FILTERS, boardHref, filterOf, newThreadHref, queryOf } from "./talk.js";
import { useThreads } from "./useTalk.js";
import "./Discussions.css";

/** T12(a)'s sentence (D176): the drawing's lead, said only while there is nothing. */
export const BOARD_LEAD =
  "Questions for the table, rumors about quests, and anything worth keeping out of the Discord scroll.";

export default function Board() {
  const { id: campaignId } = useParams();
  const { search } = useLocation();
  const navigate = useNavigate();
  const routed = useRouted();
  const { user } = useAuth();
  const me = user?.id ?? null;
  const filter = filterOf(search);
  const query = queryOf(search);
  const list = useThreads(campaignId, query);
  const everything = filter === "all" && !query.state;
  const empty = list.status === "ready" && list.threads.length === 0;
  const boardEmpty = empty && everything;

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
          title="Wayside Table couldn’t load the discussions"
          actions={
            <Button size="sm" onClick={list.retry}>
              Try again
            </Button>
          }
        >
          Nothing in them has changed.
        </Banner>
      )}
      {empty && !everything && <p className="talk-empty">Nothing here yet.</p>}
      {list.threads.length > 0 && (
        <>
          <ThreadList threads={list.threads} campaignId={campaignId} me={me} routed={routed} />
          {list.next && (
            <div className="talk-more">
              {list.moreFailed && <InlineError>Wayside Table couldn’t load the older threads. Try again.</InlineError>}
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
