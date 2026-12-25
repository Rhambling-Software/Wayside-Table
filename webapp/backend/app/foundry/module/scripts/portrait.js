// A linked character's portrait, sent to Wayside Table on request (#1494).
// Contract: docs/design/foundry-members.md, "A portrait the module sends".
//
// A world behind a sign-in serves its pictures only to a signed-in browser, so
// Wayside Table's own fetch gets a login page. This browser is signed in and on
// Foundry's origin: it reads the picture and sends the bytes in one frame.
//
// One frame, never chunks: a picture that does not fit is downscaled and
// re-encoded (by the injected reader) until it does, or refused as too large.
// No Foundry globals in here: the world, the reader and the encoder are
// injected, so the tests drive every path with fakes. Never logs a name, a
// path or the bytes.

import { FRAME_BUDGET, ID_MAX } from "./members.js";

/** The decoded bytes the server accepts (base64: 60,000 characters). */
export const PORTRAIT_MAX_BYTES = 45000;
export const PORTRAIT_TYPES = Object.freeze(["image/png", "image/jpeg", "image/webp", "image/gif"]);
const TOKEN_RE = /^[A-Za-z0-9_-]{16,64}$/;
// The server's own list (foundry_members.PORTRAIT_EXTENSIONS): nothing else is read.
export const PORTRAIT_EXTENSIONS = Object.freeze([".png", ".jpg", ".jpeg", ".webp", ".gif"]);
const URL_MAX = 2048;

const bytesOf = (text) => new TextEncoder().encode(text).length;

/** Base64 of a Uint8Array, in pieces so a large array never overflows the stack. */
export function toBase64(bytes) {
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(bin);
}

/**
 * A picture path or URL as an address on *origin*, or null when it points
 * anywhere else (another host, another scheme, a data: or blob: URL).
 */
export function sameOriginUrl(img, origin) {
  if (typeof img !== "string" || !img || typeof origin !== "string") return null;
  let url;
  try { url = new URL(img, `${origin}/`); } catch { return null; }
  // A blob: URL reports the origin it was made on: only plain http(s) counts.
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (url.origin !== origin) return null;
  return url.href;
}

/**
 * The decoded path of an address on *origin* with no query or fragment, or
 * null. Two addresses are the same picture when their paths are equal: the
 * server and the browser percent-encode a few characters differently.
 */
export function picturePath(href, origin) {
  let url;
  try { url = new URL(href); } catch { return null; }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (url.origin !== origin || url.search || url.hash || url.username || url.password) return null;
  try { return decodeURIComponent(url.pathname); } catch { return null; }
}

