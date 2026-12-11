/**
 * One page of a sheet, drawn from the definition's `views.sheet` (lane 11 PR 9,
 * #737; contract §3.2 and §3.9).
 *
 * The page is a list of groups and a group a list of blocks, each naming a
 * field or a glob of them. This file turns those into the drawing's cards, so
 * Pathfinder, 5e and the generic sheet are one renderer: what differs is the
 * definition, never this code. The rules it follows are in the order it needs
 * them:
 *
 *   atoms   a block, with its glob expanded over the definition's fields
 *   runs    neighbouring atoms that are one thing to look at (Str, Dex … as a
 *           row of six, skills and lores as one list, the three kinds of
 *           action as one table)
 *   items   what a run draws: a line, a block in the card, or a card of its own
 *           (a spell rank)
 *
 * A field the reader may not see is not in the server's `values`, `data` or
 * `entries`, so it draws nothing; a group with nothing to draw is not drawn.
 */

import { Fragment } from "react";
import { Link } from "react-router";
import { AUDIENCE_ICONS, AudiencePill, Chip, Fold, Icon, cx } from "../../ui/index.js";
import {
  AbilitiesGrid,
  ActionsTable,
  ArmorLine,
  BasicActions,
  DerivedTable,
  FeatsByLevel,
  InventoryTable,
  NameList,
  Prose,
  RankLine,
  ResourceLine,
  RowsTable,
  SkillList,
  Stat,
  TrackLine,
  fieldOf,
  isDotPool,
  slotHint,
  preparedCaster,
  preparedSlot,
  spellNotes,
  spellRank,
  words,
} from "./Fields.jsx";
import { firstName } from "../discussions/talk.js";
import { GroupAudience, GroupLock, RowsEditor, SourceField, isEditable } from "./EditFields.jsx";
import { EntriesEditor } from "./EntriesEditor.jsx";
import { compactItems } from "./Compact.jsx";
import { PAPER_STYLES, paperBody, paperTitled } from "./Paper.jsx";
import { Conditions, SpellList, focusPool, slotPool } from "./Hot.jsx";
import { grouped, isSignedSpec, plain, rowName, viewPages } from "./model.js";
import { hotColumns } from "./hot.js";

/** What the header says, so the page body does not say it twice. */
export const HEADER_FIELDS = new Set([
  "name",
  "class",
  "class.subclass",
  "ancestry",
  "heritage",
  "species",
  "background",
  "level",
  "xp.current",
  "xp.next",
  "size",
  "alignment",
  "deity",
]);

const FOOT = /^(bulk|invested|wealth|coins|carrying)\./;
const FOOT_GLOBS = new Set(["wealth", "coins"]);
const SLOT_PATHS = [/^slots\.(\d+)\.left$/, /^spell_slots\.(\d+)$/];
const NARROW = new Set(["gm", "mine", "chosen"]);
const TEXTY = new Set(["str", "text"]);

/* ── Atoms and runs ───────────────────────────────────────────────────────── */

function atomsOf(model, block) {
  if (block.text) return [{ t: "text", text: block.text }];
  if (!block.field) return [];
  const paths = model.expand(block.field);
  if (!paths.length) return [];
  if (block.field.includes("*")) {
    const segs = block.field.split(".");
    const star = segs.indexOf("*");
    return [
      {
        t: "glob",
        glob: block.field,
        prefix: segs.slice(0, star).join("."),
        last: segs.slice(star + 1).join("."),
        star,
        paths,
      },
    ];
  }
  return [{ t: "field", path: block.field, ...(block.label ? { label: block.label } : {}), ...(block.layout ? { layout: block.layout } : {}) }];
}

const isFoot = (a) => (a.t === "field" ? FOOT.test(a.path) : a.t === "glob" && FOOT_GLOBS.has(a.prefix));

/** A derived list of `name` and `value` alone is a skill by another name (a Lore). */
function isLoreLike(model, path) {
  const spec = model.spec(path);
  if (spec?.type !== "derived_rows") return false;
  const keys = Object.keys(spec.columns ?? {});
  return keys.length === 2 && keys.includes("name") && keys.includes("value");
}

function buildRuns(model, atoms) {
  const runs = [];
  for (const a of atoms) {
    const prev = runs[runs.length - 1];
    if (a.t === "glob" && prev?.t === "globrun" && prev.prefix === a.prefix) {
      prev.atoms.push(a);
    } else if (a.t === "glob") {
      runs.push({ t: "globrun", prefix: a.prefix, atoms: [a], extras: [] });
    } else if (a.t === "field" && a.path.startsWith("actions_from.")) {
      if (prev?.t === "actions") prev.paths.push(a.path);
      else runs.push({ t: "actions", paths: [a.path] });
    } else if (a.t === "field" && prev?.t === "globrun" && isLoreLike(model, a.path)) {
      prev.extras.push(a.path);
    } else {
      runs.push(a);
    }
  }
  return runs;
}

/* ── The line under an inventory: Bulk, wealth, invested ──────────────────── */

