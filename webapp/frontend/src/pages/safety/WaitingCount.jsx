/**
 * Table mode's quiet count, on the GM's face (T4(a); IS-205's GM door; lane 7,
 * #733).
 *
 * The drawing gave the GM's aside a "Flag something quietly" button, which
 * would have flagged to the GM herself. In its place: "2 waiting in Table
 * rules & safety" — a number and nothing else, no text, kind or day — from
 * `GET …/safety/waiting`, asked on a slow poll while the tab is visible so a
 * flag sent from a player's screen during the session is heard during it.
 * Table mode has no bell and no Contents, so without this it would sit unseen
 * until afterwards. Nothing at all when none wait.
 *
 * The link opens the page in a new tab, as Players' view does: following it
 * must not take the GM off the board mid-scene.
 */

import { useCallback, useState } from "react";
import { Icon } from "../../ui/index.js";
import { fetchSafetyWaiting } from "../../api/safety.js";
import { usePoll } from "../../shell/usePoll.js";
import { TABLE_RULES } from "../../vocabulary.js";
import "./doors.css";

export const WAITING_EVERY = 20_000;

/** How many wait, for a GM; 0 until it answers, and 0 when it cannot. */
export function useWaitingCount(campaignId) {
  const [state, setState] = useState({ id: null, n: 0 });
  const ask = useCallback(() => {
    if (!campaignId) return;
    fetchSafetyWaiting(campaignId)
      .then((d) => setState({ id: campaignId, n: Number(d?.waiting) || 0 }))
      .catch(() => {});
  }, [campaignId]);
  usePoll(ask, WAITING_EVERY, { on: Boolean(campaignId) });
  return state.id === campaignId ? state.n : 0;
}

export function WaitingCount({ campaignId, count }) {
  if (!count) return null;
  return (
    <p className="qb-waiting" role="status">
      <Icon name="safety" />
      <a href={`/campaigns/${campaignId}/safety`} target="_blank" rel="noopener">
        {count} waiting in {TABLE_RULES}
        <span aria-hidden="true"> ↗</span>
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
    </p>
  );
}
