/**
 * CampaignContext — which campaign the user is currently *inside* (#378).
 *
 * The nav bar shows a campaign's own destinations (Sessions / Prep / Wiki /
 * Highlights) whenever you are inside one. On the `/campaigns/:id/*` family the
 * URL already says which campaign that is. On the session surfaces
 * (`/sessions/:id`, `…/recording`, `…/shelf`) it does not, and the bar must not
 * spend an API call per navigation to find out — so the page, which has already
 * loaded the session, declares the campaign it belongs to.
 *
 * A declaration is tagged with the pathname it was made on. That is what keeps
 * a stale campaign out of the bar after you navigate away: the moment the
 * location changes, a declaration made on the old path stops counting. No
 * clear-on-unmount (which would flicker the links off and on again when moving
 * between two sessions of the same campaign), and no ordering assumptions
 * between the old page unmounting and the new one loading its data.
 *
 * Both hooks are no-ops outside a provider, so a page can still be rendered on
 * its own in a test without standing up the whole app shell.
 */

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { useLocation, useMatch } from "react-router";

const CampaignContext = createContext(null);

/**
 * First segments under `/campaigns/` that are pages, not campaign ids (#727).
 *
 * `useMatch("/campaigns/:id")` matches `/campaigns/new` as happily as it
 * matches a UUID, so without this the frame would draw a campaign's Contents
 * for the New campaign page and poll `/api/campaigns/new/live` for a campaign
 * that does not exist. The route table resolves the page correctly on its own
 * — a static segment outranks a dynamic one — which is exactly why this has to
 * be said here as well.
 */
const NOT_CAMPAIGN_IDS = new Set(["new"]);

export function CampaignProvider({ children }) {
  const [declared, setDeclared] = useState(null);
  const value = useMemo(() => ({ declared, setDeclared }), [declared]);
  return <CampaignContext.Provider value={value}>{children}</CampaignContext.Provider>;
}

/**
 * Declare the campaign this page belongs to, for pages whose route does not
 * carry a campaign id. Safe to call with `null` until the data arrives.
 */
export function useDeclareCampaign(campaignId) {
  const ctx = useContext(CampaignContext);
  const setDeclared = ctx?.setDeclared;
  const { pathname } = useLocation();

  useEffect(() => {
    if (!campaignId || !setDeclared) return;
    setDeclared((prev) =>
      prev?.pathname === pathname && prev?.campaignId === campaignId
        ? prev // same claim as last time — don't churn context consumers
        : { pathname, campaignId },
    );
  }, [campaignId, pathname, setDeclared]);
}

/**
 * The campaign the user is inside, or null. The route wins over a declaration:
 * it cannot be stale.
 */
export function useActiveCampaignId() {
  const ctx = useContext(CampaignContext);
  const { pathname } = useLocation();
  const campaignRoot = useMatch("/campaigns/:id");
  const campaignSubRoute = useMatch("/campaigns/:id/*");

  const fromRoute = campaignRoot?.params?.id ?? campaignSubRoute?.params?.id ?? null;
  if (fromRoute && !NOT_CAMPAIGN_IDS.has(fromRoute)) return fromRoute;

  const declared = ctx?.declared;
  return declared?.pathname === pathname ? declared.campaignId : null;
}
