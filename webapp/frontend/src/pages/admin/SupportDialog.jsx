/**
 * What an administrator can do about a session's recording (#1396), asked
 * first: Admin → Problems and Admin → Recording & retention open the same one.
 *
 * It names the campaign and the session's number, never its title: an
 * administrator sees no content here (D426).
 */

import { Banner, Modal, useAsync } from "../../ui/index.js";
import {
  adminNewSummary,
  adminProcessAgain,
  adminStopProcessing,
  adminSuggestAgain,
} from "../../api/sessions.js";
import { whyNot } from "../../utils/plainError.js";

export const sessionOf = (number) => (number == null ? "a session" : `Session ${number}`);

const TOLD = "Wayside Table tells its GMs that you did this.";

/** `about` is `{session, campaign, replaces, summaryOnly}`. `process` is for one
 *  that failed or is stuck, and goes on from where it got to. */
export const ACTS = {
  transcribe: {
    label: "Transcribe the recording again",
    what: "transcribe the recording again",
    send: adminProcessAgain,
    says: ({ session, campaign }) =>
      `Wayside Table writes a new transcript and summary of ${session} of ${campaign}. A GM can restore the current ones.`,
  },
  process: {
    label: "Process the recording again",
    what: "process the recording again",
    send: adminProcessAgain,
    says: ({ session, campaign, replaces, summaryOnly }) =>
      (summaryOnly
        ? `Wayside Table goes on from the transcript it has, and writes the summary of ${session} of ${campaign}.`
        : `Wayside Table writes a new transcript and summary of ${session} of ${campaign}.`) +
      (replaces ? ` A GM can restore the current ${summaryOnly ? "one" : "ones"}.` : ""),
  },
  summary: {
    label: "Summarize the transcript again",
    what: "summarize the transcript again",
    send: adminNewSummary,
    says: ({ session, campaign }) =>
      `Wayside Table writes a new summary of ${session} of ${campaign} from its transcript. A GM can restore the current one.`,
  },
  stop: {
    label: "Stop processing",
    what: "stop processing it",
    send: adminStopProcessing,
    says: ({ session, campaign }) =>
      `Wayside Table stops working on ${session} of ${campaign}. It keeps the recording, so you or a GM can process it again.`,
  },
  wiki_suggestions: {
    label: "Suggest wiki updates again",
    what: "suggest wiki updates again",
    send: adminSuggestAgain,
    says: ({ session, campaign }) => `Wayside Table suggests wiki updates from ${session} of ${campaign} again.`,
  },
};

/** `asked` is `{act, sessionId, about}`, or null while nothing is asked. */
export function SupportDialog({ asked, onClose, onDone }) {
  const act = asked && ACTS[asked.act];
  const send = useAsync(async () => {
    await act.send(asked.sessionId);
    onDone();
  });
  const close = () => {
    send.reset();
    onClose();
  };
  return (
    <Modal
      open={Boolean(asked)}
      onClose={close}
      title={act?.label}
      tier="confirm"
      confirmLabel={act?.label}
      onConfirm={() => send.run()}
      busy={send.busy}
    >
      {act && (
        <p style={{ margin: 0 }}>
          {act.says(asked.about)} {TOLD}
        </p>
      )}
      {send.failed && (
        <Banner kind="warn" title="Nothing changed">
          {whyNot(send.error, act?.what)}
        </Banner>
      )}
    </Modal>
  );
}
