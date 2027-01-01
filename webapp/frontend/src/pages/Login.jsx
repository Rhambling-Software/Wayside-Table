/**
 * Sign in: a page behind the front door (PUB-1; D62, IS-386, D421).
 *
 * What it offers is the server's choice (`/auth/ways`): a code by email
 * or a passkey, the operator's identity provider, or both. Wayside Table keeps no passwords.
 *
 * The steps, as drawn in lane1d.html:
 *
 *   ask       the address to email a code to, or the provider's button
 *   code      the code. Out of tries or expired, it can only ask for another
 *   name      the right code, and no account yet: the name other people see
 *   invite    the same, on a server that needs an invite for a new account
 *   provider  the account with this address is signed in to another way
 *   offer     signed in with a code for the first time here: add a passkey?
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
import { CodeEntry, Landing, NotSent, askTrouble, said } from "../components/CodeEntry.jsx";
import { PublicPage } from "../shell/PublicPage.jsx";
import { askForCode, checkCode, fetchWays, makeAccount } from "../api/auth.js";
import { ApiError } from "../api/client.js";
import { addPasskey, notePasskeyOffered, signInWithPasskey } from "../api/passkeys.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { withNext } from "../hooks/useSignInLink.js";
import { canOfferInField, canUsePasskeys, deviceHoldsPasskeys, deviceName, whyNoPasskey } from "../passkeys.js";
import { DELETED, EXPIRED, clearSignInReason, peekSignInReason } from "../signInReason.js";
import { whyNot } from "../utils/plainError.js";
import { SIGN_IN, pageTitle } from "../vocabulary.js";
import "./Login.css";

const NEW_ACCOUNT = "New account";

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

/**
 * What making an account agrees to, on a server with terms of its own (#1871).
 * In a new tab: leaving this page would lose the step somebody is on.
 */
