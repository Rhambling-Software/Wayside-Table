/**
 * The transcript's Versions (#1491), beside the summary's (`SummaryVersions`).
 *
 * The last five texts the transcript has held, newest first — "Versions · 3 ·
 * any can be restored" — each saying what made it and when: "From the
 * recording", "Your edit", "Put back", "A member’s lines removed". The one
 * showing says so; any other can be put back, which asks first and is itself
 * reversible, because the version it replaces stays in the list (until five
 * newer ones push it out). Put back carries the session's #403 token, and is
 * not offered while the recording is being processed, which would replace it.
 */

import { useRef, useState } from "react";
import { Button, Chip, useAsync } from "../../ui/index.js";
import { putBackTranscriptVersion } from "../../api/sessions.js";
import { slotDay } from "./sessionText.js";
import { putBackTitle, versionWhat } from "./review.js";
import { PutBackQuestion } from "./reviewForms.jsx";

export default function TranscriptVersions({ read, session, me, processing, onPutBack }) {
  const [asking, setAsking] = useState(null);
  const fold = useRef(null);
  const put = useAsync(async (version) => {
    try {
      await putBackTranscriptVersion(session.id, version.id, session.updated_at);
    } catch (e) {
      if (e?.status === 409) await onPutBack?.();
      throw e;
    }
    setAsking(null);
    await onPutBack?.();
    fold.current?.querySelector("summary")?.focus();
    return true;
  });

  const versions = read?.value ?? [];
  if (!versions.length) return null;
  const n = versions.length;

  return (
    <details className="log sess-rev__fold sess-versions" ref={fold}>
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">Transcript versions</span>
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
                    why={processing ? "Not while the recording is being processed." : undefined}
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
          what="transcript"
          title={putBackTitle(asking, me, undefined, "transcript")}
          busy={put.busy}
          error={put.failed ? put.error : null}
          onKeep={() => setAsking(null)}
          onPutBack={() => put.run(asking)}
        />
      )}
    </details>
  );
}