function footOf(model, only = null) {
  const v = (p) => model.value(p);
  const num = (n) => typeof n === "number";
  // On a sheet page each group says only what its own fields are (the
  // Inventory its bulk, the Currency its wealth); `only` is those prefixes.
  const has = (...names) => !only || names.some((n) => only.has(n));
  let hint = null;
  if (has("bulk", "carrying") && num(v("bulk.total")) && num(v("bulk.encumbered_at")) && num(v("bulk.max"))) {
    hint = `Bulk ${plain(v("bulk.total"))} · encumbered at ${plain(v("bulk.encumbered_at"))}, max ${plain(v("bulk.max"))}`;
  } else if (has("bulk", "carrying") && num(v("carrying.weight")) && num(v("carrying.capacity"))) {
    hint = `Carrying ${plain(v("carrying.weight"))} of ${plain(v("carrying.capacity"))}`;
  }
  const parts = [];
  const coins = ["pp", "gp", "ep", "sp", "cp"]
    .map((d) => [d, v(`wealth.${d}`) ?? v(`coins.${d}`)])
    .filter(([, n]) => has("wealth", "coins") && num(n) && n > 0);
  if (coins.length) parts.push(`Wealth ${coins.map(([d, n]) => `${grouped(n)} ${d}`).join(", ")}`);
  if (has("invested") && num(v("invested.count")) && num(v("invested.max"))) {
    parts.push(`invested ${v("invested.count")} of ${v("invested.max")}`);
  }
  const encumbered = has("bulk") && v("bulk.encumbered") === true;
  return { hint, foot: parts.join(" · "), encumbered };
}

/* ── What each run draws ──────────────────────────────────────────────────── */

const unitOf = (model, path) => {
  const spec = model.spec(path);
  if (spec?.unit) return spec.unit;
  const dir = path.includes(".") ? path.slice(0, path.lastIndexOf(".")) : path;
  return model.spec(`${path}.base`)?.unit ?? model.spec(`${dir}.base`)?.unit;
};

function isStat(model, path, spec) {
  return Boolean(spec.overridable) || isSignedSpec(path, spec) || model.rankSibling(path) !== null;
}

function entriesItems(ctx, path, spec) {
  const { model } = ctx;
  const keep = ctx.rowKeep?.[path];
  const rows = keep ? model.entriesOf(path).filter(keep) : model.entriesOf(path);
  // Being edited: each row's own fields, Remove, and Add from the loaded content.
  if (ctx.ed) {
    if (ctx.firstGroupOf?.[path] !== undefined && ctx.firstGroupOf[path] !== ctx.gi) return [];
    return [{ t: "inline", key: path, wide: true, node: <EntriesEditor model={model} path={path} ed={ctx.ed} /> }];
  }
  if (!rows.length) return [];
  const kinds = spec.kinds ?? [];
  if (kinds.includes("spell")) return spellItems(ctx, path, spec, rows);
  if (kinds.includes("item")) {
    // A share of the inventory (Held Items, Consumables) is named by its box.
    return [{ t: "inline", key: path, node: <InventoryTable model={model} rows={rows} kind="item" label={keep ? ctx.groupTitle : null} /> }];
  }
  if (kinds.includes("feat")) {
    if (rows.every((r) => fieldOf(r, "slot") === "feature")) {
      return [{ t: "line", key: path, style: "rem", label: spec.label, text: rows.map((r) => r.name ?? r.entry?.name ?? r.ref?.name).join(", ") }];
    }
    if (rows.some((r) => typeof fieldOf(r, "level") === "number")) {
      return [{ t: "inline", key: path, node: <FeatsByLevel rows={rows} /> }];
    }
  }
  return [{ t: "inline", key: path, node: <NameList rows={rows} /> }];
}

/** Rank cards for spells, with the slots each rank has left. */
function spellItems(ctx, path, spec, rows) {
  const { model } = ctx;
  const cantrip = path.includes("cantrip");
  const focus = path.includes("focus");
  const note = spellNotes(rows);
  const { hot } = ctx;
  const expendable = Boolean(ctx.hotColumns[path]?.has("expended"));
  if (cantrip || focus) {
    const focusNote = (r) => (focus && spellRank(r) !== null ? `rank ${spellRank(r)}` : note(r));
    // A focus spell spends a focus point; a cantrip costs nothing, so has no Cast.
    const node =
      hot && focus ? (
        <SpellList model={model} rows={rows} hot={hot} pool={focusPool(model)} note={focusNote} />
      ) : (
        <NameList rows={rows} note={focusNote} />
      );
    return [{ t: "inline", key: path, node }];
  }
  const word = model.spec("spell_slots.1") ? "Level" : "Rank";
  const ranks = new Set(rows.map(spellRank).filter((n) => n !== null));
  for (const r of ctx.slotRanks()) ranks.add(r);
  const cards = [...ranks]
    .sort((a, b) => b - a)
    .map((r) => ({
      t: "card",
      key: `${path}-${r}`,
      title: `${word} ${r}`,
      hint: slotHint(ctx.slotFor(r)),
      node: hot ? (
        <SpellList
          model={model}
          rows={rows.filter((row) => spellRank(row) === r)}
          hot={hot}
          pool={preparedCaster(model) ? null : slotPool(model, r, word)}
          expendable={expendable}
          note={note}
        />
      ) : (
        <NameList rows={rows.filter((row) => spellRank(row) === r)} note={note} />
      ),
    }));
  const loose = rows.filter((row) => spellRank(row) === null);
  if (loose.length) cards.push({ t: "inline", key: `${path}-loose`, node: <NameList rows={loose} note={note} /> });
  return cards;
}

