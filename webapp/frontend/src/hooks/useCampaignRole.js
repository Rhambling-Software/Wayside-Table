/**
 * useIsGm — whether the reader runs this campaign (lane 3, #729).
 *
 * Three of the redesign's campaign pages need the answer before they can draw:
 * Highlights says where lines come from only to the person who can add them,
 * Storyline's "no story yet" has a GM wording and a player one, and Analytics
 * hides the share panel and the whole-table view from a player (D14). None of
 * them has a reason to read the member list, which is what the old pages did —
 * a request per page for one word.
 *
 * So the answer comes from `GET /api/campaigns`, whose rows carry `my_role`.
 * That is the read the frame itself makes on every screen
 * (`shell/AppFrame.jsx`), and the shared client de-dupes identical GETs for
 * fifteen seconds — so on a page rendered inside the frame this costs nothing
 * on the wire. Reading the same field as the Contents also means a page and
 * the rail beside it can never disagree about who is looking.
 *
 * `known` is not `!gm`: until the list answers, nobody is a GM *and* nobody is
 * known not to be, and a page that draws the player's words in the gap would
 * flicker them away.
 *
 * `failed` is the third state (#1722): the list could not be read, so `known`
 * will stay false until `retry` is called. A page that only adds GM controls
 * can ignore it and draw without them. A page that waits for `known` before it
 * draws anything must not, or it says "Loading…" for good: it shows its own
 * "didn’t load" banner, and Try again calls `retry`.
 */

import { useCallback, useEffect, useState } from "react";
import { fetchCampaigns } from "../api/campaigns.js";

export function useIsGm(campaignId) {
  const [role, setRole] = useState({ id: null, value: null });
  const [failedFor, setFailedFor] = useState(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => {
        const mine = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId);
        setRole({ id: campaignId, value: mine?.my_role ?? null });
      })
      .catch((e) => {
        if (!ctrl.signal.aborted && e?.name !== "AbortError") setFailedFor(campaignId);
      });
    return () => ctrl.abort();
  }, [campaignId, attempt]);

  const retry = useCallback(() => {
    setFailedFor(null);
    setAttempt((n) => n + 1);
  }, []);

  const answered = role.id === campaignId;
  return {
    gm: answered && role.value === "gm",
    known: answered,
    failed: !answered && Boolean(campaignId) && failedFor === campaignId,
    retry,
  };
}

/**
 * useCampaignSystemKey — the campaign's game system key ("pf2e", "dnd5e"), or
 * null until known or when it has none. A page with no sheet yet has no
 * sheet's system to go by (the rc1 live check: a 5e page offered Pathbuilder).
 */
export function useCampaignSystemKey(campaignId) {
  const [found, setFound] = useState({ id: null, key: null });

  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => {
        const mine = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId);
        setFound({ id: campaignId, key: mine?.game_system_ref?.key ?? null });
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId]);

  return found.id === campaignId ? found.key : null;
}

/**
 * useCampaignRules — the campaign's D&D 5e rules edition ("2014" or "2024"),
 * null when the campaign is not a 5e game (or could not be read), and
 * undefined while it is still being read. A sheet picks its
 * `views.sheet_editions[rules]` pages by it (#1513).
 */
export function useCampaignRules(campaignId) {
  const [found, setFound] = useState({ id: null, rules: null });

  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => {
        const mine = (Array.isArray(list) ? list : []).find((c) => c.id === campaignId);
        const rules = mine?.game_system_ref?.key === "dnd5e" ? (mine.dnd5e_rules ?? "2024") : null;
        setFound({ id: campaignId, rules: rules == null ? null : String(rules) });
      })
      .catch((e) => {
        // Not knowing is not waiting: fall back to the default sheet.
        if (e?.name !== "AbortError") setFound({ id: campaignId, rules: null });
      });
    return () => ctrl.abort();
  }, [campaignId]);

  // `undefined` while the campaign is still being read, so a sheet with rules
  // editions can wait rather than draw the 2024 sheet and then swap to 2014.
  if (!campaignId) return null;
  return found.id === campaignId ? found.rules : undefined;
}
