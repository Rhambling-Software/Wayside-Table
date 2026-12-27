/**
 * Passkeys (#1148, part 3). Each step asks the server for options first, which
 * the browser needs to make or use one (`src/passkeys.js`).
 */

import { request } from "./client.js";
import { makePasskey, readPasskey } from "../passkeys.js";

const send = (path, data, options = {}) =>
  request(path, { method: "POST", body: JSON.stringify(data ?? {}), ...options });
const signedOut = { handleUnauthorized: false };

/** `[{ id, name, created_at, last_used_at }]`. */
export const fetchPasskeys = (options = {}) => request("/auth/passkeys", options);

/** Make one on this device and add it to the account. */
export async function addPasskey(name) {
  const credential = await makePasskey(await send("/auth/passkeys/options"));
  return send("/auth/passkeys", { credential, name });
}
export const renamePasskey = (id, name) =>
  request(`/auth/passkeys/${id}`, { method: "PATCH", body: JSON.stringify({ name }) });
export const removePasskey = (id) =>
  request(`/auth/passkeys/${id}`, { method: "DELETE", responseType: "none" });

/** The offer after signing in was shown. It is made once. */
export const notePasskeyOffered = () =>
  send("/auth/passkeys/offered", {}, { responseType: "none" });

/** Sign in. Answers what `checkCode` does. `how` is `readPasskey`'s. */
export async function signInWithPasskey(next, how) {
  const options = await send("/auth/passkey/options", {}, signedOut);
  const credential = await readPasskey(options, how);
  return send("/auth/passkey/check", { credential, next }, signedOut);
}

/** Confirm that it's you. */
export async function confirmWithPasskey() {
  const credential = await readPasskey(await send("/auth/confirm/passkey/options"));
  await send("/auth/confirm/passkey", { credential }, { responseType: "none" });
}
