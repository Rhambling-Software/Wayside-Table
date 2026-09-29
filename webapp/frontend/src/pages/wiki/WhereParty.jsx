/**
 * "Where the party is" (IS-124's map half; lane 8 page P7, #734): the last
 * stop on the main party's trail, with the session it closed and the days on
 * the road, and a way onto the map. The server leaves a stop's place out when
 * the reader can't see its map, and then nothing is said here at all.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Section } from "../../ui/index.js";
import { fetchTrail, mapHref } from "../../api/maps.js";
import { fetchParties } from "../../api/parties.js";
import { sessionLabel } from "../../vocabulary.js";

export default function WhereParty({ campaignId, sessions }) {
  const [where, setWhere] = useState(null);
  useEffect(() => {
    let alive = true;
    (async () => {
      const parties = await fetchParties(campaignId);
      const party = (parties ?? []).find((p) => p.is_main) ?? (parties ?? [])[0];
      if (!party) return null;
      const trail = await fetchTrail(campaignId, party.id);
      const last = (trail ?? [])[(trail ?? []).length - 1];
      return last && last.map_id ? { party, stop: last } : null;
    })()
      .then((w) => alive && setWhere(w))
      .catch(() => alive && setWhere(null));
    return () => {
      alive = false;
    };
  }, [campaignId]);

  if (!where) return null;
  const { party, stop } = where;
  const session = (sessions ?? []).find((s) => s.id === stop.session_id);
  const bits = [
    session ? `after ${sessionLabel(session)}` : null,
    stop.days_on_road != null ? `${stop.days_on_road} ${stop.days_on_road === 1 ? "day" : "days"} on the road` : null,
  ].filter(Boolean);
  return (
    <Section title="Where the party is">
      <p className="wiki-where">
        <b>{party.name}</b> {stop.place ? `is at ${stop.place}` : "has stopped"}
        {bits.length > 0 && <span className="faint"> · {bits.join(" · ")}</span>}
        {" · "}
        <Link to={mapHref(campaignId, stop.map_id, stop.marker_id)}>See it on the map</Link>
      </p>
    </Section>
  );
}
