import { FENCE_OPEN, HEADING, MARKER } from "../wiki/wikiText.js";

export function escapeRegex(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

const QUOTE_MARKS = /^(?:[ \t]*>)*/;

/**
 * `text` with every line that is not prose blanked to spaces, the same length:
 * `:::` marker lines (a link in one names nobody, and the page would not
 * save), fenced code, and headings (a link elsewhere finds a section by its
 * heading's words). Wiki health's "Link it" leaves the same lines alone
 * (`wiki_health.py`'s `_bare_text`).
 */
function onlyProse(text) {
  let fence = null;
  return text
    .split("\n")
    .map((line) => {
      const blank = " ".repeat(line.length);
      const marks = QUOTE_MARKS.exec(line)[0];
      const depth = marks.split(">").length - 1;
      const inner = line.slice(marks.length).trim();
      if (fence && depth < fence.depth) fence = null; // the quotation it was in has ended
      const ticks = FENCE_OPEN.exec(inner);
      if (fence) {
        if (ticks && !ticks[2].trim() && ticks[1][0] === fence.ch && ticks[1].length >= fence.length) fence = null;
        return blank;
      }
      if (ticks) {
        fence = { ch: ticks[1][0], length: ticks[1].length, depth };
        return blank;
      }
      return MARKER.test(line) || HEADING.test(inner) ? blank : line;
    })
    .join("\n");
}

/** What a link inside would break: a link, a footnote's mark, code, an address. */
const NOT_WORDS = [
  /\[\[[^\]]+\]\]/g,
  /\[[^\]]+\]\([^)]+\)/g,
  /\[\^[^\]\s]+\]/g,
  /`(?:[^`\n]|\n(?![ \t]*\n))+`/g,
  /https?:\/\/\S+/gi,
];

function findProtectedRanges(text) {
  return NOT_WORDS.flatMap((pattern) =>
    [...text.matchAll(pattern)].map((m) => ({ start: m.index, end: m.index + m[0].length })),
  );
}

function overlaps(aStart, aEnd, bStart, bEnd) {
  return aStart < bEnd && bStart < aEnd;
}

function isProtected(start, end, ranges) {
  return ranges.some((range) => overlaps(start, end, range.start, range.end));
}

function makeSnippet(text, start, end, radius = 30) {
  const left = Math.max(0, start - radius);
  const right = Math.min(text.length, end + radius);
  const prefix = left > 0 ? "..." : "";
  const suffix = right < text.length ? "..." : "";
  return `${prefix}${text.slice(left, right)}${suffix}`;
}

export function buildLinkSuggestions({ body, entries, currentEntryId = null }) {
  if (!body || !body.trim()) return [];
  const nonProposed = (entries ?? []).filter((entry) => {
    if (entry?.proposed_by_bot) return false;
    return true;
  });

  const titleMap = new Map();
  for (const entry of nonProposed) {
    const key = (entry.title ?? "").trim().toLowerCase();
    if (!key) continue;
    const list = titleMap.get(key) ?? [];
    list.push(entry);
    titleMap.set(key, list);
  }

  const aliasMap = new Map();
  for (const entry of nonProposed) {
    for (const aliasObj of entry.aliases ?? []) {
      const alias = (aliasObj?.alias ?? "").trim();
      if (!alias) continue;
      const key = alias.toLowerCase();
      const list = aliasMap.get(key) ?? [];
      list.push(entry);
      aliasMap.set(key, list);
    }
  }

  const candidates = [];
  const isTitleAliasCollision = (key, entry) => {
    const aliasMatches = aliasMap.get(key) ?? [];
    const titleMatches = titleMap.get(key) ?? [];
    return (
      aliasMatches.some((aliasEntry) => String(aliasEntry.id) !== String(entry.id)) ||
      titleMatches.some((titleEntry) => String(titleEntry.id) !== String(entry.id))
    );
  };

  for (const [key, matches] of titleMap.entries()) {
    if (matches.length !== 1) continue;
    const entry = matches[0];
    if (currentEntryId && String(entry.id) === String(currentEntryId)) continue;
    if (isTitleAliasCollision(key, entry)) continue;
    candidates.push({
      token: key,
      entry,
      source: "title",
      source_text: entry.title,
    });
  }

  for (const [key, matches] of aliasMap.entries()) {
    const uniqueById = new Map(matches.map((entry) => [String(entry.id), entry]));
    if (uniqueById.size !== 1) continue;
    const entry = [...uniqueById.values()][0];
    if (currentEntryId && String(entry.id) === String(currentEntryId)) continue;
    if (isTitleAliasCollision(key, entry)) continue;

    candidates.push({
      token: key,
      entry,
      source: "alias",
      source_text: key,
    });
  }

  if (candidates.length === 0) return [];

  const prose = onlyProse(body);
  const protectedRanges = findProtectedRanges(prose);
  const raw = [];

  for (const candidate of candidates) {
    // Not `\b`, which knows only the letters a to z: "Élan" would never match.
    const regex = new RegExp(`(?<![\\p{L}\\p{M}\\p{N}_])${escapeRegex(candidate.token)}(?![\\p{L}\\p{M}\\p{N}_])`, "giu");
    let match;
    while ((match = regex.exec(prose)) !== null) {
      const start = match.index;
      const end = start + match[0].length;
      if (isProtected(start, end, protectedRanges)) continue;
      raw.push({
        matched_text: match[0],
        entry_id: candidate.entry.id,
        entry_title: candidate.entry.title,
        entry_type: candidate.entry.entry_type,
        source: candidate.source,
        start,
        end,
        context_snippet: makeSnippet(body, start, end),
      });
    }
  }

  raw.sort((a, b) => {
    if (a.start !== b.start) return a.start - b.start;
    const lenDiff = (b.end - b.start) - (a.end - a.start);
    if (lenDiff !== 0) return lenDiff;
    if (a.source !== b.source) return a.source === "title" ? -1 : 1;
    return String(a.entry_id).localeCompare(String(b.entry_id));
  });

  const selected = [];
  for (const suggestion of raw) {
    const hasOverlap = selected.some((existing) =>
      overlaps(suggestion.start, suggestion.end, existing.start, existing.end)
    );
    if (!hasOverlap) selected.push(suggestion);
  }

  return selected.map((suggestion) => ({
    ...suggestion,
    id: `${suggestion.entry_id}:${suggestion.start}:${suggestion.end}:${suggestion.source}`,
  }));
}

export function applySuggestionToBody(body, suggestion) {
  if (!suggestion) return body;
  const { start, end, entry_title: entryTitle } = suggestion;
  if (typeof start !== "number" || typeof end !== "number") return body;
  if (start < 0 || end > body.length || start >= end) return body;
  // The words stay as written: `[[Title]]` when they are the title exactly,
  // else `[[Title|the words]]` (Wiki health's "Link it" writes the same).
  const shown = body.slice(start, end);
  const link = shown === entryTitle ? `[[${entryTitle}]]` : `[[${entryTitle}|${shown}]]`;
  return `${body.slice(0, start)}${link}${body.slice(end)}`;
}

export function applySuggestionsToBody(body, suggestions) {
  const sorted = [...(suggestions ?? [])].sort((a, b) => b.start - a.start);
  let nextBody = body;
  for (const suggestion of sorted) {
    nextBody = applySuggestionToBody(nextBody, suggestion);
  }
  return nextBody;
}
