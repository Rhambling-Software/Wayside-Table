// The part of a piece of Foundry HTML the players can read. Foundry keeps text
// for the GM inside otherwise public HTML and leaves it out only when it draws
// the page: a secret block that has not been revealed, and an element marked
// with who may see it. Text sent to Wayside Table is read from the source, so it
// goes through here before its tags are stripped. No Foundry globals and no
// DOM: the tests run it as it is.
//
// When the HTML is not well formed, this drops too much rather than too little:
// a private element that is never closed takes the rest of the text with it.

const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"]);
const ATTR_RE = /([^\s=/"'>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
// Left where something was dropped, so the words on each side stay apart
// wherever a tag would have kept them apart.
const GAP = "<wbr>";

/** Whether an element with these attributes is kept from the players. */
function isPrivate(attrs) {
  for (const m of attrs.matchAll(ATTR_RE)) {
    const name = m[1].toLowerCase();
    const value = (m[2] ?? m[3] ?? m[4] ?? "").trim().toLowerCase();
    if (name === "class") {
      const classes = value.split(/\s+/);
      if (classes.includes("secret") && !classes.includes("revealed")) return true;
    }
    // "all" is the only value that says the players may see it.
    if (name === "data-visibility" && value !== "" && value !== "all") return true;
  }
  return false;
}

/** The index just after the tag that starts at *from*, or the end of the text.
 *  A ">" inside a quoted attribute value does not end the tag. */
function tagEnd(html, from) {
  let quote = null;
  for (let i = from; i < html.length; i += 1) {
    const ch = html[i];
    if (quote) {
      if (ch === quote) quote = null;
    } else if (ch === ">") {
      return i + 1;
    } else if ((ch === '"' || ch === "'") && /=\s*$/.test(html.slice(Math.max(from, i - 8), i))) {
      quote = ch;
    }
  }
  return html.length;
}

/** *html* without the elements the players can't see, their content included,
 *  and without comments. */
export function publicHtml(html) {
  if (typeof html !== "string") return "";
  let out = "";
  let at = 0;
  // The elements open inside a private one, itself first; empty when outside.
  let open = [];
  const keep = (text) => { if (open.length === 0) out += text; };
  while (at < html.length) {
    const lt = html.indexOf("<", at);
    if (lt < 0) { keep(html.slice(at)); break; }
    keep(html.slice(at, lt));
    if (html.startsWith("<!--", lt)) {
      const end = html.indexOf("-->", lt + 4);
      keep(GAP);
      at = end < 0 ? html.length : end + 3;
      continue;
    }
    const m = /^<(\/?)([a-z][^\s/>]*)/i.exec(html.slice(lt, lt + 80));
    if (!m) { keep("<"); at = lt + 1; continue; }
    const end = tagEnd(html, lt + m[0].length);
    const name = m[2].toLowerCase();
    const attrs = html.slice(lt + m[0].length, end);
    at = end;
    if (m[1]) {
      if (open.length === 0) out += html.slice(lt, end);
      else {
        const i = open.lastIndexOf(name);
        if (i >= 0) open = open.slice(0, i);
      }
    } else if (open.length > 0) {
      if (!VOID.has(name)) open.push(name);
    } else if (isPrivate(attrs)) {
      out += GAP;
      if (!VOID.has(name)) open.push(name);
    } else {
      out += html.slice(lt, end);
    }
  }
  return out;
}
