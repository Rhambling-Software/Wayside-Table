/**
 * wikiText.js — the pure parser behind `WikiText` (lane 8 PR P1, #734).
 *
 * The block syntax is `app/services/wiki_text.py`'s, drawn in
 * `shared/wiki.js`'s `blocks()`: `:::gm`, `:::for <names>`, `:::party
 * [name]`, headings, lists, a quote, a table, a fenced code block, and
 * `[[links]]`/`![[embeds]]`/`[^footnotes]` inline (`wiki_links.py`).
 *
 * **This module never decides who sees what.** The server has already
 * rendered the text for the reader — `render_for` drops every block a viewer
 * is outside without a trace, and keeps a block's markers when they are
 * inside it, so the page can label it. So a `:::gm` marker reaching this
 * parser means the current reader may read it (most often because they are a
 * GM), and it is rendered as a labelled aside; there is nothing else for it
 * to check. Parse only, render only — never filter.
 *
 * `parseWikiDoc(text)` → `{ blocks, footnotes }`
 *   `blocks`   a tree of block nodes (see below)
 *   `footnotes` `[{ label, raw }]`, in the order first referenced inline
 *               (falling back to definition order for one never referenced),
 *               each with its `[^label]: raw` target line, unparsed — a
 *               reference's *kind* (a URL, a thread, a rule, a session
 *               moment) is server data this module is not given in lane 8 PR
 *               P1; the References section that resolves them is P2's.
 *
 * Block nodes: `{type:"heading"|"paragraph"|"hr"|"blockquote"|"code"|
 * "table"|"list"|"aside"}`, each carrying the fields its render needs (see
 * the shapes inline below); a paragraph's and a table cell's text is raw
 * markdown, further split into inline tokens by `parseInline`.
 *
 * Inline tokens: `{type:"text",value}`, `{type:"strong"|"em"|"del",
 * children}`, `{type:"code",value}`, `{type:"link",title,section,display,
 * embed}`, `{type:"footnoteRef",label}`, `{type:"weblink",href,value}`,
 * `{type:"image",src,alt}`.
 */

import { isOwnPicture, outsidePictureHref } from "./ownPicture.js";

// ── Lines ────────────────────────────────────────────────────────────────────

/** A marker line: `:::` after only spaces or tabs. A quotation's `>` is taken
 * off before its lines are read, so one inside a quotation is found here too
 * (`wiki_text.py`'s `MARKER` reads the `>` itself). */
const LINE_MARKER = /^[ \t]*:::(.*)$/;
/** A marker line in a text read line by line, inside a quotation or not:
 * exactly `wiki_text.py`'s `MARKER`. */
export const MARKER = /^(?:[ \t]*>)*[ \t]*:::(.*)$/;
/** `\:::`, however many backslashes: how a literal `:::` is written. */
const ESCAPED = /^([ \t]*)\\(\\*:::.*)$/;
/** A closing run of `#` is not part of the title, but needs a space before it
 * (`wiki_text.py`'s `heading`): "Notes on C#" keeps its own. */
