/**
 * The sheet's API client (lane 11 PR 9, #737). `webapp/backend/app/routers/sheets.py`
 * is the contract; the routes are numbered as in the build contract §3.8.
 */

import { request, requestUpload } from "./client.js";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}`;

/** Route #3: the sheet of a page, filtered for this reader. 404 = the page has none. */
export const fetchSheet = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet`, { cache: false, ...options });

/**
 * Route #1: a definition. It is immutable for its digest (`?v=` is the cache
 * key the server's ETag answers to), so it is kept for the life of the page
 * rather than the client's 15 s window.
 */
const DAY = 24 * 60 * 60 * 1000;
export const fetchSheetDefinition = (definitionId, digest, options = {}) =>
  request(`/api/sheet-definitions/${definitionId}${digest ? `?v=${encodeURIComponent(digest)}` : ""}`, {
    cacheTtlMs: DAY,
    ...options,
  });

/** Route #8: the hot half (resources) of a sheet, for a table that polls it. */
export const fetchSheetResources = (campaignId, sheetId, { sinceRev, ...options } = {}) =>
  request(
    `${campaignBase(campaignId)}/sheets/${sheetId}/resources${sinceRev != null ? `?since_rev=${sinceRev}` : ""}`,
    { cache: false, ...options },
  );

/** Route #11: where the Wayside Table JSON export is (an attachment, so a plain link). */
export const sheetExportUrl = (campaignId, sheetId) =>
  `${campaignBase(campaignId)}/sheets/${sheetId}/export?format=questboard`;

/** Route #4: make a sheet for a person or a creature's page. 201 → SheetOut; 409 = it has one. */
export const createSheet = (campaignId, entryId, body = {}, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/**
 * Route #5: autosave. `body` is `{expected_version, data?, entries?, visibility?,
 * locks?}`. A 409 carries `{detail, current}` in `error.body`; a 422 about a value
 * adds `errors: [{path, message}]`; a 403 says which field is locked.
 */
export const patchSheet = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
    ...options,
  });

/** Route #9: the versions of a sheet, newest first. */
export const fetchSheetVersions = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/versions`, { cache: false, ...options });

/** Route #10: put a version back, as a new version on top. */
export const restoreSheetVersion = (campaignId, sheetId, versionId, expectedVersion, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/versions/${versionId}/restore`, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion }),
    ...options,
  });

/**
 * Update to version n (#958, D83): what it would change (a GM's read that saves
 * nothing; 404 no such version, 422 no way to update from this sheet's version),
 * and doing it (a 409 carries `{detail, current}` in `error.body`).
 */
export const previewSheetUpgrade = (campaignId, sheetId, to, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/upgrade?to=${to}`, { cache: false, ...options });

export const applySheetUpgrade = (campaignId, sheetId, to, expectedVersion, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/upgrade?to=${to}&expected_version=${expectedVersion}`, {
    method: "POST",
    ...options,
  });

/** Route #12: the loaded content a field of this sheet could name (a class, a heritage …). */
export const fetchSheetPicker = (campaignId, sheetId, params = {}, options = {}) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const qs = q.toString();
  return request(`${campaignBase(campaignId)}/sheets/${sheetId}/picker${qs ? `?${qs}` : ""}`, {
    cache: false,
    ...options,
  });
};

/**
 * Route #6: one row from the loaded content, appended (no `expected_version`:
 * an append cannot overwrite anyone). `body` is `{field?, ref: {entry_id},
 * fields?}`. 201 → SheetOut, a version later.
 */
export const addSheetEntry = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/entries`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/**
 * Route #7: the hot half at the table — `ops: [{path, op: set|add|reset,
 * value?, part?}]`, a condition as `conditions.<slug>`, one row's hot column
 * as `{path, row, column}`. No version. → `{resources, resources_rev, values,
 * derivations, absent, rows}`.
 */
export const postSheetResources = (campaignId, sheetId, ops, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/resources`, {
    method: "POST",
    body: JSON.stringify({ ops }),
    ...options,
  });

/** Route #14's list: each rest, whether it can be taken (and why not), and what it gives back now. */
export const fetchSheetRests = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/rests`, { cache: false, ...options });

/**
 * Route #14: take a rest (`{rest, spend?: {count, rolled}}`), or with
 * `preview: true` only say what it would do. → the hot half, plus `changes`.
 */
export const takeSheetRest = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/rest`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/** Route #15: the Show the table dialog — `{groups: [{id, label, shown, gm_only}], targets, playing_session_id, live_reveal_ids}`. GM only. */
export const fetchSheetReveal = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/reveal`, { cache: false, ...options });

/**
 * Route #16: Show the table (D206) — the groups become the party's for good;
 * while a session is played, shown at the table now as well. → `{shown_groups, reveal_id}`.
 */
export const showSheetToTable = (campaignId, sheetId, { groups, targets }, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/reveal`, {
    method: "POST",
    body: JSON.stringify({ groups, targets }),
    ...options,
  });

