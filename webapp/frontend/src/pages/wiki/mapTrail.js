/**
 * What the map page works out from the world it loaded: where a party that is
 * on a map below stands on this one (#593), and how the trail crosses a
 * travel link between two maps (IS-078). Plain functions, so they can be read
 * and tested without a canvas.
 */

const MAX_DEPTH = 8;

/** A map's opening marker: `parent_marker_id`, else a marker whose `child_map_id` is the map. */
export function openingMarker(map, markerById, allMarkers) {
  if (!map) return null;
  return (map.parent_marker_id && markerById[map.parent_marker_id]) || allMarkers.find((k) => k.child_map_id === map.id) || null;
}

/**
 * The party's last stop is on a map below `currentId` (follow the opening
 * markers up): the marker on `currentId` that opens that branch, and the map
 * just below `currentId`. Null when the stop is here, is nowhere the reader
 * can see, or is not under this map.
 */
export function carriedUp({ maps, markersBy, trail }, currentId) {
  const last = trail[trail.length - 1];
  if (!last || !last.map_id || last.map_id === currentId) return null;
  const all = Object.values(markersBy).flat();
  const markerById = Object.fromEntries(all.map((m) => [m.id, m]));
  const mapById = Object.fromEntries(maps.map((m) => [m.id, m]));
  let m = mapById[last.map_id];
  for (let i = 0; m && i < MAX_DEPTH; i += 1) {
    const opener = openingMarker(m, markerById, all);
    if (!opener) return null;
    if (opener.map_id === currentId) return { marker: opener, below: m };
    m = mapById[opener.map_id];
  }
  return null;
}

/**
 * The trail as drawn on `currentId`: the points to join in order, with a leg
 * that leaves this map ending at the travel-link marker it left by, and one
 * that arrives starting from the marker it came in by. `via` is the label of
 * that marker, by the stop it led to, for the list's text.
 * `links` are this map's links (`ends: [{marker_id, label, map_id}, …]`).
 */
export function trailAcross(trail, currentId, links, markersHere) {
  const byId = Object.fromEntries(markersHere.map((m) => [m.id, m]));
  const hopTo = (otherMapId) => {
    for (const l of links) {
      const mine = l.ends.find((e) => e.map_id === currentId && byId[e.marker_id]);
      const far = l.ends.find((e) => e !== mine && e.map_id === otherMapId);
      if (mine && far) return byId[mine.marker_id];
    }
    return null;
  };
  const line = [];
  const via = {};
  let prev = null;
  for (const s of trail) {
    if (!s.map_id) continue;
    if (prev && prev.map_id !== s.map_id) {
      const other = prev.map_id === currentId ? s.map_id : s.map_id === currentId ? prev.map_id : null;
      const hop = other && hopTo(other);
      if (hop) {
        line.push([hop.x, hop.y]);
        via[s.id] = hop.label;
      }
    }
    if (s.map_id === currentId && s.x != null) line.push([s.x, s.y]);
    prev = s;
  }
  return { line, via };
}
