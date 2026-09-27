/**
 * Content notices (ADMIN-13, #555, backend in `routers/content_notices.py`).
 *
 * Rightsholder notices and takedowns — a sibling of `api/contentPacks.js`
 * rather than more of it, matching the backend's own split: these routes are
 * about the operator's claim file, not about the content, and the two only
 * meet in `apply_notice_actions` (`op: "disable" | "enable" | "remove_pack" |
 * "remove_records"`, each naming a pack from the notice's own `targets`).
 *
 * Everything under `/api/admin/content-notices` is admin-only. The one open
 * route, `notice-contact`, is on the `/content-packs` prefix and lives in
 * `api/contentPacks.js` instead — it is a fact about the instance a licences
 * page reads, not an admin control (see that module's own read of it, and
 * `pages/Licences.jsx`).
 */

import { request } from "./client.js";

const BASE = "/api/admin/content-notices";

// ── Where they write to ─────────────────────────────────────────────────────

export const fetchNoticeContact = (options = {}) =>
  request(`${BASE}/contact`, { ...options, cache: false, errorMessage: "Could not read the published contact" });

export const saveNoticeContact = (data) =>
  request(`${BASE}/contact`, {
    method: "PUT",
    body: JSON.stringify(data),
    errorMessage: "Could not save the published contact",
  });

// ── The notice file ──────────────────────────────────────────────────────────

/** `status` narrows to one of `NOTICE_STATUSES`; omitted reads every notice. */
export const fetchNotices = ({ status, limit = 200 } = {}, options = {}) => {
  const params = new URLSearchParams({ limit: String(limit) });
  if (status) params.set("status", status);
  return request(`${BASE}?${params.toString()}`, { ...options, cache: false, errorMessage: "The notices would not load" });
};

export const fetchNotice = (noticeId, options = {}) =>
  request(`${BASE}/${noticeId}`, { ...options, cache: false, errorMessage: "This notice could not be loaded" });

export const createNotice = (data) =>
  request(BASE, {
    method: "POST",
    body: JSON.stringify(data),
    errorMessage: "The notice was not recorded",
  });

/** A PATCH: only the keys present in `changes` are sent, so `null` clears a
 *  field (the counter-notice, the reviewer) without disturbing the rest —
 *  the server tells the two apart by which keys arrived at all. */
export const updateNotice = (noticeId, changes) =>
  request(`${BASE}/${noticeId}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
    errorMessage: "Not saved",
  });

/**
 * Act on a notice: one or more `{op, pack_id, record_ids}` actions, applied
 * all-or-nothing. `op` is `"disable"`, `"enable"`, `"remove_pack"` or
 * `"remove_records"`.
 */
export const actOnNotice = (noticeId, actions) =>
  request(`${BASE}/${noticeId}/actions`, {
    method: "POST",
    body: JSON.stringify({ actions }),
    errorMessage: "Nothing was applied. If any part fails, none of it does.",
  });
