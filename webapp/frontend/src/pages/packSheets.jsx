/**
 * Sheet definitions in content packs (ADMIN-11, IS-430, IS-431; lane 11
 * PR 14, #737). The drawing's "Packs, and the definition" (lane9.html).
 *
 *   - `SheetReport` — the upload report: what the validator said about each
 *     definition a pack carried, and its fixtures. One error stops that
 *     definition and nothing else: the pack's content has gone in by the time
 *     this is read (PR 8's `pack_sheets.apply`), so the report says so rather
 *     than offering to activate anything.
 *   - `PackDefinitions` — a loaded pack's own definitions, with their
 *     versions, how many sheets are on each and the fixtures' verdict.
 *   - `DefinitionsTable` — every definition on the instance (route #21):
 *     built in, from a pack, or made from a pack's older stat block.
 *
 * Shared by the campaign's Content packs and the instance's: a campaign pack's
 * definitions are ignored with a note (Q9), which the report shows as it is.
 */

import { Chip, Icon, Table } from "../ui/index.js";
import "./packSheets.css";

// Its own copy of `contentPacksShared.plural`, which imports this file.
const plural = (n, word) => `${n} ${n === 1 ? word : /(s|x|ch|sh)$/.test(word) ? `${word}es` : `${word}s`}`;

/** A kind's own word, and what a sheet on it is called. */
const KIND = {
  character: { word: "character", made: "sheet" },
  creature: { word: "creature", made: "block" },
  group: { word: "group", made: "sheet" },
};
const kindWord = (kind) => KIND[kind]?.word ?? kind ?? "definition";
const madeWord = (kind) => KIND[kind]?.made ?? "sheet";

