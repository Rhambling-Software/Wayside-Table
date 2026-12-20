/**
 * Fill it in's rows (#1328): what a roll does to the editor's fact rows, and
 * what the rows become when saved as a bundle. Pure; the editor holds the
 * state and `src/api/fill.js` makes the calls.
 *
 * A row a die has filled carries `_fill` (underscore keys never reach the
 * wire, `rowsOnWire`):
 *
 *   { kind: "value" }                                   a table value
 *   { kind: "new",  page, existing, dropped, clash }    a link to a page the
 *                                                       save will make
 *   { kind: "have", page, existing }                    a link to a page the
 *                                                       campaign has (the row's
 *                                                       `related_entry_id`)
 *
 * `page` is the roll's new page `{entry_type, title, body, facts}`;
 * `existing` is the "One you have..." menu, up to 8 `{id, title}`.
 */

const norm = (s) => String(s ?? "").trim().toLowerCase().replace(/\s+/g, " ");
const has = (v) => String(v ?? "").trim() !== "";

let counter = 0;
function newId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  counter += 1;
  return `tmp-${Date.now()}-${counter}`;
}

/** The row with its roll forgotten (its value is left as it is). */
export function withoutFill(row) {
  const { _fill, ...rest } = row; // eslint-disable-line no-unused-vars
  return rest;
}

/** The row emptied: no value, no link, no roll. */
export function emptied(row) {
  const { _fill, related_entry_id, ...rest } = row; // eslint-disable-line no-unused-vars
  return { ...rest, value: "" };
}

/** A row holds a value the writer or Quest Board gave: a roll never goes over it. */
export function isFilled(row) {
  return has(row.value) && !row._fill;
}

/** The suggested rows with nothing in them (the ones a die can fill). */
export function isEmptySuggestion(row) {
  return Boolean(row._sugg) && !has(row.value);
}

/** What the editor has, by label, for `filled` in a roll (rolled values count: they feed `dependsOn`). */
export function filledMap(rows) {
  const out = {};
  for (const r of rows ?? []) if (has(r.label) && has(r.value) && !r._fill?.dropped) out[r.label.trim()] = String(r.value);
  return out;
}

/** The labels whose greyed known value the roll must never go over (D320). */
export function knownLabels(rows) {
  return (rows ?? []).filter((r) => r._known?.value && !has(r.value)).map((r) => r.label.trim());
}

/** The roll's answer for one fact, set on the row it is for (matched by label); other rows untouched. */
export function applyRolled(rows, fact) {
  let done = false;
  return rows.map((row) => {
    if (done || norm(row.label) !== norm(fact.label)) return row;
    done = true;
    const { related_entry_id, ...rest } = row; // eslint-disable-line no-unused-vars
    if (fact.kind === "value") return { ...rest, value: fact.value ?? "", _fill: { kind: "value" } };
    if (!fact.new) return row;
    return {
      ...rest,
      value: fact.new.title,
      _fill: { kind: "new", page: fact.new, existing: fact.existing ?? [], dropped: false },
    };
  });
}

/** The writer chose a page the campaign has for a link fact. */
export function chooseExisting(row, page) {
  return {
    ...row,
    value: page.title,
    related_entry_id: page.id,
    _fill: { ...row._fill, kind: "have", dropped: false, clash: null },
  };
}

/** Back to the rolled new page. */
export function chooseNew(row) {
  const { related_entry_id, ...rest } = row; // eslint-disable-line no-unused-vars
  return { ...rest, value: row._fill.page.title, _fill: { ...row._fill, kind: "new", dropped: false, clash: null } };
}

/** Drop: the fact that pointed at the page is empty again; the page stays listed so Keep can bring it back. */
export function dropped(row) {
  const { related_entry_id, ...rest } = row; // eslint-disable-line no-unused-vars
  return { ...rest, value: "", _fill: { ...row._fill, kind: "new", dropped: true, clash: null } };
}

/** The rows after a roll was set aside: every rolled value and link is emptied (Discard). */
export function discardRolled(rows) {
  return rows.map((r) => (r._fill ? emptied(r) : r));
}

/** The pages this save would make: one per row that holds a new page, kept or dropped. */
export function bundleOf(rows) {
  return (rows ?? [])
    .filter((r) => r._fill?.kind === "new")
    .map((r) => ({ rowId: r.id, fact: r.label, page: r._fill.page, dropped: Boolean(r._fill.dropped), clash: r._fill.clash ?? null }));
}

export const keptCount = (rows) => bundleOf(rows).filter((b) => !b.dropped).length;