/** Route #17: Take it back — the groups (all when none are named) back to the GM's, live showings down. */
export const takeSheetBack = (campaignId, sheetId, groups = null, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/reveal/take-back`, {
    method: "POST",
    body: JSON.stringify(groups ? { groups } : {}),
    ...options,
  });

/** Route #18: Make a block (IS-421) — a new GM-only NPC page with a copy of this character. 201 → `{lore_entry_id, sheet_id, skipped}`. */
export const projectSheet = (campaignId, sheetId, title = null, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/project`, {
    method: "POST",
    body: JSON.stringify(title ? { title } : {}),
    ...options,
  });

/** Route #2: the campaign's definitions — `{character, creature, generic}`, each `{id, version, name, digest, system}`. */
export const fetchCampaignSheetDefinitions = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheet-definitions`, { cacheTtlMs: 60 * 1000, ...options });

/**
 * Route #13: the sheets this reader may add a record of `kind` to — a rules
 * result's "Add to a sheet ▾" (IS-433). `[{sheet_id, lore_entry_id, title,
 * entity_kind, mine, fields: [{path, label}]}]`; `[]` = no menu.
 */
export const fetchEditableSheets = (campaignId, kind = null, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/editable${kind ? `?kind=${encodeURIComponent(kind)}` : ""}`, {
    cache: false,
    ...options,
  });

/**
 * Route #20: draft a person's or a creature's block with the campaign's model
 * (IS-432). 201 → the draft, which waits in Suggested wiki updates; 422 when
 * the campaign's game has no block to draft; 409 when the page has a draft.
 */
export const draftSheetBlock = (campaignId, entryId, { note = null } = {}, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet/draft`, {
    method: "POST",
    body: JSON.stringify(note ? { mode: "generate_statblock", note } : { mode: "generate_statblock" }),
    ...options,
  });

/** Route #21: every sheet definition on the instance, for Admin → Content packs (IS-430). */
export const fetchAdminSheetDefinitions = (options = {}) =>
  request(`/api/admin/sheet-definitions`, { cache: false, ...options });

/* ── Start a character (lane 11 PR 15; routes #22–25) ─────────────────────── */

/**
 * Route #22: start a character — `{for_user_id?, character_id?, name?,
 * lore_entry_id?}`. → `{sheet, steps}` (201; 200 when the page already had one
 * being started, carried on).
 */
export const startCharacter = (campaignId, body = {}, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/creations`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/** Members' "Carry on with …" (Q7): the characters still being started this reader may carry on. */
export const fetchCreations = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/creations`, { cache: false, ...options });

/** A character being started, as route #22 answers: `{sheet, steps}`. */
export const fetchCreation = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/creation`, { cache: false, ...options });

/**
 * Route #23: the server rolls a generator's method and keeps it (D85: only
 * while a character is started or levels up). → `{roll, reroll_allowed}`;
 * 409 "This method allows one roll."
 */
export const rollForSheet = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/roll`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/** Route #24: finish. 422 names the steps still to do (`errors: [{path: step id, message}]`). */
export const finishCharacter = (campaignId, sheetId, expectedVersion, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/finish`, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion }),
    ...options,
  });

/** Route #25: throw away a character still being started (409 once finished). */
export const deleteStartedCharacter = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}`, { method: "DELETE", ...options });

/* ── Level up (lane 11 PR 16; routes #26–28) ─────────────────────────────── */

/**
 * Route #26: the feats a level's step may take — `{step?, category?, level?, q?}`.
 * → `{results: [{entry_id, name, kind, level, summary, fields, source, eligible, why?}],
 * fits, fits_label, filters, sorts, total, page, per_page}`; also `f_<key>`, `sort`, `page`,
 * `per_page` and `all=1` (#1243). A row with `eligible: false` carries its `why`.
 */
export const fetchLevelOptions = (campaignId, sheetId, params = {}, options = {}) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  const qs = q.toString();
  return request(`${campaignBase(campaignId)}/sheets/${sheetId}/options${qs ? `?${qs}` : ""}`, {
    cache: false,
    ...options,
  });
};

/**
 * Route #27: the level's steps and What changes, for `{to_level?, choices, hp?}`.
 * Changes nothing. → `{from_level, to_level, steps, changes, valid, missing, problems}`.
 */
export const previewLevelUp = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/level-up/preview`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/**
 * Route #28, Reach level n: the preview's body on `expected_version`. → SheetOut
 * + `milestone: {id, title, session_id, session_title}`; 409 `{detail, current}`.
 */