export const HEADING = /^(#{1,6})\s+(.+?)(?:\s+#+)?$/;
const HR = /^(-{3,}|\*{3,})\s*$/;
export const FENCE_OPEN = /^(`{3,}|~{3,})(.*)$/;
/** A quotation's line. Only spaces and tabs may come before or after its `>`,
 * so this and `wiki_text.py` agree on where a block inside one starts. */
const QUOTE = /^[ \t]*>[ \t]?(.*)$/;
const LIST_ITEM = /^([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_SEP = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$/;
const FOOTNOTE_DEF = /^ {0,3}\[\^([^\]\s]+)\]:[ \t]*(.*?)[ \t]*$/;

function normalise(text) {
  return String(text ?? "").replace(/\r\n?/g, "\n");
}

/** How `:::gm` (etc.) is written in prose: one backslash removed. */
function unescapeLine(line) {
  const m = ESCAPED.exec(line);
  return m ? m[1] + m[2] : line;
}

function parseHeader(rest) {
  const trimmed = rest.trim();
  const sp = trimmed.search(/\s/);
  const kind = (sp === -1 ? trimmed : trimmed.slice(0, sp)).toLowerCase();
  const tail = sp === -1 ? "" : trimmed.slice(sp + 1).trim();
  if (kind === "gm" && !tail) return { kind: "gm" };
  if (kind === "party") return { kind: "party", party: tail || null };
  if (kind === "for") {
    const who = tail
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (who.length) return { kind: "for", who };
  }
  return { kind: "unknown" };
}

function splitTableRow(line) {
  const PH = "\u0001";
  const safe = line
    .trim()
    .replace(/\[\[[^\]]*\]\]/g, (m) => m.split("|").join(PH))
    .replace(/^\||\|$/g, "");
  return safe.split("|").map((c) => c.split(PH).join("|").trim());
}

// ── Blocks ───────────────────────────────────────────────────────────────────

/**
 * Parse `lines` (already split, not normalised again) into a block tree.
 * Recursive, for a blockquote's or an aside's own lines.
 */
function parseBlocks(lines) {
  const out = [];
  let i = 0;
  let para = [];
  const flushPara = () => {
    if (para.length) {
      out.push({ type: "paragraph", text: para.join(" ") });
      para = [];
    }
  };

  while (i < lines.length) {
    const raw = lines[i];
    const t = raw.trim();

    // A footnote definition is never prose; it never reaches the flow.
    const fn = FOOTNOTE_DEF.exec(t);
    if (fn) {
      flushPara();
      out.push({ type: "footnoteDef", label: fn[1], raw: fn[2] });
      i += 1;
      continue;
    }

    if (t === "") {
      flushPara();
      i += 1;
      continue;
    }

    const marker = LINE_MARKER.exec(raw);
    if (marker) {
      flushPara();
      const header = parseHeader(marker[1]);
      const inner = [];
      i += 1;
      while (i < lines.length && LINE_MARKER.exec(lines[i])?.[1]?.trim() !== "" && lines[i].trim() !== ":::") {
        inner.push(lines[i]);
        i += 1;
      }
      // The loop above stops one line early when the closer is a bare
      // `:::`; consume it. (An unclosed block simply runs to the end.)
      if (i < lines.length && lines[i].trim() === ":::") i += 1;
      out.push({ type: "aside", ...header, children: parseBlocks(inner) });
      continue;
    }

    const heading = HEADING.exec(t);
    if (heading) {
      flushPara();
      out.push({ type: "heading", level: Math.min(6, heading[1].length), text: heading[2] });
      i += 1;
      continue;
    }

    if (HR.test(t)) {
      flushPara();
      out.push({ type: "hr" });
      i += 1;
      continue;
    }

    const fence = FENCE_OPEN.exec(t);
    if (fence) {
      flushPara();
      const ch = fence[1][0];
      const openLen = fence[1].length;
      const lang = fence[2].trim();
      const closes = (line) => {
        const m = /^(`{3,}|~{3,})\s*$/.exec(line.trim());
        return Boolean(m) && m[1][0] === ch && m[1].length >= openLen;
      };
      const code = [];
      i += 1;
      while (i < lines.length && !closes(lines[i])) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1; // the closing fence, or past the end if unclosed
      out.push({ type: "code", code: code.join("\n"), lang: lang || null });
      continue;
    }

    if (QUOTE.test(raw)) {
      flushPara();
      const quote = [];
      while (i < lines.length && QUOTE.test(lines[i])) {
        quote.push(QUOTE.exec(lines[i])[1]);
        i += 1;
      }
      out.push({ type: "blockquote", children: parseBlocks(quote) });
      continue;
    }

    if (/^\|.*\|$/.test(t) && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1].trim())) {
      flushPara();
      const head = splitTableRow(t);
      const align = splitTableRow(lines[i + 1]).map((c) =>
        /^:-+:$/.test(c) ? "center" : /-:$/.test(c) ? "right" : /^:-+$/.test(c) ? "left" : null,
      );
      i += 2;
      const rows = [];
      while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      out.push({ type: "table", head, align, rows });
      continue;
    }

    const item = LIST_ITEM.exec(t);
    if (item) {
      flushPara();
      const ordered = /\d/.test(item[1]);
      const items = [];
      while (i < lines.length) {
        const tt = lines[i].trim();
        const mm = LIST_ITEM.exec(tt);
        if (mm && /\d/.test(mm[1]) === ordered) {
          items.push(mm[2]);
          i += 1;
          continue;
        }
        if (tt && !mm && /^\s{2,}/.test(lines[i]) && items.length) {
          items[items.length - 1] += ` ${tt}`;
          i += 1;
          continue;
        }
        break;
      }
      const task = items.some((x) => /^\[[ xX]\]\s/.test(x));
      out.push({
        type: "list",
        ordered,
        task,
        items: items.map((x) => {
          const tm = /^\[([ xX])\]\s+(.*)$/.exec(x);
          return tm ? { text: tm[2], done: tm[1] !== " " } : { text: x };
        }),
      });
      continue;
    }

    para.push(unescapeLine(raw.trim()));
    i += 1;
  }
  flushPara();
  return out;
}

