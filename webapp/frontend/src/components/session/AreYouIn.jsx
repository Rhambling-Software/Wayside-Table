/**
 * Are you in? (IS-011, SE-025, SE-026, SE-027, IS-231) — lifted out of This
 * week (CAMP-1) when the session page's confirmed state needed the same
 * control (#730, lane 4, SESS-2). It is the same question on both pages, so
 * it is one control in the same words.
 *
 * The three answers are `aria-pressed`, the one being saved says so, and what
 * was saved is said back in words ("Saved — a maybe."). A failure says it did
 * not save and leaves the answer the server still has on screen, rather than
 * the one that did not stick. Then the roster, whose rows print the character
 * for a player and the person for the GM, each with their own pronouns.
 *
 * Both pages count the players, from the roster (never a field — two copies
 * of a fact can disagree), through `answeredLine` in roster.js (#1202):
 *
 * - **This week** (`layout="inline"`) prints it on the line it confirms the
 *   answer on: "Saved — you are in. 4 of 5 players have answered."
 * - **The session page** (`layout="table"`) follows its drawing: the
 *   confirmation on its own line, then "At the table · 4 of 5 players have answered"
 *   over the roster. The GM who set the time is not who the question is for
 *   (the rule #812 settled for pencilled in).
 */

import { useState } from "react";
import { Banner, Busy, Button, Icon, useAsync } from "../../ui/index.js";
import { setMyRsvp } from "../../api/sessions.js";
import { ARE_YOU_IN } from "../../vocabulary.js";
import AnswerButtons from "./AnswerButtons.jsx";
import Roster from "./Roster.jsx";
import { answeredLine, rsvpOpen } from "./roster.js";
import "./session.css";

/** What was saved, said back in words — one sentence per answer. */
export const SAID = {
  yes: "Saved. You’re in.",
  maybe: "Saved. You’re a maybe.",
  no: "Saved. You’re out.",
};

export default function AreYouIn({ session, roster, me, onSaved, layout = "inline", saidClass }) {
  const mine = roster.find((r) => r.user_id === me);
  const open = rsvpOpen(session);

  // The answer the server has, until a save of our own lands — and, while one
  // is in flight, which button is the one doing the work.
  const [saved, setSaved] = useState(null);
  const [asking, setAsking] = useState(null);
  const pick = saved ?? mine?.status ?? null;

  const answer = useAsync(async (status) => {
    await setMyRsvp(session.id, status);
    setSaved(status);
    await onSaved?.();
    return status;
  });

  const say = (status) => {
    setAsking(status);
    answer.run(status);
  };

  const count = answeredLine(roster);

  return (
    <>
      {open && mine && (
        <>
          <AnswerButtons
            label={ARE_YOU_IN}
            pick={pick}
            saving={answer.busy ? asking : null}
            onPick={say}
          />
          {answer.busy ? (
            <Busy className={saidClass}>Saving…</Busy>
          ) : answer.failed ? (
            <Banner
              kind="warn"
              title="Wayside Table couldn’t save your answer"
              className={saidClass}
              actions={
                <Button size="sm" onClick={answer.retry}>
                  Try again
                </Button>
              }
            >
              It still says what it said before.
            </Banner>
          ) : (
            <p className={saidClass}>
              {pick ? (
                <>
                  <Icon name="good" /> {SAID[pick]}
                </>
              ) : (
                "You haven’t answered yet."
              )}
              {layout === "inline" && count && (
                <>
                  {" "}
                  <b>{count}.</b>
                </>
              )}
            </p>
          )}
        </>
      )}

      {!open && layout === "inline" && (
        <p className={saidClass}>
          {count && <b>{count}. </b>}
          {session.vote
            ? "You answer in the vote on a time."
            : "Answers open once the time is settled."}
        </p>
      )}

      {layout === "table" && (
        <div className="spread sess__sofar">
          <span className="label">At the table</span>
          {count && <span className="faint">{count}</span>}
        </div>
      )}
      <Roster roster={roster} />
    </>
  );
}