/** Whether a path ends in one of the picture extensions. */
export function isPicturePath(path) {
  const lower = typeof path === "string" ? path.toLowerCase() : "";
  return PORTRAIT_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

/**
 * deps:
 *   getActor(id)            the Actor, or null
 *   allowed(id)             true for an actor the module listed, watches, or
 *                           Wayside Table linked: nothing else is ever sent
 *   origin()                Foundry's own origin (window.location.origin)
 *   readPortrait(url, max)  reads the server-checked address only; resolves { type, bytes: Uint8Array } that fits in
 *                           *max* bytes, { tooLarge: true }, or null
 *   send(frame)             link.send
 *   isHolder()              true while this browser holds the link
 *   log                     { debug }: never given a name or a path
 */
export function createPortraits(deps) {
  const { getActor, allowed, origin, readPortrait, send, isHolder, log } = deps;

  function reply(actor, token, reason) {
    send({ type: "event", name: "portrait_unavailable", data: { actor, token, reason } });
  }

  async function answer(actorId, token, asked, max) {
    if (!allowed(actorId)) {
      log.debug("quest-board | portrait refused: actor not linked");
      return reply(actorId, token, "not_linked");
    }
    const actor = getActor(actorId);
    const img = typeof actor?.img === "string" ? actor.img : "";
    if (!img) return reply(actorId, token, "no_image");
    const here = origin();
    const current = sameOriginUrl(img, here);
    if (!current) return reply(actorId, token, "off_origin");
    // Only the address the server checked and will record, and only while it
    // is still this actor's picture: a picture changed since is not sent.
    const askedPath = picturePath(asked, here);
    if (!askedPath) return reply(actorId, token, "off_origin");
    if (picturePath(current, here) !== askedPath) return reply(actorId, token, "changed");
    if (!isPicturePath(askedPath)) return reply(actorId, token, "not_image");
    let got;
    try { got = await readPortrait(asked, max); } catch { got = null; }
    // The link may have changed hands while the picture was read.
    if (!isHolder()) return undefined;
    if (got?.tooLarge) return reply(actorId, token, "too_large");
    if (!got || !(got.bytes instanceof Uint8Array) || got.bytes.length === 0) {
      return reply(actorId, token, "unreadable");
    }
    if (!PORTRAIT_TYPES.includes(got.type)) return reply(actorId, token, "bad_type");
    if (got.bytes.length > max) return reply(actorId, token, "too_large");
    const frame = {
      type: "event",
      name: "portrait",
      data: { actor: actorId, token, url: asked, type: got.type, data: toBase64(got.bytes) },
    };
    if (bytesOf(JSON.stringify(frame)) > FRAME_BUDGET) return reply(actorId, token, "too_large");
    send(frame);
    return undefined;
  }

  return {
    /**
     * The server's `portrait` request: false when it is not one, otherwise a
     * promise that settles once the answer (a picture or a refusal) is sent.
     * A malformed request is dropped without an answer.
     */
    request(frame) {
      if (frame?.name !== "portrait") return false;
      const { actor, token, url } = frame;
      if (
        typeof actor !== "string" || !actor || actor.length > ID_MAX
        || typeof token !== "string" || !TOKEN_RE.test(token)
        || typeof url !== "string" || !url || url.length > URL_MAX
      ) {
        log.debug("quest-board | portrait request refused: bad request");
        return Promise.resolve();
      }
      if (!isHolder()) return Promise.resolve();
      const asked = Number.isInteger(frame.max_bytes) && frame.max_bytes > 0 ? frame.max_bytes : PORTRAIT_MAX_BYTES;
      return answer(actor, token, url, Math.min(asked, PORTRAIT_MAX_BYTES)).catch(() => {
        log.debug("quest-board | portrait could not be sent");
      });
    },
  };
}

// Widest side of a downscaled portrait, tried largest first.
const SIDES = [768, 512, 384, 256];
const QUALITIES = [0.85, 0.7];

/**
 * The browser's reader: fetches *url* with the signed-in session (same origin
 * only), sends an allowed picture that already fits as it is, and otherwise
 * draws it smaller and re-encodes it as WebP until it fits. Not run under
 * `node --test`: it needs a browser's fetch, createImageBitmap and a canvas.
 */
export async function readPortraitInBrowser(url, max) {
  const res = await fetch(url, { credentials: "same-origin", redirect: "error" });
  if (!res.ok) return null;
  const blob = await res.blob();
  const type = (blob.type || "").split(";")[0].trim().toLowerCase();
  if (!type.startsWith("image/") || type === "image/svg+xml") return null;
  if (PORTRAIT_TYPES.includes(type) && blob.size <= max) {
    return { type, bytes: new Uint8Array(await blob.arrayBuffer()) };
  }
  let bitmap;
  try { bitmap = await createImageBitmap(blob); } catch { return null; }
  try {
    for (const side of SIDES) {
      const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
      const w = Math.max(1, Math.round(bitmap.width * scale));
      const h = Math.max(1, Math.round(bitmap.height * scale));
      const canvas = new OffscreenCanvas(w, h);
      canvas.getContext("2d").drawImage(bitmap, 0, 0, w, h);
      for (const quality of QUALITIES) {
        const out = await canvas.convertToBlob({ type: "image/webp", quality });
        if (out.type === "image/webp" && out.size <= max) {
          return { type: "image/webp", bytes: new Uint8Array(await out.arrayBuffer()) };
        }
      }
    }
  } finally {
    bitmap.close?.();
  }
  return { tooLarge: true };
}
