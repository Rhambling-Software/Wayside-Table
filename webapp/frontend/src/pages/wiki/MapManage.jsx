/**
 * Looking after the maps and atlases themselves (#1263): adding a map (and
 * not making a second one when its picture fails), changing a picture, a
 * map's or atlas's name, level and audience, and the bin. GM only.
 */

import { useEffect, useRef, useState } from "react";
import {
  AudienceControl,
  Banner,
  Busy,
  Button,
  Chip,
  Field,
  Form,
  FormActions,
  InlineError,
  Select,
  useAsync,
} from "../../ui/index.js";
import {
  createAtlas,
  createMap,
  fetchMapsBin,
  restoreAtlas,
  restoreMap,
  updateAtlas,
  updateMap,
  uploadMapImage,
} from "../../api/maps.js";
import { audienceWire, sameAudienceChoice } from "./MapForms.jsx";

const AUDIENCES = ["table", "party", "chosen", "gm"];
const PICTURE_TYPES = "image/png,image/jpeg,image/webp";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** "19 October", fixed rather than the reader's locale (as the wiki's bin does). */
export function dayText(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

function AudienceRow({ value, onChange, roster }) {
  return (
    <div className="form__row">
      <span className="form__lab">Who sees it</span>
      <AudienceControl value={value} onChange={onChange} roster={roster} gm use="article" options={AUDIENCES} label="Who sees it" />
    </div>
  );
}

/* ── Add a map ───────────────────────────────────────────────────────────── */

/**
 * The map is made once. If its picture is then refused, what was made is
 * kept and only the upload is tried again; giving up leaves the map without
 * a picture, which the map's page offers to add (A2).
 */
export function AddMapForm({ campaignId, world, current, roster, onDone, onCancel }) {
  const here = current ? world.markersBy[current.id] ?? [] : [];
  const atlas = current ? world.atlases.find((a) => a.id === current.atlas_id) : null;
  const inside = [
    ...here.map((m) => ({ value: `marker:${m.id}`, label: `${current.name} · ${m.label} opens it` })),
    ...(atlas ? [{ value: `atlas:${atlas.id}`, label: `The ${atlas.name} atlas, at the top` }] : []),
    { value: "new", label: "Its own atlas" },
  ];
  const [name, setName] = useState("");
  const [level, setLevel] = useState("");
  const [audience, setAudience] = useState({ kind: "table" });
  const [where, setWhere] = useState(inside[0]?.value ?? "new");
  const [file, setFile] = useState(null);
  const made = useRef({ atlasId: null, map: null });
  const [created, setCreated] = useState(null);

  const save = useAsync(async () => {
    const m = made.current;
    if (!m.map) {
      const wire = audienceWire(audience);
      let parent = null;
      if (!m.atlasId) {
        if (where === "new") {
          m.atlasId = (await createAtlas(campaignId, { name: name.trim(), audience: wire })).id;
        } else if (where.startsWith("atlas:")) {
          m.atlasId = where.slice(6);
        } else {
          m.atlasId = current.atlas_id;
        }
      }
      if (where.startsWith("marker:")) parent = where.slice(7);
      m.map = await createMap(campaignId, m.atlasId, {
        name: name.trim(),
        scale_label: level.trim() || null,
        parent_marker_id: parent,
        audience: wire,
      });
      setCreated(m.map);
    }
    onDone(await uploadMapImage(campaignId, m.map.id, file));
  });

  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim() && file) save.run();
      }}
    >
      <Field label="Name" required value={name} disabled={Boolean(created)} onChange={(e) => setName(e.target.value)} />
      <Field
        label="Level name (Region, Town…)"
        value={level}
        disabled={Boolean(created)}
        onChange={(e) => setLevel(e.target.value)}
      />
      <Select label="Inside" value={where} disabled={Boolean(created)} onChange={(e) => setWhere(e.target.value)} options={inside} />
      {!created && <AudienceRow value={audience} onChange={setAudience} roster={roster} />}
      <Field
        label="The picture"
        type="file"
        accept={PICTURE_TYPES}
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      <p className="faint qmap__hint">An image; there is no drawing tool. Large images are tiled so they pan smoothly on a phone.</p>
      {save.failed && (
        <InlineError onRetry={save.retry}>
          {created ? `The picture didn’t upload, so ${created.name} has none yet.` : "The map wasn’t made."} {save.error?.message}
        </InlineError>
      )}
      <FormActions>
        <Button
          type="submit"
          variant="primary"
          busy={save.busy}
          why={!name.trim() ? "Give it a name." : !file ? "Choose the picture." : undefined}
        >
          {save.busy ? "Adding…" : created ? "Upload the picture" : "Add the map"}
        </Button>
        {created ? (
          <Button variant="ghost" onClick={() => onDone(created)}>
            Leave it without a picture
          </Button>
        ) : (
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </FormActions>
    </Form>
  );
}

/* ── A map's picture ─────────────────────────────────────────────────────── */

