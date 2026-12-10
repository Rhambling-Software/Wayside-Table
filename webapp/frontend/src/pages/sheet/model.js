/**
 * The sheet page's reading of a `SheetOut` and its definition (lane 11 PR 9,
 * #737; contract §3.8 and §3.9).
 *
 * The server is the truth. `values` are what it worked out for this reader,
 * `derivations` the terms of each, `absent` the fields whose `when` is false;
 * this file only looks things up in them and puts numbers in the words a sheet
 * prints. The one thing it evaluates is a page's own `when` (a view predicate:
 * does the Spells page exist for this character), which the server never sends
 * an answer to.
 */

import { compileDefinition, evaluateInContext, truthy } from "../../sheets/index.js";

export const MINUS = "−";

export const isEmpty = (v) =>
  v === null || v === undefined || v === "" || (Array.isArray(v) && v.length === 0);

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** "+12" and "−1": a check's bonus, with the sign it is always read with. */
export function signed(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return String(n ?? "");
  return n < 0 ? `${MINUS}${Math.abs(n)}` : `+${n}`;
}

/** A number as a sheet prints it: the true minus, no trailing noise. */
export function plain(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return String(n ?? "");
  const t = Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100);
  return n < 0 ? `${MINUS}${t.slice(1)}` : t;
}

/** Bulk the way Pathfinder prints it: 0.1 is L, nothing is a dash. */
export function bulkText(b) {
  if (b === null || b === undefined || b === "") return "—";
  if (b === 0) return "—";
  if (b > 0 && b < 1) return "L";
  return plain(b);
}

const NUMBER = new Intl.NumberFormat("en-US");
export const grouped = (n) => (typeof n === "number" ? NUMBER.format(n) : String(n ?? ""));

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export const capitalise = cap;

/** "deadly-d8" reads "deadly d8". */
export const traitText = (t) => String(t).replace(/-/g, " ");

const RANKED_LAST = new Set(["total", "dc", "attack"]);
const SIGNED_LAST = new Set(["mod", "save", "attack", "initiative", "proficiency_bonus", "map2", "map3"]);
const SIGNED_SELECTOR = /^(d20\.)?(save|check|attack|skill|perception)(\.|$)/;

const selectorsOf = (spec) => {
  const s = spec?.selectors;
  return Array.isArray(s) ? s : typeof s === "string" ? [s] : [];
};

/**
 * Whether a number is a check's bonus (drawn "+12") rather than a total (AC
 * 23, a DC, Bulk). From what the field says about itself: its type, the last
 * word of its name, and the rolls it takes modifiers for (its `selectors`).
 */
export function isSignedSpec(path, spec) {
  if (!spec) return false;
  if (spec.type === "modifier") return true;
  const last = String(path).split(".").pop();
  if (SIGNED_LAST.has(last) || last.endsWith("_mod")) return true;
  return selectorsOf(spec).some((s) => SIGNED_SELECTOR.test(String(s)));
}

/** A derivation from the server, as `Derivation`'s props. */
export function derivationProps(d) {
  if (!d || typeof d !== "object") return null;
  const all = Array.isArray(d.terms) ? d.terms : [];
  // A sheet prints the parts that count: "Item 0" and "Clumsy or enfeebled 0"
  // are left out whenever another term is there to say something.
  const shown = all.some((t) => t.value !== 0) ? all.filter((t) => t.value !== 0) : all;
  const terms = shown.map((t) => ({
    // "10 10" reads as one figure: a term whose label is its own number is unnamed.
    label: String(t.label) === String(t.value) ? "" : t.label,
    value: t.value,
    note: t.note || undefined,
  }));
  const modifiers = (Array.isArray(d.modifiers) ? d.modifiers : [])
    .filter((m) => m && m.applied)
    .map((m) => ({ label: m.label, value: m.value, note: m.mode === "add" ? m.stack : m.mode }));
  let override;
  if (d.override) {
    const o = d.override;
    override = `Set by hand${o.reason ? `: ${o.reason}` : ""}${o.computed != null ? ` (worked out: ${plain(o.computed)})` : ""}`;
  }
  return { terms, modifiers, override };
}

/** The glob `abilities.*.mod` as a test for one path (`*` is one segment). */
function globTest(glob) {
  const g = glob.split(".");
  return (path) => {
    const p = path.split(".");
    return p.length === g.length && g.every((seg, i) => seg === "*" || seg === p[i]);
  };
}

/** One row's own name: what it was called, else what it is in the content. */
export const rowName = (row) => row?.name ?? row?.entry?.name ?? row?.ref?.name ?? "—";