function fieldItems(ctx, path) {
  const { model } = ctx;
  const spec = model.spec(path);
  if (!spec || model.absent.has(path) || (HEADER_FIELDS.has(path) && !ctx.paper)) return [];
  const { ed } = ctx;
  const raw = model.value(path);
  // Being edited, a source field is an input, empty or not; what it works out stays text.
  if (ed && spec.type !== "rank" && spec.type !== "rows" && isEditable(spec)) {
    return [{ t: "inline", key: path, node: <SourceField model={model} path={path} ed={ed} /> }];
  }
  switch (spec.type) {
    case "computed": {
      if (raw === undefined || raw === null || typeof raw === "object") return [];
      if (isStat(model, path, spec)) return [{ t: "inline", key: path, node: <Stat model={model} path={path} ed={ed} /> }];
      const unit = unitOf(model, path);
      return [{ t: "line", key: path, style: "rem", label: spec.label, text: `${plain(raw)}${unit ? ` ${unit}` : ""}` }];
    }
    case "resource": {
      const bare = String(spec.label ?? "").toLowerCase() === String(ctx.groupTitle ?? "").toLowerCase();
      return [
        {
          t: "inline",
          key: path,
          pips: isDotPool(model, path),
          // A character linked to Foundry takes its pools from Foundry: no
          // table controls here (owner, 2026-12-10, #1513).
          node: <ResourceLine model={model} path={path} hot={ctx.linked ? null : ctx.hot} bare={bare} />,
        },
      ];
    }
    case "track":
      return [{ t: "inline", key: path, pips: true, track: true, node: <TrackLine model={model} path={path} hot={ctx.hot} /> }];
    case "rank":
      return [{ t: "inline", key: path, node: <RankLine model={model} path={path} ed={ed} /> }];
    case "richtext": {
      const text = model.sheet.prose?.[spec.wiki_section];
      // On a paper page a box's title already names its one piece of prose.
      const label = ctx.paper && ctx.groupTitle && ctx.groupSingle ? null : spec.label;
      return text ? [{ t: "inline", key: path, prose: true, node: <Prose label={label} text={text} /> }] : [];
    }
    case "rows":
      if (ed) {
        if (ctx.firstGroupOf?.[path] !== undefined && ctx.firstGroupOf[path] !== ctx.gi) return [];
        return [{ t: "inline", key: path, node: <RowsEditor model={model} path={path} ed={ed} /> }];
      }
    {
      const keep = ctx.rowKeep?.[path];
      const shown = Array.isArray(raw) ? (keep ? raw.filter(keep) : raw) : [];
      return shown.length ? [{ t: "inline", key: path, node: <RowsTable model={model} path={path} rows={keep ? shown : undefined} /> }] : [];
    }
    case "derived_rows":
      if (!Array.isArray(raw) || !raw.length) return [];
      if (path === "armor.worn") return [{ t: "inline", key: path, node: <ArmorLine model={model} path={path} /> }];
    {
      const keep = ctx.rowKeep?.[path];
      const shown = keep ? raw.filter(keep) : raw;
      if (!shown.length) return [];
      return [{ t: "inline", key: path, wide: true, node: <DerivedTable model={model} path={path} withFrom={path === "strikes"} rows={keep ? shown : undefined} /> }];
    }
    case "entries":
      return entriesItems(ctx, path, spec);
    case "bool":
      return raw === true ? [{ t: "inline", key: path, node: <Chip>{spec.label}</Chip> }] : [];
    default: {
      const text = words(spec, raw);
      if (text === null) {
        // A blank box on the paper sheet: the label with a dash. Lists have no box, so no dash.
        const scalar = !Array.isArray(raw) && spec.type !== "tags";
        if (ctx.sheetLayout && !ed && scalar) {
          return [{ t: "line", key: path, style: TEXTY.has(spec.type) ? "text" : "rem", label: spec.label, text: "\u2014" }];
        }
        return [];
      }
      const unit = typeof raw === "number" && !spec.unit ? unitOf(model, path) : null;
      return [{ t: "line", key: path, style: TEXTY.has(spec.type) ? "text" : "rem", label: spec.label, text: unit ? `${text} ${unit}` : text }];
    }
  }
}

function globItems(ctx, run) {
  const { model } = ctx;
  const firstPaths = run.atoms[0].paths;
  const spec = model.spec(firstPaths[0]);
  const lasts = run.atoms.map((a) => a.last);
  const keyIndex = run.atoms[0].star;
  const keys = [...new Set(run.atoms.flatMap((a) => a.paths.map((p) => p.split(".")[keyIndex])))];
  if (lasts.includes("mod") || lasts.includes("score")) {
    return [{ t: "inline", key: run.prefix, wide: true, node: <AbilitiesGrid model={model} prefix={run.prefix} keys={keys} ed={ctx.ed} /> }];
  }
  if (spec?.type === "resource") {
    if (ctx.spellsShown) return [];
    return run.atoms.flatMap((a) => a.paths.flatMap((p) => fieldItems(ctx, p)));
  }
  const computed = run.atoms.filter((a) => model.spec(a.paths[0])?.type === "computed");
  if (computed.length) {
    const paths = computed.flatMap((a) => a.paths);
    if (paths.length <= 6 && !run.extras.length) {
      return paths.flatMap((p) => fieldItems(ctx, p));
    }
    return [{ t: "inline", key: run.prefix, wide: true, node: <SkillList model={model} paths={paths} extras={run.extras} ed={ctx.ed} /> }];
  }
  return run.atoms.flatMap((a) => a.paths.flatMap((p) => fieldItems(ctx, p)));
}

