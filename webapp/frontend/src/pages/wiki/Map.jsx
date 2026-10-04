/**
 * The map (WIKI-11, lane 8 page P7, #734; the drawing is lane6d `map`, Design
 * A's screen 9). `/campaigns/:id/wiki/map`, with `?map=` for one map and
 * `&marker=` for a marker on it.
 *
 * An atlas is a chain of maps: a marker opens the map of that place (IS-070,
 * `parent_marker_id` or the marker's `child_map_id`), with a trail of crumbs
 * back up. Travel links join markers across maps (IS-071). The party's trail
 * is one stop per place, each with its sessions and the days on the road
 * (IS-077, IS-093), and "The party is here" sits in the label of the town it
 * stands in (IS-082).
 *
 * **Who sees what is the server's.** Atlases, maps, markers, links and the
 * trail's places all arrive already cut to the reader; this page never
 * filters by audience. A GM's copy says how many GM-only markers it shows.
 *
 * **Keyboard.** The canvas pans with the arrow keys and zooms with + and −
 * and its buttons; every marker on it is a button; and "On this map" lists
 * every marker too (the text alternative, and a phone's easiest way in).
 *
 * **Departures, for want of a server (said rather than faked):**
 * - A marker can't be moved or renamed: there is no update route. Remove it
 *   and add it again.
 * - Travel links are listed and followed, but made only through the API
 *   (there is no picker of another map's markers yet).
 * - "Keep a filter" is not remembered between visits.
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
  Choices,
  Doc,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  Modal,
  Section,
  Select,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useRoster } from "../discussions/useTalk.js";
import {
  addTrailStop,
  createAtlas,
  createMap,
  createMarker,
  deleteMarker,
  fetchAtlases,
  fetchLinks,
  fetchMap,
  fetchMaps,
  fetchMarkers,
  fetchTrail,
  revealMarker,
  undoRevealMarker,
  uploadMapImage,
} from "../../api/maps.js";
import { fetchParties } from "../../api/parties.js";
import { fetchSessions } from "../../api/sessions.js";
import { sessionLabel, THE_MAP, WIKI } from "../../vocabulary.js";
import MapCanvas, { KIND_NAME } from "./MapCanvas.jsx";
import "./Map.css";

const FILTERS = [
  ["place", "Places"],
  ["quest", "Quests"],
  ["note", "Notes"],
  ["holding", "Holdings"],
  ["portal", "Travel links"],
  ["danger", "Dangers"],
  ["trail", "The party's trail"],
];

const PLAYER_KINDS = [
  { value: "note", label: "A note" },
  { value: "place", label: "A place" },
  { value: "danger", label: "Danger" },
];
const GM_KINDS = [...PLAYER_KINDS, { value: "quest", label: "A quest" }, { value: "holding", label: "A holding" }, { value: "portal", label: "A travel link" }];

const days = (n) => (n == null ? "" : `${n} ${n === 1 ? "day" : "days"} on the road`);

/* ── Loading the atlas world ─────────────────────────────────────────────── */

async function loadWorld(campaignId) {
  const [atlases, parties, sessions] = await Promise.all([
    fetchAtlases(campaignId),
    fetchParties(campaignId).catch(() => []),
    fetchSessions(campaignId).catch(() => []),
  ]);
  const lists = await Promise.all((atlases ?? []).map((a) => fetchMaps(campaignId, a.id)));
  const maps = lists.flat();
  const markerLists = await Promise.all(maps.map((m) => fetchMarkers(campaignId, m.id).catch(() => [])));
  const markersBy = Object.fromEntries(maps.map((m, i) => [m.id, markerLists[i] ?? []]));
  const party = (parties ?? []).find((p) => p.is_main) ?? (parties ?? [])[0] ?? null;
  const trail = party ? await fetchTrail(campaignId, party.id).catch(() => []) : [];
  return {
    atlases: atlases ?? [],
    maps,
    markersBy,
    party,
    trail: trail ?? [],
    sessions: Array.isArray(sessions) ? sessions : [],
  };
}

function rootOf(atlas, maps) {
  const mine = maps.filter((m) => m.atlas_id === atlas.id);
  return mine.find((m) => m.id === atlas.root_map_id) ?? mine.find((m) => !m.parent_marker_id) ?? mine[0] ?? null;
}

/* ── The selected marker's panel ─────────────────────────────────────────── */