function Agreement({ ways, children }) {
  if (!ways.terms_url) return null;
  const away = { target: "_blank", rel: "noopener noreferrer" };
  return (
    <p className="pub__small">
      {children} you agree to this server’s{" "}
      <a href={ways.terms_url} {...away}>
        terms
      </a>
      . Read its{" "}
      <a href={ways.privacy_url || "/privacy"} {...away}>
        privacy policy
      </a>{" "}
      too.
    </p>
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

/**
 * Signing in with a passkey: from its button, and from the address box, where
 * browsers that can offer the ones they have. Only one request to the browser
 * can be open, so the button's stops the box's.
 */
function usePasskey({ on, next, onState }) {
  const [round, setRound] = useState(0);
  const inField = useRef(null);
  const latest = useRef(onState);
  useEffect(() => {
    latest.current = onState;
  });
  const use = useAsync(async (how) => {
    if (how?.refused) throw how.refused;
    const answer = await signInWithPasskey(next, how);
    latest.current(answer);
    return true;
  });
  const { run } = use;

  useEffect(() => {
    if (!on) return undefined;
    const stop = new AbortController();
    inField.current = stop;
    canOfferInField()
      .then((can) => can && !stop.signal.aborted && signInWithPasskey(next, { signal: stop.signal, inField: true }))
      .then((answer) => answer && latest.current(answer))
      .catch((error) => {
        // Closed, replaced or never offered: nobody asked for anything. The
        // server's refusal is of a passkey somebody picked.
        if (error instanceof ApiError && error.status === 400) run({ refused: error });
      });
    // The server forgets what the box is waiting with after 10 minutes.
    const renew = setTimeout(() => setRound((n) => n + 1), 9 * 60 * 1000);
    return () => {
      clearTimeout(renew);
      stop.abort();
    };
  }, [on, next, round, run]);

  return {
    ...use,
    start: async () => {
      inField.current?.abort();
      // Then the box can offer them again.
      if (!(await run())) setRound((n) => n + 1);
    },
  };
}

/** The server's reasons are worth saying. The browser's are "it didn't happen". */
function PasskeyTrouble({ error }) {
  if (error instanceof ApiError && error.status !== 400) {
    return <InlineError>{said(error, "sign you in")}</InlineError>;
  }
  return (
    <Banner kind="warn" title="The passkey didn’t sign you in">
      Try again, or use a code.
    </Banner>
  );
}

function AskStep({ ways, carry, address, setAddress, ask, again, onState }) {
  const { onField, notSent, other } = askTrouble(ask);
  const [usable] = useState(() => Boolean(ways.passkeys) && canUsePasskeys());
  const passkey = usePasskey({ on: usable, next: carry.next, onState });
  return (
    <>
      {notSent && <NotSent />}
      {passkey.failed && <PasskeyTrouble error={passkey.error} />}
      <h1>{SIGN_IN}</h1>
      {ways.email && (
        <Form noValidate onSubmit={() => ask.run(address)}>
          <Landing on={again}>
            <Field
              label="Email address"
              type="email"
              autoComplete={usable ? "email webauthn" : "email"}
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
      {ways.email && (usable || ways.provider) && <div className="signin__or">or</div>}
      {usable && (
        <Button busy={passkey.busy} onClick={passkey.start}>
          Use a passkey
        </Button>
      )}
      {ways.provider && <ProviderButton ways={ways} carry={carry} primary={!ways.email} />}
      {ways.email && <p className="pub__small">To make an account, ask for a code.</p>}
      {ways.provider && <Agreement ways={ways}>Signing in for the first time makes your account, and</Agreement>}
    </>
  );
}

function CodeStep({ sent, ask, onState, onOther }) {
  return (
    <CodeEntry
      heading={<h1>Enter your code</h1>}
      sent={sent}
      ask={ask}
      onCode={async (code) => onState(await checkCode(code))}
      label={SIGN_IN}
      busyLabel="Signing in…"
      onOther={onOther}
    />
  );
}

function NameStep({ email, ways, onState, onOther }) {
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
        {!over && <Agreement ways={ways}>By making an account,</Agreement>}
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

function PausedStep({ email, onOther }) {
  return (
    <>
      <StepHeading>New accounts are paused</StepHeading>
      <p className="pub__lead">
        <b>{email}</b> doesn’t have an account, and this Wayside Table isn’t taking new ones right
        now. If a GM sent you an invite link, open it and sign in from there. If not, try again
        later.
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

/** Once for each account, on a device that can hold one. */
function OfferStep({ redirect }) {
  const leave = () => window.location.assign(redirect);
  const add = useAsync(async () => {
    await addPasskey(deviceName());
    leave();
    return true;
  });
  useEffect(() => {
    notePasskeyOffered().catch(() => {}); // then it is offered once more
  }, []);
  return (
    <>
      <StepHeading>Add a passkey</StepHeading>
      <p className="pub__lead">
        Sign in with this device’s fingerprint, face or PIN instead of a code.
      </p>
      {add.failed && (
        <InlineError>{whyNoPasskey(add.error) ?? said(add.error, "add the passkey")}</InlineError>
      )}
      <div className="row-wrap">
        <Button variant="primary" busy={add.busy} onClick={() => add.run()}>
          {add.busy ? "Adding…" : "Add a passkey"}
        </Button>
        <Button variant="ghost" disabled={add.busy} onClick={leave}>
          Not now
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
  const [landing, setLanding] = useState(null);
  const ways = useAsync(fetchWays, { immediate: true });
  const head = ["name", "invite", "paused"].includes(step) ? NEW_ACCOUNT : SIGN_IN;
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

  const onState = async ({ state, redirect, offer_passkey: offer }) => {
    if (state !== "signed_in") return setStep(state);
    const to = redirect || "/dashboard";
    if (offer && (await deviceHoldsPasskeys())) {
      setLanding(to);
      return setStep("offer");
    }
    // A full page load: everything asked before now was asked signed out.
    return window.location.assign(to);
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
      {step === "offer" && <OfferStep redirect={landing} />}
      {step === "invite" && <InviteStep {...shared} />}
      {step === "paused" && <PausedStep {...shared} />}
      {step === "provider" && <ProviderStep {...shared} />}
    </PublicPage>
  );
}
