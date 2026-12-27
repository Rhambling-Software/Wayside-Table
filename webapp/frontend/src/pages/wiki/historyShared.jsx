/**
 * What the three History pages share (#1825): the way back, the page that says
 * a version can't be read, and Restore.
 */

import { Link, useNavigate } from "react-router";
import { Banner, Button, Doc, useAsync } from "../../ui/index.js";
import { restoreLoreVersion } from "../../api/campaigns.js";
import { WIKI } from "../../vocabulary.js";
import { compareHref, historyHref } from "./historyWords.js";
import "./History.css";

export function BackToHistory({ campaignId, entryId }) {
  return (
    <p className="hist-back">
      <Link className="btn btn--ghost btn--sm" to={historyHref(campaignId, entryId)}>
        ‹ History
      </Link>
    </p>
  );
}

/** A page of History that couldn't be read: not this reader's, gone, or not loaded. */
export function HistoryFailed({ error, campaignId, entryId, what, onRetry }) {
  if (error?.status === 403 || error?.status === 404) {
    const mine = error.status === 403;
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={mine ? "You can’t see this page’s history" : "This isn’t here"}>
        <p className="muted">
          {mine ? "History is for the people who can edit the page." : "The page or the version may have been deleted, or never existed."}
        </p>
        <Link className="btn" to={`/campaigns/${campaignId}/wiki/${entryId}`}>
          Back to the page
        </Link>
      </Doc>
    );
  }
  return (
    <Doc className="qb qb-wiki" label={WIKI}>
      <Banner kind="warn" title={`Wayside Table couldn’t load ${what}`} actions={<Button onClick={onRetry}>Try again</Button>}>
        The page is unchanged.
      </Banner>
    </Doc>
  );
}

/**
 * Restore, from a version that is being read or compared. It takes effect at
 * once (D12), only on the page as it was when this reader loaded it, and the
 * list it goes back to offers Undo.
 */
export function useRestore({ campaignId, entryId }) {
  const navigate = useNavigate();
  return useAsync(async (version, pageVersionId) => {
    const done = await restoreLoreVersion(campaignId, entryId, version.id, { ifVersionId: pageVersionId });
    navigate(historyHref(campaignId, entryId), {
      state: { restored: { saved_at: version.saved_at, versionId: done.version_id, undoVersionId: done.undo_version_id } },
    });
    return true;
  });
}

export function RestoreFailed({ restore, campaignId, entryId, versionId, onCompare }) {
  if (!restore.failed) return null;
  const moved = restore.error?.status === 409;
  return (
    <Banner
      kind="warn"
      title="Wayside Table couldn’t restore that version"
      actions={
        moved && (
          <Link className="btn btn--sm" to={compareHref(campaignId, entryId, versionId)} onClick={onCompare}>
            Compare with now
          </Link>
        )
      }
    >
      {moved ? "Someone changed the page while you were reading. Compare again, then restore." : restore.error?.message}
    </Banner>
  );
}
