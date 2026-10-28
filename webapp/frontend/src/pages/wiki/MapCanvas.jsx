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

import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { mapImageUrl, mapTileTemplate } from "../../api/maps.js";
import { isPressKey, pressedMarker } from "./mapHit.js";

export const KIND_NAME = {
  place: "Place",
  quest: "Quest",
  note: "Note",
  holding: "Holding",
  portal: "Travel link",
  danger: "Danger",
};

const toLatLng = (x, y) => L.latLng(-y, x);
const ALWAYS_LABELLED = new Set(["place", "portal"]);

function iconFor({ kind, label, gm, selected, quiet }) {
  const root = document.createElement("span");
  root.className = "qmk__pt";
  const glyph = document.createElement("span");
  glyph.className = "qmk__glyph";
  glyph.setAttribute("aria-hidden", "true");
  root.appendChild(glyph);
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
 *   campaignId, map              the map (width, height, tiles_status, has_image)
 *   markers                      the markers to draw (already filtered)
 *   selected                     the selected marker's id, "here", or "trail:<key>"
 *   onSelect(id)
 *   here                         {x, y, label} — where the party is, on this map
 *   trail                        {line: [[x, y]…], places: [{key, x, y, label}]}
 *   placing, onPick({x, y})      adding a marker: the next click picks the spot
 *   onReady(api)                 {center() → {x, y}}
 *   label                        the region's accessible name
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
}) {
  const el = useRef(null);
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
      L.tileLayer(mapTileTemplate(campaignId, map.id), {
        tileSize: 256,
        // The layer's own minZoom defaults to 0, and a whole map fits at a
        // negative zoom: without this it hides itself and asks for nothing.
        minZoom: -6,
        minNativeZoom: 0,
        maxNativeZoom: 0,
        noWrap: true,
        bounds,
        keepBuffer: 1,
      }).addTo(lm);
    } else {
      L.imageOverlay(mapImageUrl(campaignId, map.id), bounds).addTo(lm);
    }
    lm.fitBounds(bounds);
    lm.setMinZoom(lm.getZoom() - 1);
    layer.current = L.layerGroup().addTo(lm);
    lm.on("click", (e) => {
      if (!cb.current.placing) return;
      cb.current.onPick?.({ x: Math.round(e.latlng.lng), y: Math.round(-e.latlng.lat) });
    });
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
  }, [campaignId, map?.id, map?.tiles_status, drawable, w, h]);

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
    if (trail?.line?.length > 1) {
      L.polyline(
        trail.line.map(([x, y]) => toLatLng(x, y)),
        { className: "qmap-trail", interactive: false },
      ).addTo(group);
    }
    for (const p of trail?.places ?? []) {
      // Its label is the sessions ("5·6"), above the point: the place's own
      // marker already says its name below it.
      add(`trail:${p.key}`, p.x, p.y, { kind: "trail", label: p.badge, selected: selected === `trail:${p.key}` }, `The party's trail: ${p.label}`);
    }
    const hereNear = here && markers.find((m) => Math.abs(m.x - here.x) + Math.abs(m.y - here.y) < 24);
    for (const m of markers) {
      const gm = m.audience?.kind === "gm";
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
          quiet: hereNear?.id === m.id || !ALWAYS_LABELLED.has(m.kind),
        },
        `${KIND_NAME[m.kind] ?? "Marker"}: ${m.label}${gm ? " (GMs only)" : ""}`,
      );
    }
    if (here) {
      const text = hereNear ? `The party is here · ${hereNear.label}` : "The party is here";
      add("here", here.x, here.y, { kind: "party", label: text, selected: selected === "here" }, text);
    }
  }, [markers, selected, here, trail, drawable, map?.id, map?.tiles_status]);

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
      // The map's own shape, capped in height: a wide coast on a phone is a
      // short strip, not a strip inside a tall empty box.
      style={{ aspectRatio: `${w} / ${h}` }}
      role="region"
      aria-label={label}
    />
  );
}
