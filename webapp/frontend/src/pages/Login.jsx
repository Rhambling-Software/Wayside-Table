/**
 * Sign in: a page behind the front door (PUB-1; D62, IS-386, D421).
 *
 * What it offers is the server's choice (`/auth/ways`): a code by email, the
 * operator's identity provider, or both. Wayside Table keeps no passwords.
 *
 * The steps, as drawn in lane1d.html:
 *
 *   ask       the address to email a code to, or the provider's button
 *   code      the code. Out of tries or expired, it can only ask for another
 *   name      the right code, and no account yet: the name other people see
 *   invite    the same, on a server that needs an invite for a new account
 *   provider  the account with this address is signed in to another way
 *
 * Nothing before the right code says whether an address has an account.
 *
 * And the reasons somebody lands here:
 *
 *   SH-074  Checking, while the session probe is in flight, with no footer
 *   SH-032  Your session ran out
 *   SH-152  the goodbye after deleting your account
 *   SH-073  already signed in: it goes to Home before it paints
 */

import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { Banner, Busy, Button, Field, Form, InlineError, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { askForCode, checkCode, fetchWays, makeAccount } from "../api/auth.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { withNext } from "../hooks/useSignInLink.js";
import { DELETED, EXPIRED, clearSignInReason, peekSignInReason } from "../signInReason.js";
import { whyNot } from "../utils/plainError.js";
import { SIGN_IN, pageTitle } from "../vocabulary.js";
import "./Login.css";

const NEW_ACCOUNT = "New account";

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
function said(error, what) {
  const text = whyNot(error, what);
  if (!error?.retryAfter) return text;
  return text.replace(/Try again in [^.]*\.$/, `Try again at ${timeIn(error.retryAfter)}.`);
}

/** The heading of a step with no field to land in, so the change is heard. */
function StepHeading({ children }) {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <h1 ref={ref} tabIndex={-1}>
      {children}
    </h1>
  );
}

/** A field to type in straight away, on a step the reader has just asked for. */
function Landing({ on = true, className, children }) {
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
function askTrouble(ask) {
  if (!ask.failed) return {};
  const { status } = ask.error;
  if (status === 400 || status === 429) return { onField: said(ask.error, "email a code") };
  // The banner's title says the first half of the server's sentence.
  if (status === 502) return { notSent: true };
  return { other: said(ask.error, "email a code") };
}

function NotSent() {
  return (
    <Banner kind="warn" title="Wayside Table couldn’t send the email">
      Try again in a few minutes. If it fails again, tell this server’s administrator.
    </Banner>
  );
}

function ProviderButton({ ways, carry, primary }) {
  return (
    // The server's, not a route: it leaves for the provider.
    <Button
      variant={primary ? "primary" : undefined}
      href={withNext("/auth/login", carry)}
      rel="external"
    >
      {ways.provider_name ? `Sign in with ${ways.provider_name}` : SIGN_IN}
    </Button>
  );
}

function AskStep({ ways, carry, address, setAddress, ask, again }) {
  const { onField, notSent, other } = askTrouble(ask);
  return (
    <>
      {notSent && <NotSent />}
      <h1>{SIGN_IN}</h1>
      {ways.email && (
        <Form noValidate onSubmit={() => ask.run(address)}>
          <Landing on={again}>
            <Field
              label="Email address"
              type="email"
              autoComplete="email"
              value={address}
              error={onField}
              onChange={(e) => setAddress(e.target.value)}
            />
          </Landing>
          {other && <InlineError>{other}</InlineError>}
          <Button type="submit" variant="primary" busy={ask.busy}>
            {ask.busy ? "Sending…" : "Email me a code"}
          </Button>
        </Form>
      )}
      {ways.email && ways.provider && <div className="signin__or">or</div>}
      {ways.provider && <ProviderButton ways={ways} carry={carry} primary={!ways.email} />}
      {ways.email && <p className="pub__small">To make an account, ask for a code.</p>}
    </>
  );
}

function CodeStep({ sent, ask, onState, onOther }) {
  const [code, setCode] = useState("");
  const check = useAsync(async (typed) => onState(await checkCode(typed)));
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
      <h1>Enter your code</h1>
      {!dead && (
        <p className="pub__lead" id="code-where">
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
        <Landing key={sent.count} className="signin__code">
          <Field
            label="Code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={40}
            value={code}
            error={refused ? check.error.message : trouble.onField}
            onChange={(e) => setCode(e.target.value)}
            {...(refused || trouble.onField ? {} : { "aria-describedby": "code-where" })}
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
            {check.busy ? "Signing in…" : SIGN_IN}
          </Button>
        )}
      </Form>
      <div className="row-wrap">
        {!dead && (
          <Button variant="ghost" size="sm" busy={ask.busy} onClick={again}>
            {ask.busy ? "Sending…" : "Email me a new code"}
          </Button>
        )}
        <Button variant="ghost" size="sm" disabled={ask.busy || check.busy} onClick={onOther}>
          Use another address
        </Button>
      </div>
    </>
  );
}

