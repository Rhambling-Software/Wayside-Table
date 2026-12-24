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

// A map's `image_version` changes when its picture does. In the address, it keeps a browser from
// showing the old picture out of its cache; a map without one keeps the plain address.
const versioned = (url, version) => (version ? `${url}?v=${encodeURIComponent(version)}` : url);

/** The private route for a map's whole image (a map whose tiles aren't cut yet). */
export const mapImageUrl = (campaignId, map) =>
  versioned(`${base(campaignId)}/maps/${map.id}/image`, map.image_version);

/** The map's 1024px picture for small uses (a 404 until its tiles are cut). */
export const mapThumbUrl = (campaignId, map) =>
  versioned(`${base(campaignId)}/maps/${map.id}/thumb`, map.image_version);

/** `{name?, scale_label?, audience?, parent_marker_id?}` (GM): any subset; null clears the level name. */
export const updateMap = (campaignId, mapId, data) => request(`${base(campaignId)}/maps/${mapId}`, json("PATCH", data));

/** `{name?, audience?, root_map_id?}` (GM): any subset. */
export const updateAtlas = (campaignId, atlasId, data) =>
  request(`${base(campaignId)}/atlases/${atlasId}`, json("PATCH", data));

/** Delete moves a map (or an atlas, and its maps) to the bin; restore brings it back. */
export const deleteMap = (campaignId, mapId) =>
  request(`${base(campaignId)}/maps/${mapId}`, { method: "DELETE", cache: false });
export const deleteAtlas = (campaignId, atlasId) =>
  request(`${base(campaignId)}/atlases/${atlasId}`, { method: "DELETE", cache: false });
export const restoreMap = (campaignId, mapId) =>
  request(`${base(campaignId)}/maps/${mapId}/restore`, { method: "POST", cache: false });
export const restoreAtlas = (campaignId, atlasId) =>
  request(`${base(campaignId)}/atlases/${atlasId}/restore`, { method: "POST", cache: false });

/** The bin (GM): `[{kind: "atlas"|"map", id, name, atlas_id, atlas_name, deleted_at, deleted_by, purge_at}]`. */
export const fetchMapsBin = (campaignId, options = {}) =>
  request(`${base(campaignId)}/maps-bin`, { cache: false, ...options });

/** Leaflet's tile template for a map, through the private tiles route. */
export const mapTileTemplate = (campaignId, map) =>
  versioned(`${base(campaignId)}/maps/${map.id}/tiles/{z}/{x}/{y}`, map.image_version);

// ── Markers and links ───────────────────────────────────────────────────

export const fetchMarkers = (campaignId, mapId, options = {}) =>
  request(`${base(campaignId)}/maps/${mapId}/markers`, { cache: false, ...options });

/** `{x, y, kind, label, line?, audience?, lore_entry_id?, child_map_id?}` → the marker. */
export const createMarker = (campaignId, mapId, data) =>
  request(`${base(campaignId)}/maps/${mapId}/markers`, json("POST", data));

/** Any of `label, line, kind, lore_entry_id, child_map_id, org_entry_id, x, y, audience`; null clears `line` and the links. */
export const updateMarker = (campaignId, markerId, data) =>
  request(`${base(campaignId)}/markers/${markerId}`, json("PATCH", data));

export const deleteMarker = (campaignId, markerId) =>
  request(`${base(campaignId)}/markers/${markerId}`, { method: "DELETE", cache: false });

/** "Reveal it…": widen a GM-only marker to `audience`. */
export const revealMarker = (campaignId, markerId, audience) =>
  request(`${base(campaignId)}/markers/${markerId}/reveal`, json("POST", { audience }));

export const undoRevealMarker = (campaignId, markerId) =>
  request(`${base(campaignId)}/markers/${markerId}/reveal/undo`, { method: "POST", cache: false });

/** `{from_marker_id, to_marker_id, note?, audience?: {kind: "table"|"gm"}}` (GM); one end is on `mapId`. */
export const createLink = (campaignId, mapId, data) =>
  request(`${base(campaignId)}/maps/${mapId}/links`, json("POST", data));

export const deleteLink = (campaignId, linkId) =>
  request(`${base(campaignId)}/links/${linkId}`, { method: "DELETE", cache: false });

/** Travel links with an end on this map: `[{id, note, audience, ends: [{marker_id, label, map_id, map_name}, …]}]`. */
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

/** Move a stop one place `"earlier"` or `"later"` among its session's stops (GM, #1275). */
export const moveTrailStop = (campaignId, partyId, stopId, direction) =>
  request(`${base(campaignId)}/parties/${partyId}/trail/${stopId}/move`, json("POST", { direction }));

/** Take a stop off a party's trail (GM). */
export const deleteTrailStop = (campaignId, partyId, stopId) =>
  request(`${base(campaignId)}/parties/${partyId}/trail/${stopId}`, { method: "DELETE", cache: false });

/** A map's own address in the app, optionally with a marker selected. */
export const mapHref = (campaignId, mapId, markerId) =>
  `/campaigns/${campaignId}/wiki/map${mapId ? `?map=${mapId}${markerId ? `&marker=${markerId}` : ""}` : ""}`;
