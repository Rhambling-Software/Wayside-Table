/**
 * "On the map" (IS-102 for a quest, IS-087 for a group's holdings; lane 8
 * page P7, #734): the markers that open this page, or mark a holding of it,
 * each a link to its spot on its map. The server leaves out any the reader
 * can't see; nothing shows when there are none.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchPageMarkers, mapHref } from "../../api/maps.js";

export default function OnTheMap({ campaignId, entryId }) {
  const [state, setState] = useState({ id: null, markers: [] });
  useEffect(() => {
    let alive = true;
    fetchPageMarkers(campaignId, entryId)
      .then((list) => alive && setState({ id: entryId, markers: Array.isArray(list) ? list : [] }))
      .catch(() => alive && setState({ id: entryId, markers: [] }));
    return () => {
      alive = false;
    };
  }, [campaignId, entryId]);

  const markers = state.id === entryId ? state.markers : [];
  if (markers.length === 0) return null;
  return (
    <div>
      <h3>On the map</h3>
      <ul className="leaf__onmap">
        {markers.map((m) => (
          <li key={m.id}>
            <Link to={mapHref(campaignId, m.map_id, m.id)}>{m.label}</Link>
            <span className="faint"> · {m.map_name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
