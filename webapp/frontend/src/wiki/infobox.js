/**
 * infobox — the pure pieces of the page's infobox (#1279, D319 to D322):
 * which rows the reader's box shows and in what order, the editor's rows for
 * a type's suggested facts, and what a save sends about the ones set aside.
 *
 * A "suggested" fact is `{label, known?: {value, source, href?}}` as the
 * server's `facts` block gives it (already minus the dismissed labels, and
 * with `known` computed for this reader). A "stored" fact is a row of
 * `sidebar_fields`.
 */

/** Kinds whose page has pronouns (the old editor's rule, WK-096; Deity added in D322). */
export const HAS_PRONOUNS = new Set(["npc", "player_character", "deity"]);

const norm = (s) => String(s ?? "").trim().toLowerCase().replace(/\s+/g, " ");
const filled = (r) => Boolean(String(r?.value ?? "").trim());

function storedRow(r, key) {
  const gm = r.audience?.kind === "gm" || r.visibility === "gm";
  return { key, label: r.label, text: r.value, href: null, gm, stored: true, related: r.related_entry_id ?? null };
}

/** The rows of the reader's box, in order (D322). */
export function infoboxRows(entry) {
  const stored = entry.sidebar_fields ?? [];
  const suggested = entry.facts?.suggested ?? [];
  const out = [];
  if (entry.pronouns && HAS_PRONOUNS.has(entry.entry_type)) {
    out.push({ key: "pronouns", label: "Pronouns", text: entry.pronouns, href: null, gm: false, stored: false });
  }
  const used = new Set();
  const keyOf = (r, i) => r.id ?? `stored-${i}`;
  for (const s of suggested) {
    const want = norm(s.label);
    const idx = stored.findIndex((r, i) => !used.has(i) && norm(r.label) === want && filled(r));
    if (idx >= 0) {
      used.add(idx);
      out.push(storedRow(stored[idx], keyOf(stored[idx], idx)));
    } else if (s.known?.value) {
      out.push({ key: `known-${want}`, label: s.label, text: s.known.value, href: s.known.href ?? null, gm: false, stored: false });
    }
    // A stored row of this label with no value is empty, so it is not shown either way.
    stored.forEach((r, i) => {
      if (norm(r.label) === want && !filled(r)) used.add(i);
    });
  }
  stored.forEach((r, i) => {
    if (used.has(i) || !filled(r)) return;
    out.push(storedRow(r, keyOf(r, i)));
  });
  return out;
}

/* ── The editor ─────────────────────────────────────────────────────────── */

let counter = 0;
function newId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  counter += 1;
  return `tmp-${Date.now()}-${counter}`;
}

/** An empty row for a suggested fact; `_sugg` is the label it came from, `_known` where Quest Board can fill it in. */
export function suggestedRow(s) {
  return { id: newId(), label: s.label, value: "", audience: { kind: "table" }, _sugg: s.label, _known: s.known ?? null };
}

/**
 * The facts panel's rows for a page: the stored rows for suggested labels in
 * suggested order, an empty row for each suggested label not stored, then
 * every other stored row. `_sugg` marks a row that stands for a suggestion.
 */
export function composeFacts(stored, suggested) {
  const rows = stored ?? [];
  const used = new Set();
  const out = [];
  for (const s of suggested ?? []) {
    const idx = rows.findIndex((r, i) => !used.has(i) && norm(r.label) === norm(s.label));
    if (idx >= 0) {
      used.add(idx);
      out.push({ ...rows[idx], _sugg: s.label, _known: s.known ?? null });
    } else {
      out.push(suggestedRow(s));
    }
  }
  rows.forEach((r, i) => {
    if (!used.has(i)) out.push(r);
  });
  return out;
}

/**
 * The rows after the page's type changed (D320): every row with a value
 * stays, as does any row the writer typed a name into; the old type's empty
 * suggestions go; the new type's labels not already present follow under a
 * divider (`_split`, the new type's name). Returns `{rows, added}`.
 */
export function changeKindFacts(rows, suggested, typeLabel) {
  const kept = (rows ?? []).filter((r) => filled(r) || !r._sugg || norm(r.label) !== norm(r._sugg));
  const have = new Set(kept.map((r) => norm(r.label)));
  const fresh = (suggested ?? []).filter((s) => !have.has(norm(s.label))).map(suggestedRow);
  const known = new Map((suggested ?? []).map((s) => [norm(s.label), s]));
  const carried = kept.map((r) => {
    const { _split, ...rest } = r; // eslint-disable-line no-unused-vars
    const s = known.get(norm(r.label));
    if (s) return { ...rest, _sugg: s.label, _known: s.known ?? null };
    const { _sugg, _known, ...plain } = rest; // eslint-disable-line no-unused-vars
    return plain;
  });
  if (fresh.length) fresh[0] = { ...fresh[0], _split: typeLabel };
  return { rows: [...carried, ...fresh], added: fresh.length };
}

/** How many rows have a value. */
export function filledCount(rows) {
  return (rows ?? []).filter(filled).length;
}

/** "a Settlement", "an NPC": the article by how the word is said. */
export function withArticle(word) {
  const w = String(word ?? "").trim();
  if (!w) return "";
  const an = /^[A-Z]{2,}$/.test(w) ? "FHLMNRSX".includes(w[0]) : /^[aeiou]/i.test(w);
  return `${an ? "an" : "a"} ${w}`;
}

/**
 * The labels set aside, as a save sends them: those the writer removed
 * (`draft.factsDismissed`), plus a suggested row's original label once its
 * name has been changed (it is then an ordinary row).
 */
export function dismissedLabels(draft) {
  const out = [...(draft.factsDismissed ?? [])];
  const seen = new Set(out.map(norm));
  for (const r of draft.sidebarFields ?? []) {
    if (r._sugg && norm(r.label) !== norm(r._sugg) && !seen.has(norm(r._sugg))) {
      seen.add(norm(r._sugg));
      out.push(r._sugg);
    }
  }
  return out;
}

/** The dismissed labels with any suggested row removed by this edit added. */
export function afterRowsChange(prevRows, nextRows, dismissed) {
  const next = new Set((nextRows ?? []).map((r) => r.id));
  const out = [...(dismissed ?? [])];
  const seen = new Set(out.map(norm));
  for (const r of prevRows ?? []) {
    if (r._sugg && !next.has(r.id) && !seen.has(norm(r._sugg))) {
      seen.add(norm(r._sugg));
      out.push(r._sugg);
    }
  }
  return out;
}

/** Where a known value comes from, for the small tag under it. */
export const SOURCE_TAG = {
  sheet: "from the sheet",
  sessions: "from sessions",
  map: "from the map",
  rules: "from the rules entry",
  member: "from the campaign",
};

/** Two label lists as sets, ignoring case. */
export function sameLabels(a, b) {
  const x = new Set((a ?? []).map(norm));
  const y = new Set((b ?? []).map(norm));
  return x.size === y.size && [...x].every((l) => y.has(l));
}
