/**
 * The events a summary was built from, and a GM's corrections to them, said
 * one way (SESS-4; the drawing's `evRow`; D31, D104; #730, lane 4). Pure, so
 * the page and its tests word each thing the same:
 *
 * - `byBeat` / `itemsFor` — the saved set (#808) read per event, and one
 *   event's corrections back into the shape `PUT …/pending-corrections/{beat}`
 *   takes. A strike stands alone; the rest combine.
 * - `eventRows` — the event log's rows (#568) with the run's events that did
 *   not check out (IS-240) put back in their place, and each one's citation.
 * - `eventsHead` — "24 events checked against the transcript · one did not
 *   check out".
 * - `tagsFor`, `wasFor` — what a change will do, in words (SE-082, SE-084).
 * - `cite` — where in the transcript an event came from, as a time (D104).
 */

import { countWord } from "../../components/session/words.js";

export const TABLE_ADMIN = "table_admin";
export const STORY_KINDS = ["other", "combat", "decision", "reveal", "travel", "social"];
/** MAX_REWRITE_CHARS in `schemas/session_beat.py` — the server refuses longer. */
export const REWORD_MAX = 500;

const plural = (n, one, many) => (n === 1 ? one : many);

/* ── The saved set, per event ─────────────────────────────────────────────── */

/**
 * `{ [beat_id]: { strike?, rewrite?, relabel?, emphasis? } }` from the saved
 * set's rows: `rewrite` is the new words, `relabel` the new kind, `emphasis`
 * true to emphasise and false to take an emphasis off.
 */
export function byBeat(set) {
  const out = {};
  for (const c of set?.corrections ?? []) {
    const mine = (out[c.beat_id] ??= {});
    if (c.action === "strike") mine.strike = true;
    else if (c.action === "rewrite") mine.rewrite = c.summary ?? "";
    else if (c.action === "relabel") mine.relabel = c.kind;
    else if (c.action === "emphasise") mine.emphasis = true;
    else if (c.action === "unemphasise") mine.emphasis = false;
  }
  return out;
}

/** One event's corrections as the PUT takes them — `[]` clears it (Undo). */
export function itemsFor(pending) {
  if (!pending) return [];
  if (pending.strike) return [{ action: "strike" }];
  const items = [];
  if (pending.rewrite != null) items.push({ action: "rewrite", summary: pending.rewrite });
  if (pending.relabel) items.push({ action: "relabel", kind: pending.relabel });
  if (pending.emphasis === true) items.push({ action: "emphasise" });
  if (pending.emphasis === false) items.push({ action: "unemphasise" });
  return items;
}

/** One event's corrections with one change made: `undefined` takes a key off. */
export function withChange(pending, change) {
  const next = { ...(pending ?? {}), ...change };
  for (const key of Object.keys(next)) if (next[key] === undefined) delete next[key];
  return next;
}

/* ── The rows ─────────────────────────────────────────────────────────────── */

/** "1:09:12" — an `HH:MM:SS` stamp without its leading zero. */
export function atTime(stamp) {
  const m = /^(\d+):(\d{2}):(\d{2})$/.exec(String(stamp ?? "").trim());
  return m ? `${Number(m[1])}:${m[2]}:${m[3]}` : null;
}

/**
 * Every row the GM corrects: the event log's, in its order, with the run's
 * events that did not check out put back where they fall (IS-240) — the log
 * leaves them out, because it is the summary's events and they are not in it.
 * Each row is `{ key, beat_id, t, who, what, kind, failed, cite, event }`;
 * `failed` is the validator's reason, `cite` the transcript time it came from.
 *
 * The run is used only when it is the one the log came from: an older run's
 * rejects are not this summary's.
 */
