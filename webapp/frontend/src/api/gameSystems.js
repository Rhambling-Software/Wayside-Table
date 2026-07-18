/**
 * Game system registry API client (#135, backend in #133).
 *
 * Read-only — any authenticated user may list the registry. Returns
 * `[{id, key, name, short_name, publisher, aliases}]`.
 */

import { request } from "./client.js";

const BASE = "/api/game-systems";

export const fetchGameSystems = (options = {}) => request(BASE, options);

/**
 * Fetch the active stat schema for a game system (#139, consumed by #140).
 *
 * Returns `{system_id, system_key, version, status, definition}`. The backend
 * responds 404 when the system has no schema (e.g. the "generic" system), which
 * surfaces here as a rejected promise — callers treat that as "no typed editor".
 * `definition[<loretype>] = {groups: [{key, label, fields: [...]}]}`.
 */
export const fetchGameSystemSchema = (systemId, options = {}) =>
  request(`${BASE}/${systemId}/schema`, options);
