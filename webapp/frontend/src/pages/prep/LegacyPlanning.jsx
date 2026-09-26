/**
 * `/campaigns/:id/planning`, while it is still the old Prep page (P1).
 *
 * Every link the app made to it named a session and the plan
 * (`?tool=session_prep&session=…`, from the session page, Sessions and This
 * week), and those — or any link naming a session and a tool the sheet has —
 * now go to that session's sheet: the plan and the beats to their sections,
 * a margin tool with its drawer open (`?tool=`, PR-013), Series Titles to
 * Suggest a title. A tool link that names no session goes to the next
 * session's sheet (`/campaigns/:id/prep`), with the same drawer open.
 *
 * Anything else stays here, on the page it always opened: a bare bookmark,
 * and the Arc Board and the quest tracker, whose editors have not moved yet
 * (the margin's arcs and quests drawers are windows onto them, IS-345). When
 * PR 4c makes this address Planning, a bare bookmark opens that instead.
 */

import { Navigate, useParams, useSearchParams } from "react-router";

/** Where on the sheet each of the old palette's tools is now. */
const ON_THE_SHEET = {
  session_prep: "#p-plan",
  beats: "#p-beats",
  series_titles: "?tool=series_titles",
  description: "?tool=description",
  rumor: "?tool=rumor",
  random_table: "?tool=random_table",
  loot_parcel: "?tool=loot_parcel",
  instant_npc: "?tool=instant_npc",
  npc_voice: "?tool=npc_voice",
  names: "?tool=names",
  arc_suggester: "?tool=arc_suggester",
};

export function sheetFor(search, campaignId = null) {
  const params = new URLSearchParams(search);
  const session = params.get("session");
  const tool = params.get("tool");
  if (tool && !(tool in ON_THE_SHEET)) return null;
  const where = tool ? ON_THE_SHEET[tool] : "";
  if (session) return `/sessions/${encodeURIComponent(session)}/prep${where}`;
  // A tool with no session: the next session's sheet, where it lives now. A
  // hash means nothing without a sheet, so the plan and beats need a session.
  if (tool && campaignId && where.startsWith("?")) return `/campaigns/${campaignId}/prep${where}`;
  return null;
}

export default function LegacyPlanning({ children }) {
  const { id } = useParams();
  const [params] = useSearchParams();
  const to = sheetFor(params.toString(), id);
  if (to) return <Navigate replace to={to} />;
  return children;
}