export function eventRows(log, run) {
  const events = log?.events ?? [];
  const rows = events.map((e, i) => ({
    key: e.beat_id ?? `${e.timestamp}-${i}`,
    beat_id: e.beat_id ?? null,
    t: e.timestamp,
    seconds: secondsOf(e.timestamp),
    who: e.actors?.length ? e.actors.join(", ") : null,
    what: e.summary,
    kind: e.kind,
    failed: null,
    cite: e.timestamp,
    event: e,
  }));
  if (run && log?.run_id && run.id === log.run_id) {
    const listed = new Set(rows.map((r) => r.beat_id).filter(Boolean));
    for (const beat of run.beats ?? []) {
      if (beat.verified || listed.has(beat.id)) continue;
      const first = beat.evidence?.[0]?.timestamp ?? null;
      const t = first ?? String(beat.range_label ?? "").split("-")[0];
      rows.push({
        key: beat.id,
        beat_id: beat.id,
        t,
        seconds: Number.isFinite(beat.t_start) ? beat.t_start : secondsOf(t),
        who: beat.actors?.length ? beat.actors.join(", ") : null,
        what: beat.summary,
        kind: beat.kind,
        failed: (beat.problems ?? []).join(" ") || "It did not match the transcript.",
        cite: first,
        event: { beat_id: beat.id, summary: beat.summary, kind: beat.kind, emphasised: false },
      });
    }
    rows.sort((a, b) => a.seconds - b.seconds);
  }
  return rows;
}

function secondsOf(stamp) {
  const m = /^(\d+):(\d{2})(?::(\d{2}))?$/.exec(String(stamp ?? "").trim());
  if (!m) return 0;
  return m[3] != null ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : Number(m[1]) * 60 + Number(m[2]);
}

/**
 * "24 events checked against the transcript · one did not check out" — every
 * event the run extracted, when the run says; otherwise the log's own count.
 */
export function eventsHead(rows, run, log) {
  const failed = rows.filter((r) => r.failed).length;
  const fromRun = run && log?.run_id && run.id === log.run_id ? (run.beats ?? []).length : null;
  const n = fromRun ?? rows.length;
  const checked = `${n} ${plural(n, "event", "events")} checked against the transcript`;
  if (!failed) return checked;
  return `${checked} · ${countWord(failed)} did not check out`;
}

/** "7 table notes" */
export const tableNotesWords = (n) => `${n} table ${plural(n, "note", "notes")}`;

/* ── What a change says ───────────────────────────────────────────────────── */

const KIND_NAME = (kind) => (kind === TABLE_ADMIN ? "a table note" : kind);

/**
 * The tags a row's saved corrections put on it, each `{ key, word, undo }` —
 * the tag in the drawing's words and what its Undo is called for a screen
 * reader.
 */
export function tagsFor(pending) {
  if (!pending) return [];
  if (pending.strike) return [{ key: "strike", word: "Struck", undo: "the strike" }];
  const tags = [];
  if (pending.rewrite != null) tags.push({ key: "rewrite", word: "Reworded", undo: "the rewording" });
  if (pending.relabel) {
    tags.push({
      key: "relabel",
      word: pending.relabel === TABLE_ADMIN ? "Now a table note" : `→ story: ${pending.relabel}`,
      undo: pending.relabel === TABLE_ADMIN ? "making it a table note" : "the change of kind",
    });
  }
  if (pending.emphasis === true) tags.push({ key: "emphasis", word: "→ emphasised", undo: "the emphasis" });
  if (pending.emphasis === false) {
    tags.push({ key: "emphasis", word: "→ not emphasised", undo: "taking the emphasis off" });
  }
  return tags;
}

/**
 * What an earlier rewrite changed the kind from (SE-084): "was: a story
 * event, reveal", "was: a story event", "was: a table note".
 */
export function wasFor(event) {
  const was = event?.original_kind;
  if (!was) return null;
  if (was === TABLE_ADMIN) return "was: a table note";
  return was === "other" ? "was: a story event" : `was: a story event, ${KIND_NAME(was)}`;
}
