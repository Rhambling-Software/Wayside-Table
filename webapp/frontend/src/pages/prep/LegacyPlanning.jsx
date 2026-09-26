/**
 * `/campaigns/:id/planning`, while it is still the old Prep page (P1).
 *
 * Every link the app made to it named a session and the plan
 * (`?tool=session_prep&session=…`, from the session page, Sessions and This
 * week), and those — or any link naming a session and the beats, or a
 * session alone — now go to that session's sheet, at the section they meant.
 *
 * Anything else stays here, on the page it always opened: a bare bookmark,
 * and a link to one of the tools the sheet's margin has not taken yet (that
 * is PR 4b; Names, the arcs, Improv and the rest are still only here). When
 * 4c makes this address Planning, a bare bookmark opens that instead.
 */

import { Navigate, useSearchParams } from "react-router";

/** The old palette's tools the sheet has now, and where on it each one is. */
const ON_THE_SHEET = { session_prep: "#p-plan", beats: "#p-beats" };

export function sheetFor(search) {
  const params = new URLSearchParams(search);
  const session = params.get("session");
  const tool = params.get("tool");
  if (!session) return null;
  if (tool && !(tool in ON_THE_SHEET)) return null;
  return `/sessions/${encodeURIComponent(session)}/prep${tool ? ON_THE_SHEET[tool] : ""}`;
}

export default function LegacyPlanning({ children }) {
  const [params] = useSearchParams();
  const to = sheetFor(params.toString());
  if (to) return <Navigate replace to={to} />;
  return children;
}
