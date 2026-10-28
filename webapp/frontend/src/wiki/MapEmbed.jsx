/**
 * `![[Map: X]]` (IS-043): a small, still picture of the map called X, linking
 * to it on the map page. Only drawn when `WikiText` was given a `campaignId`
 * (it travels in `MapEmbedCtx`, like `wantedHref`); without one the embed is
 * a link as it always was.
 *
 * The maps are looked up by name among those this reader may see (the server
 * leaves the others out of the atlas lists), once per `WikiText`, and only
 * when an article has a map embed at all.
 */

import { createContext, useContext, useEffect, useState } from "react";
import { fetchAtlases, fetchMaps, mapHref, mapImageUrl, mapThumbUrl } from "../api/maps.js";

export const MapEmbedCtx = createContext(null);

/** A per-`WikiText` loader: every map the reader can see, fetched on first use. */
export function mapEmbedLoader(campaignId) {
  let all = null;
  return {
    campaignId,
    load() {
      if (!all) {
        all = (async () => {
          const atlases = await fetchAtlases(campaignId);
          const lists = await Promise.all((atlases ?? []).map((a) => fetchMaps(campaignId, a.id)));
          return lists.flat();
        })();
      }
      return all;
    },
  };
}

/** "Map: Fogshore" → "Fogshore"; anything else → null. */
export function mapEmbedName(title) {
  const m = /^map\s*:\s*(.+)$/i.exec(String(title ?? "").trim());
  return m ? m[1].trim() : null;
}

/** The small picture: the map's thumbnail, else (a 404 until its tiles are cut) the whole image. */
function EmbedPicture({ campaignId, mapId }) {
  const [full, setFull] = useState(false);
  return (
    <img
      className="wtx-mapembed__img"
      src={full ? mapImageUrl(campaignId, mapId) : mapThumbUrl(campaignId, mapId)}
      alt=""
      loading="lazy"
      onError={() => setFull(true)}
    />
  );
}

export function MapEmbed({ name, shown }) {
  const ctx = useContext(MapEmbedCtx);
  const [found, setFound] = useState({ name: null, map: undefined });
  useEffect(() => {
    let alive = true;
    ctx
      .load()
      .then((maps) => {
        const want = name.toLowerCase();
        const map = maps.find((m) => String(m.name).toLowerCase() === want) ?? null;
        if (alive) setFound({ name, map });
      })
      .catch(() => alive && setFound({ name, map: undefined }));
    return () => {
      alive = false;
    };
  }, [ctx, name]);

  const label = shown || name;
  const map = found.name === name ? found.map : undefined;
  // Still looking, or the lookup failed: what the writer wrote, as plain text.
  if (map === undefined) return <>{label}</>;
  if (map === null) {
    return (
      <span className="wtx-link wtx-link--wanted">
        {label}
        <span className="wtx-vh"> (no such map)</span>
      </span>
    );
  }
  return (
    <a className="wtx-mapembed" href={mapHref(ctx.campaignId, map.id)}>
      {map.has_image && <EmbedPicture campaignId={ctx.campaignId} mapId={map.id} />}
      <span className="wtx-mapembed__cap">{label}</span>
    </a>
  );
}
