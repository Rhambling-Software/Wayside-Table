/**
 * CodeEntry: the field for an emailed code, wherever one is asked for (#1148,
 * D421): signing in, confirming that it's you, and taking a new address.
 *
 *   sent      what the server answered: `{ email, in_log, count }`. `count`
 *             goes up with each new code
 *   ask       the `useAsync` that emails one. It is run with the address, and
 *             resolves to something truthy
 *   onCode    what a right code does. It throws the server's refusal
 *   onOther   back to the address, where there is one to go back to
 *
 * A code that has expired or run out of tries can only be replaced, so then
 * the button asks for another.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Banner, Button, Field, Form, InlineError, useAsync } from "../ui/index.js";
import { whyNot } from "../utils/plainError.js";
import "./CodeEntry.css";

/** "7:45 PM CST", or with its day when that isn't today. */
function timeIn(seconds) {
  const at = new Date(Date.now() + seconds * 1000);
  const today = at.toDateString() === new Date().toDateString();
  return at.toLocaleString(undefined, {
    ...(today ? {} : { weekday: "short", month: "short", day: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

/** Why it didn't happen, with a wait given as a time on the reader's clock. */
export function said(error, what) {
  const text = whyNot(error, what);
  if (!error?.retryAfter) return text;
  return text.replace(/Try again in [^.]*\.$/, `Try again at ${timeIn(error.retryAfter)}.`);
}

/** A field to type in straight away, on a step the reader has just asked for. */
export function Landing({ on = true, className, children }) {
  const ref = useRef(null);
  useEffect(() => {
    if (on) ref.current?.querySelector("input")?.focus();
  }, [on]);
  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  );
}

/** What went wrong with asking: on the field, or above it when nothing typed can fix it. */
export function askTrouble(ask) {
  if (!ask.failed) return {};
  const { status } = ask.error;
  if (status === 400 || status === 429) return { onField: said(ask.error, "email a code") };
  // The banner's title says the first half of the server's sentence.
  if (status === 502) return { notSent: true };
  return { other: said(ask.error, "email a code") };
}

export function NotSent() {
  return (
    <Banner kind="warn" title="Wayside Table couldn’t send the email">
      Try again in a few minutes. If it fails again, tell this server’s administrator.
    </Banner>
  );
}

export function CodeEntry({ heading, sent, ask, onCode, label, busyLabel, onOther }) {
  const whereId = useId();
  const [code, setCode] = useState("");
  const check = useAsync(onCode);
  const trouble = askTrouble(ask);
  const dead = check.failed && check.error.status === 410;
  const refused = check.failed && (dead || check.error.status === 400);

  // A new code empties the field of the old one, and `sent.count` lands in it.
  const again = async () => {
    if (!(await ask.run(sent.email))) return;
    check.reset();
    setCode("");
  };

  return (
    <>
      {trouble.notSent && <NotSent />}
      {sent.count > 1 && !ask.failed && !check.failed && (
        <Banner title="Wayside Table made a new code">The old code no longer works.</Banner>
      )}
      {heading}
      {!dead && (
        <p className="pub__lead" id={whereId}>
          {sent.in_log ? (
            <>
              This server can’t send email yet, so the code for <b>{sent.email}</b> is in its log.
            </>
          ) : (
            <>
              Wayside Table emailed it to <b>{sent.email}</b>.
            </>
          )}{" "}
          It works for 10 minutes in this browser.
        </p>
      )}
      <Form noValidate onSubmit={() => (dead ? again() : check.run(code))}>
        <Landing key={sent.count} className="codeentry">
          <Field
            label="Code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={40}
            value={code}
            error={refused ? check.error.message : trouble.onField}
            onChange={(e) => setCode(e.target.value)}
            {...(refused || trouble.onField ? {} : { "aria-describedby": whereId })}
          />
        </Landing>
        {refused && trouble.onField && <InlineError>{trouble.onField}</InlineError>}
        {check.failed && !refused && <InlineError>{said(check.error, "check the code")}</InlineError>}
        {trouble.other && <InlineError>{trouble.other}</InlineError>}
        {dead ? (
          <Button type="submit" variant="primary" busy={ask.busy}>
            {ask.busy ? "Sending…" : "Email me a new code"}
          </Button>
        ) : (
          <Button type="submit" variant="primary" busy={check.busy}>
            {check.busy ? busyLabel : label}
          </Button>
        )}
      </Form>
      <div className="row-wrap">
        {!dead && (
          <Button variant="ghost" size="sm" busy={ask.busy} onClick={again}>
            {ask.busy ? "Sending…" : "Email me a new code"}
          </Button>
        )}
        {onOther && (
          <Button variant="ghost" size="sm" disabled={ask.busy || check.busy} onClick={onOther}>
            Use another address
          </Button>
        )}
      </div>
    </>
  );
}
