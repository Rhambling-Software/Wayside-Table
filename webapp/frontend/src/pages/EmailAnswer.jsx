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
 * session's number, title and time and the reader's current answer; nothing
 * about the campaign beyond its session, and no session id — the lookup has
 * none to give (see the departure note below), so this page has no link back
 * into Quest Board to offer and does not invent one.
 *
 * **Every failure reads as "this link has run out."** The backend collapses
 * a bad token, an expired token, and a session that has already started into
 * the same 404 (`app/routers/email.py`'s `_answer_context`), so there is one
 * dead-link state here, not the three the drawing shows for "gone",
 * "started" and "cancelled" — the API does not say which.
 */

import { useState } from "react";
import { useSearchParams } from "react-router";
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

export const ANSWER_GONE_TEXT = "Answer in Quest Board instead.";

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
  const confirm = useAsync(() => answerEmail(t, selected));

  useDocumentTitle(pageTitle("Are you in?", null));

  if (load.busy || load.status === "idle") {
    return (
      <PublicPage head={TITLE}>
        <Busy>Looking up this session…</Busy>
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
  const label = `Session ${session.session_number} · ${session.title}`;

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
      </div>

      {confirm.failed && (
        <p className="form__err" role="alert">
          That didn&rsquo;t go through: Quest Board didn&rsquo;t answer. Nothing has
          changed; try again.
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