export function makeModel(sheet, definition, rules = null) {
  const cd = compileDefinition(definition, { digest: sheet?.definition?.digest ?? null });
  const specs = new Map();
  for (const [path, f] of cd.fields) specs.set(path, f.spec);
  // An enum whose choices are a repeated group's keys ("str", "wis") reads as
  // that group's names ("Strength", "Wisdom"), as the paper sheet writes it.
  const named = Object.values(definition?.repeat ?? {}).map((r) => r?.labels).filter((l) => l && typeof l === "object");
  for (const [path, spec] of specs) {
    if (spec?.type !== "enum" || !Array.isArray(spec.choices) || !spec.choices.length) continue;
    const labels = named.find((l) => spec.choices.every((c) => typeof l[c] === "string"));
    if (labels) specs.set(path, { ...spec, choiceLabels: labels });
  }
  const absent = new Set(sheet.absent ?? []);
  // The paths the server did not send this reader (their audience excludes
  // them). Not the same as empty: a withheld field is not drawn, and no default
  // stands in for its value. Missing from an older server: nothing withheld.
  const withheld = new Set(sheet.withheld ?? []);
  const values = sheet.values ?? {};
  const data = sheet.data ?? {};
  const entries = sheet.entries ?? [];
  const resources = sheet.resources ?? {};

  const model = {
    sheet,
    definition,
    /** The campaign's D&D 5e rules ("2014" | "2024"), or null: picks the edition's view pages. */
    rules,
    specs,
    absent,
    withheld,
    entries,
    resources,
    spec: (path) => specs.get(path),
    /** The value this reader has for a path: worked out, else typed. */
    value(path) {
      if (absent.has(path)) return undefined;
      if (Object.prototype.hasOwnProperty.call(values, path)) return values[path];
      if (Object.prototype.hasOwnProperty.call(data, path)) return data[path];
      return undefined;
    },
    derivation: (path) => (sheet.derivations ? sheet.derivations[path] : undefined),
    entriesOf: (field) => entries.filter((e) => e.field === field),
    /** The paths a block names: a glob expands over the definition's fields, in its order. */
    expand(field) {
      if (!field.includes("*")) return specs.has(field) ? [field] : [];
      const test = globTest(field);
      return [...specs.keys()].filter(test);
    },
    scaleNames: (name) => definition?.scales?.[name]?.names ?? null,
    label: (path) => specs.get(path)?.label ?? path,
    /** The rank field beside a computed one (`saves.reflex.total` → `saves.reflex.rank`). */
    rankSibling(path) {
      const at = path.lastIndexOf(".");
      if (at < 0) return null;
      // Only a figure that is a rank's own bonus or DC (`saves.reflex.total`,
      // `spellcasting.dc`), not anything else that shares its prefix.
      if (!RANKED_LAST.has(path.slice(at + 1))) return null;
      const base = path.slice(0, at);
      for (const last of ["rank", "prof"]) {
        const p = `${base}.${last}`;
        if (specs.get(p)?.type === "rank") return p;
      }
      return null;
    },
    rankOf(path) {
      const spec = specs.get(path);
      if (!spec || spec.type !== "rank") return null;
      const scale = model.scaleNames(spec.scale);
      if (!scale) return null;
      const raw = model.value(path);
      const index = typeof raw === "number" ? raw : Math.max(0, scale.indexOf(raw));
      return { value: index, scale };
    },
  };
  return model;
}

/**
 * The definition's sheet view for a rules edition: `views.sheet_editions[rules]`
 * when the definition has one, else `views.sheet`. Every reader of the view
 * pages goes through here, so an edition's pages are the only pages there are.
 */
export function viewPages(definition, rules = null) {
  const views = definition?.views ?? {};
  const edition = rules == null ? null : views.sheet_editions?.[String(rules)];
  return Array.isArray(edition) ? edition : (views.sheet ?? []);
}

/**
 * The pages of the sheet this reader has: a page whose `when` is false is not
 * there (the Spells page for a fighter). A `when` that cannot be evaluated
 * here leaves the page in: showing a page is never the wrong failure.
 */
export function visiblePages(model) {
  const pages = viewPages(model.definition, model.rules);
  const context = {
    data: { ...(model.sheet.data ?? {}), ...(model.sheet.values ?? {}) },
    tables: model.definition?.tables ?? {},
    scales: model.definition?.scales ?? {},
    fields: {},
  };
  return pages.filter((page) => {
    if (!page.when) return true;
    try {
      return truthy(evaluateInContext(page.when, context));
    } catch {
      return true;
    }
  });
}

export { isObject };
