/**
 * MapCanvas — one map drawn with Leaflet (WIKI-11, lane 8 page P7, #734).
 *
 * `CRS.Simple` over the map's own pixels: a marker's `x, y` are pixels of the
 * map's image, `y` down, which Leaflet reads as `latLng(-y, x)`. The server
 * cuts one native-resolution level of 256 px tiles (`z = 0`, lane 8 PR 6), so
 * the tile layer's native zoom is 0 and Leaflet scales that level for every
 * other zoom. Until the tiles are cut, the whole image is drawn instead.
 * Both come through the private files routes, never `/media/`.
 *
 * **Keyboard and pointer (WCAG 2.1.1, 2.5.7).** The map is focusable: arrow
 * keys pan, + and − zoom, and the zoom buttons do the same without a drag.
 * Every marker is a focusable button, and Enter or Space on it selects it
 * exactly as a click does. Leaflet does not do that for a marker (it only
 * opens a bound popup on Enter), so the keydown is handled here. Every other
 * key is left to Leaflet, which pans and zooms only while the map itself has
 * focus, not one of its markers. Selecting redraws the markers, so focus is
 * put back on the one that had it. The page
 * lists every marker beside the map as well, which is the text alternative
 * and a phone's easiest way in.
 *
 * Labels are built as DOM text, never HTML strings: a marker's label is
 * whatever a player typed.
 */

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { mapImageUrl, mapThumbUrl, mapTileTemplate } from "../../api/maps.js";
import { isPressKey, pressedMarker } from "./mapHit.js";

export const KIND_NAME = {
  place: "Place",
  quest: "Quest",
  note: "Note",
  holding: "Holding",
  portal: "Portal",
  danger: "Danger",
};

const toLatLng = (x, y) => L.latLng(-y, x);
const ALWAYS_LABELLED = new Set(["place", "portal"]);

// How wide and tall an always-on label is, in screen pixels, and how far
// below its point it starts (IS-082). Close to `.qmk__label` in Map.css.
const LABEL_CHAR = 6.3;
const LABEL_PAD = 12;
const LABEL_H = 18;
const LABEL_DROP = 9;
// Which label wins when two collide: the selected one, the party's, a place,
// a travel link, then by name so the same two always give the same answer.
const LABEL_RANK = { selected: 0, party: 1, place: 2, portal: 3 };

/**
 * Of the always-on labels, the ids that must drop to hover and focus because
 * a more important one sits on top of them at this zoom (IS-082).
 * `items` are `{id, rank, text, x, y}` with x, y in screen pixels.
 */
export function crowdedLabels(items) {
  const order = [...items].sort((a, b) => a.rank - b.rank || a.text.localeCompare(b.text) || String(a.id).localeCompare(String(b.id)));
  const placed = [];
  const dropped = new Set();
  for (const it of order) {
    const w = it.text.length * LABEL_CHAR + LABEL_PAD;
    const box = { l: it.x - w / 2, r: it.x + w / 2, t: it.y + LABEL_DROP, b: it.y + LABEL_DROP + LABEL_H };
    if (placed.some((p) => box.l < p.r && box.r > p.l && box.t < p.b && box.b > p.t)) dropped.add(it.id);
    else placed.push(box);
  }
  return dropped;
}

function iconFor({ kind, label, gm, selected, quiet, opens }) {
  const root = document.createElement("span");
  root.className = "qmk__pt";
  const glyph = document.createElement("span");
  glyph.className = "qmk__glyph";
  glyph.setAttribute("aria-hidden", "true");
  root.appendChild(glyph);
  if (opens) {
    // A "+": this marker opens a map of its own.
    const plus = document.createElement("span");
    plus.className = "qmk__plus";
    plus.setAttribute("aria-hidden", "true");
    plus.textContent = "+";
    root.appendChild(plus);
  }
  if (label) {
    const text = document.createElement("span");
    text.className = "qmk__label";
    text.setAttribute("aria-hidden", "true");
    text.textContent = label;
    root.appendChild(text);
  }
  return L.divIcon({
    html: root,
    className: ["qmk", `qmk--${kind}`, gm && "qmk--gm", selected && "is-sel", quiet && "qmk--quiet"]
      .filter(Boolean)
      .join(" "),
    iconSize: null,
  });
}

/**
 * props:
 *   campaignId, map              the map (width, height, tiles_status, has_image,
 *                                tiles_min_zoom: its lowest level of tiles, #1282)
 *   markers                      the markers to draw (already filtered)
 *   selected                     the selected marker's id, "here", or "trail:<key>"
 *   onSelect(id)
 *   here                         {x, y, label} — where the party is, on this map
 *   trail                        {lines: [[[x, y]…]…], places: [{key, x, y, label}]};
 *                                each line is drawn on its own, so the trail can break
 *   placing, onPick({x, y})      adding a marker: the next click picks the spot
 *   onReady(api)                 {center() → {x, y}}
 *   label                        the region's accessible name
 *   opensMap(markerId) → bool    whether a marker opens a map of its own, for
 *                                its "+" badge; default: it has a `child_map_id`
 */
