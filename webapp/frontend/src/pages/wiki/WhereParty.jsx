/**
 * "Where the party is" (IS-124's map half; lane 8 page P7, #734): the last
 * stop on a party's trail, with the session it closed and the days on the
 * road, and a way onto the map. The server leaves a stop's place out when
 * the reader can't see its map, and then nothing is said here at all.
 *
 * On the front page it is the main party's. On the party page (IS-112) it is
 * the party being viewed (D168): pass `party`, and `trail` to list every stop
 * that can be placed, oldest first, under the line.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Section } from "../../ui/index.js";
import { fetchTrail, mapHref } from "../../api/maps.js";
import { fetchParties } from "../../api/parties.js";
import { sessionLabel } from "../../vocabulary.js";
import "./WhereParty.css";

function stopBits(stop, sessions) {
  const session = (sessions ?? []).find((s) => s.id === stop.session_id);
  return [
    session ? `after ${sessionLabel(session)}` : null,
    stop.days_on_road != null ? `${stop.days_on_road} ${stop.days_on_road === 1 ? "day" : "days"} on the road` : null,
  ].filter(Boolean);
}

export default function WhereParty({ campaignId, sessions, party: given, trail: showTrail = false }) {
  const [where, setWhere] = useState(null);
  const givenId = given?.id;
  useEffect(() => {
    let alive = true;
    (async () => {
      let party = given;
      if (!party) {
        const parties = await fetchParties(campaignId);
        party = (parties ?? []).find((p) => p.is_main) ?? (parties ?? [])[0];
      }
      if (!party) return null;
      const stops = ((await fetchTrail(campaignId, party.id)) ?? []).filter((s) => s.map_id);
      const last = stops[stops.length - 1];
      return last ? { party: { id: party.id, name: party.name }, stop: last, stops } : null;
    })()
      .then((w) => alive && setWhere(w))
      .catch(() => alive && setWhere(null));
    return () => {
      alive = false;
    };
    // `given` is read when the party changes, not on every render of its page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [campaignId, givenId]);

  // Another party's answer is not this one's while it loads.
  if (!where || (givenId && where.party.id !== givenId)) return null;
  const { party, stop, stops } = where;
  const bits = stopBits(stop, sessions);
  return (
    <Section title="Where the party is">
      <p className="wiki-where">
        <b>{party.name}</b> {stop.place ? `is at ${stop.place}` : "has stopped"}
        {bits.length > 0 && <span className="faint"> · {bits.join(" · ")}</span>}
        {" · "}
        <Link to={mapHref(campaignId, stop.map_id, stop.marker_id)}>See it on the map</Link>
      </p>
      {showTrail && stops.length > 1 && (
        <ol className="wiki-where__trail" aria-label={`${party.name}'s trail`}>
          {stops.map((s) => {
            const more = stopBits(s, sessions);
            return (
              <li key={s.id}>
                <Link to={mapHref(campaignId, s.map_id, s.marker_id)}>{s.place || "A spot on the map"}</Link>
                {more.length > 0 && <span className="faint"> · {more.join(" · ")}</span>}
              </li>
            );
          })}
        </ol>
      )}
    </Section>
  );
}
