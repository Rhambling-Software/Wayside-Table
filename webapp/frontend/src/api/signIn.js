/**
 * Profile → Signing in (#1148, part 2): the address, confirming that it's you,
 * and signing out everywhere. Signing in itself is `api/auth.js`.
 */

import { request } from "./client.js";

const send = (path, data, options = {}) =>
  request(path, { method: "POST", body: JSON.stringify(data ?? {}), ...options });

/** `{ email, confirmed_at, provider, provider_used_at }`. */
export const fetchHowISignIn = (options = {}) => request("/auth/address", options);

/** Email a code to the account's own address. `{ email, in_log }`. */
export const askToConfirm = () => send("/auth/confirm/code");
export const confirmItsMe = (code) =>
  send("/auth/confirm", { code }, { responseType: "none" });

/** Email a code to the address to sign in with from now on. */
export const askForNewAddress = (email) => send("/auth/address/code", { email });
/** Use it. Answers what `fetchHowISignIn` does. */
export const takeNewAddress = (code) => send("/auth/address", { code });

/** `{ email }`: the address a link puts back. Changes nothing. */
export const lookAtRestoreLink = (token) =>
  send("/auth/address/restore?look=true", { token }, { handleUnauthorized: false });
export const restoreAddress = (token) =>
  send("/auth/address/restore", { token }, { handleUnauthorized: false });

/** End every session, this one too. `{ redirect }`. */
export const signOutEverywhere = () => send("/auth/sign-out-everywhere");

/** Admin: give someone who has lost their email a new address. */
export const setSignInAddress = (userId, email) =>
  request(`/api/admin/users/${userId}/sign-in-address`, {
    method: "PUT",
    body: JSON.stringify({ email }),
  });
