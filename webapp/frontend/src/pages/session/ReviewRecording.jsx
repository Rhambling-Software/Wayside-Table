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
 * - **A transcript in the bin** (#680): the retention window put it there, and
 *   the server sends none of its words while it is. In place of the two folds
 *   the page says so, until when, and offers **Restore** — the transcript's
 *   counterpart of the state line's "the recording is in the bin", except
 *   that a GM can take this one back without an admin.
 * - **Process again…** (#1491) for a recording that was transcribed, offered
 *   only while the server says it can be (`processAgain`, the same rule its
 *   POST applies). It asks first, saying what is replaced, what is kept and
 *   about how long it takes; a refusal says why. Beside the transcript, its
 *   **Versions**, the last five, any of which can be put back.
 */

import { useState } from "react";
import { Banner, Button, Icon, Modal, useAsync } from "../../ui/index.js";
import { processAgain as startProcessAgain, restoreTranscript, retryAudio } from "../../api/sessions.js";
import { useMinute } from "../../utils/when.js";
import { slotDay } from "./sessionText.js";
import ErasureNotes from "./ErasureNotes.jsx";
import TranscriptState from "./TranscriptState.jsx";
import RecordingUpload, { canAddRecording } from "./RecordingUpload.jsx";
import ReviewSpeakers from "./ReviewSpeakers.jsx";
import ReviewVoices from "./ReviewVoices.jsx";
import ReviewTranscript from "./ReviewTranscript.jsx";
import TranscriptVersions from "./TranscriptVersions.jsx";
import { transcriptState } from "./read.js";
import { processAgainTakes, talkingFor, tallyParts } from "./review.js";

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

/** "Wayside Table couldn’t approve the session", said where the button was (SE-050). */
export function ApprovalFailed({ approve, children }) {
  return (
    <Banner
      kind="warn"
      className="sess-rev__failed"
      title="Wayside Table couldn’t approve the session"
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

/**
 * The transcript's bin (#680): that it is there and until when, **Restore**,
 * and what a restore did. `restore` is the page's `useAsync`, so the line
 * that follows a restore outlives the banner it replaces.
 */
export function TranscriptBin({ session, restore }) {
  const binned = Boolean(session.transcript_trashed_at);
  const day = session.transcript_permanent_deletion_at
    ? slotDay(session.transcript_permanent_deletion_at)
    : null;
  return (
    <>
      {binned && (
        <Banner
          kind="quiet"
          icon="clock"
          className="sess-rev__bin"
          title="The transcript is in the trash"
          actions={
            <Button size="sm" busy={restore.busy} onClick={() => restore.run()}>
              Restore the transcript
            </Button>
          }
        >
          {day ? `Wayside Table deletes it permanently on ${day}.` : "Wayside Table will delete it permanently."} Until then
          nobody can read or search it.
        </Banner>
      )}
      {!binned && restore.status === "done" && (
        <Banner kind="quiet" className="sess-rev__bin" title="The transcript is restored">
          {restore.result?.returns_to_bin
            ? "It’s older than this campaign keeps transcripts, so Wayside Table’s nightly clean-up puts it back in the trash unless the campaign keeps them for longer."
            : null}
        </Banner>
      )}
      {restore.failed && (
        <Banner
          kind="warn"
          className="sess-rev__failed"
          title="Wayside Table couldn’t restore the transcript"
          actions={
            <Button size="sm" busy={restore.busy} onClick={restore.retry}>
              Try again
            </Button>
          }
        >
          It’s still in the trash. Try again.
        </Banner>
      )}
    </>
  );
}

/**
 * Speech the server refused, missing from the transcript (#1609). How much, and
 * what to do about it where there is something to do.
 */
export function MissingSpeech({ losses, canProcessAgain }) {
  if (!losses?.clips) return null;
  const clips = losses.clips === 1 ? "1 clip" : `${losses.clips} clips`;
  return (
    <Banner kind="warn" className="sess-rev__failed" title="Some speech is missing from the transcript">
      Wayside Table couldn’t transcribe {clips} of the recording, {talkingFor(losses.seconds)} in all.
      {canProcessAgain && " Transcribe the recording again to try to recover the missing speech."}
    </Banner>
  );
}

/** "Process again"'s question (#1491): what goes, what stays, how long. */
export function ProcessAgainQuestion({ open, minutes, busy, error, onKeep, onGo }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title="Transcribe the recording again?"
      actions={
        <>
          <Button onClick={onKeep}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={onGo}>
            Transcribe the recording again
          </Button>
        </>
      }
    >
      <p>
        It makes a new transcript and summary from the recording, and replaces any edits you made to the
        transcript. The current transcript and summary are kept as versions you can restore.
      </p>
      <p>{processAgainTakes(minutes)}</p>
      {error && (
        <Banner kind="warn" className="sess-rev__failed" title="Wayside Table couldn’t start transcribing the recording">
          {error.status === 409 && error.message ? error.message : "The recording is as it was. Try again."}
        </Banner>
      )}
    </Modal>
  );
}

export default function ReviewRecording({
  session,
  members,
  me,
  speakers,
  ai = { on: true },
  approve,
  processAgain,
  summarize = {},
  losses,
  transcriptVersions,
  transcriptDraft,
  setTranscriptDraft,
  jump,
  onChanged,
}) {
  const now = useMinute();
  const state = transcriptState(session, { isGm: true, members, now, ai: ai.on });
  const status = session.audio_processing_status;
  const summary = Boolean((session.summary ?? "").trim());
  const approved = Boolean(session.content_approved_at);
  const here = approve.place === "recording";

  const retry = useAsync(async () => {
    await retryAudio(session.id);
    await onChanged?.();
    return true;
  });

  // Process again (#1491): offered only when the server says it can be, and
  // not for a failed recording, which has Try again.
  const [asking, setAsking] = useState(false);
  const canProcessAgain = ai.on && Boolean(processAgain?.value?.allowed) && status !== "failed";
  const again = useAsync(async () => {
    try {
      await startProcessAgain(session.id);
    } catch (e) {
      // Refused: the state it was refused for is read again, so the button
      // goes if it should, and the question says why.
      if (e?.status === 409) await onChanged?.();
      throw e;
    }
    setAsking(false);
    await onChanged?.();
    return true;
  });

  const restore = useAsync(async () => {
    let answer = null;
    try {
      answer = await restoreTranscript(session.id);
    } catch (e) {
      // Out of the bin already — another GM, another tab, or the nightly
      // clean-up after the window was lengthened. Nothing failed; the page
      // only has to catch up.
      if (e?.status !== 409) throw e;
    }
    await onChanged?.();
    return answer ?? {};
  });

  return (
    <>
      <div className="sess-read__state">
        <TranscriptState state={state} />
      </div>
      <ErasureNotes notes={session.erasure_notes} />
      {!session.transcript_trashed_at && <MissingSpeech losses={losses} canProcessAgain={canProcessAgain} />}

      {summary && !approved && <Tally counts={session.transcript_feedback_counts} />}

      {here && approve.failed && (
        <ApprovalFailed approve={approve}>
          The transcript is still waiting for you, and Wayside Table hasn’t moved anything to the trash.
        </ApprovalFailed>
      )}
      {retry.failed && (
        <Banner
          kind="warn"
          className="sess-rev__failed"
          title="Wayside Table couldn’t start processing the recording again"
          actions={
            <Button size="sm" busy={retry.busy} onClick={retry.retry}>
              Try again
            </Button>
          }
        >
          {retry.error?.status === 409 && retry.error?.message
            ? retry.error.message
            : "The recording is as it was. Try again."}
        </Banner>
      )}

      {(here || (ai.on && status === "failed") || canProcessAgain || summarize.offered) && (
        <div className="row-wrap sess-rev__acts">
          {here ? (
            <Button variant="primary" busy={approve.busy} why={approve.why} onClick={approve.ask}>
              Approve session…
            </Button>
          ) : ai.on && status === "failed" ? (
            <Button variant="primary" busy={retry.busy} onClick={() => retry.run()}>
              Try again
            </Button>
          ) : null}
          {canProcessAgain && (
            <Button
              disabled={Boolean(ai.recording)}
              onClick={() => {
                again.reset();
                setAsking(true);
              }}
            >
              Transcribe the recording again…
            </Button>
          )}
          {summarize.offered && (
            <Button why={summarize.why} busy={summarize.busy} onClick={summarize.ask}>
              Summarize the transcript again…
            </Button>
          )}
        </div>
      )}
      {asking && (
        <ProcessAgainQuestion
          open
          minutes={processAgain?.value?.estimate_minutes ?? null}
          busy={again.busy}
          error={again.failed ? again.error : null}
          onKeep={() => setAsking(false)}
          onGo={() => again.run()}
        />
      )}

      {ai.on && canAddRecording(session) && (
        <RecordingUpload session={session} onChanged={onChanged} needs={ai.recording} />
      )}

      <TranscriptBin session={session} restore={restore} />
      {ai.on && <ReviewVoices session={session} members={members} onChanged={onChanged} />}
      <ReviewSpeakers read={speakers} members={members} />
      <ReviewTranscript
        session={session}
        members={members}
        canEdit={!approved}
        canName={!approved}
        draft={transcriptDraft}
        setDraft={setTranscriptDraft}
        jump={jump}
        onSaved={onChanged}
      />
      {!session.transcript_trashed_at && (
        <TranscriptVersions
          read={transcriptVersions}
          session={session}
          me={me}
          processing={status === "processing"}
          onPutBack={onChanged}
        />
      )}
    </>
  );
}
