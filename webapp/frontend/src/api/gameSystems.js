/**
 * Game system registry API client (#135, backend in #133).
 *
 * Read-only — any authenticated user may list the registry. Returns
 * `[{id, key, name, short_name, publisher, aliases}]`.
 */

import { request } from "./client.js";

const BASE = "/api/game-systems";

export const fetchGameSystems = (options = {}) => request(BASE, options);
