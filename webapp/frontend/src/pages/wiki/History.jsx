/**
 * History — a page's versions, newest first (WIKI-5; #1825, lane 6m, D419).
 *
 * Each row says when, who, and what that save changed. The server counts from
 * what this reader may see and leaves out a save that changed nothing of it
 * ("the change that was only to a GM block is not hers to see"), so there is
 * nothing to filter here.
 *
 * Restore isn't offered in the list: it is on the page that shows the version
 * (`HistoryVersion.jsx`) and the one that compares it (`HistoryCompare.jsx`),
 * so it has been seen first. Both come back here, with Undo.
 *
 * D69: whoever may edit the page has its History, and the server enforces it.
 */

import { useCallback, useRef } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Chip, Doc, List, useAsync } from "../../ui/index.js";
import { fetchPageHistory, restoreLoreVersion } from "../../api/campaigns.js";
import ShowMore from "../../components/ShowMore.jsx";
import { focusSoon } from "../../utils/focusSoon.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { ArticleTabs } from "../discussions/ArticleTalk.jsx";
import { useTalkCount } from "../discussions/useTalk.js";
import { useRouted } from "../session/useRouted.js";
import { slotName } from "../session/sessionText.js";
import { HistoryFailed } from "./historyShared.jsx";
import { compareHref, theVersionFrom, versionHref, versionName, versionWhen, whatChanged } from "./historyWords.js";

/** How many versions one read brings back (#1670). */
const VERSIONS_SHOWN = 30;

function Restored({ restored, onUndone, campaignId, entryId }) {
  const undo = useAsync(async () => {
    await restoreLoreVersion(campaignId, entryId, restored.undoVersionId, { ifVersionId: restored.versionId });
    onUndone();
    return true;
  });
  if (undo.failed) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t undo that">
        {undo.error?.status === 409 ? "Someone has changed the page since. The version from before is in this list." : undo.error?.message}
      </Banner>
    );
  }
  return (
    <Banner
      title={`Restored ${theVersionFrom(restored)}`}
      actions={
        <Button size="sm" busy={undo.busy} onClick={() => undo.run()}>
          Undo
        </Button>
      }
    >
      The page as it was before is kept in this list.
    </Banner>
  );
}

function NoOthers({ only, isGm }) {
  // A player's list leaves out what they can't see, so it can't say nobody changed the page.
  if (!isGm || !only.saved_by) return <p className="muted hist-none">No earlier versions yet.</p>;
  return (
    <p className="muted hist-none">
      Nobody has changed this page since {only.saved_by} wrote it on {slotName(only.saved_at)}.
    </p>
  );
}

export default function History() {
  const { id: campaignId, entryId } = useParams();
  const routed = useRouted();
  const navigate = useNavigate();
  const location = useLocation();
  const { gm: isGm } = useIsGm(campaignId);
  const talkCount = useTalkCount(campaignId, { kind: "wiki", id: entryId });
  const list = useRef(null);

  const load = useAsync(
    async (size = VERSIONS_SHOWN) => ({ ...(await fetchPageHistory(campaignId, entryId, { limit: size })), size }),
    { immediate: true, keep: true },
  );
  const { run, result: history } = load;
  const size = history?.size ?? VERSIONS_SHOWN;
  const showMore = useCallback(async () => {
    const read = await run(size + VERSIONS_SHOWN);
    return read && { ...read, more: read.total > read.versions.length };
  }, [run, size]);

  if (!history) {
    if (load.failed) {
      return <HistoryFailed error={load.error} campaignId={campaignId} entryId={entryId} what="the history" onRetry={load.retry} />;
    }
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Loading the history…</Busy>
      </Doc>
    );
  }

  const { versions, total } = history;
  const type = ENTRY_TYPE_LABELS[history.entry_type];
  const restored = location.state?.restored;
  const onUndone = () => {
    navigate(location.pathname, { replace: true, state: null });
    run(size);
    focusSoon(() => list.current);
  };

  return (
    <Doc className="qb qb-wiki" label={type ? `${WIKI} · ${type}` : WIKI} title={history.title}>
      <div className="qb art-tabs-bed">
        <ArticleTabs campaignId={campaignId} entryId={entryId} active="history" talk={talkCount} history routed={routed} />
      </div>
      {restored && (
        <Restored key={restored.versionId} restored={restored} onUndone={onUndone} campaignId={campaignId} entryId={entryId} />
      )}
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the history" actions={<Button onClick={load.retry}>Try again</Button>}>
          The list below may be out of date.
        </Banner>
      )}
      {/* Focusable so the last "Show more", and an Undo, have somewhere to leave the keyboard. */}
      <div ref={list} tabIndex={-1} role="group" aria-label="Versions of this page">
        {total < 2 ? (
          <NoOthers only={versions[0]} isGm={isGm} />
        ) : (
          <>
            <div className="hist-top">
              <span className="faint">{total} versions, newest first</span>
              <Link className="btn btn--sm" to={compareHref(campaignId, entryId, versions[0].before_id)}>
                Compare two versions
              </Link>
            </div>
            <List className="hist-list">
              {versions.map((v) => (
                <li key={v.id} className={v.gm_only ? "hist-list__gm" : undefined}>
                  <div className="list__main">
                    <div className="hist-list__top">
                      <b>{versionWhen(v)}</b>
                      {v.saved_by && <span className="faint">· {v.saved_by}</span>}
                      {v.is_now && <Chip>Now</Chip>}
                      {v.gm_only && <Chip kind="gm">GMs only</Chip>}
                    </div>
                    <div className="list__sub">{whatChanged(v)}</div>
                  </div>
                  <span className="list__end">
                    {v.before_id && (
                      <Link
                        className="btn btn--sm"
                        to={compareHref(campaignId, entryId, v.before_id, v.id)}
                        aria-label={`See changes: ${versionName(v)}`}
                      >
                        See changes
                      </Link>
                    )}
                    {!v.is_now && (
                      <Link className="btn btn--sm" to={versionHref(campaignId, entryId, v.id)} aria-label={`Read: ${versionName(v)}`}>
                        Read
                      </Link>
                    )}
                  </span>
                </li>
              ))}
            </List>
            <ShowMore list={{ ...load, more: total > versions.length, showMore }} focusList={() => list.current} />
          </>
        )}
      </div>
    </Doc>
  );
}
