/**
 * Content pack API client (#553, backend in `routers/content_packs.py`).
 *
 * Three route families for what is one screen: the reads any signed-in user
 * may make (`/api/content-packs/…`), the admin's authority over every pack on
 * the instance (`/api/admin/content-packs/…`), and a GM's authority over their
 * own campaign's (`/api/campaigns/{id}/content-packs/…`). Which family a call
 * belongs to is decided here, from `campaignId`, so the component never builds
 * a path.
 *
 * Two shapes of the same import endpoint, and the choice is not cosmetic: a
 * file goes as multipart (the browser must stream the bytes) and a URL goes as
 * JSON. The backend parses the request by hand precisely so both are one
 * endpoint — see `_read_import_request`. Form fields are strings, so `affirmed`
 * is `"true"` on the multipart path and a real boolean on the JSON one.
 *
 * The affirmation travels with *every* import, including a starter pack: an
 * import that does not carry the current version is refused with a 422 whose
 * `detail` is the message, as everywhere else in this API, and whose
 * `affirmation` key carries the wording to agree to. `err.message` is therefore
 * the sentence to show and `err.body.affirmation` is the text to re-render —
 * see `affirmationFromError` below.
 */

import { request, requestUpload } from "./client.js";

const BASE = "/api/content-packs";
const ADMIN_BASE = "/api/admin/content-packs";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}/content-packs`;

/** Admin route for an instance pack, campaign route for a campaign's own. */
const packBase = (campaignId) => (campaignId ? campaignBase(campaignId) : ADMIN_BASE);

// ── Reads ─────────────────────────────────────────────────────────────────────

/** `{version, text, text_sha256}` — the exact text the server hashes. */
export const fetchAffirmation = (options = {}) =>
  request(`${BASE}/affirmation`, options);

/** `[{id, name, extensions}]`, in detection order. */
export const fetchFormats = (options = {}) => request(`${BASE}/formats`, options);

/** Packs in one scope. `campaignId` is required for campaign scope. */
export const listPacks = ({ scope = "instance", campaignId = null } = {}, options = {}) => {
  const params = new URLSearchParams({ scope });
  if (campaignId) params.set("campaign_id", campaignId);
  return request(`${BASE}?${params.toString()}`, options);
};

/**
 * One pack, including `status` while it is importing.
 *
 * Uncached by default, unlike every other read here: this exists to be polled
 * every 3 s while an import runs, and the shared client's 15 s GET cache would
 * hand back the same "importing" for five polls running.
 */
export const getPack = (packId, { campaignId = null } = {}, options = {}) =>
  request(`${packBase(campaignId)}/${packId}`, { cache: false, ...options });

/**
 * One reference entry in full (Find's preview, IS-177, IS-380). `campaignId`
 * narrows visibility the way the campaign's own Find does — a GM-only record
 * in a pack the campaign has not loaded 404s, the same as `/reference/{id}`
 * with no campaign at all.
 */
export const fetchReferenceEntry = (entryId, { campaignId, signal } = {}) => {
  const params = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
  return request(`/api/reference/${entryId}${params}`, { signal });
};

// ── Import ────────────────────────────────────────────────────────────────────

/**
 * The multipart body. `file` is the only field that has to go this way, so it
 * is the only thing that decides the encoding.
 */
function importForm({
  file,
  systemKey,
  format,
  defaultVisibility,
  affirmed,
  affirmationVersion,
}) {
  const form = new FormData();
  form.append("file", file);
  // Omitted rather than sent empty: the backend reads "" as absent anyway, and
  // an absent `format` is what asks it to detect.
  if (systemKey) form.append("system_key", systemKey);
  if (format) form.append("format", format);
  if (defaultVisibility) form.append("default_visibility", defaultVisibility);
  form.append("affirmed", affirmed ? "true" : "false");
  if (affirmationVersion) form.append("affirmation_version", affirmationVersion);
  return form;
}

function importJson({
  url,
  systemKey,
  format,
  defaultVisibility,
  affirmed,
  affirmationVersion,
}) {
  const body = { affirmed: Boolean(affirmed) };
  if (url) body.url = url;
  if (systemKey) body.system_key = systemKey;
  if (format) body.format = format;
  if (defaultVisibility) body.default_visibility = defaultVisibility;
  if (affirmationVersion) body.affirmation_version = affirmationVersion;
  return JSON.stringify(body);
}

/** POST an import to `path`: multipart for a file, JSON for a URL. */
function postImport(path, params) {
  if (params.file) {
    return requestUpload(path, importForm(params), {
      errorMessage: "Import failed",
    });
  }
  return request(path, {
    method: "POST",
    body: importJson(params),
    errorMessage: "Import failed",
  });
}

/** Import an instance-scope pack. Admin only. Returns `{pack, warnings, mode}`. */
export const importInstancePack = (params) => postImport(ADMIN_BASE, params);

/** Import a pack visible only in one campaign. That campaign's GM only. */
export const importCampaignPack = (campaignId, params) =>
  postImport(campaignBase(campaignId), params);

// ── Pack actions ──────────────────────────────────────────────────────────────

export const deletePack = (packId, { campaignId = null } = {}) =>
  request(`${packBase(campaignId)}/${packId}`, {
    method: "DELETE",
    responseType: "none",
  });

/**
 * Take a pack out of every search result, keeping its rows and recording why.
 *
 * Admin only, and admin-routed for a campaign pack too — there is deliberately
 * no GM-scoped disable: this is the answer to a rightsholder's notice, and the
 * host is who answers it.
 */
export const disablePack = (packId, reason = "") =>
  request(`${ADMIN_BASE}/${packId}/disable`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });

export const enablePack = (packId) =>
  request(`${ADMIN_BASE}/${packId}/enable`, { method: "POST" });

/**
 * The export URL, not the bytes.
 *
 * A download has to be a navigation: the response is a zip with a
 * `Content-Disposition` filename, and fetching it into memory to re-offer it
 * as a blob would throw that filename away and buffer up to 50 MiB for
 * nothing.
 */
export const exportPackUrl = (packId, { campaignId = null } = {}) =>
  `${packBase(campaignId)}/${packId}/export`;

// ── Starters ──────────────────────────────────────────────────────────────────

/** `[{key, name, system_key, licence, url, description}]`. Empty is normal. */
export const listStarters = (options = {}) => request(`${ADMIN_BASE}/starters`, options);

/** Fetch and import a starter. The affirmation is still required. */
export const importStarter = (starterKey, { affirmed, affirmationVersion } = {}) =>
  request(`${ADMIN_BASE}/starters/${encodeURIComponent(starterKey)}`, {
    method: "POST",
    body: JSON.stringify({
      affirmed: Boolean(affirmed),
      affirmation_version: affirmationVersion ?? null,
    }),
    errorMessage: "Import failed",
  });

// ── Browsing the rules (#1240) ────────────────────────────────────────────────

const referenceBase = (systemKey) => `/api/game-systems/${encodeURIComponent(systemKey)}/reference`;

/** Query string from the values that are set (not null, undefined or ""). */
const queryOf = (values) => {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) if (v != null && v !== "") params.set(k, String(v));
  return params;
};

/** A system's own filters as query params: `{tradition: "occult,arcane"}` is
 *  `f_tradition=occult,arcane` (#1242), and `sort` is left out when it is the
 *  default A to Z. */
const systemParams = (fvals, sort) => {
  const out = {};
  for (const [k, v] of Object.entries(fvals ?? {})) if (v != null && v !== "") out[`f_${k}`] = v;
  if (sort && sort !== "name") out.sort = sort;
  return out;
};

/** The kinds the campaign's packs hold, in the system's order, with counts:
 *  `{kinds: [{kind, label, count, gm_only}], packs: [{id, name, scope}], gm_only_total}`. */
export const fetchRuleKinds = (systemKey, campaignId, { packId, signal } = {}) =>
  request(`${referenceBase(systemKey)}/kinds?${queryOf({ campaign_id: campaignId, pack_id: packId })}`, { signal });

/** One numbered page of a kind, A to Z:
 *  `{total, page, per_page, capped, level_range: {min, max} | null, items}`. */
export const fetchRulesPage = (
  systemKey,
  campaignId,
  { kind, q, levelMin, levelMax, packId, fvals, sort, page = 1, perPage = 50, signal } = {},
) =>
  request(
    `${referenceBase(systemKey)}/page?${queryOf({
      campaign_id: campaignId,
      kind,
      q,
      level_min: levelMin,
      level_max: levelMax,
      pack_id: packId,
      ...systemParams(fvals, sort),
      page,
      per_page: perPage,
    })}`,
    { signal },
  );

/** The filters a kind offers, and its sorts, for the filters already set (#1242):
 *  `{filters: [{key, label, type: range|choice|multi|flag, unit, replaces,
 *  choices: [{value, label, count}] | null, range: {min, max} | null, count}],
 *  sorts: [{key, label}]}`. Choice counts are with the other filters applied. */
export const fetchRulesFilters = (
  systemKey,
  campaignId,
  { kind, q, levelMin, levelMax, packId, fvals, signal } = {},
) =>
  request(
    `${referenceBase(systemKey)}/filters?${queryOf({
      campaign_id: campaignId,
      kind,
      q,
      level_min: levelMin,
      level_max: levelMax,
      pack_id: packId,
      ...systemParams(fvals),
    })}`,
    { signal },
  );

// ── The rules library (#1241) ─────────────────────────────────────────────────

/** The game systems this server has packs loaded for, by name:
 *  `{systems: [{id, key, name, packs: [{id, name}], gm_visible}]}`. The kinds,
 *  page and entry reads above, called with no `campaignId`, are the library. */
export const fetchRulesLibrary = ({ signal } = {}) => request("/api/reference/library", { signal });

// ── Browsing one pack, in Admin (#1241) ───────────────────────────────────────
// The same shapes as the reads above, for one pack of any status, GM-only
// records included.

/** The kinds one pack holds, with counts. */
export const fetchPackKinds = (packId, { signal } = {}) =>
  request(`${ADMIN_BASE}/${packId}/browse/kinds`, { signal });

/** One numbered page of a kind in one pack. */
export const fetchPackPage = (
  packId,
  { kind, q, levelMin, levelMax, fvals, sort, page = 1, perPage = 50, signal } = {},
) =>
  request(
    `${ADMIN_BASE}/${packId}/browse/page?${queryOf({
      kind,
      q,
      level_min: levelMin,
      level_max: levelMax,
      ...systemParams(fvals, sort),
      page,
      per_page: perPage,
    })}`,
    { signal },
  );

/** The filters and sorts of a kind in one pack (#1242); see `fetchRulesFilters`. */
export const fetchPackFilters = (packId, { kind, q, levelMin, levelMax, fvals, signal } = {}) =>
  request(
    `${ADMIN_BASE}/${packId}/browse/filters?${queryOf({
      kind,
      q,
      level_min: levelMin,
      level_max: levelMax,
      ...systemParams(fvals),
    })}`,
    { signal },
  );

/** One record of a pack in full. */
export const fetchPackEntry = (packId, entryId, { signal } = {}) =>
  request(`${ADMIN_BASE}/${packId}/browse/${entryId}`, { signal });

// ── Errors ────────────────────────────────────────────────────────────────────

/**
 * The affirmation carried by a 422, or null for any other failure.
 *
 * The server refuses a stale or missing affirmation with the *current* wording
 * beside the message — `{detail, affirmation: {version, text}}` — which is what
 * lets the form re-arm with text nobody had to hard-code here. `detail` is an
 * ordinary string, so `err.message` is already the sentence to show.
 */
export function affirmationFromError(err) {
  const affirmation = err?.status === 422 ? err?.body?.affirmation : null;
  if (!affirmation || typeof affirmation !== "object" || !affirmation.text) {
    return null;
  }
  return {
    version: affirmation.version,
    text: affirmation.text,
    message: err.message || "Read the affirmation again and confirm.",
  };
}