function runItems(ctx, run, index) {
  if (run.t === "text") {
    return [{ t: "inline", key: `text-${index}`, node: <p className="rem">{run.text}</p> }];
  }
  if (run.t === "globrun") return globItems(ctx, run);
  if (run.t === "actions") {
    const { model } = ctx;
    const part = run.paths.some((p) => ctx.rowKeep?.[p]?.keepOnly);
    const basic = part ? [] : (model.definition?.actions?.basic ?? []);
    const keep = Object.fromEntries(run.paths.filter((p) => ctx.rowKeep?.[p]).map((p) => [p, ctx.rowKeep[p]]));
    const own = run.paths.some((p) => {
      const list = model.value(p);
      return Array.isArray(list) && list.some((r) => !keep[p] || keep[p](r));
    });
    if (!own && !basic.length) return [];
    return [
      {
        t: "inline",
        key: `actions-${index}`,
        wide: true,
        actions: true,
        node: (
          <>
            <ActionsTable model={model} paths={run.paths} keep={keep} label={ctx.groupTitle || "Actions"} />
            {basic.length > 0 && (
              <Fold summary="Basic actions">
                <BasicActions actions={basic} />
              </Fold>
            )}
          </>
        ),
      },
    ];
  }
  return fieldItems(ctx, run.path);
}

/* ── A group: the card, its title, who can see it ─────────────────────────── */

function audienceOf(ctx, group, groupKey) {
  const { model } = ctx;
  const first = group.blocks.map((b) => b.field).find(Boolean);
  const path = first ? model.expand(first)[0] : null;
  const spec = path ? model.spec(path) : null;
  const vis = model.sheet.visibility;
  const said = vis ? (vis[groupKey] ?? vis[spec?.group] ?? vis[path] ?? vis["*"] ?? null) : null;
  const kind = said?.kind ?? spec?.audience ?? null;
  return { said, kind };
}

/** Lines of one kind that sit next to each other are one paragraph. */
function paragraphs(items, title) {
  const out = [];
  for (const it of items) {
    const prev = out[out.length - 1];
    if (it.t === "line" && prev?.t === "lines" && prev.style === it.style) prev.lines.push(it);
    else if (it.t === "line") out.push({ t: "lines", style: it.style, key: it.key, lines: [it] });
    else out.push(it);
  }
  return out.map((it) => {
    if (it.t !== "lines") return it;
    const node =
      it.style === "text" ? (
        <p key={it.key}>
          {it.lines.map((l, i) => (
            <span key={l.key}>
              {i > 0 ? " " : ""}
              {l.label.toLowerCase() === String(title).toLowerCase() ? null : <b>{l.label}. </b>}
              {l.text}
            </span>
          ))}
        </p>
      ) : (
        <p key={it.key} className="rem">
          {it.lines.map((l, i) => (
            <span key={l.key}>
              {i > 0 ? " · " : ""}
              {l.label}: {l.text}
            </span>
          ))}
        </p>
      );
    return { t: "inline", key: it.key, node };
  });
}

/**
 * Who can see a group, as a pill: what the server says when it says (an editor
 * has the map), else what the definition and the kind of sheet make it. Never
 * a GM by name (D174): "Just you and the GM", "Just Priya and the GM".
 */
/** An audience with the names a table uses: "Priya", not "Priya Raghunathan" (the drawing's "Just Priya and the GM"). */
function shortAudience(aud) {
  if (!aud) return aud;
  const short = (p) => (p && p.name ? { ...p, name: firstName(p.name) } : p);
  if (aud.kind === "mine") return { ...aud, user: short(aud.user) };
  if (aud.kind === "chosen") return { ...aud, people: (aud.people ?? []).map(short) };
  return aud;
}

function GroupPill({ ctx, said, kind }) {
  if (said) return <AudiencePill audience={shortAudience(said)} me={ctx.me} />;
  const sheet = ctx.model.sheet;
  let k = kind ?? (sheet.entity_kind === "character" ? "party" : "gm");
  let text;
  if (k === "table") text = "Everyone at the table";
  else if (k === "party") text = "The party";
  else if (sheet.entity_kind === "character") {
    k = "mine";
    text = sheet.access?.role === "owner" ? "Just you and the GM" : `Just ${firstName(ctx.playedBy) || "the player"} and the GM`;
  } else text = "GMs only";
  return (
    <span className={cx("audpill", `audpill--${k}`, "audpill--label")}>
      <Icon name={AUDIENCE_ICONS[k]} />
      <span className="sr-only">Who can see it: </span>
      <span>{text}</span>
    </span>
  );
}

/**
 * Pips that follow one another (hero points, dying, wounded) are one row, as
 * drawn: each label tight against its pips, the pairs wrapping as units.
 */
function pipRows(items) {
  const out = [];
  for (const it of items) {
    const prev = out[out.length - 1];
    if (it.pips && prev?.pipsRow) prev.parts.push(it);
    else if (it.pips) out.push({ t: "inline", key: `pips-${it.key}`, pipsRow: true, parts: [it] });
    else out.push(it);
  }
  return out.map((it) =>
    it.pipsRow
      ? {
          t: "inline",
          key: it.key,
          node: (
            <div className="cs__pipsrow">
              {/* A pool of points first (Hero points), then the tracks, as drawn. */}
              {[...it.parts.filter((p) => !p.track), ...it.parts.filter((p) => p.track)].map((p) => (
                <Fragment key={p.key}>{p.node}</Fragment>
              ))}
            </div>
          ),
        }
      : it,
  );
}

/**
 * A group's atoms as this reader may see them: a field the server withheld
 * (`sheet.withheld`) is gone, and a pattern keeps only the paths that are not.
 * `nothingLeft` is a group that had fields, all withheld.
 */
