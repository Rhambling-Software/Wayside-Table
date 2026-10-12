/**
 * RecapText — a recap, a note or a fact drawn as prose, with its wiki links as
 * real links (D296, #1135).
 *
 * It is `WikiText`'s own inline path (`parseInline` + `InlineTokens`), not a
 * second renderer, so a link here looks and behaves like one in an article,
 * `[[T#Section|x]]` included. What differs is only who decides: the server
 * sends `links` — the targets THIS reader may open, `[{target, id,
 * campaign_id}]` — and a name that is not in it draws as its plain words, with
 * no anchor, no attribute and no styling, whether the page is hidden from this
 * reader or does not exist. Nothing here resolves a title against anything.
 *
 * Image embeds (`![[file]]`) draw nothing, an escaped `\[[` is the `[[` as
 * typed, and a `:::` line is never shown — the same rules as
 * `plainWikiText`, which is what to use where a link cannot go (inside a link,
 * a button or a clickable row, a title, anything the server cut).
 */

import { slug } from "../ui/OnThisPage/index.jsx";
import { InlineTokens } from "./WikiText.jsx";
import { MARKER, parseInline } from "./wikiText.js";

const norm = (s) => String(s ?? "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");

/** `links` → the `resolveLink` that `InlineTokens` asks. */
export function recapResolver(links) {
  const byName = new Map();
  for (const l of links ?? []) {
    if (l?.target && l.id && l.campaign_id) byName.set(norm(l.target), l);
  }
  return (title, section) => {
    const hit = byName.get(norm(title));
    if (!hit) return null;
    const anchor = section ? `#${slug(section)}` : "";
    return { kind: "page", href: `/campaigns/${hit.campaign_id}/wiki/${hit.id}${anchor}` };
  };
}

const NO_FOOTNOTES = new Map();

/** `text` → inline tokens with embeds, `:::` lines and escapes dealt with. */
export function recapTokens(text) {
  const lines = String(text ?? "")
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .filter((line) => !MARKER.test(line));
  const out = [];
  lines.forEach((line, i) => {
    if (i > 0) out.push({ type: "text", value: "\n" });
    // An escaped `\[[` is typed text: read what is around it on its own.
    line.split("\\[[").forEach((seg, j) => {
      if (j > 0) out.push({ type: "text", value: "[[" });
      out.push(...parseInline(seg));
    });
  });
  const kept = [];
  let dropped = false;
  for (const tok of out) {
    if (tok.type === "link" && tok.embed) {
      dropped = true;
      continue;
    }
    if (dropped && tok.type === "text") {
      const prev = kept[kept.length - 1];
      const spaced = prev?.type === "text" && /[ \t]$/.test(prev.value);
      kept.push({ ...tok, value: spaced ? tok.value.replace(/^[ \t]+/, "") : tok.value });
    } else {
      kept.push(tok);
    }
    dropped = false;
  }
  return kept;
}

/** Inline content only: put it in the `<p>` (or other element) you already have. */
export function RecapText({ text, links }) {
  if (!text) return null;
  const tokens = recapTokens(text);
  return <InlineTokens tokens={tokens} resolveLink={recapResolver(links)} footnoteIndex={NO_FOOTNOTES} />;
}