export default function MapCanvas({
  campaignId,
  map,
  markers,
  selected,
  onSelect,
  here,
  trail,
  placing,
  onPick,
  onReady,
  label,
  opensMap,
}) {
  const el = useRef(null);
  // The map's zoom, only so a zoom redraws the markers: which labels collide
  // depends on it (IS-082).
  const [zoom, setZoom] = useState(null);
  const leaflet = useRef(null);
  const layer = useRef(null);
  // The latest handlers, for Leaflet's listeners (bound once per map).
  const cb = useRef({});
  useEffect(() => {
    cb.current = { onSelect, onPick, placing };
  });

  const w = map?.width ?? 0;
  const h = map?.height ?? 0;
  const drawable = Boolean(map?.has_image && w > 0 && h > 0);

  // The map itself: built once per map (and again when its tiles are cut).
  useEffect(() => {
    if (!drawable || !el.current) return undefined;
    const bounds = L.latLngBounds(toLatLng(0, h), toLatLng(w, 0));
    const lm = L.map(el.current, {
      crs: L.CRS.Simple,
      minZoom: -6,
      maxZoom: 2,
      zoomSnap: 0.25,
      zoomDelta: 0.5,
      attributionControl: false,
      keyboard: true,
      maxBounds: bounds.pad(0.5),
    });
    if (map.tiles_status === "ready") {
      // The thumbnail first, under the tiles (#1282): the whole map is on
      // screen at once, soft, and sharpens as the tiles arrive. A map with no
      // thumbnail yet simply goes without.
      // Its own pane, under the tiles: an image overlay's own pane (400) is
      // above the tile pane (200), and there it hid the sharp tiles for good.
      lm.createPane("qmapThumb").style.zIndex = "150";
      const thumb = L.imageOverlay(mapThumbUrl(campaignId, map), bounds, { interactive: false, pane: "qmapThumb" }).addTo(lm);
      thumb.on("error", () => thumb.remove());
      L.tileLayer(mapTileTemplate(campaignId, map), {
        tileSize: 256,
        // The layer's own minZoom defaults to 0, and a whole map fits at a
        // negative zoom: without this it hides itself and asks for nothing.
        minZoom: -6,
        // The lowest level the worker cut (#1282): zoomed out, the page reads
        // that level's few tiles, not every native tile scaled down (an
        // 8192 × 6144 map was 768 of them). 0 for a map cut before levels.
        minNativeZoom: Math.min(0, map.tiles_min_zoom ?? 0),
        maxNativeZoom: 0,
        noWrap: true,
        bounds,
        keepBuffer: 1,
      }).addTo(lm);
    } else {
      L.imageOverlay(mapImageUrl(campaignId, map), bounds).addTo(lm);
    }
    lm.fitBounds(bounds);
    lm.setMinZoom(lm.getZoom() - 1);
    layer.current = L.layerGroup().addTo(lm);
    lm.on("click", (e) => {
      if (!cb.current.placing) return;
      cb.current.onPick?.({ x: Math.round(e.latlng.lng), y: Math.round(-e.latlng.lat) });
    });
    lm.on("zoomend", () => setZoom(lm.getZoom()));
    setZoom(lm.getZoom());
    leaflet.current = lm;
    onReady?.({
      center() {
        const c = lm.getCenter();
        return { x: Math.round(c.lng), y: Math.round(-c.lat) };
      },
    });
    return () => {
      lm.remove();
      leaflet.current = null;
      layer.current = null;
    };
    // onReady is read once per map, like the map itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [campaignId, map?.id, map?.tiles_status, map?.tiles_min_zoom, map?.image_version, drawable, w, h]);

  // What is drawn on it: redrawn whenever the markers, the selection, the
  // party or the trail change.
  useEffect(() => {
    const group = layer.current;
    if (!group) return;
    // The marker that has focus is about to be thrown away with the rest.
    const focused = group.getLayers().find((l) => l.getElement?.() === document.activeElement)?.options.markerId;
    group.clearLayers();
    // Where every marker of this drawing is. A marker's pressable area is
    // bigger than its dot, so two close markers overlap and the one on top
    // gets the click: the press goes to the nearest point instead (mapHit.js).
    const drawn = [];
    const pressed = (id, e) => {
      const lm = leaflet.current;
      const ev = e?.originalEvent;
      if (!lm || typeof ev?.clientX !== "number") return id;
      const at = lm.mouseEventToContainerPoint(ev);
      const points = drawn.map((d) => ({ id: d.id, ...lm.latLngToContainerPoint(d.at) }));
      return pressedMarker(points, at, id);
    };
    const add = (id, x, y, opts, name) => {
      const at = toLatLng(x, y);
      drawn.push({ id, at });
      const mk = L.marker(at, { icon: iconFor(opts), keyboard: true, title: name, riseOnHover: true, markerId: id });
      mk.on("click", (e) => cb.current.onSelect?.(pressed(id, e)));
      // Enter and Space press it, as they press any button (WCAG 2.1.1). The
      // focused marker is the one meant, so there is no nearest point to find.
      mk.on("keydown", (e) => {
        const ev = e.originalEvent;
        if (!isPressKey(ev)) return;
        ev.preventDefault();
        cb.current.onSelect?.(id);
      });
      mk.addTo(group);
      const node = mk.getElement();
      if (node) {
        node.setAttribute("role", "button");
        node.setAttribute("aria-label", name);
        node.setAttribute("aria-pressed", String(selected === id));
        if (focused === id) node.focus({ preventScroll: true });
      }
    };
    for (const line of trail?.lines ?? []) {
      if (line.length < 2) continue;
      L.polyline(
        line.map(([x, y]) => toLatLng(x, y)),
        { className: "qmap-trail", interactive: false },
      ).addTo(group);
    }
    for (const p of trail?.places ?? []) {
      // Its label is the sessions ("5·6"), above the point: the place's own
      // marker already says its name below it.
      add(`trail:${p.key}`, p.x, p.y, { kind: "trail", label: p.badge, selected: selected === `trail:${p.key}` }, `The party’s trail: ${p.label}`);
    }
    const hereNear = here && markers.find((m) => Math.abs(m.x - here.x) + Math.abs(m.y - here.y) < 24);
    // Always-on labels that would sit on top of each other at this zoom (IS-082):
    // the more important one keeps its label, the other drops to hover and focus.
    // `here.exact`: a label that is already the whole sentence ("The party is in
    // Kettlebridge", carried up from a map below), not a place to be added to.
    const hereText = here
      ? here.exact
        ? here.label
        : hereNear
          ? `The party is here · ${hereNear.label}`
          : "The party is here"
      : null;
    const crowded = (() => {
      const lm = leaflet.current;
      if (!lm) return new Set();
      const at = (x, y) => lm.latLngToContainerPoint(toLatLng(x, y));
      const items = markers
        .filter((m) => ALWAYS_LABELLED.has(m.kind) && hereNear?.id !== m.id)
        .map((m) => ({
          id: m.id,
          rank: selected === m.id ? LABEL_RANK.selected : LABEL_RANK[m.kind],
          text: m.label ?? "",
          ...at(m.x, m.y),
        }));
      if (here) {
        items.push({
          id: "here",
          rank: selected === "here" ? LABEL_RANK.selected : LABEL_RANK.party,
          text: hereText,
          ...at(here.x, here.y),
        });
      }
      return crowdedLabels(items);
    })();
    for (const m of markers) {
      const gm = m.audience?.kind === "gm";
      const opens = opensMap ? Boolean(opensMap(m.id)) : m.child_map_id != null;
      add(
        m.id,
        m.x,
        m.y,
        {
          kind: m.kind,
          label: m.label,
          gm,
          selected: selected === m.id,
          // The drawing's rule: places and travel links always say their
          // names; a note, a quest, a danger or a holding says it on hover,
          // focus or selection, so close markers don't pile up their labels.
          // A place the party stands in gives its label to the party's.
          quiet: hereNear?.id === m.id || !ALWAYS_LABELLED.has(m.kind) || crowded.has(m.id),
          opens,
        },
        `${KIND_NAME[m.kind] ?? "Marker"}: ${m.label}${gm ? " (GMs only)" : ""}${opens ? ", opens its own map" : ""}`,
      );
    }
    if (here) {
      add(
        "here",
        here.x,
        here.y,
        { kind: "party", label: hereText, selected: selected === "here", quiet: crowded.has("here") },
        hereText,
      );
    }
    // `zoom` is only here to redraw on a zoom; `opensMap` is read as it stands.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [markers, selected, here, trail, drawable, map?.id, map?.tiles_status, zoom]);

  // A marker chosen from the list is brought into view.
  useEffect(() => {
    const lm = leaflet.current;
    if (!lm || !selected) return;
    const m = markers.find((x) => x.id === selected);
    if (m) lm.panTo(toLatLng(m.x, m.y), { animate: true });
  }, [selected, markers]);

  // The crosshair while placing. Leaflet adds its own classes to this element
  // (`leaflet-container` among them, which keeps the tiles from being squashed
  // to nothing by the global `img { max-width: 100% }`), so a className that
  // changed between renders would wipe them: the class is toggled, never
  // rendered.
  useEffect(() => {
    el.current?.classList.toggle("qmap__canvas--placing", Boolean(placing));
  }, [placing, drawable]);

  if (!drawable) return null;
  return (
    <div
      ref={el}
      className="qmap__canvas"
      // The map's own shape on a wide screen, capped in height; on a phone
      // the box is most of the screen instead (Map.css, #1286).
      style={{ "--qmap-ratio": `${w} / ${h}` }}
      role="region"
      aria-label={label}
    />
  );
}
