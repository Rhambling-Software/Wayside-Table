/**
 * The map's marker, travel-link and trail dialogs (WIKI-11, #1260, #1263).
 * They send what the server takes and show the server's own sentence when it
 * says no (`{detail}` arrives as the error's message), with a way to try again.
 */

import { useEffect, useState } from "react";
import { AudienceControl, Button, Choices, Field, Form, FormActions, InlineError, Select, useAsync } from "../../ui/index.js";
import { sameAudience } from "../../ui/AudiencePicker/audience.js";
import { ArticlePicker } from "../prep/tools/ArticlePicker.jsx";
import { addTrailStop, createLink, createMarker, updateMarker } from "../../api/maps.js";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { sessionLabel } from "../../vocabulary.js";
import { KIND_NAME } from "./MapCanvas.jsx";

export const PLAYER_KINDS = [
  { value: "note", label: "A note" },
  { value: "place", label: "A place" },
  { value: "danger", label: "Danger" },
];
export const GM_KINDS = [
  ...PLAYER_KINDS,
  { value: "quest", label: "A quest" },
  { value: "holding", label: "A holding" },
  { value: "portal", label: "A travel link" },
];

/** An audience as the server takes it; a party names which one (D168). */
export function audienceWire(audience, partyId) {
  if (audience.kind === "chosen") return audience;
  if (audience.kind === "party") {
    const id = audience.party?.id ?? audience.party_id ?? partyId;
    return id ? { kind: "party", party_id: id } : { kind: "party" };
  }
  return { kind: audience.kind };
}

export function sameAudienceChoice(a, b) {
  if (a.kind === "party" && b.kind === "party") {
    return (a.party?.id ?? null) === (b.party?.id ?? null) || !a.party?.id || !b.party?.id;
  }
  return sameAudience(a, b);
}

/** The picked page, with its title looked up when only its id is known. */
function usePage(campaignId, id) {
  // Until the title arrives the chip says so, rather than a label that reads
  // like an answer; a page this reader can't open says that instead.
  const [page, setPage] = useState(id ? { id, title: "Loading the page…" } : null);
  useEffect(() => {
    if (!id) return undefined;
    let alive = true;
    const named = (title) => alive && setPage((p) => (p?.id === id ? { id, title } : p));
    fetchLoreEntry(campaignId, id)
      .then((e) => named(e?.title || "A page you can’t open"))
      .catch(() => named("A page you can’t open"));
    return () => {
      alive = false;
    };
  }, [campaignId, id]);
  return [page, setPage];
}

