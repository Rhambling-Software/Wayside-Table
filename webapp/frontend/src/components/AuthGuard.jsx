import { Navigate } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import LoadingScreen from "./LoadingScreen.jsx";

/**
 * Wraps any route that requires authentication.
 * Shows a loading state while the session check is in flight,
 * then redirects to /login if the user is not authenticated.
 */
export default function AuthGuard({ children }) {
  const { user, loading, retrying } = useAuth();

  // `SH-030`: the wait before any page of your own is drawn says which wait it
  // is, rather than the same "Loading…" a page chunk shows. When the server
  // could not be reached it says that instead, and keeps trying (#1239): a
  // server error is not a sign-out.
  if (loading) {
    return (
      <LoadingScreen>{retrying ? "Quest Board can’t reach its server just now. Trying again…" : "Signing you in…"}</LoadingScreen>
    );
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return children;
}
