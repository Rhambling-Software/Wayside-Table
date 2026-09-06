/**
 * Login — the whole of what a logged-out visitor is told (#390).
 *
 * It used to say three things: "Quest Board", "TTRPG session scheduling", and
 * "Sign in with SSO". The first is a name, the second undersells the product by
 * about four fifths, and the third is jargon that names the *mechanism* rather
 * than the act. Somebody following an invite link, or arriving because their GM
 * said "sign up here", had nothing to read.
 *
 * So: a tagline that names the real scope, a plain "Sign in", and links to the
 * two end-user guides — which are public routes precisely so this page can
 * point at them.
 */

import { useEffect } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";

export default function Login() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();

  // If already authenticated, skip login
  useEffect(() => {
    if (!loading && user) {
      navigate("/dashboard", { replace: true });
    }
  }, [user, loading, navigate]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <p className="text-gray-600 dark:text-gray-400">Loading…</p>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 px-4">
      <div className="w-full max-w-sm rounded-2xl bg-gray-50 dark:bg-gray-900 p-8 shadow-xl">
        <h1 className="mb-2 text-center text-3xl font-bold text-gray-900 dark:text-white">
          Quest Board
        </h1>
        <p className="mb-8 text-center text-sm text-gray-600 dark:text-gray-400">
          Scheduling, recording and summaries, and a campaign wiki — for one
          tabletop group and its Discord server.
        </p>

        <a
          href="/auth/login"
          className="block w-full rounded-lg bg-indigo-600 px-4 py-2 text-center font-semibold text-white transition hover:bg-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-400"
        >
          Sign in
        </a>

        <p className="mt-6 text-center text-xs text-gray-500 dark:text-gray-500">
          New here?{" "}
          <Link to="/help/player" className="text-indigo-500 hover:underline">
            Joining a campaign
          </Link>
          {" · "}
          <Link to="/help/gm" className="text-indigo-500 hover:underline">
            Running your first campaign
          </Link>
        </p>
      </div>
    </div>
  );
}
