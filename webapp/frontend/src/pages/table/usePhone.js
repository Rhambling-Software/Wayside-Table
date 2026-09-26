/**
 * Whether the GM's table is on a phone (D34): the width the kit's container
 * query draws the phone form at (`@container app (max-width: 640px)`).
 *
 * The kit switches *styles* on the container, never on a prop. The GM's phone
 * face is not a restyle, though — it is a different set of things, with no
 * board at all — and drawing both and hiding one would put every control on
 * the page twice for anything that does not read CSS. Table mode's `.app` is
 * the whole viewport, so the viewport's width is the container's.
 */

import { useSyncExternalStore } from "react";

export const PHONE_QUERY = "(max-width: 640px)";

const media = () => (typeof window !== "undefined" && typeof window.matchMedia === "function" ? window.matchMedia(PHONE_QUERY) : null);

function subscribe(onChange) {
  const mq = media();
  if (!mq) return () => {};
  if (mq.addEventListener) {
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }
  mq.addListener?.(onChange);
  return () => mq.removeListener?.(onChange);
}

const phone = () => Boolean(media()?.matches);

export function usePhone() {
  return useSyncExternalStore(subscribe, phone, () => false);
}
