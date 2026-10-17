/**
 * The in-world calendar's API client (#126; `docs/API.md` → "The in-world
 * calendar"). Not the iCal feed in `calendar.js`: that is real-world time.
 *
 * A GET answers `null` for a campaign with no calendar. A refused write is an
 * `ApiError` whose `body.blocked_by` lists the dates that stop it (C6).
 */

import { request } from "./client.js";

const at = (campaignId) => `/api/campaigns/${campaignId}/calendar`;
const json = (method, body) => ({ method, body: JSON.stringify(body) });

export const fetchCalendarPresets = (options = {}) => request("/api/calendar-presets", options);

export const fetchCalendar = (campaignId, options = {}) => request(at(campaignId), options);

export const saveCalendar = (campaignId, { definition, source = "custom", expectedRevision } = {}) =>
  request(
    at(campaignId),
    json("PUT", {
      definition,
      source,
      ...(expectedRevision != null ? { expected_revision: expectedRevision } : {}),
    }),
  );

/** What saving would refuse and how many dates would move. Writes nothing. */
export const checkCalendar = (campaignId, definition) =>
  request(`${at(campaignId)}/check`, json("POST", { definition }));

export const removeCalendar = (campaignId) =>
  request(at(campaignId), { method: "DELETE", responseType: "none" });

export const copyCalendarFrom = (campaignId, otherId) =>
  request(`${at(campaignId)}/copy-from/${otherId}`, { method: "POST" });

/** The calendar as the document `{format, version, definition}` a file holds. */
export const fetchCalendarFile = (campaignId) => request(`${at(campaignId)}/file`, { cache: false });

export const loadCalendarFile = (campaignId, document) =>
  request(`${at(campaignId)}/file`, json("PUT", document));
