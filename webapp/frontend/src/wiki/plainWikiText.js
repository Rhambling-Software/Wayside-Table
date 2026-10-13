/**
 * plainWikiText — wiki markup as a reader should see it where it is not
 * drawn (#1135): a recap line, a note, a card, a list row.
 *
 * `[[T|shown]]` -> `shown`; `[[T]]` and `[[T#Section]]` -> `T` (what the
 * article shows for a link with no text of its own: `display || title`);
 * `![[file]]` -> nothing, with no doubled space left behind; an escaped
 * `\[[x]]` -> `[[x]]`; a `:::` marker line is never shown. Everything else is
 * left exactly as written.
 *
 * Built on `wikiText.js`'s own atom reader (`extractAtoms`, the one reading
 * of what is a link, a code span, a footnote reference) rather than a second
 * pattern. The server's twin is `wiki_links.plain_text`; both run
 * `backend/app/sheets/conformance/wiki_plain/cases.json`.
 *
 * Not a projection: it decides nothing about who may read a block. Pass text
 * the server has already cut for this reader.
 */

import { MARKER, extractAtoms } from "./wikiText.js";

function restore(atom) {
  switch (atom.type) {
    case "link":
      return atom.embed ? "" : atom.display || atom.title;
    case "code":
      return `\`${atom.value}\``;
    case "footnoteRef":
      return `[^${atom.label}]`;
    case "image":
    case "outsideImage":
      return `![${atom.alt}](${atom.src})`;
    case "weblink":
      return `[${atom.value}](${atom.href})`;
    case "text":
      return atom.value;
    default:
      return "";
  }
}

const PLACEHOLDER = /[\ue000-\uf8ff]/g;
const HAS_PLACEHOLDER = /[\ue000-\uf8ff]/;

/** One stretch of a line with no escaped `\[[` in it → { line, embedded }. */
function plainSegment(src) {
  if (!src.includes("[[") && !HAS_PLACEHOLDER.test(src)) return { line: src, embedded: false };
  const { text: masked, keep } = extractAtoms(src);
  let embedded = false;
  const line = masked.replace(PLACEHOLDER, (ph) => {
    const atom = keep[ph.codePointAt(0) - 0xe000];
    if (!atom) return ph;
    if (atom.type === "link" && atom.embed) embedded = true;
    return restore(atom);
  });
  return { line, embedded };
}

export function plainWikiText(text) {
  if (!text) return "";
  const out = [];
  for (const raw of String(text).replace(/\r\n?/g, "\n").split("\n")) {
    if (MARKER.test(raw)) continue;
    // An escaped `\[[` is typed text: each stretch between them is read on
    // its own and they are joined with the `[[` the writer meant, so no
    // sentinel character is needed that the text itself could contain.
    let embedded = false;
    let line = raw
      .split("\\[[")
      .map((seg) => {
        const r = plainSegment(seg);
        embedded ||= r.embedded;
        return r.line;
      })
      .join("[[");
    if (embedded) {
      line = line.replace(/[ \t]{2,}/g, " ").trim();
      if (!line) continue;
    }
    out.push(line);
  }
  return out.join("\n");
}
