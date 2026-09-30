/**
 * StatBlockEditor — typed, schema-driven stat block editor for lore entries
 * (#140, backend contract in #139).
 *
 * Rendered in the wiki article edit view for npc/creature entries whose campaign
 * is linked to a game system with a stat schema. It projects the system's schema
 * `definition[entry_type]` into a grouped form, prefilled from `entry.stats`, and
 * saves by PATCHing the lore entry with `{stats: {values, visibility}}` — the
 * server stamps `system`/`schema_version` and is authoritative on validation
 * (400 → surfaced inline). Client-side constraints (min/max, enum choices) are a
 * UX nicety only.
 *
 * Edge states are read-only and never auto-migrate:
 *   - version mismatch (stored schema_version < the current schema.version):
 *     shown read-only with an "Update to v{n}" affordance that re-opens the
 *     editor against the current schema (the GM re-saves to migrate).
 *   - system mismatch (stored system !== the campaign's linked system key, or the
 *     campaign is unlinked): shown read-only with a badge and a "Delete stat
 *     block" action (PATCH `stats: null`).
 */

import { useMemo, useState } from "react";
import { updateLoreEntry } from "../api/campaigns.js";

const VISIBILITY_OPTIONS = [
  { value: "gm", label: "GM only" },
  { value: "public", label: "Public" },
  { value: "player_private", label: "Player private" },
];

/**
 * The page's stat block in this editor's shape. Since lane 11 PR 7 (D205) a
 * page's `stats` is its sheet's projection (`kind: "sheet"`); the server keeps
 * the old keys in its `legacy` member for the GMs, and saving still posts
 * `{stats: {values, visibility}}`, which the server writes into the sheet.
 * This editor goes in PR 13.
 */
export function legacyStats(stats) {
  if (stats?.kind === "sheet") return stats.legacy ?? null;
  return stats ?? null;
}

/** Flatten a schema section's groups into `{field_key: field_def}`. */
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

