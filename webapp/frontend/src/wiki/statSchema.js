/**
 * Helpers for reading a game system's stat schema (lane 11 PR 13, #737): what
 * was left of the old stat block editor once it went. The wiki draft page and
 * the GM table still project a schema's fields to label and format values.
 */

export function indexSchemaFields(section) {
  const byKey = {};
  for (const group of section?.groups ?? []) {
    for (const field of group.fields ?? []) byKey[field.key] = field;
  }
  return byKey;
}

/** Human label for a stored stat key, from the schema when available. */
export function statFieldLabel(schema, entryType, key) {
  const section = schema?.definition?.[entryType];
  return indexSchemaFields(section)[key]?.label ?? key;
}

/** Display formatting for a stored stat value in the read-only projection. */
export function formatStatValue(value) {
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === null || value === undefined) return "";
  return String(value);
}

/** Build the `values` payload from local form state, dropping empty entries so
 *  we never send blank strings/rows the server would otherwise store. */
export function buildValuesPayload(section, values) {
  const byKey = indexSchemaFields(section);
  const out = {};
  for (const [key, raw] of Object.entries(values)) {
    const field = byKey[key];
    if (!field) continue;
    if (field.type === "int") {
      if (raw === "" || raw === null || raw === undefined) continue;
      const n = Number(raw);
      out[key] = Number.isNaN(n) ? raw : n; // let the server reject non-ints
    } else if (field.type === "bool") {
      out[key] = Boolean(raw);
    } else if (field.type === "list[str]" || field.type === "list[text]") {
      const rows = (raw ?? []).filter((item) => item !== "" && item != null);
      if (rows.length) out[key] = rows;
    } else {
      if (raw === "" || raw === null || raw === undefined) continue;
      out[key] = raw;
    }
  }
  return out;
}
