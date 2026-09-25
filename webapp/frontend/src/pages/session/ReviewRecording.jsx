/**
 * `## The recording` — the GM's (SE-048, SE-050, SE-056, SE-058, SE-062,
 * SE-091 to SE-094, API-025; the drawing's `recordingSection`; #730).
 *
 * - **The state line**: the same nine-state line the Read tab draws
 *   (`transcriptState`, as the GM reads it).
 * - **What the table said** (D96): "From the table: ✓ 3 say it looks right ·
 *   ⚠ 1 flagged a problem", while the summary waits for the GM.
 * - **Approve…** while the audio is waiting for the GM (D95: the one
 *   approval sits here while approving will bin the audio, and under the
 *   summary otherwise), or **Try again** for a recording that could not be
 *   transcribed. An approval that did not go through says so here, with
 *   nothing moved (SE-050).
 * - Folded: **who the recording heard**, and **the full transcript**, which
 *   can be corrected until it is approved, and which an event's citation
 *   opens at its line (`jump`, D104).
 */

import { Banner, Button, Icon, useAsync } from "../../ui/index.js";
import { retryAudio } from "../../api/sessions.js";
import { useMinute } from "../../utils/when.js";
import ErasureNotes from "./ErasureNotes.jsx";
import TranscriptState from "./TranscriptState.jsx";
import ReviewSpeakers from "./ReviewSpeakers.jsx";
import ReviewTranscript from "./ReviewTranscript.jsx";
import { transcriptState } from "./read.js";
import { tallyParts } from "./review.js";

export function Tally({ counts }) {
  const parts = tallyParts(counts);
  return (
    <p className="sess__meta sess-tally">
      <span>From the table:</span>
      {parts.length === 0 ? (
        <span>nobody has answered yet.</span>
      ) : (
        // The separator ends a part rather than starting the next, so a line
        // that wraps never begins with one.
        parts.map((p, i) => (
          <span key={p.icon} className="sess-tally__part">
            <Icon name={p.icon} />
            {p.text}
            {i < parts.length - 1 && <span aria-hidden="true">·</span>}
          </span>
        ))
      )}
    </p>
  );
}

/** "The approval did not go through", said where the button was (SE-050). */
export function ApprovalFailed({ approve, children }) {
  return (
    <Banner
      kind="warn"
      className="sess-rev__failed"
      title="The approval did not go through"
      actions={
        <Button size="sm" busy={approve.busy} onClick={approve.retry}>
          Try again
        </Button>
      }
    >
      {children}
    </Banner>
  );
}

export default function ReviewRecording({
  session,
  members,
  speakers,
  approve,
  transcriptDraft,
  setTranscriptDraft,
  jump,
  onChanged,
}) {
  const now = useMinute();
  const state = transcriptState(session, { isGm: true, members, now });
  const status = session.audio_processing_status;
  const summary = Boolean((session.summary ?? "").trim());
  const approved = Boolean(session.content_approved_at);
  const here = approve.place === "recording";

  const retry = useAsync(async () => {
    await retryAudio(session.id);
    await onChanged?.();
    return true;
  });

  return (
    <>
      <div className="sess-read__state">
        <TranscriptState state={state} />
      </div>
      <ErasureNotes notes={session.erasure_notes} />

      {summary && !approved && <Tally counts={session.transcript_feedback_counts} />}

      {here && approve.failed && (
        <ApprovalFailed approve={approve}>
          The transcript is still waiting for you, and nothing was moved to the bin.
        </ApprovalFailed>
      )}
      {retry.failed && (
        <Banner
          kind="warn"
          className="sess-rev__failed"
          title="It did not start again"
          actions={
            <Button size="sm" busy={retry.busy} onClick={retry.retry}>
              Try again
            </Button>
          }
        >
          {retry.error?.status === 409 && retry.error?.message
            ? retry.error.message
            : "The recording is as it was — try again."}
        </Banner>
      )}

      {(here || status === "failed") && (
        <div className="row-wrap sess-rev__acts">
          {here ? (
            <Button variant="primary" busy={approve.busy} why={approve.why} onClick={approve.ask}>
              Approve…
            </Button>
          ) : (
            <Button variant="primary" busy={retry.busy} onClick={() => retry.run()}>
              Try again
            </Button>
          )}
        </div>
      )}

      <ReviewSpeakers read={speakers} members={members} />
      <ReviewTranscript
        session={session}
        members={members}
        canEdit={!approved}
        draft={transcriptDraft}
        setDraft={setTranscriptDraft}
        jump={jump}
        onSaved={onChanged}
      />
    </>
  );
}
