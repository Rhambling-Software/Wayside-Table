/**
 * The questions the GM's Review tab stops for (SESS-4; the drawing's modals;
 * #730, lane 4). Each says what it does and what stays, in numbers (D12's
 * middle tier); each keeps its own failure inside itself, so a request that
 * did not go through never closes the question on a GM who has not seen why.
 *
 * - **Approve** (D95): one question for the one approval, naming every
 *   consequence (`approvalQuestion`).
 * - **Withdraw approval** (SE-061).
 * - **Rewrite the summary** (SE-087, IS-244): with the saved corrections in
 *   it or without, and the approved-and-posted paragraph once it is.
 * - **Discard** the saved corrections (D31).
 * - **Put one back** (SE-068, D51).
 */

import { Banner, Button, Modal } from "../../ui/index.js";
import { approvalQuestion } from "./review.js";

/** A request inside a question that did not go through: what, and what is unchanged. */
function Failed({ title, children }) {
  return (
    <Banner kind="warn" className="sess-q__failed" title={title}>
      {children}
    </Banner>
  );
}

/** The server's own sentence for a refusal it explains (409, 422); ours for anything else. */
export const refusal = (error, ours) =>
  (error?.status === 409 || error?.status === 422) && error?.message ? error.message : ours;

export function ApproveQuestion({ open, session, drafts, busy, onKeep, onApprove }) {
  const q = approvalQuestion(session, { drafts });
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={q.title}
      actions={
        <>
          <Button onClick={onKeep}>Don’t approve yet</Button>
          <Button variant="primary" busy={busy} onClick={onApprove}>
            {q.confirm}
          </Button>
        </>
      }
    >
      {q.lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </Modal>
  );
}

export function WithdrawQuestion({ open, busy, error, onKeep, onWithdraw }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title="Withdraw approval?"
      actions={
        <>
          <Button onClick={onKeep}>Keep it approved</Button>
          <Button variant="primary" busy={busy} onClick={onWithdraw}>
            Withdraw approval
          </Button>
        </>
      }
    >
      <p>
        So you can correct the summary. The highlights are hidden from the players until you
        approve it again.
      </p>
      {error && (
        <Failed title="Wayside Table couldn’t withdraw the approval">
          {refusal(error, "It’s still approved, and nothing changed. Try again.")}
        </Failed>
      )}
    </Modal>
  );
}

/**
 * "Rewrite the summary from the corrected events?" With saved corrections it
 * says how many (and whose: "Your three changes", or "The three saved
 * changes" when another GM made some of them); without, it composes the same
 * events again. The second paragraph only once it is approved and posted.
 */
export function RewriteQuestion({ open, session, count, mine, busy, error, onKeep, onRewrite }) {
  const corrected = count > 0;
  const posted = Boolean(session.content_approved_at) && session.posts_to_discord !== false;
  const which = mine ? "Your" : "The";
  const changes =
    count === 1 ? `${which} 1 change is` : `${which} ${count} changes are`;
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={
        corrected
          ? "Rewrite the summary from the corrected events?"
          : "Rewrite the summary from the events?"
      }
      actions={
        <>
          <Button onClick={onKeep}>Don’t rewrite yet</Button>
          <Button variant="primary" busy={busy} onClick={onRewrite}>
            Rewrite it
          </Button>
        </>
      }
    >
      <p>
        {corrected ? `${changes} applied.` : "Wayside Table rewrites it from the same events."} The
        summary you have now is kept in Versions.
      </p>
      {posted && (
        <p>
          It’s already approved and posted. The Discord post won’t change unless you withdraw
          approval and approve again.
        </p>
      )}
      {error && (
        <Failed title="Wayside Table couldn’t start the rewrite">
          {refusal(error, "Something went wrong on our side. The summary was not changed — try again.")}
        </Failed>
      )}
    </Modal>
  );
}

/** "Summarize the transcript again"'s question (#1868). */
export function SummarizeAgainQuestion({ open, busy, error, onKeep, onGo }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title="Summarize the transcript again?"
      actions={
        <>
          <Button onClick={onKeep}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={onGo}>
            Summarize the transcript again
          </Button>
        </>
      }
    >
      <p>
        Wayside Table finds the events again in the transcript as it is now, with any edits, and writes a new summary
        from them. The transcript doesn’t change.
      </p>
      <p>
        This replaces the events and every correction made to them. The summary you have now is kept in Versions.
      </p>
      {error && (
        <Failed title="Wayside Table couldn’t start the new summary">
          {refusal(error, "Something went wrong on our side. The summary was not changed.")}
        </Failed>
      )}
    </Modal>
  );
}

export function DiscardQuestion({ open, count, busy, error, onKeep, onDiscard }) {
  const them = count === 1 ? "the change" : `the ${count} changes`;
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={`Discard ${them}?`}
      actions={
        <>
          <Button onClick={onKeep}>Keep {count === 1 ? "it" : "them"}</Button>
          <Button variant="danger" busy={busy} onClick={onDiscard}>
            Discard {count === 1 ? "it" : "them"}
          </Button>
        </>
      }
    >
      <p>
        {count === 1 ? "It’s" : "They’re"} deleted for every GM of this campaign. The summary
        stays as it is.
      </p>
      {error && (
        <Failed title="Wayside Table couldn’t discard the changes">
          Something went wrong on our side. The changes are still saved — try again.
        </Failed>
      )}
    </Modal>
  );
}

const RESTORE_409 = {
  summary:
    "The summary changed, or is being rewritten, since this page loaded it. Wayside Table has loaded it again. Look at Versions, then try again.",
  transcript:
    "The transcript changed, or the recording is being processed, since this page loaded it. Wayside Table has loaded it again. Look at Versions, then try again.",
};

export function PutBackQuestion({ open, title, busy, error, onKeep, onPutBack, what = "summary" }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={title}
      actions={
        <>
          <Button onClick={onKeep}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={onPutBack}>
            Restore
          </Button>
        </>
      }
    >
      <p>It replaces the {what} you have now, which stays in Versions.</p>
      {error && (
        <Failed title="Wayside Table couldn’t restore it">
          {error.status === 409
            ? RESTORE_409[what]
            : `Something went wrong on our side. The ${what} is as it was — try again.`}
        </Failed>
      )}
    </Modal>
  );
}
