import { Navigate } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import LoadingScreen from "./LoadingScreen.jsx";

/**
 * Wraps any route that requires authentication.
 * Shows a loading state while the session check is in flight,
 * then redirects to /login if the user is not authenticated.
 */
export default function AuthGuard({ children }) {
  const { user, loading } = useAuth();

  // `SH-030`: the wait before any page of your own is drawn says which wait it
  // is, rather than the same "Loading…" a page chunk shows.
  if (loading) {
    return <LoadingScreen>Signing you in…</LoadingScreen>;
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  return children;
}