function shownAtoms(model, group) {
  const all = group.blocks.flatMap((b) => atomsOf(model, b));
  if (!model.withheld.size) return { atoms: all, nothingLeft: false };
  const atoms = [];
  let hadFields = false;
  let hasFields = false;
  // A line of text is a note on the field before it: it goes with it.
  let lastShown = true;
  for (const a of all) {
    if (a.t === "text") {
      if (lastShown) atoms.push(a);
    } else if (a.t === "field") {
      hadFields = true;
      lastShown = !model.withheld.has(a.path);
      if (lastShown) {
        hasFields = true;
        atoms.push(a);
      }
    } else if (a.t === "glob") {
      hadFields = true;
      const paths = a.paths.filter((p) => !model.withheld.has(p));
      lastShown = paths.length > 0;
      if (lastShown) {
        hasFields = true;
        atoms.push({ ...a, paths });
      }
    }
  }
  return { atoms, nothingLeft: hadFields && !hasFields };
}

/** Whether a page draws anything for this reader (a page of withheld groups is not offered). */
export function pageHasGroups(model, page, hot = null) {
  const ctx = pageContext(model, page, { me: null, pageEditUrl: null, playedBy: null, hot });
  return page.groups.some((g, i) => renderGroup(ctx, g, i).length > 0);
}

/**
 * A box group's title is drawn when the paper sheet prints one over its boxes
 * ("Coins", "Spellcasting"), and left to a screen reader when the boxes name
 * themselves: the banner, a strip across the page, or a title that is just
 * its first box's label ("Armor Class").
 */
function boxTitleShown(ctx, group, gi) {
  if (!ctx.paper || !group.title || gi === 0) return false;
  const columns = ctx.paperColumns ?? 12;
  if (!group.area || (group.area.span ?? 1) >= columns) return false;
  const first = (group.blocks ?? []).find((b) => b.field);
  if (!first) return true;
  const path = ctx.model.expand(first.field)[0];
  const label = String(first.label ?? ctx.model.spec(path)?.label ?? "").toLowerCase();
  return !(label && group.title.toLowerCase().includes(label));
}

/**
 * A block's `source_of` / `source_not` (#1513): `{list path: row => keep}`,
 * the rows of a `rows` list whose `source` names (or does not name) what
 * another field holds, so Species Traits and Class Features split one list.
 */
function rowKeepOf(model, group) {
  const out = {};
  for (const b of group.blocks ?? []) {
    if (!b.field || !(b.source_of || b.source_not)) continue;
    const ref = b.source_of ?? b.source_not;
    const spec = model.spec(ref);
    const names = new Set(
      (spec?.type === "entries" ? model.entriesOf(ref).map(rowName) : [model.value(ref)])
        .filter((n) => typeof n === "string" && n)
        .map((n) => n.toLowerCase()),
    );
    const names_ = (row) => names.has(String(row?.source ?? "").trim().toLowerCase());
    out[b.field] = b.source_of ? names_ : (row) => !names_(row);
  }
  for (const b of group.blocks ?? []) {
    if (!b.field || !(b.keep || b.drop)) continue;
    const col = (row, k) => {
      const v = row?.fields && k in row.fields ? row.fields[k] : (row?.entry?.fields?.[k] ?? row?.entry?.[k] ?? row?.[k]);
      return v === undefined || v === null ? "" : String(v);
    };
    const hit = (row, rule) => Object.entries(rule).every(([k, vals]) => vals.map(String).includes(col(row, k)));
    const prev = out[b.field];
    const fn = (row) => (!prev || prev(row)) && (!b.keep || hit(row, b.keep)) && (!b.drop || !hit(row, b.drop));
    // A block that keeps only some rows (Free Actions and Reactions) is a part
    // of the list, not the list: the basic actions stay with the rest.
    fn.keepOnly = Boolean(b.keep);
    out[b.field] = fn;
  }
  return out;
}

/** A group drawn in one of the printed sheet's shapes (Paper.jsx), in its box. */
function paperCard(ctx, group, gi, atoms, style, foot) {
  const body = paperBody(ctx, group, atoms, style);
  const groupKey = `view:${ctx.pageId}:${gi}`;
  const { said, kind } = audienceOf(ctx, group, groupKey);
  const gm = kind !== null && NARROW.has(kind);
  const pill = group.audience_group ? <GroupPill ctx={ctx} said={said} kind={kind} /> : null;
  const titled = paperTitled(style) && group.title;
  const footText = foot.foot || foot.encumbered;
  return [
    <div
      key={`g-${gi}`}
      className={cx("csg", "pp", `pp--${style}`, gm && "csg--gm", ctx.captions === "foot" && "pp--foot")}
      role="group"
      aria-label={group.title || undefined}
    >
      <h2 className={cx("csg__t", "pp__t", !titled && "sr-only")}>
        {group.title}
        {pill && <span className="row-wrap">{pill}</span>}
      </h2>
      <div className="pp__body">{body}</div>
      {ctx.primary && atoms.some((a) => a.t === "field" && a.path === ctx.primary) && <Conditions model={ctx.model} hot={ctx.hot} />}
      {ctx.pageEditUrl && atoms.some((a) => a.t === "field" && ctx.model.spec(a.path)?.type === "richtext") && (
        <div className="row-wrap">
          <Link className="btn btn--ghost btn--sm" to={ctx.pageEditUrl}>
            Edit on the page
          </Link>
        </div>
      )}
      {footText && (
        <div className="row-wrap">
          {foot.foot && <span className="rem">{foot.foot}</span>}
          {foot.encumbered && <Chip kind="warn">Encumbered</Chip>}
        </div>
      )}
    </div>,
  ];
}

