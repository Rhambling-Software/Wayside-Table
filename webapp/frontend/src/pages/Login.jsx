/**
 * Sign in — a page behind the front door (PUB-1; D62, IS-386).
 *
 * One button, because signing in happens somewhere else: the provider's, and
 * Quest Board never sees the password. What the page adds is the reason you
 * are here.
 *
 *   SH-074  Checking, while the session probe is in flight — and no footer,
 *           because a list of links under a spinner is furniture
 *   SH-032  Your session ran out, where today it is silent and reads as a
 *           first visit
 *   SH-152  the goodbye after deleting your account — the last thing it sees
 *   SH-073  already signed in: it goes to Home before it paints
 *
 * The tagline that used to be here has moved to the front door (D62): this
 * page is reached by people who already know what they are signing in to, and
 * anybody who does not starts at `/`.
 */

import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { Banner, Busy, Button } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { DELETED, EXPIRED, clearSignInReason, peekSignInReason } from "../signInReason.js";
import { SIGN_IN, pageTitle } from "../vocabulary.js";

export default function Login() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  useDocumentTitle(pageTitle(SIGN_IN));

  // Already signed in: there is nothing to draw, so it goes to Home.
  useEffect(() => {
    if (!loading && user) navigate("/dashboard", { replace: true });
  }, [user, loading, navigate]);

  // Read once, on the way in, and cleared after — see signInReason.js.
  const [reason] = useState(() => peekSignInReason(params.get("reason")));
  useEffect(() => clearSignInReason(), []);

  /* A `?next=` handed to this page rides along to the provider, so somebody
     who followed an invitation and had to sign in first comes straight back
     to it (SH-087). What is actually honoured is the backend's allowlist —
     `_safe_next` in `routers/auth.py` — so an address it does not recognise
     is dropped there rather than trusted here. */
  const next = params.get("next");
  const signInHref = next ? `/auth/login?next=${encodeURIComponent(next)}` : "/auth/login";

  if (loading) {
    return (
      <PublicPage footer={false}>
        <Busy>Checking whether you are signed in…</Busy>
      </PublicPage>
    );
  }

  return (
    <PublicPage head={SIGN_IN}>
      {reason === EXPIRED && (
        <Banner kind="quiet" icon="clock" title="You were signed out">
          Your session ran out. Sign in again and you will come back to where you were.
        </Banner>
      )}
      {reason === DELETED && (
        <Banner kind="quiet" title="Your account is gone">
          Everything of yours has been deleted. Nothing is kept.
        </Banner>
      )}

      <h1>{SIGN_IN}</h1>
      <p className="pub__lead">
        Signing in happens with the account you use for Discord or your provider; Quest Board
        never sees your password.
      </p>
      <div className="row-wrap">
        {/* The server's, not a route: it leaves for the provider. */}
        <Button variant="primary" href={signInHref} rel="external">
          {SIGN_IN}
        </Button>
      </div>
      <p className="pub__small">
        New here? Start at <a href="/">the front door</a>, or read{" "}
        <a href="/help/player">joining a campaign</a>.
      </p>
    </PublicPage>
  );
}
