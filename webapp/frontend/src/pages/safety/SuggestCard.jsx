/**
 * "Suggest something, anonymously" (IS-208), and what it says once it is sent
 * (IS-017).
 *
 * The promise under the heading is close to the drawing's, adapted for T3(a)
 * and T10(b) — "Not even the GM can see who sent it" — never naming a GM
 * (D174). It is true because the server keeps no name, no address and no
 * time for what is sent, only the day (#121).
 *
 * A line, a veil or "Not sure" is one choice of three, so it is a radio
 * group (`Segmented`), not three toggles; a veil is chosen to begin with, as
 * drawn.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Button, Card, Icon, InlineError, Segmented } from "../../ui/index.js";
import { sendToTheGms } from "../../api/safety.js";
import { nobodyCanSee } from "./words.js";
import { SENT_WORDS, sendFailure } from "./send.js";

const KINDS = [
  { value: "line", label: "A line" },
  { value: "veil", label: "A veil" },
  { value: "unsure", label: "Not sure" },
];

export function SuggestCard({ campaignId, gmNames = [] }) {
  const [kind, setKind] = useState("veil");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [sent, setSent] = useState(false);
  const sentRef = useRef(null);
  const boxRef = useRef(null);
  const headId = useId();
  const promiseId = useId();
  const errId = useId();
  // Focus follows the card between its two faces, so neither leaves it on a
  // button that has just gone. Not on the first draw: arriving on the page is
  // not a reason to move anybody.
  const moved = useRef(false);

  useEffect(() => {
    if (!moved.current) return;
    (sent ? sentRef : boxRef).current?.focus();
  }, [sent]);

  const send = async () => {
    if (!text.trim()) {
      setError("Write what you want to suggest first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await sendToTheGms(campaignId, { kind, text: text.trim() });
      moved.current = true;
      setText("");
      setKind("veil");
      setSent(true);
    } catch (e) {
      setError(sendFailure(e));
    } finally {
      setBusy(false);
    }
  };

  if (sent) {
    return (
      <Card className="qb-safety__card">
        <b tabIndex={-1} ref={sentRef} className="qb-safety__cardHead">
          <Icon name="good" /> Sent
        </b>
        <p role="status">{SENT_WORDS}</p>
        <div>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              moved.current = true;
              setSent(false);
            }}
          >
            Suggest something else
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <Card className="qb-safety__card qb-safety__suggest">
      <b className="qb-safety__cardHead" id={headId}>
        <Icon name="safety" /> Suggest something, anonymously
      </b>
      <p className="faint qb-safety__small" id={promiseId}>
        {nobodyCanSee(gmNames)}
      </p>
      <Segmented label="What it is" options={KINDS} value={kind} onChange={setKind} />
      <textarea
        ref={boxRef}
        className="field"
        rows={2}
        maxLength={2000}
        placeholder="What should be left out, or kept off-screen?"
        aria-labelledby={headId}
        aria-describedby={error ? `${promiseId} ${errId}` : promiseId}
        aria-invalid={error ? true : undefined}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      {error && <InlineError id={errId}>{error}</InlineError>}
      <div>
        <Button variant="primary" busy={busy} onClick={send}>
          {busy ? "Sending…" : "Send it"}
        </Button>
      </div>
    </Card>
  );
}