export function renderGroup(outer, group, gi) {
  const ctx = { ...outer, gi, groupTitle: group.title, groupSingle: (group.blocks ?? []).length === 1, rowKeep: rowKeepOf(outer.model, group) };
  const { model } = ctx;
  const { atoms, nothingLeft } = shownAtoms(model, group);
  // Every field of this group was withheld from this reader: no card, no
  // reminder line that belonged to it.
  if (nothingLeft) return [];
  // A paper "boxes" group of coins (5e Coins, PF2e Wealth) draws each coin in
  // its own box, as the sheet does, rather than as the foot's "Wealth" line.
  const boxed = ctx.paper && group.style === "boxes";
  const footy = (a) => !boxed && isFoot(a);
  const footPrefixes = ctx.sheetLayout
    ? new Set(atoms.filter(footy).map((a) => (a.t === "field" ? a.path.split(".")[0] : a.prefix)))
    : null;
  const foot = atoms.some(footy) ? footOf(model, footPrefixes) : { hint: null, foot: "", encumbered: false };
  const rest = atoms.filter((a) => !footy(a));
  // `compact: true` is the older spelling of `style: "compact"`.
  const style = ctx.sheetLayout && !ctx.ed ? (group.style ?? (group.compact ? "compact" : "default")) : "default";
  if (ctx.paper && PAPER_STYLES.has(style)) return paperCard(ctx, group, gi, rest, style, foot);
  const compact = style !== "default";
  // A paper page's banner writes the name, class and level in its own boxes,
  // as the printed sheet does; other pages leave them to the header.
  const skip = ctx.paper ? new Set() : new Set(HEADER_FIELDS);
  let drawn = compact
    ? compactItems(ctx, rest, skip, (atom, i) => buildRuns(model, [atom]).flatMap((run) => runItems(ctx, run, i)), style, group.title)
    : buildRuns(model, rest).flatMap((run, i) => runItems(ctx, run, i));
  // A paper box with nothing filled in yet still shows its lines, each with a
  // dash, the way a blank printed sheet does ("Ancestry —"), rather than
  // "None yet" over a box that has named places to write in.
  if (!drawn.length && ctx.sheetLayout && !ctx.ed) drawn = compactItems(ctx, rest, skip, () => [], "compact", group.title);
  const items = pipRows(paragraphs(drawn, group.title));
  // Conditions sit with the hit points (the drawing's phone still): the group
  // that holds the sheet's first pool.
  if (ctx.primary && atoms.some((a) => a.t === "field" && a.path === ctx.primary)) {
    const conditions = <Conditions model={model} hot={ctx.hot} />;
    items.push({ t: "inline", key: "conditions", node: conditions });
  }
  const inline = items.filter((it) => it.t === "inline");
  const cards = items.filter((it) => it.t === "card");
  const out = [];
  const footText = foot.foot || foot.encumbered;
  if (inline.length || footText) {
    const groupKey = `view:${ctx.pageId}:${gi}`;
    const { said, kind } = audienceOf(ctx, group, groupKey);
    const gm = kind !== null && NARROW.has(kind);
    const wide = inline.some((it) => it.wide);
    // Being edited, the pill is the picker (and the GM can lock the whole group).
    const { ed } = ctx;
    const pill = group.audience_group && !ed ? <GroupPill ctx={ctx} said={said} kind={kind} /> : null;
    const picker =
      group.audience_group && ed ? (
        <div className="cs__audrow">
        <GroupAudience ed={ed} groupKey={groupKey} current={said ?? ed.defaultAudience(kind)} label={group.title} />
        <GroupLock ed={ed} lockKey={groupKey} label={group.title} />
        </div>
      ) : null;
    const hasProse = inline.some((it) => it.prose);
    out.push(
      <div
        key={`g-${gi}`}
        className={cx(
          "csg",
          gm && "csg--gm",
          wide && "csg--wide",
          inline.some((it) => it.actions) && "csg--actions",
          ctx.sheetLayout && (group.span ?? 1) > 1 && "csg--strip",
          style === "compact" && "csg--compact",
          (style === "box" || style === "boxes") && "csg--boxes",
          (style === "box" || style === "boxes") && boxTitleShown(ctx, group, gi) && "csg--titled",
        )}
      >
        <h2 className="csg__t">
          {group.title}
          {foot.hint && <span className="rem">{foot.hint}</span>}
          {pill && <span className="row-wrap">{pill}</span>}
        </h2>
        {picker}
        {inline.map((it) => (
          <div key={it.key} className={cx("csg__item", it.wide && "csg__item--wide")}>
            {it.node}
          </div>
        ))}
        {footText && (
          <div className="row-wrap">
            {foot.foot && <span className="rem">{foot.foot}</span>}
            {foot.encumbered && <Chip kind="warn">Encumbered</Chip>}
          </div>
        )}
        {hasProse && ctx.pageEditUrl && (
          <div className="row-wrap">
            <Link className="btn btn--ghost btn--sm" to={ctx.pageEditUrl}>
              Edit on the page
            </Link>
          </div>
        )}
      </div>,
    );
  }
  // A sheet-layout page keeps every box in its place, like the paper sheet it
  // follows (#1513): a group with nothing in it yet still draws, empty, so the
  // layout doesn't shift from one character to the next.
  const headerOnly = !ctx.paper && group.blocks.every((b) => b.field && HEADER_FIELDS.has(b.field));
  // Only a box this reader may see something in: fields withheld from them,
  // or absent from this sheet, draw no empty box either.
  const globRe = (f) => new RegExp(`^${f.replace(/\./g, "\\.").replace(/\*/g, "[^.]+")}(\\..*)?$`);
  const readable = group.blocks.some((b) => {
    if (!b.field) return false;
    const re = globRe(b.field);
    for (const path of model.specs.keys()) {
      if (re.test(path) && !model.absent.has(path) && !model.withheld.has(path)) return true;
    }
    return false;
  });
  // Nor where something was withheld from them: an empty box would say there
  // is nothing there when there is something they may not see.
  const withheldHere = group.blocks.some((b) => {
    if (!b.field) return false;
    const re = globRe(b.field);
    for (const path of model.withheld) if (re.test(path) || path.startsWith(`${b.field.split(".*")[0]}.`) || path === b.field.split(".")[0]) return true;
    return false;
  });
  if (!out.length && !cards.length && ctx.sheetLayout && !ctx.ed && !headerOnly && readable && !withheldHere) {
    out.push(
      <div
        key={`g-${gi}`}
        className={cx("csg", "csg--empty", (group.span ?? 1) > 1 && "csg--strip")}
      >
        <h2 className="csg__t">{group.title}</h2>
        <p className="faint">None yet</p>
      </div>,
    );
  }
  for (const c of cards) {
    out.push(
      <div key={c.key} className="csg">
        <h2 className="csg__t">
          {c.title}
          {c.hint && <span className="rem">{c.hint}</span>}
        </h2>
        {c.node}
      </div>,
    );
  }
  return out;
}

