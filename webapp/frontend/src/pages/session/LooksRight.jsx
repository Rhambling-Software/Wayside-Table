/**
 * Does this look right? (D96; #810's endpoints; #730.)
 *
 * The table's accuracy check on a summary, asked under the summary itself now
 * that nothing reaches Discord before the GM approves it. A player answers
 * Accurate, Some issues or Wrong; the answer they gave is pressed; pressing it
 * again takes it back. The GM reads the tally while reviewing — not here — and
 * is not asked: approving is their answer.
 *
 * Only while the summary is waiting for the GM. Once it is approved the
 * question has been answered for the table, and the server closes it (409); a
 * 409 therefore means "approved since you opened the page", and the page is
 * read again, which takes the question away.
 */

import { useState } from "react";
import { Banner, Busy, Button, Icon, useAsync } from "../../ui/index.js";
import { clearMyTranscriptFeedback, setMyTranscriptFeedback } from "../../api/sessions.js";
import { FEEDBACK_WORDS } from "../../vocabulary.js";

const ICONS = { accurate: "good", issues: "warning", wrong: "no" };
const ORDER = ["accurate", "issues", "wrong"];

export default function LooksRight({ session, gmName, onChanged }) {
  // The answer the server has, until a save of our own lands; `undefined`
  // means "whatever the session said".
  const [mine, setMine] = useState(undefined);
  const [asking, setAsking] = useState(null);
  const pick = mine !== undefined ? mine : (session.my_feedback ?? null);

  const answer = useAsync(async (rating) => {
    try {
      if (rating === null) await clearMyTranscriptFeedback(session.id);
      else await setMyTranscriptFeedback(session.id, rating);
    } catch (e) {
      // Approved since the page was read: the question has closed.
      if (e?.status === 409) {
        await onChanged?.();
        return "closed";
      }
      throw e;
    }
    setMine(rating);
    return rating;
  });

  const say = (rating) => {
    const next = rating === pick ? null : rating;
    setAsking(rating);
    answer.run(next);
  };

  return (
    <div className="looksright">
      <p className="looksright__q" id={`looksright-${session.id}`}>
        Does this look right?
      </p>
      <div className="rsvp" role="group" aria-labelledby={`looksright-${session.id}`}>
        {ORDER.map((key) => (
          <Button
            key={key}
            size="sm"
            aria-pressed={pick === key}
            busy={answer.busy && asking === key}
            onClick={() => say(key)}
          >
            <Icon name={ICONS[key]} />
            {FEEDBACK_WORDS[key]}
          </Button>
        ))}
      </div>
      {answer.busy ? (
        <Busy className="sess__said">Saving…</Busy>
      ) : answer.failed ? (
        <Banner
          kind="warn"
          className="sess__said"
          title="Wayside Table couldn’t save your answer"
          actions={
            <Button size="sm" onClick={answer.retry}>
              Try again
            </Button>
          }
        >
          It still says what it said before.
        </Banner>
      ) : (
        pick && (
          <p className="sess__said">
            <Icon name="good" /> Answer saved. {gmName ?? "The GM"} sees it before approving.
          </p>
        )
      )}
    </div>
  );
}
