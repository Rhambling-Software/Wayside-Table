// Test helper (lane 11 PR 9, #737): a `SheetOut` as the server would send it,
// built from the backend's own builtin definitions and fixtures — Ossian Vale,
// Tam Ridley, the generic sheet — so the page is drawn from the shape the
// server really has and not from a hand-made copy of it.
//
// The values, derivations and absent list are the evaluator's (the server's
// evaluator and this one pass the same conformance fixtures); the entry rows
// get the `entry` and `gone` a saved sheet's rows carry. The files are read by
// a path relative to this one, the repository layout, as `src/sheets/
// conformance.test.js` reads them: CI's full checkout has it, and a local
// Docker run copies the backend's `app/sheets/` to `/backend/app/sheets/`.
//
// Not imported by the app; nothing but tests use it.

import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { evaluate } from "../../sheets/index.js";

const SHEETS = resolve(dirname(fileURLToPath(import.meta.url)), "../../../../backend/app/sheets");
const read = (path) => JSON.parse(readFileSync(path, "utf-8"));

export const loadDefinition = (ref) => {
  const [system, kind] = ref.split("/");
  return read(join(SHEETS, "builtin", system, `${kind}.json`));
};

export const loadFixture = (system, name) => read(join(SHEETS, "builtin", system, "fixtures", `${name}.json`));

let swaps = 0;

const SYSTEMS = {
  pf2e: { id: "sys-pf2e", key: "pf2e", short_name: "Pathfinder 2e" },
  dnd5e: { id: "sys-5e", key: "dnd5e", short_name: "D&D 5e" },
  generic: { id: "sys-generic", key: "generic", short_name: "Generic" },
};

const GM = {
  role: "gm",
  can_edit: true,
  can_edit_visibility: true,
  can_lock: true,
  can_level: true,
  can_offer_level: false,
  can_project: true,
  can_reveal: true,
  can_rest: true,
  can_upgrade: true,
};
export const MEMBER = {
  role: "member",
  can_edit: false,
  can_edit_visibility: false,
  can_lock: false,
  can_level: false,
  can_offer_level: false,
  can_project: false,
  can_reveal: false,
  can_rest: false,
  can_upgrade: false,
};

/** A row of a saved sheet: what was stored, plus the entry it resolves to and whether it is gone. */
function entryRow(row, reference) {
  const ref = row.ref ?? null;
  const live = ref?.entry_id ? reference[ref.entry_id] : null;
  let entry = null;
  if (ref) {
    const base = live ?? { kind: ref.kind, slug: ref.slug, name: ref.name, fields: row.snapshot?.fields ?? {} };
    entry = {
      entry_id: ref.entry_id,
      pack_id: ref.pack_id,
      kind: base.kind ?? ref.kind,
      slug: base.slug ?? ref.slug,
      name: base.name ?? ref.name,
      level: row.snapshot?.level ?? null,
      traits: row.snapshot?.traits ?? [],
      summary: row.snapshot?.summary ?? "",
      fields: { ...(base.fields ?? {}), ...(row.overrides ?? {}) },
    };
  }
  return {
    ...row,
    entry,
    gone: ref && !live ? { reason: "removed", pack_name: ref.pack_name ?? null, when: "2026-09-14T09:00:00Z" } : null,
  };
}

/**
 * `SheetOut` for a fixture. `changes` merges over the result (an access block,
 * a `visibility`, `prose`, a different `data`), and `definition` swaps in a
 * changed definition (it is given its own digest, so the compile cache cannot
 * hand back the original).
 */
export function buildSheet(system, name, { changes = {}, definition: swapped = null, evaluated = true } = {}) {
  const doc = loadFixture(system, name);
  const definition = swapped ?? loadDefinition(doc.definition);
  const state = {
    data: doc.data ?? {},
    entries: doc.entries ?? [],
    resources: doc.resources ?? {},
    overrides: doc.overrides ?? {},
  };
  const run = evaluated
    ? evaluate(definition, state, { reference: doc.reference ?? {}, ext: doc.ext ?? {} })
    : { values: {}, derivations: {}, absent: [] };
  const head = definition.sheet;
  const sheet = {
    id: `sheet-${name}`,
    lore_entry_id: "entry-1",
    campaign_id: "campaign-1",
    status: "active",
    system: SYSTEMS[head.system],
    entity_kind: head.entity_kind,
    definition: {
      id: `def-${head.id}`,
      version: head.version,
      status: "active",
      latest_version: head.version,
      name: head.name,
      licence: head.licence ?? null,
      digest: swapped ? `changed-${(swaps += 1)}` : `builtin-${head.id}`,
    },
    data: state.data,
    entries: state.entries.map((row) => entryRow(row, doc.reference ?? {})),
    resources: state.resources,
    overrides: state.overrides,
    values: run.values,
    derivations: run.derivations,
    absent: run.absent,
    visibility: null,
    locked_paths: [],
    rolls_log: [],
    prose: {},
    advancement: null,
    access: GM,
    version: 3,
    resources_rev: 1,
    updated_at: "2026-09-28T21:14:00Z",
    updated_by: { id: "u-dana", name: "Dana Whitlock" },
    notices: head.licence?.notice ? [{ licence_id: head.licence.id, text: head.licence.notice }] : [],
    ...changes,
  };
  return { sheet, definition };
}

/** Just the SheetOut. */
export const buildSheetOut = (system, name, options) => buildSheet(system, name, options).sheet;
