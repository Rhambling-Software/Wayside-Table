/**
 * Versions (D51, IS-379, IS-245, API-024; the drawing's `versionsFold`;
 * #730, lane 4).
 *
 * Every text the summary has held, newest first — "Versions · 3 · any can be
 * put back" — each saying what made it and when: "Rewritten after two
 * corrections · Mon, Sep 15", "Your edit", "From the recording", "Restored".
 * The one showing says so; any other can be restored, which asks first
 * (SE-068) and is itself reversible, because the version it replaces stays
 * in the list. A restore carries the session's #403 token, so a summary
 * changed somewhere else since this page read it is never overwritten unseen.
 */

import { useRef, useState } from "react";
import { Button, Chip, useAsync } from "../../ui/index.js";
import { putBackSummaryVersion } from "../../api/sessions.js";
import { slotDay } from "./sessionText.js";
import { putBackTitle, versionWhat } from "./review.js";
import { PutBackQuestion } from "./reviewForms.jsx";

export default function SummaryVersions({ read, session, me, running, onPutBack }) {
  const [asking, setAsking] = useState(null);
  const fold = useRef(null);
  const put = useAsync(async (version) => {
    try {
      await putBackSummaryVersion(session.id, version.id, session.updated_at);
    } catch (e) {
      // Somebody changed it, or a rewrite is running: read everything again,
      // so the next try is against what is there now.
      if (e?.status === 409) await onPutBack?.();
      throw e;
    }
    setAsking(null);
    await onPutBack?.();
    // The row that was clicked is "Showing" now, so focus goes to the fold
    // it is in rather than to the top of the page.
    fold.current?.querySelector("summary")?.focus();
    return true;
  });

  const versions = read.value ?? [];
  if (!versions.length) return null;
  const n = versions.length;

  return (
    <details className="log sess-rev__fold sess-versions" ref={fold}>
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">Versions</span>
        <span className="log__sub">{n === 1 ? "1 · the only one so far" : `${n} · any can be restored`}</span>
      </summary>
      <div className="log__body">
        <ul className="list">
          {versions.map((v) => (
            <li key={v.id}>
              <div className="list__main">
                <div className="list__title">{versionWhat(v, me)}</div>
                <div className="list__sub">{slotDay(v.created_at)}</div>
              </div>
              <span className="list__end">
                {v.showing ? (
                  <Chip kind="on">Showing</Chip>
                ) : (
                  <Button
                    size="sm"
                    variant="ghost"
                    why={running ? "Not while the summary is being rewritten." : undefined}
                    onClick={() => {
                      put.reset();
                      setAsking(v);
                    }}
                  >
                    Restore this version
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      </div>
      {asking && (
        <PutBackQuestion
          open
          title={putBackTitle(asking, me)}
          busy={put.busy}
          error={put.failed ? put.error : null}
          onKeep={() => setAsking(null)}
          onPutBack={() => put.run(asking)}
        />
      )}
    </details>
  );
}
