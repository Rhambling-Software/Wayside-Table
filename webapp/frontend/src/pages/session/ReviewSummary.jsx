/**
 * `## The summary` — the GM's (SE-059, SE-061, SE-067, SE-068, SE-087 to
 * SE-090, IS-244 to IS-246, IS-379; D51, D95; the drawing's `summarySection`;
 * #730, lane 4).
 *
 * The plate, then **Edit it yourself** and **Rewrite from the events**, and
 * at the right **Approve…** (D95: here unless approving would bin the audio,
 * when it sits under The recording) or **Withdraw approval**.
 *
 * - **Editing** is a box with Save and Cancel, saved with the session's #403
 *   token; a change made somewhere else since is said, and the edit kept.
 *   The draft is the page's, which is what arms the leave guard (D22).
 * - **A rewrite** says where it is: running ("Rewriting from 21 events ·
 *   0:48 · usually a minute or two", lane 0's `Busy`), stuck (the server's
 *   call, with Start it again), failed (with the model's error, and that the
 *   summary did not change), and — once it finishes while you watch — done.
 * - **Versions** (D51): every one, and any can be put back.
 *
 * While a rewrite runs, the three buttons it holds — Edit, Rewrite, Approve —
 * say so once, on one line above them, and each keeps its reason as its
 * accessible description.
 */

import { useId } from "react";
import { focusIfLost, focusSoon } from "../../utils/focusSoon.js";
import { Banner, Busy, Button, FormActions, Textarea, useAsync } from "../../ui/index.js";
import { updateSession } from "../../api/sessions.js";
import { ApprovalFailed } from "./ReviewRecording.jsx";
import SummaryVersions from "./SummaryVersions.jsx";
import { minutesSince } from "./review.js";
import { useEditToken } from "./useEditToken.js";
import { refusal } from "./reviewForms.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";

const sentence = (text) => {
  const t = String(text ?? "").trim();
  if (!t) return "";
  return /[.!?]$/.test(t) ? t : `${t}.`;
};

function Plate({ text, links }) {
  const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  return (
    <div className="plate sess-plate sess-rev__plate">
      {paragraphs.map((p, i) => (
        <p className="prose sess-plate__p" key={i}>
          <RecapText text={p} links={links} />
        </p>
      ))}
    </div>
  );
}

/** Where a rewrite is, said above the summary it is rewriting. */
function RewriteLine({ rewrite }) {
  const { state, recompose } = rewrite;
  // There is nothing to start again while AI features are off (#1857).
  if (rewrite.off && state !== "running") return null;
  if (state === "running") {
    return (
      <Busy
        className="sess-rev__busy"
        since={Date.parse(recompose?.requested_at ?? "") || undefined}
        usually="usually 1 or 2 minutes"
      >
        {rewrite.events ? `Rewriting from ${rewrite.events} events` : "Rewriting the summary"}
      </Busy>
    );
  }
  if (state === "stale") {
    const minutes = recompose?.requested_at ? minutesSince(recompose.requested_at) : null;
    return (
      <Banner
        kind="warn"
        className="sess-rev__failed"
        title={
          minutes != null
            ? `This rewrite has shown nothing for ${minutes} minutes`
            : "This rewrite has shown nothing for a long while"
        }
        actions={
          <Button size="sm" busy={rewrite.busy} onClick={rewrite.again}>
            Start it again
          </Button>
        }
      >
        The summary hasn’t changed. You can start the rewrite again.
      </Banner>
    );
  }
  if (state === "failed") {
    const why = sentence(recompose?.error);
    return (
      <Banner
        kind="warn"
        className="sess-rev__failed"
        title="The rewrite failed"
        actions={
          <Button size="sm" busy={rewrite.busy} onClick={rewrite.again}>
            Try again
          </Button>
        }
      >
        {why ? `The model answered with an error: ${why} ` : ""}The summary didn’t change.
      </Banner>
    );
  }
  if (rewrite.doneHere) {
    return (
      <Banner
        kind="quiet"
        className="sess-rev__failed"
        title={rewrite.doneHere.corrected ? "Rewritten from the corrected events" : "Rewritten from the events"}
      >
        The earlier version is in Versions, and you can restore it.
      </Banner>
    );
  }
  return null;
}

/** What the summary on show was written with (#1869): a GM's to read. */
function writtenWith({ summary_length: length, summary_instructions: said }) {
  const name = { short: "Short", long: "Long" }[length] ?? "Standard length";
  return said ? `${name}. “${said}”` : `${name}, no instructions`;
}

