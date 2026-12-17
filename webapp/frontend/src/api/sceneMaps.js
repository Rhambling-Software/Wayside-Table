import { request } from "./client.js";

// ── A scene and its Foundry map (#689, D383, D386) ───────────────────────────
//
// The GM's alone. A scene pairs with one map of the connected Foundry world,
// and a map with one scene: choosing a map paired elsewhere moves it. Opening a
// paired scene at the table shows its map to the GM in Foundry (a view, never
// an activation). Foundry moving the players is offered, never acted on.

/** `{connected, world, maps: [{id, name, scene_id, scene_name}]}`. `connected`
 *  is false (and `maps` empty) while no Foundry world is open. */
export const fetchFoundryMaps = (campaignId, options = {}) =>
  request(`/api/campaigns/${campaignId}/foundry/maps`, { cache: false, ...options });

/** Pair a scene with one of the world's maps; answers the scene. */
export const pairSceneMap = (campaignId, sceneId, mapId) =>
  request(`/api/campaigns/${campaignId}/scenes/${sceneId}/foundry-map`, {
    method: "PUT",
    body: JSON.stringify({ map_id: mapId }),
  });

/** Take the pairing off; answers the scene. */
export const unpairSceneMap = (campaignId, sceneId) =>
  request(`/api/campaigns/${campaignId}/scenes/${sceneId}/foundry-map`, { method: "DELETE" });

/** `{offer: {map_id, map_name, scene_id, scene_name, at} | null}` for a session's table. */
export const fetchSceneOffer = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/foundry/scene-offer`, { cache: false, ...options });

/** The table opened a paired scene: show its map to the GM. `{queued}`; false,
 *  quietly, for an unpaired scene or while no world is open. */
export const viewSceneInFoundry = (sessionId, sceneId) =>
  request(`/api/sessions/${sessionId}/foundry/view-scene`, {
    method: "POST",
    body: JSON.stringify({ scene_id: sceneId }),
  });
