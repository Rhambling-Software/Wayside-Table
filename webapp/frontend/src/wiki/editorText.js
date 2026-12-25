/**
 * editorText — the wiki editor's pure pieces (WIKI-7, WIKI-8, lane 8 PR P3,
 * #734): what a toolbar button does to the text, the `[[` autocomplete's
 * query, a pasted document turned into Markdown, the `:::` line an audience
 * opens a block with, and — the one that matters most — **what a save sends**.
 *
 * Kept out of the components so each can be tested as a function of its
 * inputs, the save payload above all (`savePayload`, below).
 */

import { sameAudience, toWire } from "../ui/index.js";
import { HAS_PRONOUNS, composeFacts, dismissedLabels, sameLabels } from "./infobox.js";

/* ── A block's opening line, from the picker's answer ──────────────────────── */

/**
 * The `:::` line a chosen audience opens a block with, in the server's own
 * shape (`wiki_text.header_for`): characters by name, then players as
 * `@Name`, comma-joined. Each person is written as what they *are* — a
 * character or a player — not as what the picker's Players | Characters
 * switch happened to be on: a player's own choice always carries her as a
 * player (the picker adds her, the server requires her), so a
 * characters-only line from a player would name a character called "Priya"
 * and be refused.
 *
 * `table` and `mine` name no block (a block for everyone is just text), so
 * they give null.
 */
export function markerFor(audience) {
  if (!audience) return null;
  if (audience.kind === "gm") return ":::gm";
  if (audience.kind === "party") return ":::party";
  if (audience.kind !== "chosen") return null;
  const people = audience.people ?? [];
  const characters = people.filter((p) => p.character_id).map((p) => p.name);
  const players = people.filter((p) => !p.character_id && p.name).map((p) => `@${p.name}`);
  const names = [...characters, ...players];
  return names.length ? `:::for ${names.join(", ")}` : null;
}

/* ── The toolbar ───────────────────────────────────────────────────────────── */

/** Wrapped around the selection (or a placeholder, selected so typing
 * replaces it). */
const WRAP = {
  bold: ["**", "**", "bold text"],
  italic: ["*", "*", "italic text"],
  strike: ["~~", "~~", "struck text"],
  link: ["[[", "]]", "Page title"],
  url: ["[", "](https://)", "link text"],
};

/** Put at the start of the caret's line. */
const LINE = { h2: "## ", list: "- ", olist: "1. ", task: "- [ ] ", quote: "> " };

/**
 * One toolbar button's edit: `{ value, start, end }` — the new text and
 * what to select afterwards. `tool` is one of `WRAP`'s or `LINE`'s keys,
 * `table`, or `block` (with `marker`, the `:::` line `markerFor` made).
 */
export function applyTool(value, start, end, tool, marker = null) {
  const v = value ?? "";
  if (WRAP[tool]) {
    const [before, after, placeholder] = WRAP[tool];
    const sel = v.slice(start, end) || placeholder;
    const a = start + before.length;
    return { value: v.slice(0, start) + before + sel + after + v.slice(end), start: a, end: a + sel.length };
  }
  if (LINE[tool]) {
    const ls = v.lastIndexOf("\n", start - 1) + 1;
    const p = LINE[tool];
    return { value: v.slice(0, ls) + p + v.slice(ls), start: start + p.length, end: end + p.length };
  }
  if (tool === "table") {
    const lead = end > 0 && v[end - 1] !== "\n" ? "\n\n" : end > 0 && v[end - 2] !== "\n" ? "\n" : "";
    const t = `${lead}| Column | Column |\n| --- | --- |\n|  |  |\n`;
    const at = end + t.length;
    return { value: v.slice(0, end) + t + v.slice(end), start: at, end: at };
  }
  if (tool === "block" && marker) {
    const sel = v.slice(start, end);
    const body = sel || "";
    const lead = start > 0 && v[start - 1] !== "\n" ? "\n\n" : start > 0 && v[start - 2] !== "\n" ? "\n" : "";
    const opening = `${lead}${marker}\n`;
    const t = `${opening}${body}\n:::\n`;
    const a = start + opening.length;
    return { value: v.slice(0, start) + t + v.slice(end), start: a, end: a + body.length };
  }
  return { value: v, start, end };
}

