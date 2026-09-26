/**
 * How many things wait in Table rules & safety, for the count beside its
 * Contents entry (IS-212; lane 7, #733).
 *
 * **A GM's only.** A player sees neither the queue nor its size (#121), and
 * the server answers them 403 — so a player is never asked, and the answer is
 * null for them whatever happens.
 *
 * Read on every navigation, and after every write to the queue (a GM adding or
 * dismissing one, or anybody sending one in this tab), the same two triggers
 * as the frame's other counts. A failure is no count, never a banner.
 *
 * `GET …/safety/waiting` is a number and nothing else. The Discussions entry's
 * count comes from `…/talk-counts`, which carries this same number for a GM;
 * whoever lands second may fold the two reads into one.
 */

import { useEffect, useState } from "react";
import { onApiWrite } from "../api/client.js";
import { changesSafetyWaiting, fetchSafetyWaiting } from "../api/safety.js";

export function useSafetyWaiting(campaignId, gm, pathname) {
  const [state, setState] = useState({ id: null, n: null });
  const [writes, setWrites] = useState(0);

  useEffect(
    () =>
      onApiWrite(({ path }) => {
        if (changesSafetyWaiting(path)) setWrites((n) => n + 1);
      }),
    [],
  );

  useEffect(() => {
    if (!campaignId || !gm) return undefined;
    const ctrl = new AbortController();
    fetchSafetyWaiting(campaignId, { signal: ctrl.signal })
      .then((d) => setState({ id: campaignId, n: Number(d?.waiting) || 0 }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId, gm, pathname, writes]);

  return gm && state.id === campaignId ? state.n : null;
}
