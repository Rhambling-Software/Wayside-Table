/**
 * useCampaignAi — whether this campaign's AI features are there, and whether
 * they can be used now (#1857).
 *
 *   on         the campaign's switch. While it is off, nothing that needs AI is
 *              drawn: no button, and no note about what is missing.
 *   writing    why what writes can't be used now, or null: `{ title, text, action }`
 *   recording  the same for recording, which needs a transcript and a summary too
 *
 * The switch comes from `GET /api/campaigns`, which the frame reads on every
 * screen, so it costs no request. The reasons are the add-on's, and a server
 * without one is never asked. With a reason, the features stay on the page,
 * greyed out, and `AiNeeds` says it.
 *
 * `on` is false until the first answer, so a feature never appears and goes
 * away again. A list that can't be read counts as on: the server refuses what
 * the switch forbids, whatever a page shows.
 */

import { useContext, useEffect, useState } from "react";
import { fetchAiNotices } from "../api/addon.js";
import { fetchCampaigns } from "../api/campaigns.js";
import { AddonNoticesContext } from "./useAddonNotices.js";

const NOTHING = { writing: null, recording: null };

/** The last answer for each campaign, so moving between its pages doesn't blink. */
const last = new Map();

export function useCampaignAi(campaignId) {
  const asks = useContext(AddonNoticesContext);
  const [found, setFound] = useState({ id: null, on: false });
  const [said, setSaid] = useState({ id: null, ...NOTHING });

  useEffect(() => {
    if (!campaignId) return undefined;
    const stop = new AbortController();
    const settle = (on) => {
      if (stop.signal.aborted) return;
      last.set(campaignId, on);
      setFound({ id: campaignId, on });
    };
    Promise.resolve(fetchCampaigns({ signal: stop.signal }))
      .then((list) => {
        const mine = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId);
        settle(mine?.ai_enabled !== false);
      })
      .catch(() => settle(true));
    return () => stop.abort();
  }, [campaignId]);

  const known = found.id === campaignId;
  const on = known ? found.on : (last.get(campaignId) ?? false);

  useEffect(() => {
    if (!asks || !on || !campaignId) return undefined;
    const stop = new AbortController();
    fetchAiNotices(campaignId, { signal: stop.signal })
      .then((answer) => setSaid({ id: campaignId, ...NOTHING, ...answer }))
      .catch(() => !stop.signal.aborted && setSaid({ id: campaignId, ...NOTHING }));
    return () => stop.abort();
  }, [asks, on, campaignId]);

  const reasons = asks && on && said.id === campaignId ? said : NOTHING;
  return { on, known, writing: reasons.writing, recording: reasons.recording };
}

const ended = (text) => (/[.!?…]$/.test(text) ? text : `${text}.`);

/** The reason as sentences: "AI features need AI credits. You have 0." */
export const reasonText = (reason) => [reason?.title, reason?.text].filter(Boolean).map(ended).join(" ");
