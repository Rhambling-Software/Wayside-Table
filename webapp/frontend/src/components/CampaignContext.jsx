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
 *
 * A session page passes the session as well (#760, D86), so the frame can name
 * it — "Session 14" in the crumb and the Contents — without a request of its
 * own. Only its `id`, `number` and `title` are kept, and `sections` when the
 * page has them.
 *
 * `sections` is the session page's place in the frame (#730, lane 4): the
 * headings it draws, `[{ id, label }]`, in its own order — "Times to vote on ·
 * Who is in · Notes" for a vote. They differ by the session's state, which is
 * why the page says them rather than the shell knowing them: the shell would
 * have to load the session to find out which list it is. The Contents hangs
 * them under Sessions and follows the scroll through them, as it does
 * Profile's.
 *
 * `sheet` is a character sheet's place in the frame (lane 11 PR 9, #737): the
 * page it belongs to and its own pages, `{ entryId, title, group, page, pages:
 * [{ id, label }] }`. The pages are the definition's (Statistics · Abilities &
 * inventory · Notes & actions · Spells, which differ by system and by what the
 * character has), so the page says them and the Contents hangs them under the
 * wiki group the person is in, the way a session's headings hang under
 * Sessions. `page` is the one on screen: an address (`?page=`), not a scroll.
 */
export function useDeclareCampaign(campaignId, session = null, sheet = null) {
  const ctx = useContext(CampaignContext);
  const setDeclared = ctx?.setDeclared;
  const { pathname } = useLocation();
  const sessionId = session?.id ?? null;
  const number = session?.number ?? null;
  const title = session?.title ?? null;
  // Compared as a string, so a page that builds the list inline on every
  // render does not re-declare the same place each time.
  const sectionsKey = session?.sections?.length
    ? JSON.stringify(session.sections.map((s) => [s.id, s.label]))
    : "";
  const sheetKey = sheet
    ? JSON.stringify([
        sheet.entryId,
        sheet.title,
        sheet.group,
        sheet.page,
        sheet.pages.map((p) => [p.id, p.label]),
        sheet.has !== false,
      ])
    : "";

  useEffect(() => {
    if (!campaignId || !setDeclared) return;
    const sections = sectionsKey
      ? JSON.parse(sectionsKey).map(([id, label]) => ({ id, label }))
      : null;
    const named = sessionId ? { id: sessionId, number, title, sections } : null;
    let place = null;
    if (sheetKey) {
      const [entryId, sheetTitle, group, page, pages, has] = JSON.parse(sheetKey);
      place = { entryId, title: sheetTitle, group, page, has, pages: pages.map(([id, label]) => ({ id, label })) };
    }
    setDeclared((prev) =>
      prev?.pathname === pathname &&
      prev?.campaignId === campaignId &&
      prev?.session?.id === named?.id &&
      prev?.session?.number === named?.number &&
      prev?.session?.title === named?.title &&
      (prev?.sectionsKey ?? "") === sectionsKey &&
      (prev?.sheetKey ?? "") === sheetKey
        ? prev // same claim as last time — don't churn context consumers
        : { pathname, campaignId, session: named, sectionsKey, sheet: place, sheetKey },
    );
  }, [campaignId, pathname, setDeclared, sessionId, number, title, sectionsKey, sheetKey]);
}

/**
 * The sheet the page on screen declared, or null — `{ entryId, title, group,
 * page, pages, has }`. Held to the same rule as the session: a declaration made on
 * another path stops counting the moment the address changes.
 */
export function useActiveSheet() {
  const ctx = useContext(CampaignContext);
  const { pathname } = useLocation();
  const declared = ctx?.declared;
  return declared?.pathname === pathname ? (declared.sheet ?? null) : null;
}

/**
 * The session the page on screen declared, or null — `{ id, number, title,
 * sections }`.
 * Held to the same rule as the campaign: a declaration made on another path
 * stops counting the moment the address changes.
 */
export function useActiveSession() {
  const ctx = useContext(CampaignContext);
  const { pathname } = useLocation();
  const declared = ctx?.declared;
  return declared?.pathname === pathname ? (declared.session ?? null) : null;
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
