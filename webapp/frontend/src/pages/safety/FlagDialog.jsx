/**
 * "Flag something to the GM" — the one dialog behind all four doors (IS-210,
 * IS-205; lane 7, #733). Never a GM's name (T10(b), D174).
 *
 * This week's "Flag a concern", a live or played session's page (T2(a)) and
 * Table mode's players' face ("Flag something quietly") all open this, and
 * all feed the one queue a GM works on Table rules & safety. A flag from a
 * session says which one ("About Session 13"); This week's is about no
 * session in particular.
 *
 * **Anonymous, and nothing here pretends otherwise.** The request carries the
 * words, the kind (`concern`) and the session, and the server stores no more
 * than that and the day (#121, T3(a)). The answer is `{ sent: true }`, so the
 * client never holds anything that could be tied back either.
 *
 * Once it has gone, the dialog says so in place, with IS-017's sentence, and
 * focus moves to Close — the Send button it was on is gone.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Button, InlineError, Modal } from "../../ui/index.js";
import { sendToTheGms } from "../../api/safety.js";
import { flagTitle } from "./words.js";
import { SENT_WORDS, sendFailure } from "./send.js";

export function FlagDialog({ open, onClose, campaignId, session = null, gmNames = [] }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [sent, setSent] = useState(false);
  const closeRef = useRef(null);
  const aboutId = useId();
  const errId = useId();

  useEffect(() => {
    if (sent) closeRef.current?.focus();
  }, [sent]);

  const close = () => {
    if (busy) return;
    setText("");
    setError(null);
    setSent(false);
    onClose?.();
  };

  const send = async () => {
    if (!text.trim()) {
      setError("Write what you want to flag first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await sendToTheGms(campaignId, { kind: "concern", text: text.trim(), sessionId: session?.id ?? null });
      setText("");
      setSent(true);
    } catch (e) {
      setError(sendFailure(e));
    } finally {
      setBusy(false);
    }
  };

  const about = session?.label ? `About ${session.label}. ` : "";

  return (
    <Modal
      open={open}
      onClose={close}
      title={sent ? "Sent" : flagTitle(gmNames)}
      className="qb-flag"
      actions={
        sent ? (
          <Button ref={closeRef} onClick={close}>
            Close
          </Button>
        ) : (
          <>
            <Button onClick={close}>Cancel</Button>
            <Button variant="primary" busy={busy} onClick={send}>
              {busy ? "Sending…" : "Send it"}
            </Button>
          </>
        )
      }
    >
      {sent ? (
        <p role="status">{SENT_WORDS}</p>
      ) : (
        <>
          <p className="faint" id={aboutId}>
            {about}No name is stored with it.
          </p>
          <textarea
            className="field"
            rows={3}
            maxLength={2000}
            aria-label="What you want to flag"
            aria-describedby={error ? `${aboutId} ${errId}` : aboutId}
            aria-invalid={error ? true : undefined}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          {error && <InlineError id={errId}>{error}</InlineError>}
        </>
      )}
    </Modal>
  );
}
