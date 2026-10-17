/**
 * outsidePictures — the pictures in a page's text that live on another site
 * (#1181), and the rewrite that points the text at the stored copy instead.
 *
 * Since #1138 a page draws only pictures this server stores; an outside
 * address in text is a link. "Bring it in" downloads one once and stores it,
 * and the text is rewritten from the outside address to the stored one.
 *
 * Two shapes are found: `![alt](https://…)`, and a bare picture address alone
 * on its own line (`https://…/heron.png`). Only `https` addresses are offered,
 * because only those are fetched. Fenced code, and code between backticks,
 * are text and not pictures, as the server reads them.
 */

const MARKDOWN_PICTURE = /!\[[^\]\n]*\]\(\s*(https:\/\/[^\s)]+)(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)/g;
const BARE_PICTURE = /^[ \t]*(https:\/\/\S+?\.(?:png|jpe?g|gif|webp)(?:[?#]\S*)?)[ \t]*$/i;
const FENCE = /^\s{0,3}(```|~~~)/;

/** Blank out `inline code` so a picture written in it is not found. */
const maskInline = (line) => line.replace(/`[^`\n]*`/g, (m) => " ".repeat(m.length));

/**
 * `[{ url, start, end, bare }]` for every outside picture in `text`, in order;
 * `start`/`end` are the address's own positions in `text`.
 */
export function outsidePictures(text) {
  const found = [];
  if (!text) return found;
  let offset = 0;
  let fenced = null;
  for (const raw of text.split(/(?<=\n)/)) {
    const line = raw.replace(/\r?\n$/, "");
    const fence = FENCE.exec(line);
    if (fenced) {
      if (fence && fence[1] === fenced) fenced = null;
    } else if (fence) {
      fenced = fence[1];
    } else {
      const masked = maskInline(line);
      const bare = BARE_PICTURE.exec(masked);
      if (bare) {
        const start = offset + masked.indexOf(bare[1]);
        found.push({ url: bare[1], start, end: start + bare[1].length, bare: true });
      } else {
        for (const m of masked.matchAll(MARKDOWN_PICTURE)) {
          const start = offset + m.index + m[0].indexOf(m[1]);
          found.push({ url: m[1], start, end: start + m[1].length, bare: false });
        }
      }
    }
    offset += raw.length;
  }
  return found;
}

/** The distinct addresses, in the order they first appear. */
export const outsideAddresses = (text) => [...new Set(outsidePictures(text).map((p) => p.url))];

/** "example.com" for the address, or the address itself if it is not one. */
export function hostOf(url) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

/**
 * `text` with every occurrence of the outside address `url` pointed at the
 * stored `stored` address. A bare address becomes `![](stored)`; one inside
 * `![alt](…)` keeps its alt text.
 */
export function bringIntoText(text, url, stored) {
  let out = text;
  for (const p of outsidePictures(text).filter((x) => x.url === url).reverse()) {
    out = out.slice(0, p.start) + (p.bare ? `![](${stored})` : stored) + out.slice(p.end);
  }
  return out;
}