/** Add a marker (`marker` absent) or edit one. */
export function MarkerForm({ campaignId, mapId, spot, marker, gm, roster, world, partyId, onDone, onCancel }) {
  const editing = Boolean(marker);
  const [label, setLabel] = useState(marker?.label ?? "");
  const [kind, setKind] = useState(marker?.kind ?? "note");
  const [line, setLine] = useState(marker?.line ?? "");
  const [audience, setAudience] = useState(marker?.audience ?? (gm ? { kind: "table" } : { kind: "mine" }));
  const [page, setPage] = usePage(campaignId, marker?.lore_entry_id ?? null);
  const [holder, setHolder] = usePage(campaignId, marker?.org_entry_id ?? null);
  const [opens, setOpens] = useState(marker?.child_map_id ?? "");
  const mapOptions = [
    { value: "", label: "No map" },
    ...world.maps
      .filter((m) => m.id !== mapId)
      .map((m) => ({
        value: m.id,
        label: `${world.atlases.find((a) => a.id === m.atlas_id)?.name ?? "Atlas"} · ${m.name}`,
      })),
  ];
  const audienceOptions = ["table", "party", "chosen", "gm", ...(audience.kind === "mine" ? ["mine"] : [])];

  const save = useAsync(async () => {
    const text = label.trim();
    const about = line.trim() || null;
    const heldBy = kind === "holding" ? holder?.id ?? null : null;
    if (!editing) {
      const body = {
        x: spot.x,
        y: spot.y,
        kind,
        label: text,
        line: about,
        audience: audienceWire(audience, partyId),
      };
      if (gm && page) body.lore_entry_id = page.id;
      if (gm && heldBy) body.org_entry_id = heldBy;
      if (gm && opens) body.child_map_id = opens;
      onDone(await createMarker(campaignId, mapId, body));
      return;
    }
    const body = {};
    if (text !== marker.label) body.label = text;
    if (about !== (marker.line || null)) body.line = about;
    if (kind !== marker.kind) body.kind = kind;
    if (gm) {
      if ((page?.id ?? null) !== (marker.lore_entry_id ?? null)) body.lore_entry_id = page?.id ?? null;
      if ((heldBy ?? null) !== (marker.org_entry_id ?? null)) body.org_entry_id = heldBy;
      if ((opens || null) !== (marker.child_map_id ?? null)) body.child_map_id = opens || null;
    }
    if (!sameAudienceChoice(audience, marker.audience)) body.audience = audienceWire(audience, partyId);
    onDone(Object.keys(body).length ? await updateMarker(campaignId, marker.id, body) : marker);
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
            options={audienceOptions}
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
      {gm && <ArticlePicker campaignId={campaignId} label="The page it’s about" value={page} onChange={setPage} />}
      {gm && kind === "holding" && (
        <ArticlePicker
          campaignId={campaignId}
          label="Held by"
          value={holder}
          onChange={setHolder}
          entryType="organization"
        />
      )}
      {gm && (
        <Select label="Opens this map" value={opens} onChange={(e) => setOpens(e.target.value)} options={mapOptions} />
      )}
      {save.failed && <InlineError onRetry={save.retry}>{editing ? "It wasn’t saved." : "It wasn’t added."} {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!label.trim() ? "Say what is here." : undefined}>
          {editing ? "Save it" : "Add it"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** "Link to another map…": which map, which marker on it (or a new one, placed), a note, who sees it. */
export function LinkForm({ campaignId, marker, world, current, onDone, onPlace, onCancel }) {
  const others = world.maps.filter((m) => m.id !== current.id);
  const [mapId, setMapId] = useState(others[0]?.id ?? "");
  const there = world.markersBy[mapId] ?? [];
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [who, setWho] = useState("table");
  const choice = target && there.some((m) => m.id === target) ? target : "new";
  const save = useAsync(async () => {
    if (choice === "new") {
      onPlace({ mapId, note: note.trim() || null, audience: who });
      return;
    }
    await createLink(campaignId, current.id, {
      from_marker_id: marker.id,
      to_marker_id: choice,
      note: note.trim() || null,
      audience: { kind: who },
    });
    onDone();
  });
  if (others.length === 0) {
    return (
      <Form onSubmit={(e) => e.preventDefault()}>
        <p className="muted">There is no other map to link to yet.</p>
        <FormActions>
          <Button variant="ghost" onClick={onCancel}>
            Close
          </Button>
        </FormActions>
      </Form>
    );
  }
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (mapId) save.run();
      }}
    >
      <Select
        label="Which map"
        value={mapId}
        onChange={(e) => {
          setMapId(e.target.value);
          setTarget("");
        }}
        options={others.map((m) => ({
          value: m.id,
          label: `${world.atlases.find((a) => a.id === m.atlas_id)?.name ?? "Atlas"} · ${m.name}`,
        }))}
      />
      <Select
        label="Which marker"
        value={choice}
        onChange={(e) => setTarget(e.target.value)}
        options={[
          ...there.map((m) => ({ value: m.id, label: `${m.label} · ${KIND_NAME[m.kind] ?? "Marker"}` })),
          { value: "new", label: "A new travel link marker there…" },
        ]}
      />
      <Field label="A note" value={note} onChange={(e) => setNote(e.target.value)} />
      <Choices
        legend="Who sees it"
        name="link-audience"
        value={who}
        onChange={setWho}
        options={[
          { value: "table", title: "Everyone at the table" },
          { value: "gm", title: "GMs only" },
        ]}
      />
      {save.failed && <InlineError onRetry={save.retry}>The link wasn’t made. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {choice === "new" ? "Choose the spot" : "Link them"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** How many markers the stop form lists before it asks for a search. */
const MARKERS_SHOWN = 8;

/**
 * "Where did the party end up?": a marker, or a spot on the map.
 *
 * The marker is found by searching its name, not picked from a dropdown
 * (#1271): a long campaign's map holds dozens of markers, or hundreds. Every
 * kind is offered, a danger or a note as much as a place. With no marker
 * chosen, the form goes on to choose a spot on the map.
 */
export function EndedForm({ campaignId, party, markers, sessions, onDone, onSpot, onCancel }) {
  const played = sessions
    .filter((s) => s.status === "completed" || s.status === "in_progress")
    .sort((a, b) => (b.number ?? 0) - (a.number ?? 0));
  const [sessionId, setSessionId] = useState(played[0]?.id ?? "");
  const [marker, setMarker] = useState(null);
  const [q, setQ] = useState("");
  const [road, setRoad] = useState("");
  const days = road === "" ? null : Number(road);
  const query = q.trim().toLocaleLowerCase();
  const matching = [...markers]
    .sort((a, b) => a.label.localeCompare(b.label))
    .filter((m) => !query || m.label.toLocaleLowerCase().includes(query));
  const shown = matching.slice(0, MARKERS_SHOWN);
  const more = matching.length - shown.length;
  const save = useAsync(async () => {
    if (!marker) {
      onSpot({ sessionId: sessionId || null, days });
      return;
    }
    await addTrailStop(campaignId, party.id, { session_id: sessionId || null, marker_id: marker.id, days_on_road: days });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        save.run();
      }}
    >
      <Select
        label="Which session"
        value={sessionId}
        onChange={(e) => setSessionId(e.target.value)}
        options={[
          ...played.map((s) => ({ value: s.id, label: `${sessionLabel(s)}${s.title && s.number != null ? ` · ${s.title}` : ""}` })),
          { value: "", label: "Between sessions" },
        ]}
      />
      {marker ? (
        <div className="qmap__markerpick">
          <span className="label">A marker on the map</span>
          <span className="chip">
            {marker.label} <span className="muted">· {KIND_NAME[marker.kind] ?? marker.kind}</span>
            <button type="button" className="qmap__markerx" aria-label={`Take off ${marker.label}`} onClick={() => setMarker(null)}>
              ×
            </button>
          </span>
        </div>
      ) : (
        markers.length > 0 && (
          <div className="qmap__markerpick">
            <Field label="A marker on the map" type="search" value={q} placeholder="Search the markers" autoComplete="off" onChange={(e) => setQ(e.target.value)} />
            {shown.length > 0 ? (
              <ul className="qmap__markerlist">
                {shown.map((m) => (
                  <li key={m.id}>
                    <button type="button" className="qmap__markeropt" aria-label={`Choose ${m.label}`} onClick={() => setMarker(m)}>
                      {m.label} <span className="muted">· {KIND_NAME[m.kind] ?? m.kind}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted" role="status">
                No marker matches. Leave it empty to choose a spot instead.
              </p>
            )}
            {more > 0 && <p className="muted">{more === 1 ? "One more." : `${more} more.`} Type to narrow it down.</p>}
          </div>
        )
      )}
      <Field label="Days on the road since the last stop" type="number" min="0" value={road} onChange={(e) => setRoad(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>The stop wasn’t saved. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {marker ? "Save the stop" : "Choose the spot"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}