export function PictureForm({ campaignId, map, onDone, onCancel }) {
  const [file, setFile] = useState(null);
  const save = useAsync(async () => onDone(await uploadMapImage(campaignId, map.id, file)));
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (file) save.run();
      }}
    >
      <Field
        label="The picture"
        type="file"
        accept={PICTURE_TYPES}
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      {map.has_image && <p className="faint qmap__hint">The map keeps its present picture until the new one has passed.</p>}
      {save.failed && <InlineError onRetry={save.retry}>The picture didn’t upload. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!file ? "Choose the picture." : undefined}>
          {map.has_image ? "Replace the picture" : "Add the picture"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── A map's and an atlas's settings ─────────────────────────────────────── */

export function MapSettingsForm({ campaignId, map, roster, onDone, onCancel, onPicture, onDelete }) {
  const [name, setName] = useState(map.name);
  const [level, setLevel] = useState(map.scale_label ?? "");
  const [audience, setAudience] = useState(map.audience ?? { kind: "table" });
  const save = useAsync(async () => {
    const body = {};
    if (name.trim() !== map.name) body.name = name.trim();
    if ((level.trim() || null) !== (map.scale_label || null)) body.scale_label = level.trim() || null;
    if (!sameAudienceChoice(audience, map.audience ?? { kind: "table" })) body.audience = audienceWire(audience);
    if (Object.keys(body).length) await updateMap(campaignId, map.id, body);
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) save.run();
      }}
    >
      <Field label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      <Field label="Level name (Region, Town…)" value={level} onChange={(e) => setLevel(e.target.value)} />
      <AudienceRow value={audience} onChange={setAudience} roster={roster} />
      <div className="row-wrap">
        <Button onClick={onPicture}>{map.has_image ? "Replace the picture" : "Add the picture"}</Button>
        <Button variant="danger" onClick={onDelete}>
          Delete this map
        </Button>
      </div>
      {save.failed && <InlineError onRetry={save.retry}>It wasn’t saved. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!name.trim() ? "Give it a name." : undefined}>
          Save it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

export function AtlasSettingsForm({ campaignId, atlas, maps, roster, onDone, onCancel, onDelete }) {
  const first = maps.find((m) => m.id === atlas.root_map_id) ?? maps.find((m) => !m.parent_marker_id) ?? maps[0] ?? null;
  const [name, setName] = useState(atlas.name);
  const [root, setRoot] = useState(first?.id ?? "");
  const [audience, setAudience] = useState(atlas.audience ?? { kind: "table" });
  const save = useAsync(async () => {
    const body = {};
    if (name.trim() !== atlas.name) body.name = name.trim();
    if (root && root !== first?.id) body.root_map_id = root;
    if (!sameAudienceChoice(audience, atlas.audience ?? { kind: "table" })) body.audience = audienceWire(audience);
    if (Object.keys(body).length) await updateAtlas(campaignId, atlas.id, body);
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) save.run();
      }}
    >
      <Field label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      <AudienceRow value={audience} onChange={setAudience} roster={roster} />
      {maps.length > 0 && (
        <Select
          label="First map"
          value={root}
          onChange={(e) => setRoot(e.target.value)}
          options={maps.map((m) => ({ value: m.id, label: m.name }))}
        />
      )}
      <div className="row-wrap">
        <Button variant="danger" onClick={onDelete}>
          Delete this atlas
        </Button>
      </div>
      {save.failed && <InlineError onRetry={save.retry}>It wasn’t saved. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!name.trim() ? "Give it a name." : undefined}>
          Save it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── The bin ─────────────────────────────────────────────────────────────── */

export function BinList({ campaignId, onRestored }) {
  const load = useAsync(() => fetchMapsBin(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);
  const [failed, setFailed] = useState({}); // "kind:id" → the server's sentence
  const [busy, setBusy] = useState(null);

  const restore = async (row) => {
    const key = `${row.kind}:${row.id}`;
    setBusy(key);
    setFailed((f) => ({ ...f, [key]: null }));
    try {
      await (row.kind === "atlas" ? restoreAtlas : restoreMap)(campaignId, row.id);
      onRestored();
      run();
    } catch (e) {
      setFailed((f) => ({ ...f, [key]: e?.message || "It wasn’t put back." }));
    } finally {
      setBusy(null);
    }
  };

  if (load.status === "idle" || (load.busy && !load.result)) return <Busy>Loading the trash…</Busy>;
  if (load.failed) {
    return (
      <Banner kind="warn" title="The trash didn’t load" actions={<Button onClick={load.retry}>Try again</Button>}>
        Nothing has been lost.
      </Banner>
    );
  }
  const rows = load.result ?? [];
  if (rows.length === 0) return <p className="muted">Nothing is in the trash.</p>;
  return (
    <ul className="qmap__bin">
      {rows.map((r) => {
        const key = `${r.kind}:${r.id}`;
        return (
          <li key={key}>
            <div className="qmap__binrow">
              <span>
                <b>{r.name}</b>{" "}
                <span className="faint">
                  {r.kind === "atlas" ? "Atlas" : `Map${r.atlas_name ? ` in ${r.atlas_name}` : ""}`}
                  {r.deleted_by?.name ? ` · deleted by ${r.deleted_by.name}` : ""}
                  {r.purge_at ? ` · deleted for good on ${dayText(r.purge_at)}` : ""}
                </span>
              </span>
              <Button size="sm" busy={busy === key} onClick={() => restore(r)} aria-label={`Restore ${r.name}`}>
                Restore
              </Button>
            </div>
            {failed[key] && (
              <InlineError onRetry={() => restore(r)}>
                {r.name} wasn’t put back. {failed[key]}
              </InlineError>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** A map's row in "Maps in this atlas". */
export function MapRow({ map, here, onOpen, onSettings }) {
  return (
    <li className="qmap__binrow">
      <span>
        {map.scale_label && <span className="qmap__lvl">{map.scale_label}</span>}
        <b>{map.name}</b>
        {here && <span className="faint"> · open now</span>}
        {map.audience?.kind === "gm" && (
          <>
            {" "}
            <Chip kind="gm">GMs only</Chip>
          </>
        )}
        {!map.has_image && <span className="faint"> · no picture</span>}
      </span>
      <span className="row-wrap">
        {!here && (
          <Button size="sm" onClick={onOpen} aria-label={`Open ${map.name}`}>
            Open
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={onSettings} aria-label={`Settings for ${map.name}`}>
          Settings
        </Button>
      </span>
    </li>
  );
}