/** A row's "Who sees it" as the fill route takes it. */
export function visibilityOf(row) {
  const v = row.visibility;
  if (v === "public" || v === "gm" || v === "player_private") return v;
  const kind = row.audience?.kind;
  if (!kind || kind === "table") return "public";
  if (kind === "mine") return "player_private";
  return "gm"; // a wider-than-me, narrower-than-table audience this route cannot say: the narrow side
}

/**
 * The body of `POST .../fill/save`: the editor's page, and one new page per
 * kept row. Keys are `k1...`, handed out in row order; `keyRows` says which
 * row each is, so a 409 can be shown on the right one.
 *
 * `only`: send only the rolled rows' facts (a page that already exists).
 */
export function saveBody({ rows, page, only = false }) {
  const keyRows = {};
  const pages = [];
  const facts = [];
  let n = 0;
  for (const r of rows) {
    if (!has(r.label)) continue;
    const label = r.label.trim();
    const f = r._fill;
    if (f?.kind === "new" && !f.dropped) {
      n += 1;
      const key = `k${n}`;
      keyRows[key] = r.id;
      pages.push({
        key,
        entry_type: f.page.entry_type,
        title: f.page.title,
        body: f.page.body ?? "",
        facts: (f.page.facts ?? []).map((x) => ({ label: x.label, value: x.value, ...(x.visibility ? { visibility: x.visibility } : {}) })),
        // A rolled person's pronouns (#1376) go on their new page.
        ...(f.page.pronouns ? { pronouns: f.page.pronouns } : {}),
      });
      facts.push({ label, page_key: key, visibility: visibilityOf(r) });
      continue;
    }
    if (only && !f) continue;
    if (!has(r.value) || (r._sugg && !has(r.value))) continue;
    if (r.related_entry_id) facts.push({ label, related_entry_id: r.related_entry_id, value: String(r.value).trim(), visibility: visibilityOf(r) });
    else facts.push({ label, value: String(r.value).trim(), visibility: visibilityOf(r) });
  }
  return { body: { page: { ...page, facts }, pages }, keyRows };
}

/** Rows from a saved page's facts, in place of the rolled ones (matched by label); the others stay. */
export function withSavedFacts(rows, savedFacts) {
  const byLabel = new Map();
  for (const f of savedFacts ?? []) if (!byLabel.has(norm(f.label))) byLabel.set(norm(f.label), f);
  return rows.map((r) => {
    if (!r._fill) return r;
    const f = byLabel.get(norm(r.label));
    if (!f) return withoutFill(r);
    // The row as the server stored it, so the ordinary save that follows sees nothing to change.
    return { ...f, _sugg: r._sugg, _known: r._known ?? null };
  });
}

/** Typing in a rolled row's value makes it the writer's own: the roll, and any page it pointed at, are let go. */
export function settleTyped(prev, next) {
  const was = new Map((prev ?? []).map((r) => [r.id, r]));
  return next.map((r) => {
    const p = was.get(r.id);
    if (p?._fill && r.value !== p.value) {
      const { related_entry_id, ...rest } = withoutFill(r); // eslint-disable-line no-unused-vars
      return rest;
    }
    return r;
  });
}

/** The sentence for a failed roll: the API's own for a 4xx, ours for anything else. */
export function rollError(err) {
  return err?.status && err.status >= 400 && err.status < 500 ? err.message : "Quest Board couldn’t roll that. Try again.";
}

/** The rows for a fill-company result: each fact set on the row with its label (a new row where there is none). */
export function applyCompany(rows, draft) {
  const pages = new Map((draft.pages ?? []).map((p) => [p.key, p]));
  const labels = new Set((draft.facts ?? []).map((f) => norm(f.label)));
  // A suggested row for a label the company sets is replaced; all else stays. Staff is one fact per person.
  const kept = rows.filter((r) => !(labels.has(norm(r.label)) && !has(r.value)) && !(r._fill && labels.has(norm(r.label))));
  const made = (draft.facts ?? []).map((f) => {
    const row = {
      id: newId(),
      label: f.label,
      value: f.value ?? "",
      audience: { kind: f.visibility === "gm" ? "gm" : "table" },
      _sugg: f.label,
    };
    if (f.page_key && pages.has(f.page_key)) {
      const page = pages.get(f.page_key);
      const existingId = draft.location?.existing_id;
      if (page.entry_type === "settlement" && existingId) return { ...row, related_entry_id: existingId, _fill: { kind: "have", page, existing: [] } };
      return { ...row, value: page.title, _fill: { kind: "new", page, existing: [], dropped: false } };
    }
    if (f.related_entry_id) return { ...row, related_entry_id: f.related_entry_id, _fill: { kind: "have", page: null, existing: [] } };
    return { ...row, _fill: { kind: "value" } };
  });
  return [...kept, ...made];
}
