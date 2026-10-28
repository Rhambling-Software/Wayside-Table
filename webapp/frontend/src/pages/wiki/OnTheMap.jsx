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
  // A marker that opens this page is "on the map"; one that only names this
  // group as its holder is one of its holdings (IS-087).
  const holdings = markers.filter((m) => m.lore_entry_id !== entryId && m.org_entry_id === entryId);
  const onMap = markers.filter((m) => !holdings.includes(m));
  if (markers.length === 0) return null;
  return (
    <>
      <Group title="On the map" list={onMap} campaignId={campaignId} />
      <Group title="Holdings on the map" list={holdings} campaignId={campaignId} />
    </>
  );
}

function Group({ title, list, campaignId }) {
  if (list.length === 0) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className="leaf__onmap">
        {list.map((m) => (
          <li key={m.id}>
            <Link to={mapHref(campaignId, m.map_id, m.id)}>{m.label}</Link>
            <span className="faint"> · {m.map_name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
