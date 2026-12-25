/**
 * The map (WIKI-11, lane 8 page P7, #734; the drawing is lane6d `map`, Design
 * A's screen 9). `/campaigns/:id/wiki/map`, with `?map=` for one map and
 * `&marker=` for a marker on it.
 *
 * An atlas is a chain of maps: a marker opens the map of that place (IS-070,
 * `parent_marker_id` or the marker's `child_map_id`), with a trail of crumbs
 * back up that carry each map's level name. Travel links join markers across
 * maps (IS-071), made and removed here by a GM. The party's trail is one stop
 * per place, each with its sessions and the days on the road (IS-077,
 * IS-093), drawn across a travel link between maps (IS-078); "The party is
 * here" sits in the label of the town it stands in (IS-082), and a party on a
 * map below is shown at the marker that opens it (#593). A campaign with
 * more than one party has a switcher (D168).
 *
 * **Who sees what is the server's.** Atlases, maps, markers, links and the
 * trail's places all arrive already cut to the reader; this page never
 * filters by audience. A GM's copy says how many GM-only markers it shows,
 * and every marker a player added says whose it is and who sees it (IS-076).
 *
 * **What can be changed here** (#1260, #1263). A marker can be edited and
 * moved by a GM or by whoever added it (a player only as a note, place or
 * danger, with no links). A GM links markers to pages, holders and maps, and
 * to each other; keeps the list of an atlas's maps, renames them, changes
 * who sees them, replaces their pictures, and sends maps and atlases to the
 * bin and back. Every removal asks first, in the page, and every failure
 * shows the server's sentence with a way to try again.
 *
 * **Keyboard.** The canvas pans with the arrow keys and zooms with + and −
 * and its buttons; every marker on it is a button; and "On this map" lists
 * every marker too (the text alternative, and a phone's easiest way in).
 *
 * **Left as it was.** The Surface/Underground switch (IS-073) and trail
 * suggestions from the event log are deferred in the plan; a map's "inside"
 * (its opening marker) is chosen when the map is added.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import {
  AudienceControl,
  Banner,
  Busy,
  Button,
  Chip,
  ChipButton,
  Doc,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  Modal,
  Section,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useRoster } from "../discussions/useTalk.js";
import {
  addTrailStop,
  createLink,
  createMarker,
  deleteAtlas,
  deleteLink,
  deleteMap,
  deleteMarker,
  deleteTrailStop,
  moveTrailStop,
  fetchAtlases,
  fetchLinks,
  fetchMap,
  fetchMaps,
  fetchMarkers,
  fetchTrail,
  revealMarker,
  undoRevealMarker,
  updateMap,
  updateMarker,
} from "../../api/maps.js";
import { whyNot } from "../../utils/plainError.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchParties } from "../../api/parties.js";
import { fetchSessions } from "../../api/sessions.js";
import { sessionLabel, THE_MAP, WIKI } from "../../vocabulary.js";
import MapCanvas, { KIND_NAME } from "./MapCanvas.jsx";
import { LinkForm, MarkerForm, StopForm } from "./MapForms.jsx";
import { AddMapForm, AtlasSettingsForm, BinList, MapRow, MapSettingsForm, PictureForm } from "./MapManage.jsx";
import { carriedUp, openingMarker, trailAcross } from "./mapTrail.js";
import "./Map.css";

const FILTERS = [
  ["place", "Places"],
  ["quest", "Quests"],
  ["note", "Notes"],
  ["holding", "Holdings"],
  ["portal", "Portals"],
  ["danger", "Dangers"],
  ["trail", "The party’s trail"],
];

const TRASH_DAYS = 30;
const days = (n) => (n == null ? "" : `${n} ${n === 1 ? "day" : "days"} on the road`);

/** The kinds a reader has turned off, kept per campaign on this device. */
const filterKey = (campaignId) => `qb:map-filter:${campaignId}`;
function readOff(campaignId) {
  try {
    const v = JSON.parse(localStorage.getItem(filterKey(campaignId)) ?? "[]");
    return Array.isArray(v) ? v.filter((k) => FILTERS.some(([f]) => f === k)) : [];
  } catch {
    return [];
  }
}
function saveOff(campaignId, off) {
  try {
    localStorage.setItem(filterKey(campaignId), JSON.stringify(off));
  } catch {
    // Private mode or a full store: the filter just isn't kept.
  }
}

/* ── Loading the atlas world ─────────────────────────────────────────────── */

async function loadWorld(campaignId, wantedParty) {
  const [atlases, parties, sessions] = await Promise.all([
    fetchAtlases(campaignId),
    fetchParties(campaignId).catch(() => []),
    fetchSessions(campaignId).catch(() => []),
  ]);
  const lists = await Promise.all((atlases ?? []).map((a) => fetchMaps(campaignId, a.id)));
  const maps = lists.flat();
  // null: that map's markers couldn't be read, which isn't the same as none.
  const markerLists = await Promise.all(maps.map((m) => fetchMarkers(campaignId, m.id).then((l) => l ?? [], () => null)));
  const markersBy = Object.fromEntries(maps.map((m, i) => [m.id, markerLists[i] ?? []]));
  const unread = new Set(maps.filter((_, i) => markerLists[i] === null).map((m) => m.id));
  const all = Array.isArray(parties) ? parties : [];
  const party = all.find((p) => p.id === wantedParty) ?? all.find((p) => p.is_main) ?? all[0] ?? null;
  const trail = party ? await fetchTrail(campaignId, party.id).catch(() => []) : [];
  return {
    atlases: atlases ?? [],
    maps,
    markersBy,
    unread,
    parties: all,
    party,
    trail: trail ?? [],
    sessions: Array.isArray(sessions) ? sessions : [],
  };
}

function rootOf(atlas, maps) {
  const mine = maps.filter((m) => m.atlas_id === atlas.id);
  return mine.find((m) => m.id === atlas.root_map_id) ?? mine.find((m) => !m.parent_marker_id) ?? mine[0] ?? null;
}

/* ── Whose a marker is, and who sees it (IS-076) ─────────────────────────── */