/* ── `[[` autocomplete ─────────────────────────────────────────────────────── */

/** What is being typed after an unclosed `[[` before the caret, or null. */
export function acQuery(value, caret) {
  const m = /\[\[([^[\]\n|#]{0,40})$/.exec((value ?? "").slice(0, caret));
  return m ? m[1] : null;
}

/** The link the autocomplete picked, replacing the `[[query` it came from. */
export function acInsert(value, caret, title) {
  const v = value ?? "";
  let start = v.lastIndexOf("[[", caret);
  if (start < 0 || v.slice(start, caret).includes("]]")) start = caret;
  const ins = `[[${title}]]`;
  // A `]]` already typed straight after the caret belongs to this link.
  const tail = v.slice(caret).startsWith("]]") ? caret + 2 : caret;
  return { value: v.slice(0, start) + ins + v.slice(tail), caret: start + ins.length };
}

const norm = (s) => (s ?? "").trim().toLowerCase().replace(/\s+/g, " ");

/**
 * The pages a `[[query` could mean (the drawing's `acItems`): names that
 * start with it first, then names that contain it, six at most. `entries`
 * is the list this reader was given, so a page they can't see is never
 * offered.
 */
export function acItems(query, entries) {
  const q = norm(query);
  const out = [];
  const seen = new Set();
  const push = (e) => {
    if (seen.has(e.id)) return;
    seen.add(e.id);
    out.push(e);
  };
  const names = (e) => [e.title, ...(e.aliases ?? []).map((a) => a.alias)];
  for (const e of entries ?? []) if (names(e).some((n) => norm(n).startsWith(q))) push(e);
  if (q) for (const e of entries ?? []) if (norm(e.title).indexOf(q) > 0) push(e);
  return out.slice(0, 6);
}

/**
 * The maps the `[[` menu offers for *query* (#1277): after `Map:`, every map
 * whose name holds the rest; otherwise the maps whose name starts with what
 * is typed, so `![[Fog` finds Fogshore too. Each as its embed's title,
 * `Map: <name>`. `only` says the query asked for maps, so no page is offered.
 */
export function acMaps(query, maps) {
  const asked = /^\s*map\s*:\s*(.*)$/i.exec(query ?? "");
  const q = norm(asked ? asked[1] : query);
  const hits = (maps ?? []).filter((m) => (asked ? norm(m.name).includes(q) : q && norm(m.name).startsWith(q)));
  return { only: Boolean(asked), maps: hits.slice(0, asked ? 6 : 3).map((m) => ({ title: `Map: ${m.name}`, map: m })) };
}

/* ── Pasting from a document (IS-045) ──────────────────────────────────────── */

const SAFE_HREF = /^(https?:|mailto:)/i;
const NOT_TEXT = /^(script|style|meta|title)$/i;
const INLINE = /^(a|abbr|b|bdi|bdo|br|cite|code|del|dfn|em|font|i|img|ins|kbd|label|mark|q|s|samp|small|span|strike|strong|sub|sup|time|u|var|wbr)$/i;

/** Part of a line: text, or an inline element with nothing but inline ones in it. */
const inLine = (n) =>
  n.nodeType === 3 || (n.nodeType === 1 && INLINE.test(n.tagName) && [...n.children].every((c) => NOT_TEXT.test(c.tagName) || inLine(c)));

function inlineMd(node) {
  let out = "";
  for (const child of node.childNodes) {
    if (child.nodeType === 3) {
      out += child.nodeValue.replace(/\s+/g, " ");
      continue;
    }
    if (child.nodeType !== 1) continue;
    const tag = child.tagName.toLowerCase();
    if (NOT_TEXT.test(tag)) continue;
    const inner = inlineMd(child);
    const style = (child.getAttribute("style") ?? "").toLowerCase();
    if (tag === "br") out += "\n";
    // Google Docs wraps a paste in a <b> that says it isn't bold.
    else if (((tag === "strong" || tag === "b") && !/font-weight:\s*(normal|[1-5]00)/.test(style)) || /font-weight:\s*(bold|[6-9]00)/.test(style)) out += inner.trim() ? `**${inner.trim()}**` : inner;
    else if (tag === "em" || tag === "i" || /font-style:\s*italic/.test(style)) out += inner.trim() ? `*${inner.trim()}*` : inner;
    else if (tag === "s" || tag === "del" || tag === "strike") out += inner.trim() ? `~~${inner.trim()}~~` : inner;
    else if (tag === "code") out += `\`${child.textContent}\``;
    else if (tag === "a") {
      const href = child.getAttribute("href") ?? "";
      out += SAFE_HREF.test(href) && inner.trim() ? `[${inner.trim()}](${href})` : inner;
    } else out += inner;
  }
  return out;
}

function blockMd(node, out, depth = 0) {
  // Text and inline elements side by side are one paragraph, not one each.
  let line = [];
  const endLine = () => {
    const t = inlineMd({ childNodes: line }).trim();
    line = [];
    if (t) out.push(t);
  };
  for (const child of node.childNodes) {
    if (inLine(child)) {
      line.push(child);
      continue;
    }
    if (child.nodeType !== 1 || NOT_TEXT.test(child.tagName)) continue;
    endLine();
    const tag = child.tagName.toLowerCase();
    const h = /^h([1-6])$/.exec(tag);
    if (h) {
      // A pasted document's title is not the page's: its top heading drops
      // to the page's section level, the way the editor's own Heading is.
      const level = Math.max(2, Number(h[1]));
      out.push(`${"#".repeat(level)} ${inlineMd(child).trim()}`);
    } else if (tag === "ul" || tag === "ol") {
      const items = [];
      let n = 1;
      for (const li of child.children) {
        if (li.tagName.toLowerCase() !== "li") continue;
        const nested = [];
        const text = [];
        for (const part of li.childNodes) {
          if (part.nodeType === 1 && /^(ul|ol)$/i.test(part.tagName)) blockMd({ childNodes: [part] }, nested, depth + 1);
          else text.push(part.nodeType === 3 ? part.nodeValue.replace(/\s+/g, " ") : inlineMd({ childNodes: [part] }));
        }
        const mark = tag === "ol" ? `${n++}.` : "-";
        items.push(`${"  ".repeat(depth)}${mark} ${text.join("").trim()}`);
        items.push(...nested);
      }
      out.push(items.join("\n"));
    } else if (tag === "blockquote") {
      const inner = [];
      blockMd(child, inner, depth);
      out.push(inner.map((b) => b.split("\n").map((l) => `> ${l}`).join("\n")).join("\n>\n"));
    } else if (tag === "p" || tag === "li") {
      const t = inlineMd(child).trim();
      if (t) out.push(t);
    } else if (tag === "table") {
      const rows = [...child.querySelectorAll("tr")].map((tr) =>
        [...tr.children].map((c) => inlineMd(c).trim().replace(/\|/g, "\\|")),
      );
      if (rows.length) {
        const width = Math.max(...rows.map((r) => r.length));
        const line = (r) => `| ${Array.from({ length: width }, (_, i) => r[i] ?? "").join(" | ")} |`;
        out.push([line(rows[0]), `|${" --- |".repeat(width)}`, ...rows.slice(1).map(line)].join("\n"));
      }
    } else {
      // A wrapper (a div, or an inline element around blocks) is walked.
      blockMd(child, out, depth);
    }
  }
  endLine();
}

/**
 * A document's HTML clipboard (Docs, Word, a web page) as Markdown:
 * headings, bold, italics, strikethrough, lists, quotes, tables and web
 * links come across; colours, fonts and anything executable do not. Null
 * when the paste carries nothing worth converting (plain text, which the
 * textarea takes as it is).
 */
export function htmlToMarkdown(html) {
  if (!html || typeof DOMParser === "undefined") return null;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const body = doc.body;
  if (!body || !body.querySelector("h1,h2,h3,h4,h5,h6,strong,b,em,i,ul,ol,a,blockquote,table,s,del,p")) return null;
  const out = [];
  blockMd(body, out);
  const md = out.join("\n\n").replace(/\n{3,}/g, "\n\n").trim();
  return md || null;
}

/**
 * Where `[start, end]` of `before` is in `after`: the text may have been
 * edited while a picture was on its way (#1716). An edit before the place
 * moves it and one after it doesn't. When the edit touched the selected words
 * themselves the range comes back empty, so nothing the writer typed is
 * replaced.
 */
export function carryRange(before, after, start, end = start) {
  if (before === after) return { start, end };
  const most = Math.min(before.length, after.length);
  let from = 0;
  while (from < most && before[from] === after[from]) from += 1;
  let same = 0;
  while (same < most - from && before[before.length - 1 - same] === after[after.length - 1 - same]) same += 1;
  const was = before.length - same; // the edit replaced before[from..was] with after[from..is]
  const is = after.length - same;
  if (from >= end) return { start, end };
  if (was <= start) return { start: start + is - was, end: end + is - was };
  const at = from < start ? is : start;
  return { start: at, end: at };
}

/* ── The device copy (IS-047) ──────────────────────────────────────────────── */

/**
 * Where this tab's unsaved copy is kept. **Per person**, not per device: a
 * GM's draft of a page holds her GM blocks, and a player who signs in on the
 * same computer must never be offered it.
 */
export function draftKey(campaignId, userId, entryId, section = null) {
  return `qb:wiki-draft:${campaignId}:${userId ?? "anon"}:${entryId ?? "new"}${section == null ? "" : `#${section}`}`;
}

/* ── What a save sends ─────────────────────────────────────────────────────── */

/** A suggested fact left as it came: its own label, no value (#1279). It is not saved and does not block saving. */
function untouchedSuggestion(r) {
  return Boolean(r._sugg) && !String(r.value ?? "").trim() && String(r.label ?? "").trim().toLowerCase() === String(r._sugg).trim().toLowerCase();
}

/**
 * Facts or timeline rows as `PATCH` takes them, a row with nothing in it
 * left out. A row's `audience` goes back **exactly as the server gave it**
 * unless someone changed it here (`withAudience`): cutting an untouched one
 * down to the picker's wire shape would drop what the picker can't say (a
 * named party's `party_id`), and the server would store the row as the main
 * party's.
 */
export function rowsOnWire(rows, required) {
  return (rows ?? [])
    .filter((r) => required.some((k) => String(r[k] ?? "").trim()) && !untouchedSuggestion(r))
    .map((r) => {
      const out = {};
      for (const [k, v] of Object.entries(r)) if (!k.startsWith("_")) out[k] = v;
      // A date comes back from the server with its sort number; the server works
      // that out itself and refuses a date that carries one (#126).
      if (out.world_date) {
        const date = { ...out.world_date };
        delete date.sort;
        out.world_date = date;
      }
      return out;
    });
}

/** A row with the audience the picker chose: stored on the wire, and the
 * picker's own value kept beside it (`_picked`) so its pill keeps the names. */
export function withAudience(row, picked) {
  const next = { ...row, audience: toWire(picked), _picked: picked };
  delete next.visibility;
  return next;
}

/**
 * A stored row's audience as the picker reads it. The server keeps a row's
 * audience in the wire shape (ids, no names), or — a row from before lane 8
 * — only an old `visibility` word; the names come from the roster.
 */
export function rowAudience(row, roster) {
  if (row._picked) return row._picked;
  const gms = roster?.gms ?? [];
  const wire = row.audience;
  if (wire && typeof wire === "object") {
    const name = (p) => {
      if (p.character_id) {
        const c = (roster?.characters ?? []).find((x) => x.character_id === p.character_id);
        return { character_id: p.character_id, name: c?.name ?? "A character" };
      }
      const u = [...(roster?.players ?? []), ...gms].find((x) => x.user_id === p.user_id);
      return { user_id: p.user_id, name: u?.name ?? "Someone" };
    };
    const people = (wire.people ?? []).map(name);
    const by = people.some((p) => p.character_id) ? "characters" : "players";
    const user = wire.user_id ? name({ user_id: wire.user_id }) : null;
    return { kind: wire.kind, people, by, gms, user };
  }
  if (row.visibility === "gm") return { kind: "gm", people: [], by: "players", gms };
  if (row.visibility === "player_private") return { kind: "chosen", people: [], by: "players", gms };
  return { kind: "table", people: [], by: "players", gms };
}

const FACT_KEYS = ["label", "value"];
const EVENT_KEYS = ["title", "details"];

/** The rows the server would refuse for a blank required field
 * (`LoreSidebarFieldInput`, `LoreTimelineEventInput`), each with the first
 * box that needs filling: `{noun, row, col, words}`. */
export function blankCells(facts, events) {
  const blank = (v) => !String(v ?? "").trim();
  const bad = [];
  for (const f of rowsOnWire(facts, FACT_KEYS)) {
    if (blank(f.label)) bad.push({ noun: "fact", row: f.id, col: "label", words: "This fact needs a name." });
    else if (blank(f.value)) bad.push({ noun: "fact", row: f.id, col: "value", words: "This fact needs a value." });
  }
  for (const e of rowsOnWire(events, EVENT_KEYS)) {
    const event = { noun: "event", row: e.id };
    if (blank(e.title)) bad.push({ ...event, col: "title", words: "This event needs a line saying what happened." });
    // A named age needs its name and a place in the order (#126).
    else if (e.named_age && blank(e.named_age.label)) bad.push({ ...event, col: "age", words: "This age needs a name." });
    else if (e.named_age && e.named_age.sort == null) bad.push({ ...event, col: "after", words: "Pick what this age comes after." });
  }
  return bad;
}

/** What kind of row each of those is. */
export const incompleteRows = (facts, events) => blankCells(facts, events).map((b) => b.noun);

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/**
 * **What one Save sends** — the rule this editor exists to get right.
 *
 * `entry` is the page as `GET /lore/:id` gave it **to this reader**: its
 * `text` is already `wiki_text.render_for`'s copy, with every block she is
 * outside of gone. `draft` is what the editor holds now. The text sent is
 * `draft.text` and nothing else: an edit of the reader's own copy, never a
 * body rebuilt from parts, never anything this component was not given. The
 * server's `merge_edit` puts every block she can't see back where it was.
 *
 * Only what changed is sent, beside `base_version_id` (IS-049): a field left
 * alone is not rewritten from a copy that may be older than the server's,
 * and an unchanged save doesn't write a version into History. Kind and the
 * page's own audience are a GM's (the server 403s a player who sends them).
 *
 * With `section` (IS-048), the text is that section only, as
 * `GET …/sections/:index` gave it, and nothing else of the page is sent.
 *
 * Returns null when nothing has changed.
 */
export function savePayload({ entry, draft, isGm, section = null, rewriteLinks = false, renameKind = "alias" }) {
  const base = { base_version_id: entry.version_id };
  if (section != null) {
    if (draft.text === section.text) return null;
    return { ...base, section: section.index, text: draft.text };
  }
  const out = {};
  if (draft.text !== (entry.text ?? "")) out.text = draft.text;
  const title = draft.title.trim();
  if (title !== entry.title) {
    out.title = title;
    if (rewriteLinks) out.rewrite_links = true;
    // #1377: what the old name becomes. keep_old_title is still sent for a
    // backend that does not know rename_kind yet.
    out.rename_kind = renameKind;
    out.keep_old_title = renameKind !== "none";
  }
  const pronouns = draft.pronouns.trim() || null;
  if (pronouns !== (entry.pronouns || null)) out.pronouns = pronouns;
  if (isGm && draft.entryType !== entry.entry_type) out.entry_type = draft.entryType;
  const facts = rowsOnWire(draft.sidebarFields, FACT_KEYS);
  if (!same(facts, rowsOnWire(entry.sidebar_fields, FACT_KEYS))) out.sidebar_fields = facts;
  const events = rowsOnWire(draft.timelineEvents, EVENT_KEYS);
  if (!same(events, rowsOnWire(entry.timeline_events, EVENT_KEYS))) out.timeline_events = events;
  const caption = (draft.imageCaption ?? "").trim() || null;
  if (caption !== (entry.image_caption || null)) out.image_caption = caption;
  const mapId = draft.pictureKind === "map" ? (draft.imageMapId ?? null) : null;
  if (mapId !== (entry.image_map?.id ?? null)) out.image_map_id = mapId;
  const dismissed = dismissedLabels(draft);
  if (!sameLabels(dismissed, entry.facts?.dismissed ?? [])) out.facts_dismissed = dismissed;
  if (isGm && draft.audienceChanged && draft.audience && !sameAudience(draft.audience, entry.audience ?? { kind: "table" })) {
    out.audience = toWire(draft.audience);
  }
  return Object.keys(out).length ? { ...base, ...out } : null;
}

/** The editor's fields as they start, from the page this reader was given. */
export function draftFrom(entry) {
  return {
    entryType: entry.entry_type,
    title: entry.title ?? "",
    pronouns: entry.pronouns ?? "",
    text: entry.text ?? "",
    sidebarFields: composeFacts(entry.sidebar_fields, entry.facts?.suggested),
    factsDismissed: entry.facts?.dismissed ?? [],
    factsMeta: entry.facts ? { system: entry.facts.system ?? null, system_label: entry.facts.system_label ?? null, type_label: entry.facts.type_label ?? null } : null,
    imageCaption: entry.image_caption ?? "",
    pictureKind: entry.image_map ? "map" : "pic",
    imageMapId: entry.image_map?.id ?? null,
    timelineEvents: entry.timeline_events ?? [],
    audience: entry.audience ?? { kind: "table" },
  };
}

/* ── Taking up a newer version (IS-049, #1715) ───────────────────────────── */

/** Which of `savePayload`'s keys each of the draft's fields is sent as. */
const FIELDS = [
  ["text", ["text"], null],
  ["title", ["title"], "the name"],
  ["pronouns", ["pronouns"], "the pronouns"],
  ["entry_type", ["entryType"], "the kind of page"],
  ["sidebar_fields", ["sidebarFields", "factsMeta"], "the facts"],
  ["timeline_events", ["timelineEvents"], "the timeline"],
  ["image_caption", ["imageCaption"], "the picture’s caption"],
  ["image_map_id", ["pictureKind", "imageMapId"], "the picture"],
  ["facts_dismissed", ["factsDismissed"], null],
  ["audience", ["audience"], "who sees the page"],
];

const normLabel = (r) => String(r.label ?? "").trim().toLowerCase();

/** Rows rolled and not saved yet, put onto another version's rows. */
function carryRolled(rows, onto) {
  const rolled = rows.filter((r) => r._fill);
  const left = onto.filter((o) => String(o.value ?? "").trim() || !rolled.some((r) => normLabel(r) === normLabel(o)));
  return [...left, ...rolled];
}

/**
 * The draft moved from the version it started from (`entry`) to the page as
 * it now is (`current`): a field the writer never touched takes the newer
 * value, so a save doesn't put the old one back. `both` names what both
 * people changed, where the writer's own is kept.
 */
export function rebaseDraft({ entry, current, draft, isGm }) {
  const fresh = draftFrom(current);
  // A rolled fact is sent with its new page, not as an edit of the facts.
  const typed = { ...draft, sidebarFields: (draft.sidebarFields ?? []).filter((r) => !r._fill) };
  const mine = savePayload({ entry, draft: typed, isGm }) ?? {};
  const theirs = savePayload({ entry, draft: { ...fresh, audienceChanged: true }, isGm }) ?? {};
  const next = { ...draft };
  const both = [];
  for (const [sent, keys, words] of FIELDS) {
    if (sent in mine) {
      if (words && sent in theirs && !same(mine[sent], theirs[sent])) both.push(words);
      continue;
    }
    for (const k of keys) next[k] = fresh[k];
    if (sent === "sidebar_fields") next.sidebarFields = carryRolled(draft.sidebarFields ?? [], fresh.sidebarFields);
  }
  return { draft: next, both };
}

/** What tells a section apart from the page's others: its heading, and which
 * of the headings that say the same it is. */
export function sectionAnchor(sections, index) {
  const at = (sections ?? []).find((s) => s.index === index);
  if (!at) return null;
  const alike = sections.filter((s) => s.level === at.level && s.title === at.title);
  return { level: at.level, title: at.title, nth: alike.indexOf(at), of: alike.length };
}

/** Where that section is on another version of the page, or null if it is
 * gone, renamed, or can't be told from another. */
export function findSection(sections, anchor) {
  if (!anchor) return null;
  const alike = (sections ?? []).filter((s) => s.level === anchor.level && s.title === anchor.title);
  return alike.length === anchor.of ? alike[anchor.nth].index : null;
}

export { HAS_PRONOUNS };
