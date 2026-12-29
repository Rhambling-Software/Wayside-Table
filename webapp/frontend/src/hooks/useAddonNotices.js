/**
 * What the add-on says on one of the app's pages (#1145,
 * docs/design/add-on-seam.md, section 6): `[{ kind, title, text, action, blocks }]`.
 * Always empty on a server without one, which is never asked.
 *
 * A notice is extra. While it loads, and when it can't be read, there is none.
 */

import { createContext, useContext, useEffect, useState } from "react";
import { fetchAddonNotices } from "../api/addon.js";

/** Whether this server's add-on has notices. The frame says so, for its pages. */
export const AddonNoticesContext = createContext(false);

const NONE = [];

/** @param {string|null} place  `home`, `new-campaign`, `delete-account` or
 *  `campaign/<id>`. Nothing is asked for while it is null. */
export function useAddonNotices(place, { asks, changed } = {}) {
  const inFrame = useContext(AddonNoticesContext);
  const wanted = (asks ?? inFrame) ? place : null;
  const [said, setSaid] = useState({ place: null, notices: NONE });
  useEffect(() => {
    if (!wanted) return undefined;
    const stop = new AbortController();
    fetchAddonNotices(wanted, { signal: stop.signal })
      .then((notices) => setSaid({ place: wanted, notices }))
      .catch(() => !stop.signal.aborted && setSaid({ place: wanted, notices: NONE }));
    return () => stop.abort();
  }, [wanted, changed]);
  // Never the notices of the page before.
  return wanted && said.place === wanted ? said.notices : NONE;
}