/**
 * The reading context for one page: the model, and the few things a group
 * needs to know about its neighbours (whether slots are drawn with the spells
 * that use them, where "Edit on the page" goes, who the reader is).
 */
/** The sheet's first pool (hit points): where its conditions are drawn. */
function primaryPool(model) {
  for (const [path, spec] of model.specs) if (spec.type === "resource" && !model.absent.has(path) && !model.withheld.has(path)) return path;
  return null;
}

export function pageContext(model, page, { me, pageEditUrl, playedBy, ed = null, hot = null }) {
  const pageIndex = viewPages(model.definition, model.rules).indexOf(page);
  const pageId = page.id ?? String(pageIndex);
  const slotRanks = () => {
    const found = [];
    for (const path of model.specs.keys()) {
      for (const re of SLOT_PATHS) {
        const m = re.exec(path);
        if (m && !model.absent.has(path) && (model.value(`${path}.max`) ?? 0) > 0) found.push(Number(m[1]));
      }
    }
    return found;
  };
  const slotFor = (rank) => {
    if (preparedCaster(model)) return preparedSlot(model, rank);
    for (const path of [`slots.${rank}.left`, `spell_slots.${rank}`]) {
      if (!model.specs.has(path) || model.absent.has(path)) continue;
      const max = model.value(`${path}.max`);
      if (typeof max !== "number" || max <= 0) continue;
      const raw = model.resources[path];
      const left = raw && typeof raw === "object" ? (raw.current ?? raw.value ?? max) : (raw ?? max);
      return { left, max };
    }
    return null;
  };
  const spellsShown = page.groups.some((g) =>
    g.blocks.some((b) => {
      const spec = b.field ? model.spec(b.field) : null;
      return (
        spec?.type === "entries" &&
        (spec.kinds ?? []).includes("spell") &&
        !b.field.includes("cantrip") &&
        !b.field.includes("focus") &&
        model.entriesOf(b.field).length > 0
      );
    }),
  );
  // The first group on the page that names each field: being edited, a list
  // split across boxes (Held Items, Consumables…) is one editor, there (#1513).
  const firstGroupOf = {};
  (page.groups ?? []).forEach((g, gi) => {
    for (const b of g.blocks ?? []) if (b.field && !(b.field in firstGroupOf)) firstGroupOf[b.field] = gi;
  });
  return {
    firstGroupOf,
    model,
    me,
    pageEditUrl,
    playedBy,
    slotRanks,
    slotFor,
    spellsShown,
    ed,
    hot,
    hotColumns: hotColumns(model.definition),
    primary: primaryPool(model),
    pageId,
  };
}

/**
 * The source fields the header names (and the identity fields no page draws),
 * in the definition's order: the inputs for what the page body leaves out.
 */
function identityPaths(model) {
  const shown = new Set();
  for (const page of viewPages(model.definition, model.rules)) {
    for (const g of page.groups ?? []) for (const b of g.blocks ?? []) if (b.field) for (const p of model.expand(b.field)) shown.add(p);
  }
  const out = [];
  for (const [path, spec] of model.specs) {
    if (!isEditable(spec) || model.absent.has(path)) continue;
    if (HEADER_FIELDS.has(path) || (spec.group === "identity" && !shown.has(path))) out.push(path);
  }
  return out;
}

/**
 * A "sheet" page's groups, placed like the system's printed sheet (#1513).
 *
 * Reading order is definition order, and so is the DOM: a run of one-column
 * groups is a band of `columns` stacks (a group goes to the stack of its
 * `column`; groups of a stack keep definition order, so an author lists one
 * column's groups together), and a group that spans more than one column is a
 * band of its own, across the page, where it was defined. Nothing depends on
 * where a group is drawn: on a phone every band is one column, in the same
 * order.
 */
export function sheetBands(page, placed) {
  const columns = page.columns ?? 3;
  const bands = [];
  for (const { gi, group, cards } of placed) {
    const column = Math.min(group.column ?? 1, columns);
    const span = Math.min(group.span ?? 1, columns - column + 1);
    const last = bands[bands.length - 1];
    if (span > 1) {
      bands.push({ kind: "span", key: `b-${gi}`, column, span, cards });
    } else if (last?.kind === "cols") {
      last.cols[column] = [...(last.cols[column] ?? []), ...cards];
    } else {
      bands.push({ kind: "cols", key: `b-${gi}`, cols: { [column]: cards } });
    }
  }
  return { columns, bands };
}

