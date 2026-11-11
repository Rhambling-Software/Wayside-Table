/**
 * Fill it in (#1328, docs/design/fill-it-in.md "HTTP"): the dice, the company
 * template and the one-transaction save. Rolling is stateless; only
 * `saveFill` writes.
 */

import { request } from "./client.js";

const base = (campaignId) => `/api/campaigns/${campaignId}/wiki/fill`;

const post = (campaignId, path, body) =>
  request(`${base(campaignId)}/${path}`, { method: "POST", body: JSON.stringify(body) });

/**
 * One suggested fact (`fact`), or the rest of the page (`fact: null`).
 * `{facts: [{label, kind: "value", value} | {label, kind: "page", new, existing}]}`.
 */
export const rollFill = (campaignId, { entryType, fact = null, filled = {}, known = [], title = null }) =>
  post(campaignId, "roll", {
    entry_type: entryType,
    fact,
    filled,
    known,
    context: { title },
  });

/** The company template's draft; a null size or trade is "Surprise me". */
export const rollCompany = (campaignId, { size = null, trade = null, locationId = null } = {}) =>
  post(campaignId, "company", { size, trade, location_id: locationId });

/**
 * Save a draft bundle: the editor's page and the new pages it points at.
 * 201 `{page, made}`; 202 `{suggested: true, ...}` where players suggest;
 * 409 `{detail, clashes: [{key, title, existing_id}]}` (read `err.body`).
 */
export const saveFill = (campaignId, { page, pages = [] }) => post(campaignId, "save", { page, pages });