function NameStep({ email, onState, onOther }) {
  const [name, setName] = useState("");
  const make = useAsync(async (typed) => onState(await makeAccount(typed)));
  // Too late, already made, or no longer let in: another name won't help.
  const over = make.failed && [403, 409, 410].includes(make.error.status);
  return (
    <>
      <h1>Make your account</h1>
      <p className="pub__lead" id="name-why">
        <b>{email}</b> doesn’t have an account yet.
      </p>
      <Form noValidate onSubmit={() => make.run(name)}>
        <Landing>
          <Field
            label="Name other people see"
            autoComplete="nickname"
            maxLength={100}
            value={name}
            error={make.failed && make.error.status === 400 ? make.error.message : undefined}
            onChange={(e) => setName(e.target.value)}
            {...(make.failed ? {} : { "aria-describedby": "name-why" })}
          />
        </Landing>
        {make.failed && make.error.status !== 400 && (
          <InlineError>{said(make.error, "make your account")}</InlineError>
        )}
        {!over && (
          <Button type="submit" variant="primary" busy={make.busy}>
            {make.busy ? "Making your account…" : "Make your account"}
          </Button>
        )}
      </Form>
      <div className="row-wrap">
        <Button variant={over ? "primary" : "ghost"} size={over ? undefined : "sm"} disabled={make.busy} onClick={onOther}>
          {over ? "Start again" : "Use another address"}
        </Button>
      </div>
    </>
  );
}

function InviteStep({ email, onOther }) {
  return (
    <>
      <StepHeading>You need an invite</StepHeading>
      <p className="pub__lead">
        <b>{email}</b> doesn’t have an account, and this server needs an invite to make one. Ask
        your GM for an invite link.
      </p>
      <div className="row-wrap">
        <Button onClick={onOther}>Use another address</Button>
      </div>
    </>
  );
}

function ProviderStep({ email, ways, carry, onOther }) {
  const name = ways.provider_name;
  if (!ways.provider) {
    return (
      <>
        <StepHeading>This account can’t use codes yet</StepHeading>
        <p className="pub__lead">
          The account with <b>{email}</b> was made with an identity provider this server no longer
          uses. Ask this server’s administrator to set its address.
        </p>
        <div className="row-wrap">
          <Button onClick={onOther}>Use another address</Button>
        </div>
      </>
    );
  }
  return (
    <>
      <StepHeading>
        {name ? `Sign in with ${name}` : "Sign in with your identity provider"}
      </StepHeading>
      <p className="pub__lead">
        The account with <b>{email}</b> uses {name || "this server’s identity provider"}. To use
        codes too, sign in and add the address in Profile → Signing in.
      </p>
      <div className="row-wrap">
        <ProviderButton ways={ways} carry={carry} primary />
        <Button variant="ghost" onClick={onOther}>
          Use another address
        </Button>
      </div>
    </>
  );
}

export default function Login() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [step, setStep] = useState("ask");
  const [address, setAddress] = useState("");
  const [sent, setSent] = useState(null);
  const [again, setAgain] = useState(false);
  const ways = useAsync(fetchWays, { immediate: true });
  const head = step === "name" || step === "invite" ? NEW_ACCOUNT : SIGN_IN;
  useDocumentTitle(pageTitle(head));

  // Already signed in: there is nothing to draw, so it goes to Home.
  useEffect(() => {
    if (!loading && user) navigate("/dashboard", { replace: true });
  }, [user, loading, navigate]);

  // Read once, on the way in, and cleared after — see signInReason.js.
  const [reason] = useState(() => peekSignInReason(params.get("reason")));
  useEffect(() => clearSignInReason(), []);

  /* Where to go afterwards, so somebody who followed an invitation and had to
     sign in first comes straight back to it (SH-087). The server checks both
     (`_safe_next` in `routers/auth.py`), so neither is trusted here. */
  const carry = { next: params.get("next"), inviteCode: params.get("invite_code") };

  const ask = useAsync(async (to) => {
    const answer = await askForCode({
      email: to,
      next: carry.next,
      invite_code: carry.inviteCode ?? "",
    });
    setSent((was) => ({ ...answer, count: (was?.count ?? 0) + 1 }));
    setStep("code");
    return true;
  });

  const onState = ({ state, redirect }) => {
    // A full page load: everything asked before now was asked signed out.
    if (state === "signed_in") window.location.assign(redirect || "/dashboard");
    else setStep(state);
  };
  const onOther = () => {
    ask.reset();
    setSent(null);
    setAgain(true);
    setStep("ask");
  };

  if (loading || (!ways.failed && ways.status !== "done")) {
    return (
      <PublicPage footer={false}>
        <Busy>Checking whether you’re signed in…</Busy>
      </PublicPage>
    );
  }

  if (ways.failed) {
    return (
      <PublicPage head={SIGN_IN}>
        <h1>{SIGN_IN}</h1>
        <InlineError onRetry={ways.retry}>
          {whyNot(ways.error, "load this page")}
        </InlineError>
      </PublicPage>
    );
  }

  const shared = { ways: ways.result, carry, email: sent?.email, onState, onOther };
  return (
    <PublicPage head={head} className="signin">
      {step === "ask" && reason === EXPIRED && (
        <Banner kind="quiet" icon="clock" title="You were signed out">
          Your session ran out. Sign in again to pick up where you were.
        </Banner>
      )}
      {step === "ask" && reason === DELETED && (
        <Banner kind="quiet" title="Your account is gone">
          Wayside Table deleted everything of yours and kept nothing.
        </Banner>
      )}
      {step === "ask" && (
        <AskStep {...shared} address={address} setAddress={setAddress} ask={ask} again={again} />
      )}
      {step === "code" && <CodeStep {...shared} sent={sent} ask={ask} />}
      {step === "name" && <NameStep {...shared} />}
      {step === "invite" && <InviteStep {...shared} />}
      {step === "provider" && <ProviderStep {...shared} />}
    </PublicPage>
  );
}