function SheetColumns({ page, placed }) {
  const { columns, bands } = sheetBands(page, placed);
  return (
    <div className="cs__sheet" data-columns={columns}>
      {bands.map((band) => (
        <div key={band.key} className="cs__band" style={{ "--cs-cols": columns }}>
          {band.kind === "span" ? (
            <div
              className="cs__col cs__col--span"
              data-column={band.column}
              data-span={band.span}
              style={{ gridColumn: `${band.column} / span ${band.span}` }}
            >
              {band.cards}
            </div>
          ) : (
            Object.keys(band.cols)
              .map(Number)
              .sort((a, b) => a - b)
              .map((n) => (
                <div key={n} className="cs__col" data-column={n} data-span={1} style={{ gridColumn: String(n) }}>
                  {band.cols[n]}
                </div>
              ))
          )}
        </div>
      ))}
    </div>
  );
}

/**
 * A "paper" page (#1513): one CSS grid of `columns` (default 12), each group a
 * cell at its `area`. The DOM is definition order, which is the reading order;
 * a group with no `area` takes the full width. On a phone the grid is one
 * column in that same order (Sheet.css).
 */
export function paperCell(group, columns) {
  const a = group.area;
  if (!a) return { gridColumn: "1 / -1" };
  const col = Math.min(a.col, columns);
  const span = Math.min(a.span ?? 1, columns - col + 1);
  const rows = a.rows ?? 1;
  const style = { gridColumn: `${col} / span ${span}` };
  if (a.row != null) style.gridRow = `${a.row} / span ${rows}`;
  else if (rows > 1) style.gridRow = `span ${rows}`;
  return style;
}

/**
 * A paper page whose groups give no `row` is drawn as the paper sheet is: each
 * column of boxes stacks on its own, so a tall box in one column never pushes
 * the next column's boxes apart (#1513). Groups go, in definition order, into
 * bands; within a band, groups with the same `col` and `span` stack, and a
 * group whose columns overlap another stack's (or that spans the page) starts
 * a new band. The DOM is band by band, stack by stack, which is the order a
 * phone reads them in.
 */
export function paperBands(placed, columns) {
  if (placed.some((p) => p.group.area?.row != null)) return null;
  const bands = [];
  let band = null;
  for (const p of placed) {
    const a = p.group.area;
    const col = a ? Math.min(a.col, columns) : 1;
    const span = a ? Math.min(a.span ?? 1, columns - col + 1) : columns;
    const full = span >= columns;
    const fresh = Boolean(a?.break);
    let stack = band && !band.full && !full && !fresh ? band.stacks.find((st) => st.col === col && st.span === span) : null;
    if (!stack) {
      const clash = band && (fresh || band.full || full || band.stacks.some((st) => col < st.col + st.span && st.col < col + span));
      if (!band || clash) {
        band = { full, stacks: [] };
        bands.push(band);
      }
      stack = { col, span, items: [] };
      band.stacks.push(stack);
    }
    stack.items.push(p);
  }
  return bands;
}

function PaperGrid({ page, placed }) {
  const columns = page.columns ?? 12;
  const grid = { gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` };
  const bands = paperBands(placed, columns);
  if (!bands) {
    return (
      <div className="cs__paper" data-columns={columns} style={grid}>
        {placed.map((p) => (
          <div key={`p-${p.gi}`} className="cs__cell" style={paperCell(p.group, columns)}>
            {p.cards}
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="cs__bands">
      {bands.map((band) => (
        <div key={`b-${band.stacks[0].items[0].gi}`} className="cs__paper cs__paper--stacks" data-columns={columns} style={grid}>
          {band.stacks.map((st) => (
            <div
              key={`s-${st.items[0].gi}`}
              className={cx("cs__cell", "cs__stack", st.items.length === 1 && "cs__stack--one")}
              style={{ gridColumn: `${st.col} / span ${st.span}` }}
            >
              {st.items.flatMap((p) => p.cards)}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function SheetPageBody({ model, page, me, pageEditUrl, playedBy = null, headed = false, ed = null, hot = null, identity = false, linked = false }) {
  // Being edited, a page keeps the flow layout: the editor's inputs want the
  // room the cards give them, and the printed sheet has no editing mode.
  const paper = page.layout === "paper" && !ed;
  const sheetLayout = (page.layout === "sheet" || page.layout === "paper") && !ed;
  const ctx = { ...pageContext(model, page, { me, pageEditUrl, playedBy, ed, hot }), sheetLayout, paper, linked, captions: page.captions ?? "top" };
  const placed = sheetLayout
    ? page.groups.map((group, gi) => ({ gi, group, cards: renderGroup(ctx, group, gi) })).filter((p) => p.cards.length)
    : [];
  const cards = sheetLayout ? placed.flatMap((p) => p.cards) : page.groups.flatMap((g, i) => renderGroup(ctx, g, i));
  // What the header names is typed in a card of its own, on the first page.
  if (ed && identity) {
    const paths = identityPaths(model);
    if (paths.length) {
      cards.unshift(
        <div key="identity" className="csg">
          <h2 className="csg__t">Who they are</h2>
          {paths.map((p) => (
            <div key={p} className="csg__item">
              <SourceField model={model} path={p} ed={ed} />
            </div>
          ))}
        </div>,
      );
    }
  }
  return (
    <section className="cs__page" aria-label={page.page}>
      {headed && <h2 className="cs__pagehead">{page.page}</h2>}
      {!cards.length ? (
        <p className="muted">Nothing on this page yet.</p>
      ) : paper ? (
        <PaperGrid page={page} placed={placed} />
      ) : sheetLayout ? (
        <SheetColumns page={page} placed={placed} />
      ) : (
        <div className="cs__grid">{cards}</div>
      )}
    </section>
  );
}
