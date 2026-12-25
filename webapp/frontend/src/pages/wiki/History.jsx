/**
 * History — an article's edit history, per reader, with restore (WIKI-5,
 * lane 8 PR P2, #734, 6b:845-905).
 *
 * `GET /lore/{id}/versions` (#884's server) already drops any version whose
 * *rendered* text, facts and timeline equal the one right after it — "the
 * change that was only to a GM block is not hers to see" — so what arrives
 * here is exactly the list this reader gets to compare and restore, with
 * nothing further to filter client-side.
 *
 * Restoring goes through the server's own `POST …/versions/{id}/restore`
 * (#408), which snapshots the current page first so the restore is itself
 * undoable. The old article page never called this endpoint — it PATCHed the
 * old version's raw fields back over the live entry instead, which the
 * survey calls out as a live bug (a player's restore could clobber the GM
 * blocks she cannot see). This page only ever calls the real one.
 *
 * D69: whoever may see this page also sees its History — the GM, or the
 * page's own primary owner — and the server enforces the same rule, so a
 * denied reader gets a 403 here rather than an empty list.
 *
 * **Not built (a departure, not a decision):** ticking two versions to
 * compare them side by side (IS-050). Each row still shows its own
 * rendered text as a preview, and restoring any row is one click; the
 * side-by-side diff view is deferred — flagged in this PR's report.
 */

import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { Banner, Busy, Button, Doc, List, useAsync } from "../../ui/index.js";
import { fetchLoreEntry, fetchLoreVersions, restoreLoreVersion } from "../../api/campaigns.js";
import ShowMore from "../../components/ShowMore.jsx";
import { useShowMore } from "../../hooks/useShowMore.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { agoText } from "../discussions/talk.js";
import { ArticleTabs } from "../discussions/ArticleTalk.jsx";
import { useTalkCount } from "../discussions/useTalk.js";
import { useRouted } from "../session/useRouted.js";

/** How many versions one read brings back (#1670). */
const VERSIONS_SHOWN = 30;

export default function History() {
  const { id: campaignId, entryId } = useParams();
  const routed = useRouted();
  const talkCount = useTalkCount(campaignId, { kind: "wiki", id: entryId });
  const [restoring, setRestoring] = useState(null);
  const [restoreError, setRestoreError] = useState(null);

  const entryLoad = useAsync(() => fetchLoreEntry(campaignId, entryId));
  // The list stays while it is read again after a restore, so the button that
  // was pressed does too (#1723).
  const versionsLoad = useShowMore((limit) => fetchLoreVersions(campaignId, entryId, { limit }), VERSIONS_SHOWN);
  const list = useRef(null);
  const { run: loadEntry } = entryLoad;
  useEffect(() => {
    loadEntry();
  }, [loadEntry]);

  const handleRestore = async (version) => {
    setRestoring(version.id);
    setRestoreError(null);
    try {
      await restoreLoreVersion(campaignId, entryId, version.id);
      await versionsLoad.retry();
    } catch (e) {
      setRestoreError(e.message);
    } finally {
      setRestoring(null);
    }
  };

  if (entryLoad.status === "idle" || entryLoad.busy || (!versionsLoad.result && !versionsLoad.failed)) {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Loading the history…</Busy>
      </Doc>
    );
  }

  if (entryLoad.failed) {
    const status = entryLoad.error?.status;
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={status === 403 ? "This page isn’t shared with you" : "This page isn’t here"}>
        <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
          Back to the wiki
        </Link>
      </Doc>
    );
  }

  const entry = entryLoad.result.entry;
  const type = ENTRY_TYPE_LABELS[entry.entry_type];

  const notLoaded = versionsLoad.failed && (
    <Banner kind="warn" title="Wayside Table couldn’t load history" actions={<Button onClick={versionsLoad.retry}>Try again</Button>}>
      {versionsLoad.error?.status === 403
        ? "You can’t view edit history for this page."
        : versionsLoad.result
          ? "The list below may be out of date."
          : "Nothing about the page has changed."}
    </Banner>
  );

  if (!versionsLoad.result) {
    return (
      <Doc className="qb qb-wiki" label={type ? `${WIKI} · ${type}` : WIKI} title={`History · ${entry.title}`}>
        {notLoaded}
      </Doc>
    );
  }

  const versions = versionsLoad.rows;

  return (
    <Doc className="qb qb-wiki" label={type ? `${WIKI} · ${type}` : WIKI} title={`History · ${entry.title}`}>
      <div className="qb art-tabs-bed">
        <ArticleTabs campaignId={campaignId} entryId={entryId} active="history" talk={talkCount} history routed={routed} />
      </div>
      {restoreError && (
        <Banner kind="warn" title="Wayside Table couldn’t restore that version">
          {restoreError}
        </Banner>
      )}
      {notLoaded}
      {versions.length === 0 ? (
        <p className="muted" style={{ marginTop: "var(--sp-4)" }}>No edit history yet.</p>
      ) : (
        // Focusable so the last "Show more" has somewhere to leave the keyboard.
        <div ref={list} tabIndex={-1} role="group" aria-label="Versions of this page">
          <List>
            {versions.map((v) => (
              <li key={v.id}>
                <div className="list__main">
                  <div className="list__title">
                    {v.title} <span className="faint">· {agoText(v.created_at)}</span>
                  </div>
                  {v.body && <div className="list__sub wiki-history__preview">{v.body.slice(0, 240)}</div>}
                </div>
                <span className="list__end">
                  <Button size="sm" onClick={() => handleRestore(v)} busy={restoring === v.id}>
                    Put back
                  </Button>
                </span>
              </li>
            ))}
          </List>
          <ShowMore list={versionsLoad} focusList={() => list.current} />
        </div>
      )}
    </Doc>
  );
}
