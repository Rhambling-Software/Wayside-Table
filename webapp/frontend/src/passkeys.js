/**
 * Passkeys in the browser (#1148, D421): making one, using one, and what this
 * device is called. The server's half is `routers/passkeys.py`; it sends and
 * takes base64url text where the browser wants bytes.
 */

const bytes = (text) =>
  Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

const text = (buffer) =>
  btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

const named = (list) => list?.map((one) => ({ ...one, id: bytes(one.id) }));

/** Browsers have none without HTTPS (or localhost). */
export const canUsePasskeys = () =>
  Boolean(window.isSecureContext && window.PublicKeyCredential && navigator.credentials?.get);

/** Whether this device itself can hold one, behind its own lock. */
export async function deviceHoldsPasskeys() {
  if (!canUsePasskeys()) return false;
  try {
    return await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
  } catch {
    return false;
  }
}

/** Whether the browser can offer one in the address box. */
export async function canOfferInField() {
  if (!canUsePasskeys()) return false;
  try {
    return Boolean(await window.PublicKeyCredential.isConditionalMediationAvailable?.());
  } catch {
    return false;
  }
}

function forServer(credential, fields) {
  const response = {};
  for (const field of fields) {
    if (credential.response[field]) response[field] = text(credential.response[field]);
  }
  return { id: credential.id, rawId: text(credential.rawId), type: credential.type, response };
}

/** Ask the device to make one. Rejects when the person cancels. */
export async function makePasskey(options) {
  const credential = await navigator.credentials.create({
    publicKey: {
      ...options,
      challenge: bytes(options.challenge),
      user: { ...options.user, id: bytes(options.user.id) },
      excludeCredentials: named(options.excludeCredentials),
    },
  });
  return forServer(credential, ["clientDataJSON", "attestationObject"]);
}

/** Ask for one. `inField` waits for the person to pick it in the address box. */
export async function readPasskey(options, { signal, inField = false } = {}) {
  const credential = await navigator.credentials.get({
    publicKey: {
      ...options,
      challenge: bytes(options.challenge),
      allowCredentials: named(options.allowCredentials),
    },
    signal,
    ...(inField ? { mediation: "conditional" } : {}),
  });
  return forServer(credential, ["clientDataJSON", "authenticatorData", "signature", "userHandle"]);
}

/** Why the browser made none, in our words. Null for an error of the server's. */
export function whyNoPasskey(error) {
  if (error?.name === "InvalidStateError") return "This device already has a passkey for your account.";
  if (error instanceof DOMException) return "The passkey wasn’t added. Try again.";
  return null;
}

const KINDS = [
  [/iPhone/, "iPhone"],
  [/iPad/, "iPad"],
  [/Android/, "Android device"],
  [/CrOS/, "Chromebook"],
  [/Windows/, "Windows computer"],
  [/Macintosh/, "Mac"],
  [/Linux/, "Linux computer"],
];

/** A name to start with, not one of `taken`: "Mac", then "Mac 2". */
export function deviceName(taken = []) {
  const agent = navigator.userAgent;
  let kind = KINDS.find(([pattern]) => pattern.test(agent))?.[1] ?? "Passkey";
  // An iPad says it is a Mac. No Mac has a touchscreen.
  if (kind === "Mac" && navigator.maxTouchPoints > 1) kind = "iPad";
  let name = kind;
  for (let n = 2; taken.includes(name); n += 1) name = `${kind} ${n}`;
  return name;
}
