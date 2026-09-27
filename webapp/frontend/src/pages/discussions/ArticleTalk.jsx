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
 * `aria-current`, as a session's is (`SessionTabs`). History is the exception
 * on the article itself: there it opens a list on the same page, so it is a
 * button that says whether the list is open.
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
 * History at all (the GM, or the article's primary owner); `onHistory` makes
 * it the button that opens the list in place, and without it History is a
 * link to the article with its list open.
 */
export function ArticleTabs({ campaignId, entryId, active, talk, history, historyOpen, onHistory, routed }) {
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
      {history &&
        (onHistory ? (
          <button type="button" className="tabs__btn" aria-expanded={Boolean(historyOpen)} onClick={onHistory}>
            <Icon name="storyline" />
            History
          </button>
        ) : (
          <a className="tabs__btn" {...link(`${base}#history`)}>
            <Icon name="storyline" />
            History
          </a>
        ))}
    </nav>
  );
}

export default function ArticleTalk() {
  const { id: campaignId, entryId } = useParams();
  const routed = useRouted();
  const [state, setState] = useState({ id: null, entry: null, error: null });
  const talk = useTalkCount(campaignId, { kind: "wiki", id: entryId });
  const { gm } = useIsGm(campaignId);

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
  }, [campaignId, entryId]);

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
        <h1>{gone ? "This article is not here" : "This article could not be loaded"}</h1>
        {gone ? (
          <Button variant="primary" {...routed(`/campaigns/${campaignId}/wiki`)}>
            Back to the wiki
          </Button>
        ) : (
          <Banner kind="warn" title="Something went wrong on our side">
            Nothing in it has changed.
          </Banner>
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
