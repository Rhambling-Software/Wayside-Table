/**
 * What an add-on adds to the menus (#1143, docs/design/add-on-seam.md):
 * `{ pages: [{ slot: "account" | "admin", path, label }], script, style }`.
 * No pages on a server without one.
 */

import { request } from "./client.js";

export const fetchAddon = (options = {}) => request("/api/addon", options);