function audienceText(marker, me, manyParties, roster) {
  const a = marker.audience;
  if (a?.kind === "mine")
    return marker.created_by === me ? "Only you and the GMs" : `${addedBy(marker, roster) ?? "Its owner"} and the GMs`;
  if (a?.kind === "party") return manyParties && a.party?.name ? `The party: ${a.party.name}` : "The party";
  if (a?.kind === "gm") return "GMs only";
  if (a?.kind === "chosen") return "People they chose";
  return "Everyone at the table";
}

/** The name of the player who added a marker, or undefined when a GM did (D174). */
const addedBy = (marker, roster) =>
  marker.created_by ? (roster?.players ?? []).find((p) => p.user_id === marker.created_by)?.name : undefined;

/* ── The selected marker's panel ─────────────────────────────────────────── */

function MarkerPanel({
  campaignId,
  marker,
  world,
  links,
  gm,
  me,
  roster,
  onZoom,
  onTravel,
  onReveal,
  onRemove,
  onEdit,
  onMove,
  onLink,
  onUnlink,
  onClose,
}) {
  const zoom = world.maps.find((m) => m.id === marker.child_map_id || m.parent_marker_id === marker.id);
  const mine = links.filter((l) => l.ends.some((e) => e.marker_id === marker.id));
  const isGmOnly = marker.audience?.kind === "gm";
  const by = addedBy(marker, roster);
  const mayChange = gm || marker.created_by === me;
  return (
    <div className={`qmap__pop${isGmOnly ? " qmap__pop--gm" : ""}`} role="group" aria-label={marker.label}>
      <div className="qmap__pophead">
        <span className="label">{KIND_NAME[marker.kind] ?? "Marker"}</span>
        {isGmOnly && <Chip kind="gm">GMs only</Chip>}
        <button type="button" className="qmap__x" onClick={onClose} aria-label="Close">
          <Icon name="close" />
        </button>
      </div>
      <div className="qmap__poptitle">{marker.label}</div>
      {marker.line && <p className="qmap__popbody">{marker.line}</p>}
      {(by || marker.kind === "note") && (
        <p className="qmap__popmeta faint">
          {audienceText(marker, me, world.parties.length > 1, roster)}
          {by ? ` · added by ${by}` : ""}
        </p>
      )}
      {zoom && !marker.lore_entry_id && <p className="qmap__popmeta faint">Opens its own map.</p>}
      {mine.map((l) => {
        const far = l.ends.find((e) => e.marker_id !== marker.id) ?? l.ends[1];
        return l.note ? (
          <p key={l.id} className="qmap__popmeta faint">
            {far.map_name}: {l.note}
          </p>
        ) : null;
      })}
      <div className="qmap__popacts">
        {zoom && (
          <Button size="sm" variant="primary" onClick={() => onZoom(zoom.id)}>
            Open the {zoom.name} map
          </Button>
        )}
        {mine.map((l) => {
          const far = l.ends.find((e) => e.marker_id !== marker.id) ?? l.ends[1];
          return (
            <span key={l.id} className="qmap__linkact">
              <Button size="sm" onClick={() => onTravel(far)}>
                Travel to {far.map_name}
                {l.audience === "gm" ? " · GMs only" : ""}
              </Button>
              {gm && (
                <Button size="sm" variant="ghost" onClick={() => onUnlink(l, far)} aria-label={`Remove the link to ${far.map_name}`}>
                  Remove
                </Button>
              )}
            </span>
          );
        })}
        {gm && marker.kind === "portal" && (
          <Button size="sm" onClick={() => onLink(marker)}>
            Link to another map…
          </Button>
        )}
        {marker.lore_entry_id && (
          <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/${marker.lore_entry_id}`}>
            Open the page
          </Link>
        )}
        {mayChange && (
          <Button size="sm" onClick={() => onEdit(marker)}>
            Edit
          </Button>
        )}
        {mayChange && (
          <Button size="sm" onClick={() => onMove(marker)}>
            Move
          </Button>
        )}
        {gm && isGmOnly && (
          <Button size="sm" variant="primary" onClick={() => onReveal(marker)}>
            Reveal it…
          </Button>
        )}
        {mayChange && (
          <Button size="sm" variant="ghost" onClick={() => onRemove(marker)}>
            Remove
          </Button>
        )}
      </div>
    </div>
  );
}

function StopPanel({ place, sessions, gm, onRemove, onClose }) {
  return (
    <div className="qmap__pop" role="group" aria-label={place.label}>
      <div className="qmap__pophead">
        <span className="label">The party&rsquo;s trail</span>
        <button type="button" className="qmap__x" onClick={onClose} aria-label="Close">
          <Icon name="close" />
        </button>
      </div>
      <div className="qmap__poptitle">{place.name}</div>
      <ul className="qmap__visits">
        {place.stops.map((s) => {
          const sess = sessions.find((x) => x.id === s.session_id);
          const text = `${sess ? sessionLabel(sess) : s.session_id ? "A session" : "Between sessions"}${sess?.title && sess.number != null ? ` · ${sess.title}` : ""}`;
          return (
            <li key={s.id}>
              {s.session_id ? <Link to={`/sessions/${s.session_id}`}>{text}</Link> : text}
              {s.days_on_road != null ? ` · ${days(s.days_on_road)}` : ""}
              {gm && (
                <>
                  {" "}
                  <Button size="sm" variant="ghost" onClick={() => onRemove(s)} aria-label={`Remove this stop, ${text}`}>
                    Remove this stop
                  </Button>
                </>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** The party's own marker (IS-082): where, which session, the days on the road. */
/* ── "On this map", kept short (#1276) ────────────────────────────────── */

/**
 * The markers under the map, by kind in the legend's order, each kind folded
 * with its count, and a search by name. While searching, every kind with a
 * match is open; the selected marker's kind is open too. Every marker is still
 * a button here: this list is the canvas's text alternative.
 */
function OnThisMap({ markers, selected, onSelect, describe }) {
  const [q, setQ] = useState("");
  const query = q.trim().toLocaleLowerCase();
  const found = query ? markers.filter((m) => m.label.toLocaleLowerCase().includes(query)) : markers;
  const kinds = FILTERS.filter(([k]) => k !== "trail")
    .map(([k, l]) => ({ kind: k, label: l, items: found.filter((m) => m.kind === k).sort((a, b) => a.label.localeCompare(b.label)) }))
    .filter((g) => g.items.length > 0);
  return (
    <div className="qmap__onmap">
      <Field label="Find a marker" type="search" value={q} autoComplete="off" onChange={(e) => setQ(e.target.value)} />
      {kinds.length === 0 && (
        <p className="muted" role="status">
          No marker matches.
        </p>
      )}
      {kinds.map((g) => (
        <details key={`${g.kind}${query ? "|q" : ""}`} className="qmap__kindgroup" open={Boolean(query) || g.items.some((m) => m.id === selected)}>
          <summary>
            <span className={`qmap__kind qmap__kind--${g.kind}`} aria-hidden="true" /> {g.label}
            <span className="faint"> · {g.items.length}</span>
          </summary>
          <ul className="qmap__list">
            {g.items.map((m) => {
              const about = describe(m);
              return (
                <li key={m.id}>
                  <button
                    type="button"
                    className={`qmap__row${selected === m.id ? " is-sel" : ""}`}
                    aria-pressed={selected === m.id}
                    onClick={() => onSelect(selected === m.id ? null : m.id)}
                  >
                    <span className={`qmap__kind qmap__kind--${m.kind}`} aria-hidden="true" />
                    <span className="qmap__rowlabel">{m.label}</span>
                    {about && <span className="faint">{about}</span>}
                    {m.audience?.kind === "gm" && <Chip kind="gm">GMs only</Chip>}
                  </button>
                </li>
              );
            })}
          </ul>
        </details>
      ))}
    </div>
  );
}

/* ── The party's trail, as a list (#1275) ────────────────────────────── */

/**
 * The trail in its groups, newest first: a session's own stops, or the stops
 * between two sessions, each group in the order the party went. These are the
 * groups a stop can be moved within.
 */
function trailGroups(trail) {
  const groups = [];
  for (const s of trail) {
    const key = `${s.after_session_number ?? "-"}|${s.session_id ?? "between"}`;
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.stops.push(s);
    else groups.push({ key, sessionId: s.session_id, stops: [s] });
  }
  return groups.reverse();
}

function stopWhere(s) {
  return s.place ?? (s.map_id ? "a spot on the map" : "somewhere off your maps");
}

/**
 * Each group is folded but the latest, so a long campaign's trail stays a
 * short list; its summary says the session, how many stops, and Show or Hide
 * (#1283). Choosing a stop's place on the map opens the groups it is in. A GM moves a
 * stop earlier or later within its group, and removes one.
 */
function TrailList({ groups, gm, sessionOf, currentId, maps, via, onOpenMap, onMove, onRemove, opened }) {
  return (
    <div className="qmap__trailgroups">
      {groups.map((g, gi) => {
        const sess = sessionOf(g.sessionId);
        const title = sess ? sessionLabel(sess) : g.sessionId ? "A session" : "Between sessions";
        const n = g.stops.length;
        return (
          <details key={g.key} className="qmap__trailgroup" open={gi === 0 || g.stops.some((s) => opened?.has(s.id))}>
            <summary>
              <b>{title}</b>
              {sess?.title && sess.number != null && <span> · {sess.title}</span>}
              <span className="faint"> · {n === 1 ? "one stop" : `${n} stops`}</span>
              {/* Says it opens (#1283): an older session's stops, and their
                  Remove and Earlier/Later, are inside. */}
              <span className="qmap__toggle" aria-hidden="true">
                <span className="qmap__toggle-show">Show</span>
                <span className="qmap__toggle-hide">Hide</span>
              </span>
            </summary>
            {g.sessionId && (
              <p className="qmap__trailsess">
                <Link to={`/sessions/${g.sessionId}`}>Open {title}</Link>
              </p>
            )}
            <ol className="qmap__trail">
              {g.stops.map((s, i) => {
                const other = s.map_id && s.map_id !== currentId ? maps.find((m) => m.id === s.map_id) : null;
                const where = stopWhere(s);
                return (
                  <li key={s.id}>
                    <span>
                      {where}
                      {other && (
                        <>
                          {" · "}
                          <button type="button" className="linkish" onClick={() => onOpenMap(other.id, s.marker_id)}>
                            on {other.name}
                          </button>
                        </>
                      )}
                      {s.jumped && <span className="faint"> · by portal or magic</span>}
                      {via[s.id] && <span className="faint"> · through {via[s.id]}</span>}
                      {s.days_on_road != null && <span className="faint"> · {days(s.days_on_road)}</span>}
                    </span>
                    {gm && (
                      <span className="qmap__trailacts">
                        {n > 1 && (
                          <>
                            <Button size="sm" variant="ghost" disabled={i === 0} onClick={() => onMove(s, "earlier")} aria-label={`Move earlier: ${where}`}>
                              Earlier
                            </Button>
                            <Button size="sm" variant="ghost" disabled={i === n - 1} onClick={() => onMove(s, "later")} aria-label={`Move later: ${where}`}>
                              Later
                            </Button>
                          </>
                        )}
                        <Button size="sm" variant="ghost" onClick={() => onRemove(s)} aria-label={`Remove this stop, ${where}`}>
                          Remove
                        </Button>
                      </span>
                    )}
                  </li>
                );
              })}
            </ol>
          </details>
        );
      })}
    </div>
  );
}

function PartyPanel({ here, party, manyParties, stop, session, maps, onOpen, onClose }) {
  const at = stop && maps.find((m) => m.id === stop.map_id);
  const text = session ? `${sessionLabel(session)}${session.title && session.number != null ? ` · ${session.title}` : ""}` : null;
  return (
    <div className="qmap__pop" role="group" aria-label="The party">
      <div className="qmap__pophead">
        <span className="label">The party</span>
        <button type="button" className="qmap__x" onClick={onClose} aria-label="Close">
          <Icon name="close" />
        </button>
      </div>
      <div className="qmap__poptitle">{here.label}</div>
      {manyParties && party && <p className="qmap__popmeta faint">{party.name}</p>}
      {stop && (
        <p className="qmap__popbody">
          {stop.place ? `At ${stop.place}` : "Stopped"}
          {at ? `, on ${at.name}` : ""}
        </p>
      )}
      {stop && (
        <p className="qmap__popmeta faint">
          {session && stop.session_id ? (
            <>
              After <Link to={`/sessions/${stop.session_id}`}>{text}</Link>
            </>
          ) : (
            "Between sessions"
          )}
          {stop.days_on_road != null ? ` · ${days(stop.days_on_road)}` : ""}
        </p>
      )}
      {here.below && stop && (
        <div className="qmap__popacts">
          <Button size="sm" variant="primary" onClick={onOpen}>
            Open the {here.below.name} map
          </Button>
        </div>
      )}
    </div>
  );
}

/* ── A small dialog the page itself owns ─────────────────────────────────── */

function RevealForm({ roster, marker, onReveal, onCancel }) {
  const [audience, setAudience] = useState({ kind: "table" });
  const save = useAsync(async () => onReveal(marker, audience));
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        save.run();
      }}
    >
      <div className="form__row">
        <span className="form__lab">Show it to</span>
        <AudienceControl value={audience} onChange={setAudience} roster={roster} gm use="article" options={["table", "party", "chosen"]} label="Show it to" />
      </div>
      {save.failed && <InlineError onRetry={save.retry}>It wasn&rsquo;t revealed. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          Reveal it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

export default function MapPage() {
  const { id: campaignId } = useParams();
  const [params, setParams] = useSearchParams();
  const { gm } = useIsGm(campaignId);
  const { user } = useAuth();
  const me = user?.id ?? null;
  const roster = useRoster(campaignId, me);

  const [partyId, setPartyId] = useState(null);
  const load = useAsync(() => loadWorld(campaignId, partyId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId, partyId]);
  // The last world stays on screen while the next one loads, so a reload after
  // an action doesn't blank the page (and the canvas) first.
  const [kept, setKept] = useState(null);
  if (load.result && load.result !== kept) setKept(load.result);
  const world = load.result ?? kept;

  const [off, setOff] = useState(() => readOff(campaignId));
  const [placing, setPlacing] = useState(null); // {kind: "marker"|"move"|"stop"|"linkend", …}
  const [dialog, setDialog] = useState(null);
  const [undo, setUndo] = useState(null); // {marker}
  const [problem, setProblem] = useState(null); // {text, retry?}: what just failed, in words
  const [canvas, setCanvas] = useState(null);
  const [links, setLinks] = useState([]);
  const [trashDays, setTrashDays] = useState(TRASH_DAYS);

  useEffect(() => {
    if (!gm) return undefined;
    let alive = true;
    fetchCampaign(campaignId)
      .then((c) => alive && Number.isFinite(c?.trash_retention_days) && setTrashDays(c.trash_retention_days))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [gm, campaignId]);

  const toggleKind = (k) =>
    setOff((o) => {
      const next = o.includes(k) ? o.filter((x) => x !== k) : [...o, k];
      saveOff(campaignId, next);
      return next;
    });

  const selected = params.get("marker");
  const setSelected = useCallback(
    (id) =>
      setParams(
        (p) => {
          const n = new URLSearchParams(p);
          if (id) n.set("marker", id);
          else n.delete("marker");
          return n;
        },
        { replace: true },
      ),
    [setParams],
  );

  const current = useMemo(() => {
    if (!world) return null;
    const asked = world.maps.find((m) => m.id === params.get("map"));
    if (asked) return asked;
    for (const a of world.atlases) {
      const r = rootOf(a, world.maps);
      if (r) return r;
    }
    return null;
  }, [world, params]);

  // A spot belongs to the map it was asked for on (#1720). Opening another one,
  // by a chip, a marker or Back, puts down a marker being added or moved and a
  // link's end; without this the next click there saved that map's position
  // onto this map's marker. A stop goes wherever the party went, so it stays.
  const [placingOver, setPlacingOver] = useState(null);
  if (current && current.id !== placingOver) {
    setPlacingOver(current.id);
    if (placing && placing.kind !== "stop" && placing.on !== current.id) setPlacing(null);
  }

  const openMap = (mapId, markerId) => {
    const n = new URLSearchParams();
    n.set("map", mapId);
    if (markerId) n.set("marker", markerId);
    setParams(n);
  };

  // Which markers open a map of their own, for the "+" on the canvas: stable,
  // because the canvas's redraw does not depend on the function.
  const opening = useMemo(() => {
    const ids = new Set();
    for (const m of world?.maps ?? []) if (m.parent_marker_id) ids.add(m.parent_marker_id);
    for (const list of Object.values(world?.markersBy ?? {})) for (const k of list) if (k.child_map_id) ids.add(k.id);
    return ids;
  }, [world]);
  const opensMap = useCallback((id) => opening.has(id), [opening]);

  // Travel links for the map on screen.
  useEffect(() => {
    if (!current) return undefined;
    let alive = true;
    fetchLinks(campaignId, current.id)
      .then((l) => alive && setLinks(Array.isArray(l) ? l : []))
      .catch(() => alive && setLinks([]));
    return () => {
      alive = false;
    };
  }, [campaignId, current]);

  // A map whose tiles are being cut is checked again until they are.
  useEffect(() => {
    if (!current || current.tiles_status !== "cutting") return undefined;
    const t = setInterval(() => {
      fetchMap(campaignId, current.id)
        .then((m) => {
          // Its tiles are cut; or its picture has just arrived (a map that
          // came in an import has none until the server has checked it, #991).
          if (m?.tiles_status && (m.tiles_status !== "cutting" || m.has_image !== current.has_image)) run();
        })
        .catch(() => {});
    }, 4000);
    return () => clearInterval(t);
  }, [campaignId, current, run]);

  // The GM has read why a new picture was refused; the map kept its old one.
  const dismissal = useAsync(async (mapId) => {
    await updateMap(campaignId, mapId, { picture_refusal_seen: true });
    run();
  });

  const onMap = useMemo(() => (current && world ? world.markersBy[current.id] ?? [] : []), [current, world]);
  const shown = useMemo(() => onMap.filter((m) => !off.includes(m.kind)), [onMap, off]);

  // The trail on this map: one stop per place, and where the party is now.
  const trailHere = useMemo(() => {
    if (!world || !current) return { lines: [], places: [], here: null, via: {} };
    const stops = world.trail.filter((s) => s.map_id === current.id && s.x != null);
    const byPlace = new Map();
    for (const s of stops) {
      const key = s.marker_id ?? `${Math.round(s.x)},${Math.round(s.y)}`;
      if (!byPlace.has(key)) byPlace.set(key, { key, x: s.x, y: s.y, name: s.place ?? "A stop", stops: [] });
      byPlace.get(key).stops.push(s);
    }
    const numberOf = (s) => world.sessions.find((x) => x.id === s.session_id)?.number;
    const places = [...byPlace.values()].map((p) => ({
      ...p,
      badge: p.stops.map(numberOf).filter((n) => n != null).join("·"),
      label: `${p.name}${p.stops.length ? `, ${p.stops.length === 1 ? "one visit" : `${p.stops.length} visits`}` : ""}`,
    }));
    const last = world.trail[world.trail.length - 1];
    let here = null;
    if (last && last.map_id === current.id && last.x != null) {
      here = { x: last.x, y: last.y, label: "The party is here" };
    } else {
      // On a map below this one: at the marker that opens that branch (#593).
      const up = carriedUp(world, current.id);
      if (up) here = { x: up.marker.x, y: up.marker.y, label: `The party is in ${up.below.name}`, exact: true, below: up.below };
    }
    const across = trailAcross(world.trail, current.id, links, onMap);
    return { lines: across.lines, places, here, via: across.via };
  }, [world, current, links, onMap]);

  const showTrail = !off.includes("trail");
  const trail = useMemo(
    () => (showTrail ? { lines: trailHere.lines, places: trailHere.places } : null),
    [showTrail, trailHere],
  );

  /** Run an action; if it fails say so in the server's words, with Retry. */
  const attempt = async (failure, fn) => {
    try {
      await fn();
      setProblem(null);
    } catch (e) {
      setProblem({ text: `${failure}${e?.message ? ` ${e.message}` : ""}`, retry: () => attempt(failure, fn) });
    }
  };

  if (load.status === "idle" || (load.busy && !world)) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={THE_MAP}>
        <Busy>Loading the map…</Busy>
      </Doc>
    );
  }
  if (load.failed && !world) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={THE_MAP}>
        <Banner kind="warn" title="The map didn’t load" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing on it has changed.
        </Banner>
      </Doc>
    );
  }

  const atlas = current ? world.atlases.find((a) => a.id === current.atlas_id) : null;
  const allMarkers = Object.values(world.markersBy).flat();
  const markerById = Object.fromEntries(allMarkers.map((m) => [m.id, m]));
  const parentMap = (m) => {
    const via = openingMarker(m, markerById, allMarkers);
    return via ? world.maps.find((x) => x.id === via.map_id) ?? null : null;
  };
  const crumbs = [];
  for (let m = current, i = 0; m && i < 8; m = parentMap(m), i += 1) crumbs.unshift(m);

  const gmOnly = gm ? shown.filter((m) => m.audience?.kind === "gm").length : 0;
  const sel = selected && (shown.find((m) => m.id === selected) ?? null);
  const selStop = selected?.startsWith("trail:") ? trailHere.places.find((p) => `trail:${p.key}` === selected) : null;
  const selHere = selected === "here" && showTrail ? trailHere.here : null;
  const lastStop = world.trail[world.trail.length - 1] ?? null;
  const manyParties = world.parties.length > 1;
  const atlasMaps = current ? world.maps.filter((m) => m.atlas_id === current.atlas_id) : [];
  const sessionOf = (id) => world.sessions.find((x) => x.id === id);

  const lead = gm
    ? "Everything, including what players can’t see. A place with its own map opens it."
    : "The world as the party knows it, with the notes you’ve shared. A place with its own map opens it.";

  const actions = (
    <span className="row-wrap">
      {current?.has_image && (
        <Button size="sm" onClick={() => setPlacing({ kind: "marker", on: current?.id })} disabled={Boolean(placing)}>
          <Icon name="add" /> Add a marker
        </Button>
      )}
      {gm && (
        <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "map" })}>
          <Icon name="add" /> Add a map
        </Button>
      )}
      {gm && world.party && current?.has_image && (
        <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "stopform" })}>
          Add a stop…
        </Button>
      )}
      {gm && (
        <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "bin" })}>
          Trash
        </Button>
      )}
    </span>
  );

  const addMapModal = (
    <Modal open={dialog?.kind === "map"} onClose={() => setDialog(null)} title="Add a map">
      {dialog?.kind === "map" && (
        <AddMapForm
          campaignId={campaignId}
          world={world}
          current={current}
          roster={roster}
          onDone={(m) => {
            setDialog(null);
            openMap(m.id);
            run();
          }}
          onCancel={() => setDialog(null)}
        />
      )}
    </Modal>
  );

  if (!current) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={THE_MAP} lead={lead} meta={gm ? actions : undefined}>
        <p className="muted">
          {gm ? "There are no maps yet." : "There are no maps yet. The GMs add them."}{" "}
          {gm && (
            <Button size="sm" variant="primary" onClick={() => setDialog({ kind: "map" })}>
              <Icon name="add" /> Add the first map
            </Button>
          )}
        </p>
        {addMapModal}
        <Modal open={dialog?.kind === "bin"} onClose={() => setDialog(null)} title="Maps in the trash">
          {dialog?.kind === "bin" && <BinList campaignId={campaignId} onRestored={run} />}
        </Modal>
      </Doc>
    );
  }

  const reveal = async (marker, audience) => {
    await revealMarker(campaignId, marker.id, audience);
    setDialog(null);
    setUndo({ marker });
    run();
  };

  /**
   * Save the stops of a plan from "Add a stop" in order, from stop *from*
   * (#1273, #1275): a marker straight away, a spot once it is picked (*spot*
   * is the one just picked, for stop *from*). Try again goes on from the
   * first stop not saved, so none is saved twice.
   */
  const saveStops = (plan, from = 0, spot = null) => {
    let next = from;
    attempt("The stop wasn’t saved.", async () => {
      while (next < plan.stops.length) {
        const st = plan.stops[next];
        let where;
        if (st.marker) where = { marker_id: st.marker.id };
        else if (spot && next === from) where = { map_id: current.id, x: spot.x, y: spot.y };
        else {
          if (next > from || spot) run();
          setPlacing({ kind: "stop", plan, index: next });
          return;
        }
        await addTrailStop(campaignId, world.party.id, {
          session_id: plan.sessionId,
          days_on_road: st.days,
          jumped: st.jumped,
          ...where,
        });
        next += 1;
      }
      run();
    });
  };

  /** A spot has been picked (or "Put it in the middle"): what it was for. */
  const pick = (spot) => {
    const what = placing;
    setPlacing(null);
    if (!what) return;
    if (what.kind === "marker") {
      setDialog({ kind: "marker", spot });
    } else if (what.kind === "move") {
      const m = what.marker;
      attempt(`${m.label} wasn’t moved.`, async () => {
        await updateMarker(campaignId, m.id, { x: spot.x, y: spot.y });
        run();
      });
    } else if (what.kind === "stop") {
      saveStops(what.plan, what.index, spot);
    } else if (what.kind === "linkend") {
      let made = null; // kept, so Retry after the link failed doesn't add a second marker
      const kind = what.audience === "gm" ? "gm" : "table";
      attempt("The link wasn’t made.", async () => {
        made ??= await createMarker(campaignId, current.id, {
          x: spot.x,
          y: spot.y,
          kind: "portal",
          label: `Portal to ${what.sameMap ? what.fromLabel : what.fromMapName}`,
          audience: { kind },
        });
        await createLink(campaignId, current.id, {
          from_marker_id: what.from,
          to_marker_id: made.id,
          note: what.note,
          audience: { kind },
        });
        setSelected(made.id);
        run();
      });
    }
  };

  const placingTitle =
    placing?.kind === "marker"
      ? "Click or tap the map where it goes"
      : placing?.kind === "stop"
        ? placing.plan.stops[placing.index].prompt
        : "Click or tap where it goes";
  const partySwitch = manyParties && (
    <div className="row-wrap qmap__parties" role="group" aria-label="Party">
      {world.parties.map((p) => (
        <ChipButton
          key={p.id}
          pressed={p.id === world.party?.id}
          onClick={() => {
            setPartyId(p.id);
            if (selected === "here" || selected?.startsWith("trail:")) setSelected(null);
          }}
        >
          {p.name}
        </ChipButton>
      ))}
    </div>
  );

  return (
    <Doc className="qb qb-wiki qmap" label={WIKI} title={THE_MAP} lead={lead} meta={actions}>
      <div className="qmap__top">
        <div className="qmap__where">
          <span className="label">
            Atlas · {atlas?.name}
            {atlas?.audience?.kind === "gm" && " · GMs only"}
          </span>
          <nav className="qmap__crumbs" aria-label="Map levels">
            {crumbs.map((m, i) =>
              i === crumbs.length - 1 ? (
                <span key={m.id} className="qmap__crumb is-here" aria-current="page">
                  {m.scale_label && <span className="qmap__lvl">{m.scale_label}</span>}
                  {m.name}
                </span>
              ) : (
                <span key={m.id} className="qmap__crumbwrap">
                  <button type="button" className="qmap__crumb" onClick={() => openMap(m.id)}>
                    {m.scale_label && <span className="qmap__lvl">{m.scale_label}</span>}
                    {m.name}
                  </button>
                  <span className="qmap__sep" aria-hidden="true">
                    ›
                  </span>
                </span>
              ),
            )}
          </nav>
        </div>
        {gmOnly > 0 && (
          <span className="qmap__gmnote faint">
            GM view · {gmOnly} GM-only marker{gmOnly > 1 ? "s" : ""} shown
          </span>
        )}
      </div>

      {world.atlases.length > 1 && (
        <div className="row-wrap qmap__atlases" role="group" aria-label="Atlas">
          {world.atlases.map((a) => (
            <ChipButton
              key={a.id}
              pressed={a.id === current.atlas_id}
              onClick={() => {
                const r = rootOf(a, world.maps);
                if (r) openMap(r.id);
              }}
            >
              {a.name}
              {a.audience?.kind === "gm" ? " · GMs only" : ""}
            </ChipButton>
          ))}
        </div>
      )}

      {partySwitch}

      <div className="row-wrap qmap__filters" role="group" aria-label="Show on the map">
        {FILTERS.map(([k, l]) => (
          <ChipButton key={k} pressed={!off.includes(k)} onClick={() => toggleKind(k)}>
            <span className={`qmap__kind qmap__kind--${k}`} aria-hidden="true" />
            {l}
          </ChipButton>
        ))}
      </div>

      {problem && (
        <Banner
          kind="warn"
          title={problem.text}
          actions={
            <>
              {problem.retry && <Button onClick={problem.retry}>Try again</Button>}
              <Button variant="ghost" onClick={() => setProblem(null)}>
                Close
              </Button>
            </>
          }
        />
      )}
      {undo && (
        <Banner
          kind="quiet"
          title={`${undo.marker.label} is on the players’ map`}
          actions={
            <Button
              onClick={async () => {
                try {
                  await undoRevealMarker(campaignId, undo.marker.id);
                  setUndo(null);
                  run();
                } catch {
                  setProblem({ text: `${undo.marker.label} is still showing. Try Undo again.` });
                }
              }}
            >
              Undo
            </Button>
          }
        >
          The people you chose can see it now.
        </Banner>
      )}
      {placing && (
        <Banner
          kind="quiet"
          title={placingTitle}
          actions={
            <>
              <Button onClick={() => canvas && pick(canvas.center())}>Put it in the middle</Button>
              <Button variant="ghost" onClick={() => setPlacing(null)}>
                Cancel
              </Button>
            </>
          }
        />
      )}
      {current.tiles_status === "cutting" && <Busy>Cutting {current.name} into tiles, so it pans smoothly on a phone…</Busy>}
      {current.tiles_status === "ready" && current.tiles_failure_reason && gm && (
        <Banner
          kind="warn"
          title="The new picture couldn’t be used"
          actions={
            <>
              <Button onClick={() => setDialog({ kind: "picture", map: current })}>Try another picture</Button>
              <Button variant="ghost" busy={dismissal.busy} onClick={() => dismissal.run(current.id)}>
                Dismiss
              </Button>
            </>
          }
        >
          {current.tiles_failure_reason}
          {dismissal.failed && <InlineError>{whyNot(dismissal.error, "dismiss this")}</InlineError>}
        </Banner>
      )}
      {current.tiles_status === "failed" && gm && (
        <Banner
          kind="warn"
          title={current.has_image ? "The map couldn’t be cut into tiles" : "The map’s picture couldn’t be used"}
          actions={
            <Button onClick={() => setDialog({ kind: "picture", map: current })}>
              {current.has_image ? "Replace the picture" : "Add the picture"}
            </Button>
          }
        >
          {current.tiles_failure_reason || "Try its picture again."}
          {current.has_image && " It still shows, more slowly."}
        </Banner>
      )}

      <div className="qmap__frame">
        {current.has_image ? (
          <MapCanvas
            campaignId={campaignId}
            map={current}
            markers={shown}
            selected={selected}
            onSelect={setSelected}
            here={showTrail ? trailHere.here : null}
            trail={trail}
            placing={Boolean(placing)}
            onPick={pick}
            onReady={setCanvas}
            opensMap={opensMap}
            label={`The map: ${current.name}. Arrow keys pan, plus and minus zoom. Every marker is also listed below it.`}
          />
        ) : (
          <div className="qmap__blank">
            <p className="muted">{gm ? `${current.name} has no picture yet.` : `${current.name} has nothing to see yet.`}</p>
            {gm && current.tiles_status !== "cutting" && (
              <Button size="sm" variant="primary" onClick={() => setDialog({ kind: "picture", map: current })}>
                Add the picture
              </Button>
            )}
          </div>
        )}
        {sel && (
          <MarkerPanel
            campaignId={campaignId}
            marker={sel}
            world={world}
            links={links}
            gm={gm}
            me={me}
            roster={roster}
            onZoom={(id) => openMap(id)}
            onTravel={(far) => openMap(far.map_id, far.marker_id)}
            onReveal={(m) => setDialog({ kind: "reveal", marker: m })}
            onRemove={(m) => setDialog({ kind: "remove", marker: m })}
            onEdit={(m) => setDialog({ kind: "edit", marker: m })}
            onMove={(m) => setPlacing({ kind: "move", on: current.id, marker: m })}
            onLink={(m) => setDialog({ kind: "link", marker: m })}
            onUnlink={(link, far) => setDialog({ kind: "unlink", link, far })}
            onClose={() => setSelected(null)}
          />
        )}
        {selStop && (
          <StopPanel
            place={selStop}
            sessions={world.sessions}
            gm={gm}
            onRemove={(s) => setDialog({ kind: "stop", stop: s })}
            onClose={() => setSelected(null)}
          />
        )}
        {selHere && (
          <PartyPanel
            here={selHere}
            party={world.party}
            manyParties={manyParties}
            stop={lastStop}
            session={lastStop ? sessionOf(lastStop.session_id) : null}
            maps={world.maps}
            onOpen={() => lastStop && openMap(lastStop.map_id, lastStop.marker_id)}
            onClose={() => setSelected(null)}
          />
        )}
      </div>

      <div className="qmap__legend" aria-hidden="true">
        {FILTERS.map(([k, l]) => (
          <span key={k}>
            <span className={`qmap__kind qmap__kind--${k}`} />
            {l}
          </span>
        ))}
        {gm && (
          <span>
            <span className="qmap__kind qmap__kind--gm" />
            GMs only
          </span>
        )}
      </div>

      <Section title={`On this map · ${shown.length}`}>
        {world.unread.has(current.id) ? (
          <InlineError onRetry={load.retry}>The markers on {current.name} didn’t load.</InlineError>
        ) : shown.length === 0 ? (
          <p className="muted">
            {onMap.length === 0 ? `${current.name} has no markers yet.` : "Nothing shows with these filters."}
          </p>
        ) : (
          <OnThisMap
            markers={shown}
            selected={selected}
            onSelect={setSelected}
            describe={(m) => {
              const by = addedBy(m, roster);
              return by ? `${by} · ${audienceText(m, me, manyParties, roster)}` : null;
            }}
          />
        )}
      </Section>

      {gm && (
        <Section title={`Maps in this atlas · ${atlasMaps.length}`}>
          <ul className="qmap__bin">
            {atlasMaps.map((m) => (
              <MapRow
                key={m.id}
                map={m}
                here={m.id === current.id}
                onOpen={() => openMap(m.id)}
                onSettings={() => setDialog({ kind: "mapSettings", map: m })}
              />
            ))}
          </ul>
          {atlas && (
            <p>
              <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "atlasSettings", atlas })}>
                Atlas settings
              </Button>
            </p>
          )}
        </Section>
      )}

      {world.trail.length > 0 && showTrail && (
        <Section title="The party’s trail">
          <TrailList
            groups={trailGroups(world.trail)}
            gm={gm}
            sessionOf={sessionOf}
            currentId={current.id}
            maps={world.maps}
            via={trailHere.via}
            onOpenMap={openMap}
            onMove={(s, direction) =>
              attempt("The stop wasn’t moved.", async () => {
                await moveTrailStop(campaignId, world.party.id, s.id, direction);
                run();
              })
            }
            onRemove={(s) => setDialog({ kind: "stop", stop: s })}
            opened={selStop ? new Set(selStop.stops.map((s) => s.id)) : null}
          />
        </Section>
      )}

      <Modal open={dialog?.kind === "marker"} onClose={() => setDialog(null)} title="Add a marker">
        {dialog?.kind === "marker" && (
          <MarkerForm
            campaignId={campaignId}
            mapId={current.id}
            spot={dialog.spot}
            gm={gm}
            roster={roster}
            world={world}
            partyId={world.party?.id}
            onDone={(m) => {
              setDialog(null);
              run();
              setSelected(m.id);
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal open={dialog?.kind === "edit"} onClose={() => setDialog(null)} title={dialog?.marker ? `Edit ${dialog.marker.label}` : "Edit"}>
        {dialog?.kind === "edit" && (
          <MarkerForm
            campaignId={campaignId}
            mapId={current.id}
            marker={dialog.marker}
            gm={gm}
            roster={roster}
            world={world}
            partyId={world.party?.id}
            onDone={() => {
              setDialog(null);
              run();
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "link"}
        onClose={() => setDialog(null)}
        title={dialog?.marker ? `Link ${dialog.marker.label} to another map` : "Link to another map"}
      >
        {dialog?.kind === "link" && (
          <LinkForm
            campaignId={campaignId}
            marker={dialog.marker}
            world={world}
            current={current}
            onDone={() => {
              setDialog(null);
              run();
            }}
            onPlace={({ mapId, note, audience }) => {
              const from = dialog.marker;
              setDialog(null);
              if (mapId !== current.id) openMap(mapId);
              setPlacing({ kind: "linkend", on: mapId, from: from.id, fromMapName: current.name, fromLabel: from.label, sameMap: mapId === current.id, note, audience });
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      {addMapModal}
      <Modal open={dialog?.kind === "stopform"} onClose={() => setDialog(null)} title="Add a stop">
        {dialog?.kind === "stopform" && (
          <StopForm
            campaignId={campaignId}
            markers={onMap}
            allMarkers={Object.values(world.markersBy).flat()}
            lastStop={lastStop}
            maps={world.maps}
            currentMapId={current.id}
            sessions={world.sessions}
            onPlan={(plan) => {
              setDialog(null);
              saveStops(plan);
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal open={dialog?.kind === "reveal"} onClose={() => setDialog(null)} title={dialog?.marker ? `Reveal ${dialog.marker.label}` : "Reveal it"}>
        {dialog?.kind === "reveal" && (
          <RevealForm roster={roster} marker={dialog.marker} onReveal={reveal} onCancel={() => setDialog(null)} />
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "mapSettings"}
        onClose={() => setDialog(null)}
        title={dialog?.map ? `Settings for ${dialog.map.name}` : "Settings"}
      >
        {dialog?.kind === "mapSettings" && (
          <MapSettingsForm
            campaignId={campaignId}
            map={dialog.map}
            roster={roster}
            onDone={() => {
              setDialog(null);
              run();
            }}
            onPicture={() => setDialog({ kind: "picture", map: dialog.map })}
            onDelete={() => setDialog({ kind: "deleteMap", map: dialog.map })}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "atlasSettings"}
        onClose={() => setDialog(null)}
        title={dialog?.atlas ? `Settings for the ${dialog.atlas.name} atlas` : "Settings"}
      >
        {dialog?.kind === "atlasSettings" && (
          <AtlasSettingsForm
            campaignId={campaignId}
            atlas={dialog.atlas}
            maps={world.maps.filter((m) => m.atlas_id === dialog.atlas.id)}
            roster={roster}
            onDone={() => {
              setDialog(null);
              run();
            }}
            onDelete={() => setDialog({ kind: "deleteAtlas", atlas: dialog.atlas })}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "picture"}
        onClose={() => setDialog(null)}
        title={dialog?.map ? `${dialog.map.has_image ? "Replace" : "Add"} the picture of ${dialog.map.name}` : "The picture"}
      >
        {dialog?.kind === "picture" && (
          <PictureForm
            campaignId={campaignId}
            map={dialog.map}
            onDone={() => {
              setDialog(null);
              run();
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal open={dialog?.kind === "bin"} onClose={() => setDialog(null)} title="Maps in the trash">
        {dialog?.kind === "bin" && <BinList campaignId={campaignId} onRestored={run} />}
      </Modal>

      <Modal
        open={dialog?.kind === "remove"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title={dialog?.marker ? `Remove ${dialog.marker.label}?` : "Remove it?"}
        consequence="It goes from the map for everyone who could see it."
        confirmLabel="Remove it"
        confirmVariant="danger"
        onConfirm={() => {
          const m = dialog.marker;
          setDialog(null);
          attempt(`${m.label} wasn’t removed; it is still on the map.`, async () => {
            await deleteMarker(campaignId, m.id);
            setSelected(null);
            run();
          });
        }}
      />
      <Modal
        open={dialog?.kind === "stop"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title="Take this stop off the trail?"
        consequence="The trail goes on without it. The session keeps everything else."
        confirmLabel="Remove this stop"
        confirmVariant="danger"
        onConfirm={() => {
          const s = dialog.stop;
          setDialog(null);
          attempt("The stop wasn’t removed; it is still on the trail.", async () => {
            await deleteTrailStop(campaignId, world.party.id, s.id);
            setSelected(null);
            run();
          });
        }}
      />
      <Modal
        open={dialog?.kind === "unlink"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title={dialog?.far ? `Remove the link to ${dialog.far.map_name}?` : "Remove the link?"}
        consequence="Both markers stay. Nobody can travel between them any more."
        confirmLabel="Remove the link"
        confirmVariant="danger"
        onConfirm={() => {
          const { link, far } = dialog;
          setDialog(null);
          attempt(`The link to ${far.map_name} wasn’t removed.`, async () => {
            await deleteLink(campaignId, link.id);
            run();
            setLinks((l) => l.filter((x) => x.id !== link.id));
          });
        }}
      />
      <Modal
        open={dialog?.kind === "deleteMap"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title={dialog?.map ? `Delete ${dialog.map.name}?` : "Delete it?"}
        consequence={`It goes to the trash with its markers, and can be restored for ${trashDays} days.`}
        confirmLabel="Delete the map"
        confirmVariant="danger"
        onConfirm={() => {
          const m = dialog.map;
          setDialog(null);
          attempt(`${m.name} wasn’t deleted.`, async () => {
            await deleteMap(campaignId, m.id);
            if (m.id === current.id) setParams(new URLSearchParams(), { replace: true });
            run();
          });
        }}
      />
      <Modal
        open={dialog?.kind === "deleteAtlas"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title={dialog?.atlas ? `Delete the ${dialog.atlas.name} atlas?` : "Delete it?"}
        consequence={`It goes to the trash with all its maps, and can be restored for ${trashDays} days.`}
        confirmLabel="Delete the atlas"
        confirmVariant="danger"
        onConfirm={() => {
          const a = dialog.atlas;
          setDialog(null);
          attempt(`The ${a.name} atlas wasn’t deleted.`, async () => {
            await deleteAtlas(campaignId, a.id);
            if (a.id === current.atlas_id) setParams(new URLSearchParams(), { replace: true });
            run();
          });
        }}
      />
    </Doc>
  );
}
