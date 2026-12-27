/**
 * HistoryVersion — one old version as the page it was (#1825, lane 6m, D419):
 * its name, text, facts and timeline, under a bar that says it is old.
 *
 * The page's picture and what is worked out today (related pages, "mentioned
 * in", the sheet) aren't part of a version, so they aren't here.
 */

import { useEffect } from "react";
import { Link, Navigate, useParams } from "react-router";
import { Busy, Button, Doc, useAsync } from "../../ui/index.js";
import { fetchPageVersion } from "../../api/campaigns.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { linkResolver } from "../../wiki/linkResolver.js";
import { HAS_PRONOUNS } from "../../wiki/infobox.js";
import { Infobox, Timeline } from "./Article.jsx";
import { BackToHistory, HistoryFailed, RestoreFailed, useRestore } from "./historyShared.jsx";
import { compareHref, versionHref, versionWhen } from "./historyWords.js";

export default function HistoryVersion() {
  const { id: campaignId, entryId, versionId } = useParams();
  const { gm: isGm } = useIsGm(campaignId);
  const load = useAsync(() => fetchPageVersion(campaignId, entryId, versionId));
  const restore = useRestore({ campaignId, entryId });
  const { run } = load;
  const { reset } = restore;
  useEffect(() => {
    reset();
    run();
  }, [run, reset, campaignId, entryId, versionId]);

  if (versionId === "now") return <Navigate to={`/campaigns/${campaignId}/wiki/${entryId}`} replace />;
  if (load.failed) {
    return <HistoryFailed error={load.error} campaignId={campaignId} entryId={entryId} what="this version" onRetry={load.retry} />;
  }
  if (load.status !== "done") {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Loading this version…</Busy>
      </Doc>
    );
  }

  const v = load.result;
  // Saves nobody but the GMs can see the difference of are one version, so its
  // own id may not be the one in the address. And it may be the page now.
  if (v.is_now) return <Navigate to={`/campaigns/${campaignId}/wiki/${entryId}`} replace />;
  const typeLabel = ENTRY_TYPE_LABELS[v.entry_type] ?? (v.entry_type === "quest" ? "Quest" : v.entry_type);
  const step = (id, words) =>
    id ? (
      <Link className="btn btn--ghost btn--sm" to={versionHref(campaignId, entryId, id)}>
        {words}
      </Link>
    ) : (
      <Button variant="ghost" size="sm" disabled>
        {words}
      </Button>
    );

  return (
    <Doc
      className="qb qb-wiki"
      label={`${WIKI} · ${typeLabel}`}
      title={v.title}
      before={
        <>
          <BackToHistory campaignId={campaignId} entryId={entryId} />
          <div className="hist-bar" role="note">
            <b>
              You’re reading an old version
              {v.saved_at ? `: ${versionWhen(v)}` : ""}
              {v.saved_by ? `, by ${v.saved_by}` : ""}
            </b>
            <div className="hist-bar__acts">
              <Link className="btn btn--sm btn--primary" to={compareHref(campaignId, entryId, v.id)}>
                Compare with now
              </Link>
              {v.can_restore && (
                <Button size="sm" busy={restore.busy} onClick={() => restore.run(v, v.version_id)}>
                  Restore this version
                </Button>
              )}
              <span className="hist-bar__steps">
                {step(v.older_id, "‹ Older")}
                {step(v.newer_id, "Newer ›")}
              </span>
            </div>
          </div>
          <RestoreFailed restore={restore} campaignId={campaignId} entryId={entryId} versionId={v.id} />
        </>
      }
      meta={v.pronouns && !HAS_PRONOUNS.has(v.entry_type) && <span className="faint">({v.pronouns})</span>}
    >
      <div className="leaf">
        <div className="leaf__main">
          <WikiText
            text={v.text}
            resolveLink={linkResolver(campaignId, v.links)}
            campaignId={campaignId}
            wantedHref={(title) => `/campaigns/${campaignId}/wiki/new?title=${encodeURIComponent(title)}`}
          />
          <Timeline campaignId={campaignId} events={v.timeline_events} />
        </div>
        <aside className="leaf__side">
          <Infobox
            campaignId={campaignId}
            entry={v}
            typeLabel={typeLabel}
            isGm={isGm}
            links={(v.links ?? [])
              .filter((l) => l.state === "page")
              .map((l) => ({ target: l.title, id: l.entry_id, campaign_id: campaignId }))}
          />
        </aside>
      </div>
    </Doc>
  );
}
