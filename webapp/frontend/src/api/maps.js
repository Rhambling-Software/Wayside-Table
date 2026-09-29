/**
 * The map's API client (lane 8 PR 6 and page P7, #734, §3.9).
 * `webapp/backend/app/routers/maps.py` is the contract.
 *
 * A map's image and tiles are never `/media/` addresses: both are read
 * through the private files routes below, which check the reader against
 * the map's (and its atlas's) audience on every request.
 */

import { request, requestUpload } from "./client.js";

const base = (campaignId) => `/api/campaigns/${campaignId}`;
const json = (method, data) => ({ method, body: JSON.stringify(data), cache: false });

// ── Atlases and maps ────────────────────────────────────────────────────

export const fetchAtlases = (campaignId, options = {}) =>
  request(`${base(campaignId)}/atlases`, { cache: false, ...options });

export const createAtlas = (campaignId, data) => request(`${base(campaignId)}/atlases`, json("POST", data));

export const fetchMaps = (campaignId, atlasId, options = {}) =>
  request(`${base(campaignId)}/atlases/${atlasId}/maps`, { cache: false, ...options });

export const fetchMap = (campaignId, mapId, options = {}) =>
  request(`${base(campaignId)}/maps/${mapId}`, { cache: false, ...options });

/** `{name, scale_label?, parent_marker_id?, audience?}` → the new map. */
export const createMap = (campaignId, atlasId, data) =>
  request(`${base(campaignId)}/atlases/${atlasId}/maps`, json("POST", data));

/** Upload a map's image (GM only, up to the cap); tiling starts on the server. */
export const uploadMapImage = (campaignId, mapId, file) => {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(`${base(campaignId)}/maps/${mapId}/image`, form);
};

/** The private route for a map's whole image (a map whose tiles aren't cut yet). */
export const mapImageUrl = (campaignId, mapId) => `${base(campaignId)}/maps/${mapId}/image`;

/** Leaflet's tile template for a map, through the private tiles route. */
export const mapTileTemplate = (campaignId, mapId) => `${base(campaignId)}/maps/${mapId}/tiles/{z}/{x}/{y}`;

// ── Markers and links ───────────────────────────────────────────────────

export const fetchMarkers = (campaignId, mapId, options = {}) =>
  request(`${base(campaignId)}/maps/${mapId}/markers`, { cache: false, ...options });

/** `{x, y, kind, label, line?, audience?, lore_entry_id?, child_map_id?}` → the marker. */
export const createMarker = (campaignId, mapId, data) =>
  request(`${base(campaignId)}/maps/${mapId}/markers`, json("POST", data));

export const deleteMarker = (campaignId, markerId) =>
  request(`${base(campaignId)}/markers/${markerId}`, { method: "DELETE", cache: false });

/** "Reveal it…": widen a GM-only marker to `audience`. */
export const revealMarker = (campaignId, markerId, audience) =>
  request(`${base(campaignId)}/markers/${markerId}/reveal`, json("POST", { audience }));

export const undoRevealMarker = (campaignId, markerId) =>
  request(`${base(campaignId)}/markers/${markerId}/reveal/undo`, { method: "POST", cache: false });

/** Travel links with an end on this map: `[{id, note, ends: [{marker_id, label, map_id, map_name}, …]}]`. */
export const fetchLinks = (campaignId, mapId, options = {}) =>
  request(`${base(campaignId)}/maps/${mapId}/links`, { cache: false, ...options });

/** Where a page is on the map ("On the map"): its markers, each with `map_name`. */
export const fetchPageMarkers = (campaignId, entryId, options = {}) =>
  request(`${base(campaignId)}/lore/${entryId}/markers`, { cache: false, ...options });

// ── The party's trail ───────────────────────────────────────────────────

/** Oldest stop first: `[{id, session_id, days_on_road, marker_id, map_id, x, y, place}]`;
 * the place fields are null where the reader can't see that map. */
export const fetchTrail = (campaignId, partyId, options = {}) =>
  request(`${base(campaignId)}/parties/${partyId}/trail`, { cache: false, ...options });

export const addTrailStop = (campaignId, partyId, data) =>
  request(`${base(campaignId)}/parties/${partyId}/trail`, json("POST", data));

/** A map's own address in the app, optionally with a marker selected. */
export const mapHref = (campaignId, mapId, markerId) =>
  `/campaigns/${campaignId}/wiki/map${mapId ? `?map=${mapId}${markerId ? `&marker=${markerId}` : ""}` : ""}`;
