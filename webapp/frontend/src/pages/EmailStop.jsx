/**
 * EmailStop — `/email/stop?t=` (D154, lane 10 PR 7b, #736).
 *
 * The footer of every notification email carries this link, and a mail app's
 * own one-click **Unsubscribe** header does the same thing without opening it
 * (`app/routers/email.py`'s `List-Unsubscribe` header). Neither this page nor
 * that header can act on a GET — mail apps and security scanners open links
 * by themselves — so a GET only ever describes what the token would stop
 * (`describeStop`), and stopping is a `POST` the reader presses a button for.
 *
 * **Never reveals more than the token names.** The token carries a user id
 * and which kind of email it is for (`app/services/email_tokens.py`); the
 * server's answer is one label sentence for that kind
 * (`_STOP_LABELS`) and nothing about who the reader is or what address the
 * email went to — there is no such field in the response, so this page names
 * neither.
 *
 * **Every refusal reads as "this link has run out."** A bad token, an old
 * one, or one signed under a rotated secret are indistinguishable at the
 * server (`app/services/email_tokens.py`'s module docstring: "old", in the
 * reader's terms) and arrive here as the same 404 with the same sentence, so
 * there is exactly one dead-link state to draw, not three. A lookup that got
 * no such answer (a restart, a lost connection) is not a dead link: it says
 * so and offers to look again (#1680).
 */

import { useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Banner, Busy, Button, InlineError, Stop, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { describeStop, stopEmail, undoStopEmail } from "../api/email.js";
import { focusSoon } from "../utils/focusSoon.js";
import { pageTitle } from "../vocabulary.js";

const TITLE = "Emails from Wayside Table";

/** D154: one sentence, whatever token it was — see the module docstring. */
export const STOP_GONE_TEXT = "Change what you get in Wayside Table → Notifications.";

export default function EmailStop() {
  const [searchParams] = useSearchParams();
  const t = searchParams.get("t") || "";
  // null until pressed; then "stopped" or "on" (put back by Undo). The
  // server's own answer is the truth either way — there is no optimistic
  // guess in between.
  const [outcome, setOutcome] = useState(null);

  // The button on the answer, which replaces the one that was pressed.
  const back = useRef(null);
  const land = (to) => (result) => {
    if (!result) return;
    setOutcome(to);
    focusSoon(() => back.current);
  };

  const load = useAsync(() => describeStop(t), { immediate: true });
  const stop = useAsync(() => stopEmail(t));
  const undo = useAsync(() => undoStopEmail(t));

  useDocumentTitle(pageTitle("Stop these emails", null));

  if (load.busy || load.status === "idle") {
    return (
      <PublicPage head={TITLE}>
        <Busy>Looking up this link…</Busy>
      </PublicPage>
    );
  }

  if (load.failed && load.error?.status !== 404 && load.error?.status !== 410) {
    return (
      <PublicPage head={TITLE}>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t look up this link"
          actions={
            <Button size="sm" onClick={load.retry}>
              Try again
            </Button>
          }
        >
          Your emails haven’t changed.
        </Banner>
      </PublicPage>
    );
  }

  if (load.failed) {
    return (
      <PublicPage head={TITLE}>
        <Stop voice="This link has run out" plain={STOP_GONE_TEXT} />
      </PublicPage>
    );
  }

  const what = load.result?.what || "these emails";

  const onStop = () => stop.run().then(land("stopped"));
  const onUndo = () => undo.run().then(land("on"));

  if (outcome === "stopped") {
    return (
      <PublicPage head={TITLE}>
        <Banner
          kind="quiet"
          title="Stopped"
          actions={
            <Button ref={back} size="sm" busy={undo.busy} onClick={onUndo}>
              Undo
            </Button>
          }
        >
          You won&rsquo;t get emails about {what} any more.
        </Banner>
        {undo.failed && (
          <InlineError onRetry={onUndo}>
            That didn&rsquo;t go through. Try again, or change it in Wayside Table →
            Notifications.
          </InlineError>
        )}
        <p className="pub__small">Other emails, the bell, and Discord are unaffected.</p>
      </PublicPage>
    );
  }

  if (outcome === "on") {
    return (
      <PublicPage head={TITLE}>
        <Banner
          kind="quiet"
          title="Back on"
          actions={
            <Button ref={back} size="sm" busy={stop.busy} onClick={onStop}>
              Stop them
            </Button>
          }
        >
          Emails about {what} will reach you again.
        </Banner>
        {stop.failed && (
          <InlineError onRetry={onStop}>
            That didn&rsquo;t go through. Try again, or change it in Wayside Table →
            Notifications.
          </InlineError>
        )}
      </PublicPage>
    );
  }

  return (
    <PublicPage head={TITLE}>
      <h1>Stop emails about {what}?</h1>
      <p className="pub__small">
        Other emails, the bell in Wayside Table, and anything you get on Discord are
        unaffected.
      </p>
      <div className="row-wrap">
        <Button variant="primary" busy={stop.busy} onClick={onStop}>
          Stop these emails
        </Button>
      </div>
      {stop.failed && (
        <InlineError onRetry={onStop}>
          That didn&rsquo;t go through. Nothing has changed; try again.
        </InlineError>
      )}
    </PublicPage>
  );
}
