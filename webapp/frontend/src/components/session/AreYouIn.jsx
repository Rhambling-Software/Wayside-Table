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
 * Two pages, two ways of counting, both from the roster (never a field — two
 * copies of a fact can disagree):
 *
 * - **This week** (`layout="inline"`) counts everybody at the table on the
 *   line it confirms the answer on: "Saved — you are in. 5 of 6 have
 *   answered."
 * - **The session page** (`layout="table"`) follows its drawing: the
 *   confirmation on its own line, then "At the table · 4 of 5 players have answered"
 *   over the roster — the players, since the GM who set the time is not who
 *   the question is for (the rule #812 settled for pencilled in).
 */

import { useState } from "react";
import { Banner, Busy, Button, Icon, useAsync } from "../../ui/index.js";
import { setMyRsvp } from "../../api/sessions.js";
import { ARE_YOU_IN } from "../../vocabulary.js";
import AnswerButtons from "./AnswerButtons.jsx";
import Roster from "./Roster.jsx";
import { rsvpOpen, tallyOf } from "./roster.js";
import "./session.css";

/** What was saved, said back in words — one sentence per answer. */
export const SAID = {
  yes: "Saved — you are in.",
  maybe: "Saved — a maybe.",
  no: "Saved — you are out.",
};

export default function AreYouIn({ session, roster, me, onSaved, layout = "inline", saidClass }) {
  const mine = roster.find((r) => r.user_id === me);
  const counted = layout === "table" ? roster.filter((r) => r.role !== "gm") : roster;
  const tally = tallyOf(counted);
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

  const count = `${tally.answered} of ${tally.of} ${layout === "table" ? "players " : ""}have answered`;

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
              title="That did not save"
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
                "Nobody has heard from you yet."
              )}
              {layout === "inline" && (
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
          <b>{count}.</b>{" "}
          {session.vote
            ? "You answer in the vote on a time."
            : "Answers open once the time is settled."}
        </p>
      )}

      {layout === "table" && (
        <div className="spread sess__sofar">
          <span className="label">At the table</span>
          {tally.of > 0 && <span className="faint">{count}</span>}
        </div>
      )}
      <Roster roster={roster} />
    </>
  );
}