/** Every `[^label]` reference in a block tree, depth-first, in reading order. */
function referencedLabels(blocks) {
  const labels = [];
  const seen = new Set();
  const scanText = (text) => {
    const re = /\[\^([^\]\s]+)\]/g;
    let m;
    while ((m = re.exec(text))) {
      if (!seen.has(m[1])) {
        seen.add(m[1]);
        labels.push(m[1]);
      }
    }
  };
  const walk = (nodes) => {
    for (const node of nodes) {
      if (node.type === "paragraph" || node.type === "heading") scanText(node.text);
      else if (node.type === "table") {
        for (const row of [node.head, ...node.rows]) for (const cell of row) scanText(cell);
      } else if (node.type === "list") {
        for (const it of node.items) scanText(it.text);
      } else if (node.children) walk(node.children);
    }
  };
  walk(blocks);
  return labels;
}

/**
 * `text` as one reader may already read it (the server's job, done) →
 * `{ blocks, footnotes }`. Footnote definitions are pulled out of the flow
 * wherever they sit (a page usually keeps them at the foot) and numbered by
 * first inline reference, the convention Markdown footnotes read by.
 */
export function parseWikiDoc(text) {
  const lines = normalise(text).split("\n");
  const withDefs = parseBlocks(lines);
  const defs = new Map();
  const strip = (nodes) =>
    nodes.filter((node) => {
      if (node.type === "footnoteDef") {
        if (!defs.has(node.label)) defs.set(node.label, node.raw);
        return false;
      }
      if (node.children) node.children = strip(node.children);
      return true;
    });
  const blocks = strip(withDefs);
  const order = referencedLabels(blocks);
  for (const label of defs.keys()) if (!order.includes(label)) order.push(label);
  const footnotes = order.filter((label) => defs.has(label)).map((label) => ({ label, raw: defs.get(label) }));
  return { blocks, footnotes };
}

// ── Inline ───────────────────────────────────────────────────────────────────

function parseLinkInner(inner) {
  const bar = inner.indexOf("|");
  const target = bar >= 0 ? inner.slice(0, bar) : inner;
  const display = bar >= 0 ? inner.slice(bar + 1).trim() : null;
  const hash = target.indexOf("#");
  const title = (hash >= 0 ? target.slice(0, hash) : target).trim();
  const section = hash >= 0 ? target.slice(hash + 1).trim() : null;
  return { title, section, display };
}

const SAFE_HREF =/^(https?:\/\/|mailto:)/i;

