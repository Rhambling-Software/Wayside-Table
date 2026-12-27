/**
 * Where a "Sign in" button leads (#1148).
 *
 * A server with only an identity provider goes straight there, in one click
 * (#1550, D397). Every other server has a choice to offer, so it goes to the
 * sign-in page, which is also the answer until the server has said which it is.
 *
 * Spread onto a `Button`: `<Button {...useSignInLink("/join/abc")}>`.
 */

import { useEffect, useState } from "react";
import { fetchWays } from "../api/auth.js";

/** `/auth/login` or `/login`, carrying where to go afterwards. */
export function withNext(path, { next, inviteCode, again } = {}) {
  const query = new URLSearchParams();
  if (next) query.set("next", next);
  if (inviteCode) query.set("invite_code", inviteCode);
  if (again) query.set("again", "true"); // the provider checks who it is again
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

export function useSignInLink(next) {
  const [providerOnly, setProviderOnly] = useState(false);
  useEffect(() => {
    let here = true;
    fetchWays()
      .then((ways) => here && setProviderOnly(ways.provider && !ways.email))
      .catch(() => {});
    return () => {
      here = false;
    };
  }, []);
  // `external`: `/auth/login` is the server's, not a route.
  return providerOnly
    ? { href: withNext("/auth/login", { next }), rel: "external" }
    : { href: withNext("/login", { next }) };
}
