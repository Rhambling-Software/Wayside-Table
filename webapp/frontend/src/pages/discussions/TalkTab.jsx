/**
 * A Talk tab's body (WIKI-4, SESS-6; the drawing's `articleTalkDoc` and
 * `sessionTalkDoc`): the board, filtered to the threads about one thing —
 * the same rows, the same thread when opened — and the door to start one
 * about it. Nothing about it is special to sessions or articles (D32).
 *
 *   about   { kind: "session" | "wiki", id }
 *   noun    "session" | "article", for its two sentences
 */

import { useAuth } from "../../hooks/useAuth.jsx";
import { Banner, Busy, Button, Icon, InlineError } from "../../ui/index.js";
import { ThreadList } from "./ThreadList.jsx";
import { newThreadHref } from "./talk.js";
import { useThreads } from "./useTalk.js";
import "./Discussions.css";

export default function TalkTab({ campaignId, about, noun, routed }) {
  const { user } = useAuth();
  const me = user?.id ?? null;
  const filters = about.kind === "session" ? { session_id: about.id } : { lore_entry_id: about.id };
  const list = useThreads(campaignId, filters);
  const empty = list.status === "ready" && list.threads.length === 0;

  return (
    <section className="talk-tab" aria-label="Talk">
      <div className="talk-tab__bar">
        <span className="faint">{list.threads.length > 0 ? `Threads about this ${noun}` : ""}</span>
        <Button {...routed(newThreadHref(campaignId, about))}>
          <Icon name="add" /> Start a thread about this
        </Button>
      </div>
      {list.status === "loading" && <Busy>Loading the threads…</Busy>}
      {list.status === "failed" && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the threads"
          actions={
            <Button size="sm" onClick={list.retry}>
              Try again
            </Button>
          }
        />
      )}
      {empty && (
        <p className="talk-empty">
          {noun === "session"
            ? "Nothing has been said about this session yet."
            : "Nothing has been asked about this article yet."}
        </p>
      )}
      {list.threads.length > 0 && (
        <ThreadList threads={list.threads} campaignId={campaignId} me={me} routed={routed} hideAbout />
      )}
      {list.next && (
        <div className="talk-more">
          {list.moreFailed && <InlineError>Wayside Table couldn’t load the older threads. Try again.</InlineError>}
          <Button size="sm" busy={list.loadingMore} onClick={list.loadMore}>
            Show older threads
          </Button>
        </div>
      )}
    </section>
  );
}