export default function ReviewSummary({
  session,
  me,
  draft,
  setDraft,
  approve,
  rewrite,
  summarize = {},
  versions,
  run,
  onChanged,
  onPutBack,
  onWithdraw,
}) {
  const text = (session.summary ?? "").trim();
  const working = session.audio_processing_status === "processing";
  const approved = Boolean(session.content_approved_at);
  const running = rewrite.state === "running";
  const editing = draft != null;

  const from = useEditToken(session.summary ?? "", session.updated_at);
  // Opening and closing the editor swaps what was pressed for something else:
  // the keyboard goes with it (#1735).
  const textId = useId();
  const editId = `${textId}-edit`;
  const save = useAsync(async (token) => {
    await updateSession(session.id, { summary: draft, expected_updated_at: token });
    setDraft(null);
    focusIfLost(editId);
    await onChanged?.();
    return true;
  });
  const conflict = save.failed && save.error?.status === 409;
  const saveAnyway = async () => {
    const fresh = (await onChanged?.()) ?? session;
    from.begin(fresh.summary ?? "", fresh.updated_at);
    save.run(fresh.updated_at);
  };

  // Only for a summary the model wrote and nobody changed since: an edit, or an
  // older version put back, is not what the latest run wrote.
  const showing = versions.value?.find((v) => v.showing)?.source;
  const wrote = ["pipeline", "rewrite"].includes(showing) ? run : null;

  const busyWhy = running ? "Not while the summary is being rewritten." : undefined;

  return (
    <>
      <RewriteLine rewrite={rewrite} />
      {rewrite.startFailed && (
        <Banner
          kind="warn"
          className="sess-rev__failed"
          title="Wayside Table couldn’t start the rewrite"
          actions={
            <Button size="sm" busy={rewrite.busy} onClick={rewrite.again}>
              Try again
            </Button>
          }
        >
          {refusal(rewrite.startError, "Something went wrong on our side. The summary was not changed.")}
        </Banner>
      )}

      {summarize.edited && !working && !running && !editing && (
        <Banner
          kind="quiet"
          className="sess-rev__failed"
          title="The transcript was edited after this summary’s events were made"
          actions={
            summarize.offered && (
              <Button size="sm" why={summarize.why} busy={summarize.busy} onClick={summarize.ask}>
                Summarize the transcript again…
              </Button>
            )
          }
        >
          The summary and its events don’t include the edits.
          {!summarize.offered && summarize.reason ? ` ${summarize.reason}` : ""}
        </Banner>
      )}

      {wrote?.summary_settings_changed &&
        !approved &&
        !rewrite.off &&
        !rewrite.why &&
        !working &&
        !running &&
        !editing && (
          <Banner
            kind="quiet"
            className="sess-rev__failed"
            title="This campaign’s summary settings have changed"
            actions={
              <Button size="sm" busy={rewrite.busy && !rewrite.startFailed} onClick={rewrite.ask}>
                Rewrite from the events
              </Button>
            }
          >
            Rewrite this summary to use them.
          </Banner>
        )}

      {editing ? (
        <>
          <Textarea
            id={textId}
            label="The summary"
            rows={10}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          {save.failed && (
            <Banner
              kind="warn"
              className="sess-rev__failed"
              title={conflict ? "The summary changed while you were editing" : "Wayside Table couldn’t save the summary"}
              actions={
                conflict ? (
                  <Button size="sm" onClick={saveAnyway}>
                    Save mine anyway
                  </Button>
                ) : (
                  <Button size="sm" onClick={save.retry}>
                    Try again
                  </Button>
                )
              }
            >
              {conflict
                ? "Your edit isn’t saved. Saving replaces what’s there now, which stays in Versions."
                : "Your edit is still here. Try again."}
            </Banner>
          )}
          <FormActions>
            <Button
              variant="primary"
              busy={save.busy}
              why={draft.trim() ? busyWhy : "Write the summary first."}
              onClick={() => save.run(from.token)}
            >
              Save the summary
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                save.reset();
                setDraft(null);
                focusIfLost(editId);
              }}
            >
              Cancel
            </Button>
          </FormActions>
        </>
      ) : text && !working ? (
        <Plate text={text} links={session.summary_links} />
      ) : (
        <p className="muted sess-read__none">No summary yet.</p>
      )}

      {wrote && text && !working && !editing && (
        <p className="form__hint sess-rev__with">{writtenWith(wrote)}</p>
      )}

      {approve.place === "summary" && approve.failed && !editing && (
        <ApprovalFailed approve={approve}>
          The summary is still waiting for you, and Wayside Table hasn’t posted or published anything.
        </ApprovalFailed>
      )}

      {!editing && !working && running && (
        // One line for the three buttons a rewrite holds, rather than the same
        // reason three times beside them; each still carries it for a screen
        // reader (`why`, which the row below hides from sight only).
        <p className="form__hint sess-rev__why">
          A rewrite is running. Editing, rewriting and approving wait for it.
        </p>
      )}
      {!editing && !working && (
        <div className={`row-wrap sess-rev__acts${running ? " sess-rev__acts--held" : ""}`}>
          <Button
            id={editId}
            why={busyWhy}
            onClick={() => {
              from.begin();
              setDraft(session.summary ?? "");
              focusSoon(textId);
            }}
          >
            {text ? "Edit it yourself" : "Write it yourself"}
          </Button>
          {text && !rewrite.off && (
            <Button
              busy={rewrite.busy && !rewrite.startFailed}
              why={running ? "A rewrite is already running." : rewrite.why}
              onClick={rewrite.ask}
            >
              Rewrite from the events
            </Button>
          )}
          <span className="sess-rev__end">
            {approve.place === "summary" && (
              <Button variant="primary" busy={approve.busy} why={approve.why} onClick={approve.ask}>
                Approve…
              </Button>
            )}
            {approved && (
              <Button variant="ghost" onClick={onWithdraw}>
                Withdraw approval
              </Button>
            )}
          </span>
        </div>
      )}

      {!editing && (
        <SummaryVersions read={versions} session={session} me={me} running={running} onPutBack={onPutBack} />
      )}
    </>
  );
}
