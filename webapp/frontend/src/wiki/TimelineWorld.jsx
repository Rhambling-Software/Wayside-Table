/**
 * "In the world" on a wiki timeline event (#126, C10, Q187).
 *
 * An event may carry a date of the campaign's calendar (day, month or year,
 * with "about"), or a named age with no year ("the Age of Ash": a short plain
 * label, placed in order by choosing what it comes after). Never free-text
 * dates (D102). Without a calendar a GM sees one line, "Set up the calendar",
 * and a player sees nothing (C12).
 *
 * The position of an age is a sort number halfway between its neighbours'
 * (`namedAgeBetween`), so placing one never renumbers another.
 */

import { useEffect, useMemo } from "react";
import { Link } from "react-router";
import { Field, Segmented, Select, useAsync } from "../ui/index.js";
import { fetchCalendar } from "../api/worldCalendar.js";
import { fetchTimeline } from "../api/campaigns.js";
import { DateField } from "../calendar/DatePicker.jsx";
import { namedAgeBetween, toSort } from "../calendar/engine.js";
import { safeFormat } from "../calendar/view.js";

export const AGE_LABEL_MAX = 60;

const MODES = [
  { value: "none", label: "No date" },
  { value: "date", label: "A date" },
  { value: "age", label: "An age" },
];

/** The campaign's calendar definition (null: none; undefined: not known yet) and its dated timeline lines. */
export function useWorldContext(campaignId, { wantLines = true } = {}) {
  const cal = useAsync(() => fetchCalendar(campaignId));
  const lines = useAsync(() => fetchTimeline(campaignId));
  const { run: loadCal } = cal;
  const { run: loadLines } = lines;
  useEffect(() => {
    loadCal();
  }, [loadCal, campaignId]);
  const has = cal.status === "done" && Boolean(cal.result);
  useEffect(() => {
    if (has && wantLines) loadLines();
  }, [has, wantLines, loadLines, campaignId]);
  return {
    definition: cal.status === "done" ? (cal.result?.definition ?? null) : undefined,
    lines: lines.status === "done" && Array.isArray(lines.result) ? lines.result : [],
  };
}

/** The mode a row is in. */
export const modeOf = (row) => (row.named_age ? "age" : row.world_date ? "date" : "none");

/** What an event's date or age says, for the Article. null when it has neither. */
export function worldText(definition, event) {
  if (event.named_age) return { text: event.named_age.label, age: true };
  if (event.world_date && definition) {
    const text = safeFormat(definition, event.world_date);
    return text ? { text, age: false } : null;
  }
  return null;
}

/** The items an age can come after, by position: lines of the campaign's timeline and this page's other rows. */
export function afterChoices({ definition, lines, rows, row, entryId }) {
  const own = `${entryId}:${row.id}`;
  const out = [];
  for (const l of lines) {
    if (l.world_sort == null || l.id === own) continue;
    // This page's own events are taken from the draft below, which is newer.
    if (entryId && typeof l.id === "string" && l.id.startsWith(`${entryId}:`)) continue;
    out.push({
      key: `line:${l.id}`,
      sort: l.world_sort,
      label: `${l.world_label ?? ""}${l.world_label ? " · " : ""}${l.title ?? l.line ?? "A session"}`,
    });
  }
  for (const r of rows) {
    if (r.id === row.id) continue;
    let sort = null;
    let when = "";
    if (r.named_age && r.named_age.sort != null) {
      sort = r.named_age.sort;
      when = r.named_age.label;
    } else if (r.world_date && definition) {
      try {
        sort = toSort(definition, r.world_date);
        when = safeFormat(definition, r.world_date);
      } catch {
        sort = null;
      }
    }
    if (sort == null || !(r.title ?? "").trim()) continue;
    out.push({ key: `row:${r.id}`, sort, label: `${when} · ${r.title.trim()}` });
  }
  return out.sort((a, b) => a.sort - b.sort);
}

/** The sort number for an age placed after `choice` (or at the very start for null). */
export function placeAfter(choices, choice) {
  if (!choice) return namedAgeBetween(null, choices.length ? choices[0].sort : null);
  const next = choices.find((c) => c.sort > choice.sort);
  return namedAgeBetween(choice.sort, next ? next.sort : null);
}

export function WorldCell({ row, rows, onChange, context, entryId, isGm, campaignId, mark = () => ({}) }) {
  const { definition, lines } = context;
  // `_mode` is the editor's own (never sent): "A date" stays chosen before one is picked.
  const mode = row._mode ?? modeOf(row);
  const choices = useMemo(
    () => (definition ? afterChoices({ definition, lines, rows, row, entryId }) : []),
    [definition, lines, rows, row, entryId],
  );
  if (definition === undefined) return null;
  if (definition === null) {
    return isGm ? (
      <div className="ed-rows__cell ed-rows__world">
        <Link className="linkish" to={`/campaigns/${campaignId}/settings/calendar`}>
          Set up the calendar
        </Link>
      </div>
    ) : null;
  }
  const name = (row.title ?? "").trim() || "this event";
  const update = (patch) => onChange({ ...row, ...patch });
  const setMode = (m) => {
    if (m === mode) return;
    if (m === "none") update({ _mode: m, world_date: undefined, named_age: undefined, _after: undefined });
    else if (m === "date") update({ _mode: m, named_age: undefined, _after: undefined });
    else update({ _mode: m, world_date: undefined, named_age: row.named_age ?? { label: "", sort: null } });
  };
  return (
    <div className="ed-rows__cell ed-rows__world">
      <span className="ed-rows__lab">In the world</span>
      <Segmented label={`In the world: ${name}`} options={MODES} value={mode} onChange={setMode} />
      {mode === "date" && (
        <DateField
          definition={definition}
          label={`Date of ${name}`}
          placeholder="Pick a date"
          allowPrecision
          value={row.world_date ?? null}
          onChange={(d) => update({ world_date: d ?? undefined })}
        />
      )}
      {mode === "age" && (
        <>
          <Field
            label={`Age for ${name}`}
            value={row.named_age.label}
            maxLength={AGE_LABEL_MAX}
            placeholder="The Age of Ash"
            {...mark("age")}
            onChange={(e) => update({ named_age: { ...row.named_age, label: e.target.value } })}
          />
          <Select
            label={`${name} comes after`}
            value={row._after ?? (row.named_age.sort == null ? "" : "keep")}
            {...mark("after")}
            onChange={(e) => {
              const v = e.target.value;
              const choice = choices.find((c) => c.key === v);
              update({ named_age: { ...row.named_age, sort: placeAfter(choices, choice) }, _after: v });
            }}
          >
            {row.named_age.sort == null && (
              <option value="" disabled>
                Pick what it comes after
              </option>
            )}
            {row.named_age.sort != null && row._after === undefined && <option value="keep">Where it is now</option>}
            <option value="__start">The beginning</option>
            {choices.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </Select>
        </>
      )}
    </div>
  );
}
