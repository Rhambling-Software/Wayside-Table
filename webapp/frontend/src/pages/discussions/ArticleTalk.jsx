/**
 * An article's Talk tab (WIKI-4; the drawing's `articleTalkDoc`; lane 7,
 * #733) at `/campaigns/:id/wiki/:entryId/talk`, and the tab bar it shares
 * with the article (IS-201).
 *
 * **T8(a): the bar goes on today's article page too.** The wiki lane rebuilds
 * the article; until it does, today's page carries Read · Talk · History, and
 * its History tab opens today's history list — the one that was a button in
 * the page's header. The wiki lane keeps the bar when it rebuilds the page.
 *
 * Each tab is an address, so the bar is links in a `nav` with
 * `aria-current`, as a session's is (`SessionTabs`). History is now its own
 * page too (WIKI-5, lane 8 PR P2, `/history`), so it is a plain link like
 * the other two — `onHistory`/`historyOpen` are gone with the inline panel
 * they used to open.
 */

import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { Banner, Busy, Button, Doc, Icon } from "../../ui/index.js";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { READ, TALK, WIKI } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import TalkTab from "./TalkTab.jsx";
import { useTalkCount } from "./useTalk.js";
import "../../ui/Tabs/Tabs.css";
import "../../components/session/session.css";
import "./Discussions.css";

/**
 * Read · Talk N · History (IS-201). `history` is whether this reader has a
 * History at all (the GM, or the article's primary owner).
 */
export function ArticleTabs({ campaignId, entryId, active, talk, history, routed }) {
  const base = `/campaigns/${campaignId}/wiki/${entryId}`;
  const link = (href) => (routed ? routed(href) : { href });
  return (
    <nav className="tabs sess-tabs art-tabs" aria-label="This article">
      <a className="tabs__btn" aria-current={active === "read" ? "page" : undefined} {...link(base)}>
        <Icon name="recap" />
        {READ}
      </a>
      <a className="tabs__btn" aria-current={active === "talk" ? "page" : undefined} {...link(`${base}/talk`)}>
        <Icon name="discussions" />
        {TALK}
        {talk ? (
          <>
            {" "}
            <span className="tabs__n">{talk}</span>
          </>
        ) : null}
      </a>
      {history && (
        <a className="tabs__btn" aria-current={active === "history" ? "page" : undefined} {...link(`${base}/history`)}>
          <Icon name="storyline" />
          History
        </a>
      )}
    </nav>
  );
}

export default function ArticleTalk() {
  const { id: campaignId, entryId } = useParams();
  const routed = useRouted();
  const [state, setState] = useState({ id: null, entry: null, error: null });
  const talk = useTalkCount(campaignId, { kind: "wiki", id: entryId });
  const { gm } = useIsGm(campaignId);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchLoreEntry(campaignId, entryId, { signal: ctrl.signal })
      // `{ entry, relationships, sessions }`: the article is `entry`.
      .then((art) =>
        setState({ id: entryId, entry: art?.entry ?? null, error: art?.entry ? null : { status: 404 } }),
      )
      .catch((error) => {
        if (error?.name !== "AbortError") setState({ id: entryId, entry: null, error });
      });
    return () => ctrl.abort();
  }, [campaignId, entryId, attempt]);

  const here = state.id === entryId;
  const entry = here ? state.entry : null;
  const error = here ? state.error : null;

  if (!entry && !error) {
    return (
      <Doc className="qb qb-talk" label={WIKI}>
        <Busy>Loading the article…</Busy>
      </Doc>
    );
  }
  if (error) {
    const gone = error.status === 404 || error.status === 403;
    return (
      <Doc className="qb qb-talk" label={WIKI}>
        <h1>{gone ? "This article isn’t here" : "Wayside Table couldn’t load this article"}</h1>
        {gone ? (
          <Button variant="primary" {...routed(`/campaigns/${campaignId}/wiki`)}>
            Back to the wiki
          </Button>
        ) : (
          <Banner
            kind="warn"
            title="Nothing in it has changed"
            actions={
              <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </Button>
            }
          />
        )}
      </Doc>
    );
  }

  const type = ENTRY_TYPE_LABELS[entry.entry_type];
  return (
    <Doc className="qb qb-talk" label={type ? `${WIKI} · ${type}` : WIKI} title={entry.title}>
      <ArticleTabs
        campaignId={campaignId}
        entryId={entryId}
        active="talk"
        talk={talk}
        history={gm || entry.viewer_owner_role === "primary"}
        routed={routed}
      />
      <TalkTab campaignId={campaignId} about={{ kind: "wiki", id: entryId }} noun="article" routed={routed} />
    </Doc>
  );
}