export function FieldInput({ field, value, onChange }) {
  const base =
    "w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm disabled:opacity-50";

  if (field.type === "int") {
    return (
      <input
        type="number"
        value={value ?? ""}
        min={field.min}
        max={field.max}
        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))}
        aria-label={field.label}
        className={base}
      />
    );
  }
  if (field.type === "text") {
    return (
      <textarea
        rows={3}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        aria-label={field.label}
        className={`${base} resize-y`}
      />
    );
  }
  if (field.type === "enum") {
    return (
      <select
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        aria-label={field.label}
        className={base}
      >
        <option value="">—</option>
        {(field.choices ?? []).map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </select>
    );
  }
  if (field.type === "bool") {
    return (
      <input
        type="checkbox"
        checked={Boolean(value)}
        onChange={(e) => onChange(e.target.checked)}
        aria-label={field.label}
        className="h-4 w-4 rounded border-gray-300 dark:border-gray-700"
      />
    );
  }
  if (field.type === "list[str]" || field.type === "list[text]") {
    const rows = Array.isArray(value) ? value : [];
    const isMultiline = field.type === "list[text]";
    const setRow = (index, next) =>
      onChange(rows.map((row, i) => (i === index ? next : row)));
    const addRow = () => onChange([...rows, ""]);
    const removeRow = (index) => onChange(rows.filter((_, i) => i !== index));
    return (
      <div className="space-y-1.5">
        {rows.map((row, index) => (
          <div key={index} className="flex items-start gap-2">
            {isMultiline ? (
              <textarea
                rows={2}
                value={row}
                onChange={(e) => setRow(index, e.target.value)}
                aria-label={`${field.label} ${index + 1}`}
                className={`${base} resize-y`}
              />
            ) : (
              <input
                type="text"
                value={row}
                onChange={(e) => setRow(index, e.target.value)}
                aria-label={`${field.label} ${index + 1}`}
                className={base}
              />
            )}
            <button
              type="button"
              onClick={() => removeRow(index)}
              aria-label={`Remove ${field.label} ${index + 1}`}
              className="mt-1 text-xs text-red-500 hover:text-red-400 transition"
            >
              ✕
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={addRow}
          className="text-xs text-indigo-400 hover:text-indigo-300 transition"
        >
          + Add {field.label}
        </button>
      </div>
    );
  }
  // str (and any unknown type) → plain text input.
  return (
    <input
      type="text"
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value)}
      aria-label={field.label}
      className={base}
    />
  );
}

/** Read-only rendering of the stored stat values, used by both edge states. */
function ReadOnlyStats({ stats, schema, entryType }) {
  const entries = Object.entries(stats?.values ?? {});
  if (entries.length === 0) {
    return <p className="text-xs text-gray-500">No stat values recorded.</p>;
  }
  return (
    <dl className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
      {entries.map(([key, value]) => (
        <div key={key} className="flex justify-between gap-3 border-b border-gray-200 dark:border-gray-800 py-1">
          <dt className="text-xs font-medium text-gray-500 dark:text-gray-400">
            {statFieldLabel(schema, entryType, key)}
          </dt>
          <dd className="text-sm text-gray-800 dark:text-gray-200 text-right">
            {formatStatValue(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

const CARD =
  "rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3";

export default function StatBlockEditor({
  campaignId,
  entryId,
  entry,
  campaign,
  schema,
  onSaved,
}) {
  const entryType = entry?.entry_type;
  const stats = legacyStats(entry?.stats);
  const linkedKey = campaign?.game_system_ref?.key ?? null;
  const section = schema?.definition?.[entryType] ?? null;

  const [values, setValues] = useState(() => ({ ...(stats?.values ?? {}) }));
  const [visibility, setVisibility] = useState(stats?.visibility ?? "gm");
  const [migrating, setMigrating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const groups = section?.groups ?? [];

  // Only npc/creature entries carry stats; the caller already gates on this but
  // guard here too so the component is safe to render unconditionally.
  const isStatType = entryType === "npc" || entryType === "creature";

  const systemMismatch = useMemo(() => {
    if (!stats) return false;
    return !linkedKey || stats.system !== linkedKey;
  }, [stats, linkedKey]);

  const versionMismatch = useMemo(() => {
    if (!stats || systemMismatch || !schema) return false;
    return (stats.schema_version ?? 0) < schema.version;
  }, [stats, systemMismatch, schema]);

  async function persist(payloadStats) {
    setSaving(true);
    setError(null);
    try {
      const updated = await updateLoreEntry(campaignId, entryId, {
        stats: payloadStats,
      });
      onSaved?.(updated);
      return true;
    } catch (err) {
      setError(err.message);
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function handleSave(e) {
    e.preventDefault();
    const payloadValues = buildValuesPayload(section, values);
    const ok = await persist({ values: payloadValues, visibility });
    if (ok) setMigrating(false);
  }

  async function handleDelete() {
    if (!window.confirm("Delete this stat block? This cannot be undone.")) return;
    await persist(null);
  }

  if (!isStatType) return null;

  // System mismatch (or campaign unlinked): read-only, cannot edit against a
  // schema that isn't this campaign's system — offer deletion only.
  if (systemMismatch) {
    return (
      <div className={CARD}>
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-sm font-medium">Stat block</p>
            <p className="text-xs text-gray-500">
              Stored for the “{stats.system ?? "unknown"}” system.
            </p>
          </div>
          <span className="inline-flex rounded border border-amber-800 bg-amber-950/40 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-amber-300">
            Not the campaign&apos;s current system
          </span>
        </div>
        <ReadOnlyStats stats={stats} schema={schema} entryType={entryType} />
        {error && <p className="text-xs text-red-400">{error}</p>}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleDelete}
            disabled={saving}
            className="text-xs text-red-500 hover:text-red-400 disabled:opacity-50 transition"
          >
            Delete stat block
          </button>
        </div>
      </div>
    );
  }

  // Version mismatch: read-only until the GM opts to migrate to the current
  // schema (re-opening the editor prefilled with the stored values).
  if (versionMismatch && !migrating) {
    return (
      <div className={CARD}>
        <div className="flex items-center justify-between gap-3">
          <div>
            <p className="text-sm font-medium">Stat block</p>
            <p className="text-xs text-gray-500">
              Recorded against schema v{stats.schema_version}; the current schema
              is v{schema.version}.
            </p>
          </div>
          <button
            type="button"
            onClick={() => { setError(null); setMigrating(true); }}
            className="shrink-0 rounded-lg border border-indigo-700 text-indigo-300 hover:bg-indigo-950 px-3 py-1.5 text-xs transition"
          >
            Update to v{schema.version}
          </button>
        </div>
        <ReadOnlyStats stats={stats} schema={schema} entryType={entryType} />
      </div>
    );
  }

  // No schema/section for this entry type and no existing stats → nothing to do.
  if (!section) {
    if (!stats) return null;
    // Linked system matches but the schema has no section for this entry type
    // (unusual) — show the stored values read-only rather than a blank form.
    return (
      <div className={CARD}>
        <p className="text-sm font-medium">Stat block</p>
        <ReadOnlyStats stats={stats} schema={schema} entryType={entryType} />
        {error && <p className="text-xs text-red-400">{error}</p>}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleDelete}
            disabled={saving}
            className="text-xs text-red-500 hover:text-red-400 disabled:opacity-50 transition"
          >
            Delete stat block
          </button>
        </div>
      </div>
    );
  }

  // Editable form (create, edit, or GM-confirmed migration).
  // `noValidate`: the schema's min/max/choices are rendered as input hints for
  // UX, but the server is authoritative on validation (#139). Native form
  // validation would otherwise block submit on an out-of-range value before it
  // ever reaches the server, so a stored value the server would accept (or a
  // clear server error) could never surface.
  return (
    <form onSubmit={handleSave} noValidate className={CARD}>
      <div className="flex items-baseline justify-between gap-3">
        <div>
          <p className="text-sm font-medium">Stat block</p>
          <p className="text-xs text-gray-500">
            {schema?.system_key ? `${schema.system_key} · ` : ""}schema v
            {schema?.version}
            {migrating ? " · migrating from an older version" : ""}
          </p>
        </div>
      </div>

      {groups.map((group) => (
        <fieldset key={group.key} className="space-y-2">
          <legend className="text-xs font-semibold uppercase tracking-wide text-gray-500">
            {group.label}
          </legend>
          <div className="grid gap-3 sm:grid-cols-[10rem_1fr] items-start">
            {(group.fields ?? []).map((field) => (
              <div key={field.key} className="contents">
                <label className="text-sm text-gray-600 dark:text-gray-300 pt-1.5">
                  {field.label}
                </label>
                <FieldInput
                  field={field}
                  value={values[field.key]}
                  onChange={(next) =>
                    setValues((prev) => ({ ...prev, [field.key]: next }))
                  }
                />
              </div>
            ))}
          </div>
        </fieldset>
      ))}

      <div className="grid gap-3 sm:grid-cols-[10rem_1fr] items-center border-t border-gray-200 dark:border-gray-800 pt-3">
        <label className="text-sm text-gray-600 dark:text-gray-300">Visibility</label>
        <select
          value={visibility}
          onChange={(e) => setVisibility(e.target.value)}
          aria-label="Stat block visibility"
          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm sm:w-48"
        >
          {VISIBILITY_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}

      <div className="flex items-center justify-between gap-3">
        {stats ? (
          <button
            type="button"
            onClick={handleDelete}
            disabled={saving}
            className="text-xs text-red-500 hover:text-red-400 disabled:opacity-50 transition"
          >
            Delete stat block
          </button>
        ) : (
          <span />
        )}
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {saving ? "Saving…" : "Save stat block"}
        </button>
      </div>
    </form>
  );
}
