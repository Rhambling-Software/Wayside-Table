/**
 * EmailAnswer — `/email/answer?t=&a=` (D155, lane 10 PR 7b, #736).
 *
 * The three buttons in a session-news email (I'm in / Maybe / I can't) each
 * link here with the answer they carry in `a`, so the page opens with it
 * already chosen (`describeAnswer`'s `current_answer` wins if the reader has
 * answered since the email went out — a stale link should not silently
 * overwrite a newer answer). Nothing is recorded until **Confirm** is
 * pressed, which is the same `attendance_service` writer the session page
 * uses, so the session page agrees the moment this page does.
 *
 * A time vote is several answers, not one, so a vote email's button opens the
 * session instead of this page (D155) — nothing here handles that case.
 *
 * **Never reveals more than the token names.** `describeAnswer` returns the
 * session's number, title, time and campaign name, the reader's current
 * answer, and the session's state; nothing else about the campaign. It also
 * gives the session's id, so the page can link into Wayside Table; that link
 * needs a sign-in, which the page does not ask for.
 *
 * **Three states, not one dead link.** A token that is bad, old, or no longer
 * a member's is a 404 and reads "This link has run out". A session that has
 * *started* or been *cancelled* is still a real link to a real session, so the
 * lookup says which and the page draws it: "Session N has started" with a way
 * into the session, or "Session N was cancelled" with who cancelled it and
 * why. A Confirm that meets one of those (a 409, nothing recorded) reloads the
 * lookup so the page flips into it rather than showing a generic error.
 */

import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Banner, Busy, Button, Segmented, Stop, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { describeAnswer, answerEmail } from "../api/email.js";
import { pageTitle } from "../vocabulary.js";

const TITLE = "Session news";

const CHOICES = [
  { value: "yes", label: "I’m in" },
  { value: "maybe", label: "Maybe" },
  { value: "no", label: "I can’t" },
];

const VALID_RSVP = new Set(CHOICES.map((c) => c.value));

export const ANSWER_GONE_TEXT = "Answer in Wayside Table instead.";

export default function EmailAnswer() {
  const [searchParams] = useSearchParams();
  const t = searchParams.get("t") || "";
  const wanted = searchParams.get("a");

  // The reader's pick on this page, seeded from the email's own button and
  // then from what they last told the server — either way, before Confirm is
  // pressed nothing has changed.
  const [selected, setSelected] = useState(VALID_RSVP.has(wanted) ? wanted : null);
  const [confirmedAs, setConfirmedAs] = useState(null);

  const load = useAsync(() => describeAnswer(t), { immediate: true });
  const confirm = useAsync(async () => {
    try {
      return await answerEmail(t, selected);
    } catch (error) {
      // 409: the session started or was cancelled since the page loaded, and
      // nothing was recorded. Ask again; the page draws whichever it is now.
      if (error?.status === 409) {
        load.run();
        return undefined;
      }
      throw error;
    }
  });

  useDocumentTitle(pageTitle("Are you in?", null));

  if (load.busy || load.status === "idle") {
    return (
      <PublicPage head={TITLE}>
        <Busy>Looking up this session…</Busy>
      </PublicPage>
    );
  }

  // Only the server's "no such link" is a link that has run out (#1733).
  if (load.failed && load.error?.status !== 404) {
    return (
      <PublicPage head={TITLE}>
        <Stop
          voice="Wayside Table couldn’t load this page."
          plain="Your link is fine. Try again in a moment."
          actions={
            <Button variant="primary" onClick={load.retry}>
              Try again
            </Button>
          }
        />
      </PublicPage>
    );
  }
  if (load.failed) {
    return (
      <PublicPage head={TITLE}>
        <Stop voice="This link has run out" plain={ANSWER_GONE_TEXT} />
      </PublicPage>
    );
  }

  const session = load.result;
  const current = confirmedAs ?? session.current_answer;
  const pick = selected ?? current ?? null;
  const number = session.session_number;
  const label = `Session ${number} · ${session.campaign_name}`;
  const sessionPath = `/sessions/${session.session_id}`;

  if (session.state === "started") {
    return (
      <PublicPage head={TITLE}>
        <span className="label">{label}</span>
        <h1>Session {number} has started</h1>
        <p>The session has begun, and this link has expired.</p>
        <div className="row-wrap">
          <Link className="btn btn--primary" to={sessionPath}>
            Open Session {number}
          </Link>
        </div>
      </PublicPage>
    );
  }

  if (session.state === "cancelled") {
    const who = session.cancelled_by;
    // The GM's own words, closed with a full stop if they left it off, so
    // the sentence after the quote doesn't run on from it.
    const reason = session.cancel_reason?.trim();
    const why = reason && !/[.!?…]$/.test(reason) ? `${reason}.` : reason;
    const said = who ? `${who} canceled it` : "It was canceled";
    return (
      <PublicPage head={TITLE}>
        <span className="label">{label}</span>
        <h1>Session {number} was canceled</h1>
        <p>{`${said}${why ? `: “${why}”` : "."} There’s nothing to answer.`}</p>
      </PublicPage>
    );
  }

  const onConfirm = () => {
    if (!pick) return;
    confirm.run().then((result) => {
      if (result) setConfirmedAs(result.rsvp);
    });
  };

  return (
    <PublicPage head={TITLE}>
      <span className="label">{label}</span>
      <h1>Are you in for Session {session.session_number}?</h1>
      <p className="pub__lead">{session.when}</p>

      {confirmedAs && (
        <Banner kind="quiet" title={confirmedTitle(confirmedAs, session.session_number)}>
          Change your answer here until the session starts.
        </Banner>
      )}
      {!confirmedAs && current && (
        <p className="pub__small">
          You said <b>{ANSWER_WORDS[current]}</b> before.
        </p>
      )}

      <Segmented options={CHOICES} value={pick} onChange={setSelected} label="Your answer" />

      <div className="row-wrap">
        <Button
          variant="primary"
          busy={confirm.busy}
          disabled={!pick || pick === current}
          onClick={onConfirm}
        >
          Confirm
        </Button>
        {confirmedAs && <Link to={sessionPath}>Open Session {number} in Wayside Table</Link>}
      </div>

      {confirm.failed && (
        <p className="form__err" role="alert">
          That didn&rsquo;t go through. Nothing has changed; try again.
        </p>
      )}

      <p className="pub__small">This link works until the session starts.</p>
    </PublicPage>
  );
}

/** The word this page uses for each answer, in "You said ___ before." */
const ANSWER_WORDS = { yes: "I'm in", maybe: "Maybe", no: "I can't" };

function confirmedTitle(rsvp, number) {
  if (rsvp === "yes") return `You're in for Session ${number}`;
  if (rsvp === "maybe") return `You might be in for Session ${number}`;
  return `You're out for Session ${number}`;
}