/**
 * Atomic runs — a code span, a link/embed, a footnote reference — never split
 * by emphasis, and never looked inside by it either (`` `*not em*` `` stays
 * exactly that). Each is pulled out to a private-use placeholder character
 * first, the way `shared/wiki.js`'s `inline` does it, so `**[[Link]]**`
 * still matches as bold *around* the link: with the atoms gone, `**` and
 * `**` are adjacent in one continuous string again, which they are not if
 * atoms are cut out of it only after emphasis has already looked for them.
 */
export function extractAtoms(src) {
  const keep = [];
  const put = (atom) => {
    const ph = String.fromCodePoint(0xe000 + keep.length);
    keep.push(atom);
    return ph;
  };
  // Text a writer typed can itself hold a private-use character; it is kept
  // as the literal it is, so it can never be mistaken for a placeholder.
  let text = src.replace(/[\ue000-\uf8ff]/g, (ch) => put({ type: "text", value: ch }));
  text = text.replace(/`([^`\n]+)`/g, (m, code) => put({ type: "code", value: code }));
  text = text.replace(/(!?)\[\[([^[\]\n]+?)\]\]/g, (m, bang, inner) =>
    put({ type: "link", embed: bang === "!", ...parseLinkInner(inner) }),
  );
  text = text.replace(/\[\^([^\]\s]+)\]/g, (m, label) => put({ type: "footnoteRef", label }));
  // A picture and a web link (the editor's ▣ and ↗, lane 8 PR P3). A picture
  // is drawn only when this app stores it (`ownPicture.js`, #1138, D297); one
  // from an outside address is a link to it, so no request is made as the
  // page opens; anything else (`javascript:`, `data:`, a path of ours that is
  // not a picture) stays the characters typed.
  text = text.replace(/!\[([^\]\n]*)\]\(([^()\s]+)\)/g, (m, alt, src) => {
    if (isOwnPicture(src)) return put({ type: "image", alt, src });
    const href = outsidePictureHref(src);
    return href ? put({ type: "outsideImage", alt, src, href }) : m;
  });
  text = text.replace(/\[([^\]\n]+)\]\(([^()\s]+)\)/g, (m, label, href) =>
    SAFE_HREF.test(href) ? put({ type: "weblink", href, value: label }) : m,
  );
  return { text, keep };
}

/** `text`, split at placeholder characters, each replaced by the atom it
 * stands for — the inverse of `extractAtoms`, applied to one text leaf. */
function splitPlaceholders(text, keep) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(/[-]/g)) {
    if (m.index > last) out.push({ type: "text", value: text.slice(last, m.index) });
    out.push(keep[m[0].codePointAt(0) - 0xe000] ?? { type: "text", value: m[0] });
    last = m.index + 1;
  }
  if (last < text.length) out.push({ type: "text", value: text.slice(last) });
  return out;
}

/** `parseEmphasis`'s tree, with every placeholder character in a text leaf
 * expanded back into the atom it stood for. */
function expandAtoms(tokens, keep) {
  const out = [];
  for (const tok of tokens) {
    if (tok.type === "text") out.push(...splitPlaceholders(tok.value, keep));
    else if (tok.children) out.push({ ...tok, children: expandAtoms(tok.children, keep) });
    else out.push(tok);
  }
  return out;
}

/** `**bold**`, `~~strike~~`, `*em*`/`_em_` on a run of plain text (no atoms
 * left in it — those were already pulled out by the caller). Each wrapper is
 * tried in turn and does not nest inside its own kind, matching the block
 * syntax's own renderer (`shared/wiki.js`'s `inline`). */
function parseEmphasis(text) {
  if (text === "") return [];
  const STRONG = /\*\*(?=\S)([\s\S]+?)\*\*/;
  const DEL = /~~(?=\S)([\s\S]+?)~~/;
  const EM = /(^|[^*\w])\*(?=\S)([^*\n]+?)\*(?!\w)|(^|[^\w])_(?=\S)([^_\n]+?)_(?!\w)/;

  for (const [re, type] of [
    [STRONG, "strong"],
    [DEL, "del"],
  ]) {
    const m = re.exec(text);
    if (m) {
      return [
        ...parseEmphasis(text.slice(0, m.index)),
        { type, children: parseEmphasis(m[1]) },
        ...parseEmphasis(text.slice(m.index + m[0].length)),
      ];
    }
  }
  const em = EM.exec(text);
  if (em) {
    const lead = em[1] ?? em[3] ?? "";
    const inner = em[2] ?? em[4] ?? "";
    return [
      ...parseEmphasis(text.slice(0, em.index)),
      ...(lead ? [{ type: "text", value: lead }] : []),
      { type: "em", children: parseEmphasis(inner) },
      ...parseEmphasis(text.slice(em.index + em[0].length)),
    ];
  }
  return [{ type: "text", value: text }];
}

/** An atom's text as the writer typed it, for a kind the caller did not allow. */
function atomSource(atom) {
  switch (atom.type) {
    case "text":
      return atom.value;
    case "code":
      return `\`${atom.value}\``;
    case "footnoteRef":
      return `[^${atom.label}]`;
    case "image":
    case "outsideImage":
      return `![${atom.alt}](${atom.src})`;
    case "weblink":
      return `[${atom.value}](${atom.href})`;
    case "link": {
      const target = atom.section != null ? `${atom.title}#${atom.section}` : atom.title;
      return `${atom.embed ? "!" : ""}[[${atom.display != null ? `${target}|${atom.display}` : target}]]`;
    }
    default:
      return "";
  }
}

