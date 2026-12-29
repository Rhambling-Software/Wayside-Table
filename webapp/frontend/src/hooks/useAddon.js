/**
 * The add-on's pages (#1143). `NONE` until the server has answered, when it
 * can't be reached, and on every server without an add-on, so nothing about
 * add-ons is drawn there.
 */

import { useEffect, useState } from "react";
import { fetchAddon } from "../api/addon.js";

const NONE = { pages: [], script: null, style: null, notices: false };

export const addonHref = (page) => `/addon/${page.path}`;

/** The page an address belongs to: its first step after `/addon/`. */
export const addonPageAt = (pages, pathname) =>
  pages.find((page) => pathname === addonHref(page) || pathname.startsWith(`${addonHref(page)}/`)) ?? null;

/** `{ pages, script, style, ready }`. `ready` once the server has answered. */
export function useAddon() {
  const [addon, setAddon] = useState({ ...NONE, ready: false });
  useEffect(() => {
    const stop = new AbortController();
    fetchAddon({ signal: stop.signal })
      .then((answer) => setAddon({ ...NONE, ...answer, ready: true }))
      .catch(() => !stop.signal.aborted && setAddon({ ...NONE, ready: true }));
    return () => stop.abort();
  }, []);
  return addon;
}
