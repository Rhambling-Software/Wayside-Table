import { createContext, useContext, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { fetchMe } from "../api/auth.js";
import { clearApiCache, setUnauthorizedHandler } from "../api/client.js";

const AuthContext = createContext(null);

/**
 * Provides authentication state to the entire application.
 * Wraps the root of the component tree (see App.jsx).
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    fetchMe()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  // Session expiry: the shared API client calls this when an authenticated
  // request comes back 401. Without it, an 8h session dying mid-use left every
  // request failing while AuthGuard happily kept rendering a dead page.
  //
  // The `/api/me` probe above opts out of this handler — it answers 401 simply
  // because nobody is logged in yet, which is not an expired session.
  useEffect(() => {
    return setUnauthorizedHandler(() => {
      clearApiCache();
      setUser(null);
      navigate("/login", { replace: true });
    });
  }, [navigate]);

  const refreshUser = () =>
    fetchMe()
      .then(setUser)
      .catch(() => setUser(null));

  return (
    <AuthContext.Provider value={{ user, loading, setUser, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

/**
 * Returns { user, loading, setUser } from the nearest AuthProvider.
 *
 * user    — authenticated User object, or null if not logged in
 * loading — true while the initial /api/me check is in flight
 * setUser — call with null to reflect a logout in UI state
 */
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (ctx === null) {
    throw new Error("useAuth must be used inside an <AuthProvider>");
  }
  return ctx;
}
