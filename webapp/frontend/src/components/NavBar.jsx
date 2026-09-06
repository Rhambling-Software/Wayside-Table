/**
 * NavBar — the application's navigation spine (#378).
 *
 * Rendered once by App's authenticated layout, not per page, so that every
 * screen has the same way out. Left to right:
 *
 *   Quest Board · campaign switcher · Sessions / Prep / Wiki / Highlights
 *                                          … display name · Profile · Admin ·
 *                                            theme · Sign out
 *
 * The campaign links appear only when you are inside a campaign (see
 * CampaignContext). Prep is the GM workspace, so it is shown to GMs only —
 * `/campaigns/:id/planning` bounces everyone else back to the campaign anyway,
 * and a link that exists to reject you is worse than no link.
 *
 * The switcher's data is the campaign list the dashboard already fetches. The
 * layout outlives every page, so that is one request per app load rather than
 * one per navigation, and the shared API client de-dupes it against the
 * dashboard's own call.
 *
 * Narrow screens: the whole bar is one wrapping flex row. The campaign links
 * drop to a second line rather than overflowing, and the user cluster keeps its
 * `ml-auto` on whichever line it lands on. No breakpoint JS, no new dependency.
 */

import { useEffect, useState } from "react";
import { Link, NavLink, useNavigate } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { useTheme } from "../hooks/useTheme.jsx";
import { useActiveCampaignId } from "./CampaignContext.jsx";
import { fetchCampaigns } from "../api/campaigns.js";
import { HIGHLIGHTS, PREP, SESSIONS, WIKI } from "../vocabulary.js";

const RAIL_LINK =
  "text-sm text-gray-500 hover:text-gray-900 dark:hover:text-white transition";

function CampaignLink({ to, end, children }) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        `text-sm transition ${
          isActive
            ? "font-medium text-gray-900 dark:text-white"
            : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
        }`
      }
    >
      {children}
    </NavLink>
  );
}

export default function NavBar() {
  const { user } = useAuth();
  const { theme, toggle } = useTheme();
  const navigate = useNavigate();
  const campaignId = useActiveCampaignId();
  const [campaigns, setCampaigns] = useState([]);

  useEffect(() => {
    const controller = new AbortController();
    fetchCampaigns({ signal: controller.signal })
      .then((list) => setCampaigns(Array.isArray(list) ? list : []))
      // A nav bar is the wrong place to report a failed list: the page below it
      // has its own error handling, and a switcher that simply isn't there is a
      // smaller failure than a banner on every screen.
      .catch(() => {});
    return () => controller.abort();
  }, []);

  const displayName = user?.effective_display_name ?? user?.display_name;
  const activeCampaign = campaigns.find((c) => c.id === campaignId) ?? null;
  const isGm = activeCampaign?.my_role === "gm";

  return (
    <nav
      aria-label="Main"
      className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 border-b border-gray-200 dark:border-gray-800 px-4 py-2 sm:px-6"
    >
      <Link
        to="/dashboard"
        className="text-sm font-bold text-gray-900 dark:text-white hover:text-indigo-500 dark:hover:text-indigo-400 transition"
      >
        Quest Board
      </Link>

      {campaigns.length > 1 ? (
        <select
          aria-label="Switch campaign"
          value={activeCampaign ? campaignId : ""}
          onChange={(e) => {
            const nextId = e.target.value;
            if (nextId) navigate(`/campaigns/${nextId}`);
          }}
          className="max-w-[12rem] rounded border border-gray-300 dark:border-gray-700 bg-transparent px-2 py-1 text-xs text-gray-600 dark:text-gray-400 focus:outline-none focus:ring-1 focus:ring-indigo-500"
        >
          {!activeCampaign && <option value="">Campaigns…</option>}
          {campaigns.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      ) : (
        activeCampaign && (
          <span className="max-w-[12rem] truncate text-sm font-medium text-gray-700 dark:text-gray-300">
            {activeCampaign.name}
          </span>
        )
      )}

      {campaignId && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <CampaignLink to={`/campaigns/${campaignId}`} end>
            {SESSIONS}
          </CampaignLink>
          {isGm && (
            <CampaignLink to={`/campaigns/${campaignId}/planning`}>{PREP}</CampaignLink>
          )}
          <CampaignLink to={`/campaigns/${campaignId}/wiki`}>{WIKI}</CampaignLink>
          <CampaignLink to={`/campaigns/${campaignId}/highlights`}>
            {HIGHLIGHTS}
          </CampaignLink>
        </div>
      )}

      <div className="ml-auto flex items-center gap-3 shrink-0">
        {displayName && (
          <span className="hidden sm:inline text-sm text-gray-600 dark:text-gray-400 truncate max-w-[140px]">
            {displayName}
          </span>
        )}
        <Link to="/profile" className={RAIL_LINK}>
          Profile
        </Link>
        {user?.is_admin && (
          <Link to="/admin" className={RAIL_LINK}>
            Admin
          </Link>
        )}
        <button
          onClick={toggle}
          title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
          className={RAIL_LINK}
        >
          {theme === "dark" ? "☀" : "☾"}
        </button>
        <a href="/auth/logout" className={RAIL_LINK}>
          Sign out
        </a>
      </div>
    </nav>
  );
}