/**
 * `text` (one paragraph, heading, list item or table cell) → inline tokens.
 *
 * `{ only: [...] }` is an allow-list of the token types to produce: any other
 * atom (`code`, `footnoteRef`, `image`, `weblink`, `link`) comes back as the
 * characters that were typed, as a plain `text` token, and emphasis is not
 * read at all. For text that is prose and not wiki markup (a recap, a note, a
 * fact — D296), where only `[[wiki links]]` may become anything but text and
 * an image or a web address a member typed must never be fetched or followed.
 */
export function parseInline(text, { only } = {}) {
  const { text: placeholderText, keep } = extractAtoms(String(text ?? ""));
  if (!only) return expandAtoms(parseEmphasis(placeholderText), keep);
  const allowed = keep.map((atom) => (only.includes(atom.type) ? atom : { type: "text", value: atomSource(atom) }));
  const out = [];
  for (const tok of splitPlaceholders(placeholderText, allowed)) {
    const prev = out[out.length - 1];
    if (tok.type === "text" && prev?.type === "text") prev.value += tok.value;
    else out.push({ ...tok });
  }
  return out;
}

/** What a reader sees of inline tokens, as plain text: a link's words without
 * its brackets, no emphasis marks, no footnote numbers. */
export function shownText(tokens) {
  return tokens
    .map((tok) => {
      if (tok.children) return shownText(tok.children);
      if (tok.type === "link") return tok.display || tok.title;
      if (tok.type === "image" || tok.type === "outsideImage") return tok.alt;
      return tok.type === "footnoteRef" ? "" : tok.value;
    })
    .join("");
}

/** The label a `:::` block reads (the drawing's `gmBlock`/`forBlock`): the
 * one place this text is written, so the parser and the renderer agree. */
export function asideLabel(node) {
  // A player named `@Priya` (W13) reads by name, like a character does — the
  // `@` is the source's way of telling the two apart, not a word for anyone.
  if (node.kind === "for") return `For ${node.who.map((w) => w.replace(/^@/, "")).join(", ")} and the GM`;
  if (node.kind === "party") return node.party ? `${node.party} and the GM` : "The party and the GM";
  // "gm" and "unknown" (a block reaching this reader that resolved to
  // nobody, which means this reader could only be a GM) read the same way.
  return "GMs only · players can’t see this";
}