/** A value from a fixture, as the file wrote it. */
function shown(value) {
  if (value === null || value === undefined) return "nothing";
  if (typeof value === "string") return `“${value}”`;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/* ── The upload report ────────────────────────────────────────────────────── */

function Issue({ issue }) {
  const where = issue.where || issue.path;
  return (
    <li>
      {where && (
        <>
          <code>{where}</code>{" "}
        </>
      )}
      {issue.message}
      {issue.suggestion && (
        <>
          {" "}
          (did you mean <code>{issue.suggestion}</code>?)
        </>
      )}
    </li>
  );
}

function FixturesLine({ fixtures }) {
  const passed = fixtures?.passed ?? 0;
  const failed = fixtures?.failed ?? 0;
  const total = passed + failed;
  if (total === 0) return null;
  if (failed === 0) {
    return (
      <li className="ok">
        <Icon name="good" /> fixtures:{" "}
        {total === 1 ? "the one sample evaluates to its expected values" : `all ${total} evaluate to their expected values`}
      </li>
    );
  }
  return (
    <li className="warn">
      <Icon name="warning" /> fixtures: {passed} of {total} pass
      <ul>
        {(fixtures.failures ?? []).map((f, i) => (
          <li key={`${f.file}-${f.path}-${i}`}>
            <code>{f.file}</code> expects <code>{f.path}</code> {shown(f.expected)}, got {shown(f.got)}
          </li>
        ))}
      </ul>
    </li>
  );
}

function ReportEntry({ entry }) {
  const what = [kindWord(entry.entity_kind), entry.version != null ? `v${entry.version}` : null]
    .filter(Boolean)
    .join(" ");
  const errors = entry.errors ?? [];
  const warnings = entry.warnings ?? [];
  const size = typeof entry.field_count === "number" ? `; ${plural(entry.field_count, "field")}` : "";
  return (
    <li className="psr__one" data-testid="sheet-report-entry">
      <ul className="vr">
        {entry.status === "activated" ? (
          <li className="ok">
            <Icon name="good" /> <code>{entry.file}</code>: {what}
            {size}, activated
          </li>
        ) : entry.status === "ignored" ? (
          <li className="warn">
            <Icon name="warning" /> <code>{entry.file}</code>: {what}, not used. {entry.note}
          </li>
        ) : (
          <li className="bad">
            <Icon name="warning" /> <code>{entry.file}</code>: {what}
            {size}, not activated
          </li>
        )}
        {errors.length > 0 && (
          <li className="bad">
            <Icon name="warning" /> <b>{plural(errors.length, "error")}:</b>
            <ul>
              {errors.map((e, i) => (
                <Issue key={i} issue={e} />
              ))}
            </ul>
          </li>
        )}
        {warnings.length > 0 && (
          <li className="warn">
            <Icon name="warning" /> {plural(warnings.length, "warning")}:
            <ul>
              {warnings.map((w, i) => (
                <Issue key={i} issue={w} />
              ))}
            </ul>
          </li>
        )}
        {entry.status !== "ignored" && <FixturesLine fixtures={entry.fixtures} />}
      </ul>
    </li>
  );
}

/**
 * What the validator said about each sheet definition in the pack just
 * loaded. Nothing when the pack carried none (or it went to the worker: its
 * report is then on the pack, `counts.sheet_definitions`).
 */
export function SheetReport({ entries }) {
  if (!entries?.length) return null;
  const refused = entries.filter((e) => e.status === "refused").length;
  return (
    <section className="psr" aria-label="Sheet definitions in this pack">
      <h3 className="psr__head">Its sheet definitions</h3>
      <ul className="psr__list">
        {entries.map((entry, i) => (
          <ReportEntry key={`${entry.file}-${i}`} entry={entry} />
        ))}
      </ul>
      {refused > 0 && (
        <p className="psr__after">
          The pack’s content went in. {refused === 1 ? "The definition that was not activated" : "The definitions that were not activated"}{" "}
          changed nothing: fix {refused === 1 ? "it" : "them"} and load the pack again.
        </p>
      )}
    </section>
  );
}

/** The warnings that the report already says, taken out of the plain list under the banner. */
export function warningsBesideReport(warnings, entries) {
  if (!entries?.length) return warnings ?? [];
  return (warnings ?? []).filter(
    (w) => !entries.some((e) => w.startsWith(`${e.file}:`) || (e.note && w === e.note)),
  );
}

/* ── A pack's own definitions ─────────────────────────────────────────────── */

/**
 * "character v2 (active, 3 sheets; v1 deprecated, 2 sheets still on it) ·
 * creature v1 (active, 14 blocks)", and the fixtures' verdict — for one pack
 * row. Nothing for a pack that brought none.
 */
export function PackDefinitions({ definitions }) {
  if (!definitions?.length) return null;
  const kinds = {};
  for (const d of definitions) (kinds[d.entity_kind] ??= []).push(d);
  const lines = Object.entries(kinds).map(([kind, list]) => {
    const [newest, ...older] = [...list].sort((a, b) => b.version - a.version);
    const made = madeWord(kind);
    const on = newest.sheets_count ? `, ${plural(newest.sheets_count, made)}` : "";
    const past = older.map(
      (d) => `v${d.version} ${d.status}${d.sheets_count ? `, ${plural(d.sheets_count, made)} still on it` : ""}`,
    );
    return `${kindWord(kind)} v${newest.version} (${newest.status}${on}${past.length ? `; ${past.join("; ")}` : ""})`;
  });
  const passed = definitions.reduce((n, d) => n + (d.fixtures?.passed ?? 0), 0);
  const failed = definitions.reduce((n, d) => n + (d.fixtures?.failed ?? 0), 0);
  return (
    <dl className="def pk__defs" data-testid="pack-definitions">
      <dt>Sheet definitions</dt>
      <dd>{lines.join(" · ")}</dd>
      {passed + failed > 0 && (
        <>
          <dt>Fixtures</dt>
          <dd>
            {failed === 0 ? (
              <>
                <Icon name="good" /> {plural(passed, "sample")} {passed === 1 ? "evaluates" : "evaluate"} to{" "}
                {passed === 1 ? "its" : "their"} expected values
              </>
            ) : (
              <>
                <Icon name="warning" /> {passed} of {passed + failed} samples evaluate to their expected values
              </>
            )}
          </dd>
        </>
      )}
    </dl>
  );
}

/* ── Every definition on the instance ─────────────────────────────────────── */

const STATUS = {
  active: { label: "Active", kind: "on" },
  deprecated: { label: "Deprecated", kind: "default" },
  draft: { label: "Draft", kind: "warn" },
};

function fromWords(d) {
  if (d.source === "builtin") return "Built in";
  if (d.source === "generated") return d.pack?.name ? `Made from ${d.pack.name}’s stat blocks` : "Made from a pack’s stat blocks";
  return d.pack?.name ?? "A pack that has been removed";
}

function fixturesWords(f) {
  const passed = f?.passed ?? 0;
  const failed = f?.failed ?? 0;
  if (passed + failed === 0) return <span className="faint">none</span>;
  if (failed === 0) {
    return (
      <>
        <Icon name="good" /> {passed} pass
      </>
    );
  }
  return (
    <>
      <Icon name="warning" /> {passed} of {passed + failed} pass
    </>
  );
}

/** Route #21's rows, newest version first within a system and kind (the server's order). */
export function DefinitionsTable({ definitions, systemName = (k) => k }) {
  const rows = (definitions ?? []).map((d) => {
    const status = STATUS[d.status] ?? { label: d.status, kind: "default" };
    return {
      id: d.id,
      name: (
        <>
          <span className="psd__name">{d.name}</span>
          <span className="faint"> · {systemName(d.system_key) ?? d.system_key}</span>
        </>
      ),
      kind: kindWord(d.entity_kind),
      version: `v${d.version}`,
      status: <Chip kind={status.kind}>{status.label}</Chip>,
      from: fromWords(d),
      sheets: d.sheets_count,
      fixtures: fixturesWords(d.fixtures),
    };
  });
  return (
    <Table
      className="psd"
      label="Sheet definitions"
      rowKey={(r) => r.id}
      columns={[
        { key: "name", label: "Definition" },
        { key: "kind", label: "For" },
        { key: "version", label: "Version" },
        { key: "status", label: "Status" },
        { key: "from", label: "From" },
        { key: "sheets", label: "Sheets on it", align: "right" },
        { key: "fixtures", label: "Fixtures" },
      ]}
      rows={rows}
    />
  );
}