export const applyLevelUp = (campaignId, sheetId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/level-up/apply`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/**
 * Route #29, Let them level up (D255): a milestone campaign's GM marks the
 * character's next level as waiting, and its player may then level up. No
 * version. → SheetOut; 403 for anyone but a GM; 409 in an XP campaign, at the
 * last level, or for a character nobody plays.
 */
export const offerLevel = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/level-waiting`, { method: "PUT", ...options });

/** Route #30, Take it back: nothing is waiting. → SheetOut. */
export const takeLevelBack = (campaignId, sheetId, options = {}) =>
  request(`${campaignBase(campaignId)}/sheets/${sheetId}/level-waiting`, { method: "DELETE", ...options });

/**
 * Convert a sheet saved for another game system into the campaign's (#958,
 * IS-424). The offer: `{offered, reason, detail, from, to, kind,
 * ai_configured}` — whether to offer it on this page's sheet, and if not why
 * (`reason`: not_allowed, no_system, same_system, no_target). Changes nothing.
 */
export const fetchSheetConvertOffer = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet/convert`, { cache: false, ...options });

/**
 * Ask the campaign's AI for the draft. Saves nothing. → `{from, to, version,
 * report: {converted, kept, not_converted, entries, hidden, warnings, counts,
 * locks}, usage}`. 422 with no AI or the same system; 503 when the model is down.
 */
export const draftSheetConversion = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet/convert/draft`, { method: "POST", ...options });

/**
 * Accept a draft: `{data, sources, entries, expected_version, replace: true}`,
 * with the draft's `from_keys` as `sources` (by path) and on each entry. The model
 * is not asked again; the server checks every value afresh. → `{committed,
 * sheet}`; 409 `{detail, current}` when the sheet moved or a lock would be
 * lost; 422 `errors` when something no longer fits.
 */
export const applySheetConversion = (campaignId, entryId, body, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet/convert/apply`, {
    method: "POST",
    body: JSON.stringify(body),
    ...options,
  });

/**
 * Pathbuilder import (#958, D82). The server never calls Pathbuilder: the browser
 * fetches the build and posts it. Without `commit` the answer is a preview that
 * saves nothing; `commit` with `expectedVersion` (and `replace` once the person
 * has confirmed replacing another character's sheet) saves. A 409 for a sheet that
 * changed meanwhile carries `{detail, current}` in `error.body`.
 */
const importQuery = ({ commit = false, expectedVersion = null, replace = false, code = null } = {}) => {
  const q = new URLSearchParams();
  if (code) q.set("code", code);
  if (commit) q.set("commit", "1");
  if (commit && expectedVersion != null) q.set("expected_version", String(expectedVersion));
  if (commit && replace) q.set("replace", "1");
  const text = q.toString();
  return text ? `?${text}` : "";
};

/** `json` is the build (an object, or its text); `code` the Pathbuilder code it came from, if any. */
export const importPathbuilderJson = (campaignId, entryId, { json, code = null }, opts = {}, options = {}) =>
  request(`${campaignBase(campaignId)}/lore/${entryId}/sheet/import/pathbuilder${importQuery(opts)}`, {
    method: "POST",
    body: JSON.stringify(code ? { json, code } : { json }),
    ...options,
  });

const newCharacterQuery = ({ commit = false, forUserId = null, characterId = null, requestId = null, code = null } = {}) => {
  const q = new URLSearchParams();
  if (code) q.set("code", code);
  if (commit) q.set("commit", "1");
  if (forUserId) q.set("for_user_id", forUserId);
  if (characterId) q.set("character_id", characterId);
  if (requestId) q.set("request_id", requestId);
  const text = q.toString();
  return text ? `?${text}` : "";
};

/** A new character from a build (#1388): the page, who plays it and the sheet, made together on commit. */
export const importPathbuilderCharacterJson = (campaignId, { json, code = null }, opts = {}, options = {}) =>
  request(`${campaignBase(campaignId)}/characters/import/pathbuilder${newCharacterQuery(opts)}`, {
    method: "POST",
    body: JSON.stringify(code ? { json, code } : { json }),
    ...options,
  });

export const importPathbuilderCharacterPdf = (campaignId, { file, code = null }, opts = {}, options = {}) => {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(
    `${campaignBase(campaignId)}/characters/import/pathbuilder/pdf${newCharacterQuery({ ...opts, code })}`,
    form,
    options,
  );
};

/** `file` is the PDF Pathbuilder filled in; `code` is optional provenance. */
export const importPathbuilderPdf = (campaignId, entryId, { file, code = null }, opts = {}, options = {}) => {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(
    `${campaignBase(campaignId)}/lore/${entryId}/sheet/import/pathbuilder/pdf${importQuery({ ...opts, code })}`,
    form,
    options,
  );
};