function MarkerPanel({ campaignId, marker, world, links, gm, me, roster, onZoom, onTravel, onReveal, onRemove, onClose }) {
  const zoom = world.maps.find((m) => m.id === marker.child_map_id || m.parent_marker_id === marker.id);
  const mine = links.filter((l) => l.ends.some((e) => e.marker_id === marker.id));
  const isGmOnly = marker.audience?.kind === "gm";
  // A player is named ("added by Priya"); a GM never is (D174).
  const by = marker.created_by && (roster?.players ?? []).find((p) => p.user_id === marker.created_by)?.name;
  const canRemove = gm || marker.created_by === me;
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
      {marker.kind === "note" && (
        <p className="qmap__popmeta faint">
          {marker.audience?.kind === "mine" ? "Just them and the GMs" : marker.audience?.kind === "party" ? "The party" : "Everyone at the table"}
          {by ? ` · added by ${by}` : ""}
        </p>
      )}
      {marker.kind !== "note" && by && !gm && <p className="qmap__popmeta faint">Added by {by}</p>}
      {zoom && !marker.lore_entry_id && <p className="qmap__popmeta faint">Opens its own map.</p>}
      <div className="qmap__popacts">
        {zoom && (
          <Button size="sm" variant="primary" onClick={() => onZoom(zoom.id)}>
            Open the {zoom.name} map
          </Button>
        )}
        {mine.map((l) => {
          const far = l.ends.find((e) => e.marker_id !== marker.id) ?? l.ends[1];
          return (
            <Button key={l.id} size="sm" onClick={() => onTravel(far)}>
              Travel to {far.map_name}
            </Button>
          );
        })}
        {marker.lore_entry_id && (
          <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/${marker.lore_entry_id}`}>
            Open the page
          </Link>
        )}
        {gm && isGmOnly && (
          <Button size="sm" variant="primary" onClick={() => onReveal(marker)}>
            Reveal it…
          </Button>
        )}
        {canRemove && (
          <Button size="sm" variant="ghost" onClick={() => onRemove(marker)}>
            Remove
          </Button>
        )}
      </div>
    </div>
  );
}

function StopPanel({ place, sessions, onClose }) {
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
          return (
            <li key={s.id}>
              {sess ? sessionLabel(sess) : "Between sessions"}
              {sess?.title && sess.number != null ? ` · ${sess.title}` : ""}
              {s.days_on_road != null ? ` · ${days(s.days_on_road)}` : ""}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/* ── Dialogs ─────────────────────────────────────────────────────────────── */

function AddMarkerForm({ campaignId, mapId, spot, gm, roster, onDone, onCancel }) {
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState("note");
  const [line, setLine] = useState("");
  const [audience, setAudience] = useState(gm ? { kind: "table" } : { kind: "mine" });
  const save = useAsync(async () => {
    const marker = await createMarker(campaignId, mapId, {
      x: spot.x,
      y: spot.y,
      kind,
      label: label.trim(),
      line: line.trim() || null,
      audience: audience.kind === "chosen" ? audience : { kind: audience.kind },
    });
    onDone(marker);
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (label.trim()) save.run();
      }}
    >
      <Field label="What is here" required value={label} onChange={(e) => setLabel(e.target.value)} />
      <Select label="Kind" value={kind} onChange={(e) => setKind(e.target.value)} options={gm ? GM_KINDS : PLAYER_KINDS} />
      <Field label="A line about it (if you like)" value={line} onChange={(e) => setLine(e.target.value)} />
      {gm ? (
        <div className="form__row">
          <span className="form__lab">Who sees it</span>
          <AudienceControl
            value={audience}
            onChange={setAudience}
            roster={roster}
            gm
            use="article"
            options={["table", "party", "chosen", "gm"]}
            label="Who sees it"
          />
        </div>
      ) : (
        <Choices
          legend="Who sees it"
          name="marker-audience"
          value={audience.kind}
          onChange={(k) => setAudience({ kind: k })}
          options={[
            { value: "mine", title: "Just you and the GMs", description: "Nobody else, until you share it." },
            { value: "party", title: "The party", description: "Everyone who plays in it." },
            { value: "table", title: "Everyone at the table", description: "Every player and the GMs." },
          ]}
        />
      )}
      {save.failed && <InlineError onRetry={save.retry}>It wasn&rsquo;t added. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!label.trim() ? "Say what is here." : undefined}>
          Add it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function AddMapForm({ campaignId, world, current, onDone, onCancel }) {
  const here = current ? world.markersBy[current.id] ?? [] : [];
  const atlas = current ? world.atlases.find((a) => a.id === current.atlas_id) : null;
  const inside = [
    ...here.map((m) => ({ value: `marker:${m.id}`, label: `${current.name} · ${m.label} opens it` })),
    ...(atlas ? [{ value: `atlas:${atlas.id}`, label: `The ${atlas.name} atlas, at the top` }] : []),
    { value: "new", label: "Its own atlas" },
  ];
  const [name, setName] = useState("");
  const [where, setWhere] = useState(inside[0]?.value ?? "new");
  const [file, setFile] = useState(null);
  const save = useAsync(async () => {
    let atlasId;
    let parent = null;
    if (where === "new") {
      atlasId = (await createAtlas(campaignId, { name: name.trim() })).id;
    } else if (where.startsWith("atlas:")) {
      atlasId = where.slice(6);
    } else {
      atlasId = current.atlas_id;
      parent = where.slice(7);
    }
    const made = await createMap(campaignId, atlasId, { name: name.trim(), parent_marker_id: parent });
    const withImage = file ? await uploadMapImage(campaignId, made.id, file) : made;
    onDone(withImage);
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() && file) save.run();
      }}
    >
      <Field label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      <Select label="Inside" value={where} onChange={(e) => setWhere(e.target.value)} options={inside} />
      <Field
        label="The picture"
        type="file"
        accept="image/png,image/jpeg,image/webp"
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      <p className="faint qmap__hint">An image; there is no drawing tool. A big one is cut into tiles so it pans smoothly on a phone.</p>
      {save.failed && (
        <InlineError onRetry={save.retry}>The map didn&rsquo;t upload. {save.error?.message}</InlineError>
      )}
      <FormActions>
        <Button
          type="submit"
          variant="primary"
          busy={save.busy}
          why={!name.trim() ? "Give it a name." : !file ? "Choose the picture." : undefined}
        >
          {save.busy ? "Adding…" : "Add the map"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function EndedForm({ campaignId, party, markers, sessions, onDone, onCancel }) {
  const played = sessions
    .filter((s) => s.status === "completed" || s.status === "in_progress")
    .sort((a, b) => (b.number ?? 0) - (a.number ?? 0));
  const [sessionId, setSessionId] = useState(played[0]?.id ?? "");
  const [markerId, setMarkerId] = useState(markers[0]?.id ?? "");
  const [road, setRoad] = useState("");
  const save = useAsync(async () => {
    await addTrailStop(campaignId, party.id, {
      session_id: sessionId || null,
      marker_id: markerId,
      days_on_road: road === "" ? null : Number(road),
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (markerId) save.run();
      }}
    >
      <Select
        label="Which session"
        value={sessionId}
        onChange={(e) => setSessionId(e.target.value)}
        options={[...played.map((s) => ({ value: s.id, label: `${sessionLabel(s)}${s.title && s.number != null ? ` · ${s.title}` : ""}` })), { value: "", label: "Between sessions" }]}
      />
      <Select
        label="A place on the map"
        value={markerId}
        onChange={(e) => setMarkerId(e.target.value)}
        options={markers.map((m) => ({ value: m.id, label: m.label }))}
      />
      <Field label="Days on the road since the last stop" type="number" min="0" value={road} onChange={(e) => setRoad(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>The stop wasn&rsquo;t saved. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!markerId ? "Choose a place." : undefined}>
          Save the stop
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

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

  const load = useAsync(() => loadWorld(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);
  const world = load.result;

  const [off, setOff] = useState([]);
  const [placing, setPlacing] = useState(false);
  const [dialog, setDialog] = useState(null); // {kind: "marker"|"map"|"ended"|"reveal"|"remove", …}
  const [undo, setUndo] = useState(null); // {marker}
  const [problem, setProblem] = useState(null); // what just failed, in words
  const [canvas, setCanvas] = useState(null);
  const [links, setLinks] = useState([]);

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

  const openMap = (mapId, markerId) => {
    const n = new URLSearchParams();
    n.set("map", mapId);
    if (markerId) n.set("marker", markerId);
    setParams(n);
  };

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

  const onMap = useMemo(() => (current && world ? world.markersBy[current.id] ?? [] : []), [current, world]);
  const shown = useMemo(() => onMap.filter((m) => !off.includes(m.kind)), [onMap, off]);

  // The trail on this map: one stop per place, and where the party is now.
  const trailHere = useMemo(() => {
    if (!world || !current) return { line: [], places: [], here: null };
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
    const here = last && last.map_id === current.id && last.x != null ? { x: last.x, y: last.y, label: "The party is here" } : null;
    return { line: stops.map((s) => [s.x, s.y]), places, here };
  }, [world, current]);

  const showTrail = !off.includes("trail");
  const trail = useMemo(
    () => (showTrail ? { line: trailHere.line, places: trailHere.places } : null),
    [showTrail, trailHere],
  );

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
        <Banner kind="warn" title="The map did not load" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing on it has changed.
        </Banner>
      </Doc>
    );
  }

  const atlas = current ? world.atlases.find((a) => a.id === current.atlas_id) : null;
  const markerById = Object.fromEntries(Object.values(world.markersBy).flat().map((m) => [m.id, m]));
  const parentMap = (m) => {
    const via = m.parent_marker_id && markerById[m.parent_marker_id];
    if (via) return world.maps.find((x) => x.id === via.map_id) ?? null;
    const child = Object.values(world.markersBy).flat().find((mk) => mk.child_map_id === m.id);
    return child ? world.maps.find((x) => x.id === child.map_id) ?? null : null;
  };
  const crumbs = [];
  for (let m = current, i = 0; m && i < 8; m = parentMap(m), i += 1) crumbs.unshift(m);

  const gmOnly = gm ? shown.filter((m) => m.audience?.kind === "gm").length : 0;
  const sel = selected && (shown.find((m) => m.id === selected) ?? null);
  const selStop = selected?.startsWith("trail:") ? trailHere.places.find((p) => `trail:${p.key}` === selected) : null;
  const placesHere = onMap.filter((m) => ["place", "portal", "holding", "quest"].includes(m.kind));

  const lead = gm
    ? "Everything on it, including what the players can’t see. A place that has its own map opens it."
    : "The world as the party knows it, with the notes you’ve shared. A place that has its own map opens it.";

  const actions = (
    <span className="row-wrap">
      {current?.has_image && (
        <Button size="sm" onClick={() => setPlacing(true)} disabled={placing}>
          <Icon name="add" /> Add a marker
        </Button>
      )}
      {gm && (
        <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "map" })}>
          <Icon name="add" /> Add a map
        </Button>
      )}
      {gm && world.party && placesHere.length > 0 && (
        <Button size="sm" variant="ghost" onClick={() => setDialog({ kind: "ended" })}>
          Where the party ended…
        </Button>
      )}
    </span>
  );

  if (!current) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={THE_MAP} lead={lead}>
        <p className="muted">
          {gm ? "There are no maps yet." : "There are no maps yet. The GMs add them."}{" "}
          {gm && (
            <Button size="sm" variant="primary" onClick={() => setDialog({ kind: "map" })}>
              <Icon name="add" /> Add the first map
            </Button>
          )}
        </p>
        <Modal open={dialog?.kind === "map"} onClose={() => setDialog(null)} title="Add a map">
          {dialog?.kind === "map" && (
            <AddMapForm
              campaignId={campaignId}
              world={world}
              current={null}
              onDone={(m) => {
                setDialog(null);
                openMap(m.id);
                run();
              }}
              onCancel={() => setDialog(null)}
            />
          )}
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

      <div className="row-wrap qmap__filters" role="group" aria-label="Show on the map">
        {FILTERS.map(([k, l]) => (
          <ChipButton
            key={k}
            pressed={!off.includes(k)}
            onClick={() => setOff((o) => (o.includes(k) ? o.filter((x) => x !== k) : [...o, k]))}
          >
            <span className={`qmap__kind qmap__kind--${k}`} aria-hidden="true" />
            {l}
          </ChipButton>
        ))}
      </div>

      {problem && (
        <Banner kind="warn" title={problem} actions={<Button onClick={() => setProblem(null)}>Close</Button>} />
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
                  setProblem(`${undo.marker.label} is still showing. Try Undo again.`);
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
          title="Click or tap the map where it goes"
          actions={
            <>
              <Button
                onClick={() => {
                  setPlacing(false);
                  if (canvas) setDialog({ kind: "marker", spot: canvas.center() });
                }}
              >
                Put it in the middle
              </Button>
              <Button variant="ghost" onClick={() => setPlacing(false)}>
                Cancel
              </Button>
            </>
          }
        />
      )}
      {current.tiles_status === "cutting" && <Busy>Cutting {current.name} into tiles, so it pans smoothly on a phone…</Busy>}
      {current.tiles_status === "failed" && gm && (
        <Banner kind="warn" title={current.has_image ? "The map couldn’t be cut into tiles" : "The map’s picture couldn’t be used"}>
          {current.tiles_failure_reason || "Try its picture again."}
          {current.has_image && " It still shows, just more slowly."}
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
            placing={placing}
            onPick={(spot) => {
              setPlacing(false);
              setDialog({ kind: "marker", spot });
            }}
            onReady={setCanvas}
            label={`The map: ${current.name}. Arrow keys pan, plus and minus zoom. Every marker is also listed below it.`}
          />
        ) : (
          <div className="qmap__blank">
            <p className="muted">{gm ? `${current.name} has no picture yet.` : `${current.name} has nothing to see yet.`}</p>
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
            onClose={() => setSelected(null)}
          />
        )}
        {selStop && <StopPanel place={selStop} sessions={world.sessions} onClose={() => setSelected(null)} />}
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
        {current.scale_label && <span className="qmap__lvl">{current.scale_label}</span>}
      </div>

      <Section title={`On this map · ${shown.length}`}>
        {shown.length === 0 ? (
          <p className="muted">
            {onMap.length === 0 ? `${current.name} has no markers yet.` : "Nothing shows with these filters."}
          </p>
        ) : (
          <ul className="qmap__list">
            {shown.map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  className={`qmap__row${selected === m.id ? " is-sel" : ""}`}
                  aria-pressed={selected === m.id}
                  onClick={() => setSelected(selected === m.id ? null : m.id)}
                >
                  <span className={`qmap__kind qmap__kind--${m.kind}`} aria-hidden="true" />
                  <span className="qmap__rowlabel">{m.label}</span>
                  <span className="faint">{KIND_NAME[m.kind]}</span>
                  {m.audience?.kind === "gm" && <Chip kind="gm">GMs only</Chip>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>

      {world.trail.length > 0 && showTrail && (
        <Section title="The party’s trail">
          <ol className="qmap__trail">
            {world.trail.map((s) => {
              const sess = world.sessions.find((x) => x.id === s.session_id);
              const onThis = s.map_id === current.id;
              const other = !onThis && s.map_id ? world.maps.find((m) => m.id === s.map_id) : null;
              return (
                <li key={s.id}>
                  <b>{sess ? sessionLabel(sess) : "Between sessions"}</b>
                  {" · "}
                  {s.place ?? (s.map_id ? "a spot on the map" : "somewhere off your maps")}
                  {other && (
                    <>
                      {" · "}
                      <button type="button" className="linkish" onClick={() => openMap(other.id, s.marker_id)}>
                        on {other.name}
                      </button>
                    </>
                  )}
                  {s.days_on_road != null && <span className="faint"> · {days(s.days_on_road)}</span>}
                </li>
              );
            })}
          </ol>
        </Section>
      )}

      <Modal open={dialog?.kind === "marker"} onClose={() => setDialog(null)} title="Add a marker">
        {dialog?.kind === "marker" && (
          <AddMarkerForm
            campaignId={campaignId}
            mapId={current.id}
            spot={dialog.spot}
            gm={gm}
            roster={roster}
            onDone={(m) => {
              setDialog(null);
              run();
              setSelected(m.id);
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal open={dialog?.kind === "map"} onClose={() => setDialog(null)} title="Add a map">
        {dialog?.kind === "map" && (
          <AddMapForm
            campaignId={campaignId}
            world={world}
            current={current}
            onDone={(m) => {
              setDialog(null);
              openMap(m.id);
              run();
            }}
            onCancel={() => setDialog(null)}
          />
        )}
      </Modal>
      <Modal
        open={dialog?.kind === "ended"}
        onClose={() => setDialog(null)}
        title="Where did the party end up?"
      >
        {dialog?.kind === "ended" && (
          <EndedForm
            campaignId={campaignId}
            party={world.party}
            markers={placesHere}
            sessions={world.sessions}
            onDone={() => {
              setDialog(null);
              run();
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
        open={dialog?.kind === "remove"}
        onClose={() => setDialog(null)}
        tier="confirm"
        title={dialog?.marker ? `Remove ${dialog.marker.label}?` : "Remove it?"}
        consequence="It goes from the map for everyone who could see it."
        confirmLabel="Remove it"
        confirmVariant="danger"
        onConfirm={async () => {
          const m = dialog.marker;
          setDialog(null);
          try {
            await deleteMarker(campaignId, m.id);
            setSelected(null);
            run();
          } catch {
            setProblem(`${m.label} wasn’t removed; it is still on the map. Try again.`);
          }
        }}
      />
    </Doc>
  );
}
