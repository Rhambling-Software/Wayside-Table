/**
 * The line of the night (#1191): the one highlight marked as the best of a
 * session, chosen by the GM or voted by the table (a campaign setting).
 *
 * This file is what the two readers of a session's highlights share: the state
 * the server describes (`GET …/line-of-the-night`), the words, and the one
 * small mark. The GM's Review tab and everybody's Read tab each draw their own
 * controls from it.
 *
 * What a viewer may know is the server's call: counts and the winner are
 * hidden until a vote closes, for everyone, and `needs_gm_pick` is the GM's
 * alone. This only draws what comes back.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Chip, Icon, useAsync } from "../../ui/index.js";
import { fetchLineOfTheNight } from "../../api/highlights.js";
import { formatSessionTime } from "../../utils/datetime.js";

export const LINE_OF_THE_NIGHT = "Line of the night";

/** A short quote of a highlight, for a control's name. */
export const shortOf = (text) => {
  const t = String(text ?? "").trim();
  return t.length > 60 ? `${t.slice(0, 57).trimEnd()}…` : t;
};

/** "Tue, Oct 20, 2026, 7:00 PM CDT" — the reader's own zone, with its name (D17). */
export const closesText = (iso) => (iso ? formatSessionTime(iso, undefined) : "");

/** "1 vote", "3 votes". */
export const votesText = (n) => `${n} ${n === 1 ? "vote" : "votes"}`;

/**
 * The session's line-of-the-night state, kept across the actions that change
 * it. `act(fn)` runs a write that answers with the new state and keeps it; a
 * write that fails leaves the old state and says so in `failed`.
 */
export function useLineOfTheNight(sessionId) {
  const [lotn, setLotn] = useState(null);
  const [failed, setFailed] = useState(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const read = useAsync(fetchLineOfTheNight);
  const { run } = read;
  useEffect(() => {
    if (!sessionId) return;
    run(sessionId).then((v) => {
      if (v && alive.current) setLotn(v);
    });
  }, [sessionId, run]);

  const write = useAsync(async (fn) => {
    setFailed(false);
    try {
      const next = await fn();
      if (next && alive.current) setLotn(next);
      return next;
    } catch (e) {
      if (alive.current) setFailed(true);
      throw e;
    }
  });
  const act = useCallback((fn) => write.run(fn), [write]);
  return { lotn, busy: write.busy, failed, act };
}

/** The mark: a small label on the line that won. `votes` shows once it is known. */
export function BestMark({ votes }) {
  return (
    <Chip kind="on" className="hl__best">
      <Icon name="good" /> {LINE_OF_THE_NIGHT}
      {typeof votes === "number" && votes > 0 && <span className="hl__votes">· {votesText(votes)}</span>}
    </Chip>
  );
}

/** The best one first, the rest in the order they came. */
export function bestFirst(items, bestId) {
  if (!bestId) return items;
  const at = items.findIndex((h) => h.id === bestId);
  if (at <= 0) return items;
  return [items[at], ...items.slice(0, at), ...items.slice(at + 1)];
}
