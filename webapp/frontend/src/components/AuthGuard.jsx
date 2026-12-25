import { Navigate, useLocation } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { EXPIRED, signInAddress } from "../signInReason.js";
import LoadingScreen from "./LoadingScreen.jsx";

/**
 * Wraps any route that requires authentication.
 * Shows a loading state while the session check is in flight,
 * then redirects to /login if the user is not authenticated, with this page as
 * the one to come back to (#1760).
 */
export default function AuthGuard({ children }) {
  const { user, loading, retrying, expired } = useAuth();
  const here = useLocation();

  // `SH-030`: the wait before any page of your own is drawn says which wait it
  // is, rather than the same "Loading…" a page chunk shows. When the server
  // could not be reached it says that instead, and keeps trying (#1239): a
  // server error is not a sign-out.
  if (loading) {
    return (
      <LoadingScreen>{retrying ? "Wayside Table can’t reach its server. Trying again…" : "Signing you in…"}</LoadingScreen>
    );
  }

  if (!user) {
    return <Navigate to={signInAddress(here, expired ? EXPIRED : null)} replace />;
  }

  return children;
}
