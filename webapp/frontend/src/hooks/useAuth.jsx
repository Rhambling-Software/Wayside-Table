import { useContext, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { fetchMe } from "../api/auth.js";
import { clearApiCache, setUnauthorizedHandler } from "../api/client.js";
import { EXPIRED, signInAddress } from "../signInReason.js";
import { AuthContext } from "./authContext.js";

const RETRY_FIRST_MS = 1000;
const RETRY_MAX_MS = 15000;

/** Only an explicit 401 means the visitor is signed out. */
const isSignedOut = (err) => err?.status === 401;

/**
 * Provides authentication state to the entire application.
 * Wraps the root of the component tree (see App.jsx).
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  // The first check of who is signed in failed for a reason other than a 401
  // and is being tried again: the wait says so, rather than "Signing you in…"
  // for as long as the server is down.
  const [retrying, setRetrying] = useState(false);
  // The session ran out on the way: `AuthGuard` can be the one that sends the
  // visitor to sign in, and has to give the same reason.
  const [expired, setExpired] = useState(false);
  const navigate = useNavigate();

  // Only a 401 from `/api/me` means "signed out". A 5xx or a dropped
  // connection means the server is struggling, not that the session is gone
  // (#1239: a backend that missed its healthchecks showed everyone as signed
  // out). So that case keeps `loading` up and retries with a growing delay,
  // rather than redirecting to the sign-in page.
  useEffect(() => {
    let cancelled = false;
    let timer = null;
    let delay = RETRY_FIRST_MS;
    const probe = () => {
      fetchMe()
        .then((me) => {
          if (cancelled) return;
          setUser(me);
          setRetrying(false);
          setLoading(false);
        })
        .catch((err) => {
          if (cancelled) return;
          if (isSignedOut(err)) {
            setUser(null);
            setRetrying(false);
            setLoading(false);
            return;
          }
          setRetrying(true);
          timer = setTimeout(probe, delay);
          delay = Math.min(delay * 2, RETRY_MAX_MS);
        });
    };
    probe();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  // Session expiry: the shared API client calls this when an authenticated
  // request comes back 401. Without it, an 8h session dying mid-use left every
  // request failing while AuthGuard happily kept rendering a dead page.
  //
  // The `/api/me` probe above opts out of this handler — it answers 401 simply
  // because nobody is logged in yet, which is not an expired session. That
  // opt-out is also what lets the sign-in page trust `?reason=expired`: only a
  // session that *was* there and is not any more arrives carrying it (SH-032).
  useEffect(() => {
    return setUnauthorizedHandler(() => {
      clearApiCache();
      setExpired(true);
      setUser(null);
      // A page's requests fail together, and the later ones can answer when
      // the visitor is already there: that must not drop the page to go back
      // to (#1760).
      if (window.location.pathname === "/login") return;
      navigate(signInAddress(window.location, EXPIRED), { replace: true });
    });
  }, [navigate]);

  // A failed refresh that is not a 401 leaves the current user as it is.
  const refreshUser = () =>
    fetchMe()
      .then(setUser)
      .catch((err) => {
        if (isSignedOut(err)) setUser(null);
      });

  return (
    <AuthContext.Provider value={{ user, loading, retrying, expired, setUser, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

/**
 * Returns the nearest AuthProvider's value.
 *
 * user    — authenticated User object, or null if not logged in
 * loading — true while the initial /api/me check is in flight
 * retrying — true while that check has failed (not a 401) and is being retried
 * expired — true once the session has run out mid-use
 * setUser — call with null to reflect a logout in UI state
 * refreshUser — read /api/me again
 */
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (ctx === null) {
    throw new Error("useAuth must be used inside an <AuthProvider>");
  }
  return ctx;
}
