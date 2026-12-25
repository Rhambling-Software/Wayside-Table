/**
 * `## The events it was built from` — the GM's (SE-069, SE-070, SE-073 to
 * SE-086, SE-155, SE-156, IS-239 to IS-243; D31, D104; the drawing's `evRow`;
 * #730, lane 4).
 *
 * "24 events checked against the transcript · one did not check out", then
 * every event the summary was written from — time · who · what — with
 * **Strike**, **Reword** and **⋯ More** (the kind picker, and Emphasise). The
 * table's own business (rules calls, dice, snacks) is folded below, each with
 * **Make it story**.
 *
 * **Every correction is saved as it is made** (D31): one click is one
 * `PUT …/pending-corrections/{beat_id}` carrying that event's whole set, and
 * Undo is a PUT of what remains. Nothing changes in the summary until the GM
 * rewrites it — the banner at the top of the page counts what is waiting — so
 * there is nothing here for a leave guard to protect except a rewording still
 * being typed. A refusal (422) is said beside the row, in the server's words.
 *
 * A changed row says what will happen in words — Struck, Reworded, Now a table
 * note, → story: reveal, → emphasised, → not emphasised — with its Undo. What
 * an earlier rewrite changed stays visible to the GM who changed it: the
 * original wording behind "Corrected by you", "was: a story event, reveal",
 * the star on an emphasised event. An event that did not check out is listed
 * where it falls, marked, with the validator's reason (IS-240). Each cites
 * where in the transcript it came from as a time, "at 1:09:12", which opens
 * the transcript at that line (D104).
 */

import { useEffect, useRef, useState, useId } from "react";
import { focusIfLost } from "../../utils/focusSoon.js";
import { Banner, Busy, Button, Icon, Menu, MenuGroup, MenuItem } from "../../ui/index.js";
import { clockOf } from "./read.js";
import EventPeople from "./EventPeople.jsx";
import {
  NO_ONE,
  REWORD_MAX,
  STORY_KINDS,
  TABLE_ADMIN,
  atTime,
  byBeat,
  eventRows,
  eventsHead,
  itemsFor,
  namesLine,
  sameNames,
  tableNotesWords,
  tagsFor,
  wasFor,
  withChange,
} from "./events.js";

const KIND_WORDS = { reveal: "Reveal", decision: "Decision", combat: "Combat", travel: "Travel", social: "Social" };

/** Why no event can be corrected just now, when none can. */
const BLOCKED = {
  running: "A rewrite is running. Events can be corrected once it finishes.",
  stale:
    "The changes saved above were made to an older summary. Discard them first, then correct these events.",
};

/** The reword box: 500 characters, counted; Escape cancels (SE-075, SE-155). */
function Reword({ row, sessionId, text, setText, actors, setActors, busy, onSave, onCancel }) {
  const box = useRef(null);
  useEffect(() => {
    box.current?.focus();
  }, []);
  const label = `The event at ${atTime(row.t) ?? row.t}, reworded`;
  return (
    <span className="evx__edit">
      <textarea
        ref={box}
        className="field"
        rows={3}
        maxLength={REWORD_MAX}
        aria-label={label}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            onCancel();
          }
        }}
      />
      <span className="form__hint">
        {text.length} of {REWORD_MAX}
      </span>
      <EventPeople
        sessionId={sessionId}
        at={atTime(row.t) ?? row.t}
        value={actors}
        onChange={setActors}
        onEscape={onCancel}
      />
      <span className="row-wrap evx__formacts">
        <Button
          size="sm"
          variant="primary"
          busy={busy}
          why={text.trim() ? undefined : "Write the event first."}
          onClick={onSave}
        >
          Save the correction
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </span>
    </span>
  );
}

/** The kind picker: a story kind, Apply or Cancel; Escape cancels (SE-078, SE-156). */
function KindPicker({ row, kinds, busy, onApply, onCancel }) {
  const [kind, setKind] = useState(kinds[0]);
  const pick = useRef(null);
  useEffect(() => {
    pick.current?.focus();
  }, []);
  const escape = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onCancel();
    }
  };
  return (
    <span className="row-wrap evx__formacts">
      <select
        ref={pick}
        className="field field--inline"
        aria-label={`What kind of event, at ${atTime(row.t) ?? row.t}`}
        value={kind}
        onChange={(e) => setKind(e.target.value)}
        onKeyDown={escape}
      >
        {kinds.map((k) => (
          <option key={k} value={k}>
            {k}
          </option>
        ))}
      </select>
      <Button size="sm" variant="primary" busy={busy} onClick={() => onApply(kind)} onKeyDown={escape}>
        Apply
      </Button>
      <Button size="sm" variant="ghost" onClick={onCancel} onKeyDown={escape}>
        Cancel
      </Button>
    </span>
  );
}

function EventRow({ row, sessionId, pending, blocked, canCite, onCite, work, note = false }) {
  const { event } = row;
  const at = atTime(row.t) ?? row.t;
  const tags = tagsFor(pending, row.what);
  const editing = work.editing?.key === row.key;
  const picking = work.picking?.key === row.key;
  const busy = Boolean(work.saving[row.key]);
  const failure = work.errors[row.key];
  const storedStruck = event.gm_action === "struck";
  const struck = Boolean(pending?.strike) || (storedStruck && pending?.rewrite == null);
  const isNote = (pending?.relabel ?? row.kind) === TABLE_ADMIN;
  const shown = pending?.rewrite ?? row.what;
  const original =
    pending?.rewrite != null ? (pending.rewrite === row.what ? null : row.what) : event.gm_action === "rewritten" ? event.original_summary : null;
  const correctable = Boolean(row.beat_id) && !blocked;
  // Who: the saved correction's people, else the event's own. A GM who chose
  // nobody is told so; an event nobody could be attached to is "Unclear".
  const people = Array.isArray(pending?.actors) ? pending.actors : row.actors;
  const chosenNobody = !people.length && (Array.isArray(pending?.actors) || Array.isArray(event.original_actors));
  // What the model said, for the GM who changed it: behind the same fold.
  const originalPeople = Array.isArray(pending?.actors)
    ? row.actors
    : Array.isArray(event.original_actors)
      ? event.original_actors
      : null;
  const change = (c) => work.save(row, withChange(pending, c));
  const [menu, setMenu] = useState(false);
  // An editor that closes takes the focus with it: back to what opened it, or
  // to what the row offers now (#1735).
  const lineId = useId();
  const rewordId = `${lineId}-reword`;
  const toWords = () =>
    focusIfLost(
      () => document.getElementById(rewordId) ?? document.getElementById(lineId)?.querySelector(".evx__acts button"),
    );

  // What More offers: the kind, and emphasis — never for a table note, which
  // is not narrated, and not twice over one already saved.
  const more = [];
  if (!note && !isNote && !pending?.relabel) {
    more.push({ label: "Make it a table note", run: () => change({ relabel: TABLE_ADMIN, emphasis: undefined }) });
    more.push({
      label: "Change what kind it is…",
      run: () => work.setPicking({ key: row.key }),
    });
  }
  if (!isNote && pending?.emphasis == null) {
    more.push(
      event.emphasised
        ? { label: "Unemphasize", run: () => change({ emphasis: false }) }
        : { label: "Emphasize", run: () => change({ emphasis: true }) },
    );
  }

  const cls = [
    "evx",
    struck && "evx--struck",
    tags.length && !pending?.strike && "evx--marked",
    row.failed && "evx--bad",
    editing && "evx--editing",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <li className={cls} id={lineId}>
      <span className="evx__t">{clockOf(row.t) ?? row.t}</span>
      <span className={`evx__who${people.length ? "" : " faint"}`}>
        {people.length ? people.join(", ") : chosenNobody ? NO_ONE : "Unclear"}
      </span>
      <span className="evx__what">
        {event.emphasised && pending?.emphasis !== false && (
          <span className="evx__star" title="Emphasized by you">
            <Icon name="good" />
            <span className="sr-only">Emphasized by you. </span>
          </span>
        )}
        {editing ? (
          <Reword
            row={row}
            sessionId={sessionId}
            text={work.editing.text}
            setText={(text) => work.setEditing({ ...work.editing, text })}
            actors={work.editing.actors}
            setActors={(actors) => work.setEditing({ ...work.editing, actors })}
            busy={busy}
            onCancel={() => {
              work.setEditing(null);
              toWords();
            }}
            onSave={() => {
              const text = work.editing.text.trim();
              const changed = !sameNames(work.editing.actors, row.actors);
              // Saving the words and people it already has is not a correction;
              // people left alone are not sent (#1190).
              work.save(
                row,
                withChange(pending, {
                  rewrite: text === row.what && !changed ? undefined : text,
                  actors: text === row.what && !changed ? undefined : changed ? work.editing.actors : undefined,
                }),
                { done: () => {
                  work.setEditing((now) => (now?.key === row.key ? null : now));
                  toWords();
                } },
              );
            }}
          />
        ) : (
          <span className="evx__text">{shown}</span>
        )}
        {!tags.length && KIND_WORDS[row.kind] && (
          <span className={`ev-kind ev-kind--${row.kind}`}>{KIND_WORDS[row.kind]}</span>
        )}
        {tags.map((t) => (
          <span key={t.key} className="evx__tag">
            {t.word}
          </span>
        ))}
        {storedStruck && !pending && <span className="evx__wasnote">struck by a GM · only GMs see it</span>}
        {wasFor(event) && <span className="evx__wasnote">{wasFor(event)}</span>}
        {row.failed && (
          <span className="evx__bad">
            <Icon name="warning" /> Didn’t pass the check: {row.failed}
          </span>
        )}
        {(original || originalPeople) && !editing && (
          <details className="evx__orig">
            <summary>Corrected by you</summary>
            {original}
            {originalPeople && (
              <span className="evx__origpeople">People were: {namesLine(originalPeople)}</span>
            )}
          </details>
        )}
        {row.cite &&
          (canCite ? (
            <button
              type="button"
              className="linkish evx__cite"
              aria-label={`At ${atTime(row.cite) ?? row.cite} in the transcript`}
              onClick={() => onCite(row.cite)}
            >
              at {atTime(row.cite) ?? row.cite}
            </button>
          ) : (
            <span className="evx__cite">at {atTime(row.cite) ?? row.cite}</span>
          ))}
        {picking && (
          <KindPicker
            row={row}
            kinds={STORY_KINDS.filter((k) => k !== row.kind)}
            busy={busy}
            onCancel={() => {
              work.setPicking(null);
              toWords();
            }}
            onApply={(kind) =>
              work.save(row, withChange(pending, { relabel: kind }), {
                done: () => {
                  work.setPicking((now) => (now?.key === row.key ? null : now));
                  toWords();
                },
              })
            }
          />
        )}
        {failure && (
          <span className="evx__err" role="alert">
            <Icon name="warning" /> {failure.message}
            {failure.again && (
              <>
                {" "}
                <button type="button" className="linkish" onClick={failure.again}>
                  Try again
                </button>
              </>
            )}
          </span>
        )}
      </span>
      <span className="evx__acts">
        {correctable && !editing && !picking && (
          <>
            {tags.map((t) => (
              <Button
                key={t.key}
                size="sm"
                variant="ghost"
                busy={busy}
                aria-label={`Undo ${t.undo}, at ${at}`}
                onClick={() => change({ [t.key]: undefined })}
              >
                Undo
              </Button>
            ))}
            {note && !pending?.relabel && (
              <Button size="sm" variant="ghost" busy={busy} onClick={() => work.setPicking({ key: row.key })}>
                Make it story
              </Button>
            )}
            {!note && !pending?.strike && (
              <>
                {!tags.length && !storedStruck && !isNote && (
                  <Button size="sm" variant="ghost" busy={busy} aria-label={`Strike the event at ${at}`} onClick={() => change({ strike: true })}>
                    Strike
                  </Button>
                )}
                {pending?.rewrite == null && !isNote && (
                  <Button
                    size="sm"
                    variant="ghost"
                    busy={busy}
                    id={rewordId}
                    aria-label={`Reword the event at ${at}`}
                    why={work.typing ? "Save or cancel the event you are rewording first." : undefined}
                    onClick={() => work.setEditing({ key: row.key, text: row.what, actors: row.actors })}
                  >
                    Reword
                  </Button>
                )}
                {more.length > 0 && !storedStruck && (
                  <Menu
                    open={menu}
                    onOpen={() => setMenu(true)}
                    onClose={() => setMenu(false)}
                    label={`More for the event at ${at}`}
                    trigger={({ ref, props }) => (
                      <Button ref={ref} size="sm" variant="ghost" busy={busy} aria-label={`More for the event at ${at}`} {...props}>
                        <Icon name="more" />
                      </Button>
                    )}
                  >
                    <MenuGroup>
                      {more.map((m) => (
                        <MenuItem key={m.label} onSelect={m.run}>
                          {m.label}
                        </MenuItem>
                      ))}
                    </MenuGroup>
                  </Menu>
                )}
              </>
            )}
          </>
        )}
      </span>
    </li>
  );
}

/**
 * `log`, `run` and `pending` are the page's reads (`useRead`): the event log,
 * the run behind it (for what did not check out), and the saved set.
 * `onSave(beatId, items)` saves one event's set and resolves to the whole set;
 * it rejects with the server's error. `blocked` is `running` or `stale` when
 * nothing can be corrected. `onUnsaved` is told when a rewording is being
 * typed, for the page's one leave guard.
 */
export default function ReviewEvents({ sessionId, log, run, pending, blocked, canCite, onCite, onSave, onUnsaved }) {
  const [editingNow, setEditing] = useState(null);
  const [pickingNow, setPicking] = useState(null);
  // A rewrite that started, or a set gone stale, closes what was open.
  const editing = blocked ? null : editingNow;
  const picking = blocked ? null : pickingNow;
  const [saving, setSaving] = useState({});
  const [errors, setErrors] = useState({});
  const saved = byBeat(pending.value?.stale ? null : pending.value);
  const rows = eventRows(log.value, run.value);

  // A rewording being typed is the one thing here not saved yet (D22).
  const typing = editing
    ? (() => {
        const row = rows.find((r) => r.key === editing.key);
        const base = saved[row?.beat_id]?.rewrite ?? row?.what ?? "";
        const people = saved[row?.beat_id]?.actors ?? row?.actors ?? [];
        return editing.text.trim() !== base.trim() || !sameNames(editing.actors ?? [], people);
      })()
    : false;
  useEffect(() => {
    onUnsaved?.(typing ? "the correction" : null);
  }, [typing, onUnsaved]);
  useEffect(() => () => onUnsaved?.(null), [onUnsaved]);

  const save = async (row, next, { done } = {}) => {
    setSaving((s) => ({ ...s, [row.key]: true }));
    setErrors((e) => ({ ...e, [row.key]: null }));
    try {
      await onSave(row.beat_id, itemsFor(next));
      done?.();
    } catch (e) {
      const said = (e?.status === 409 || e?.status === 422) && e?.message;
      setErrors((all) => ({
        ...all,
        [row.key]: said
          ? { message: e.message }
          : {
              message: "Wayside Table couldn’t save that, and nothing changed.",
              again: () => save(row, next, { done }),
            },
      }));
    } finally {
      setSaving((s) => ({ ...s, [row.key]: false }));
    }
  };

  const work = { editing, typing, setEditing, picking, setPicking, saving, errors, save };

  if (log.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="The events wouldn’t load"
        actions={
          <Button size="sm" onClick={log.load}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  if (log.status !== "done") return <Busy>Loading the events…</Busy>;
  if (!rows.length) return <p className="muted sess-read__none">No events were kept for this summary.</p>;

  const story = rows.filter((r) => r.kind !== TABLE_ADMIN);
  const notes = rows.filter((r) => r.kind === TABLE_ADMIN);
  const props = (row) => ({
    row,
    sessionId,
    pending: row.beat_id ? saved[row.beat_id] : undefined,
    blocked,
    canCite,
    onCite,
    work,
  });

  return (
    <>
      <p className="sess__meta sess-ev__head">{eventsHead(rows, run.value, log.value)}</p>
      {blocked && log.value?.run_id && <p className="form__hint sess-ev__blocked">{BLOCKED[blocked]}</p>}
      {story.length > 0 && (
        <ol className="evlist">
          {story.map((row) => (
            <EventRow key={row.key} {...props(row)} />
          ))}
        </ol>
      )}
      {notes.length > 0 && (
        <details className="log sess-rev__fold">
          <summary>
            <span className="log__chev" aria-hidden="true">
              ›
            </span>
            <span className="log__sum">{tableNotesWords(notes.length)}</span>
            <span className="log__sub">rules calls, dice and snacks, kept out of the story</span>
          </summary>
          <div className="log__body">
            <ol className="evlist">
              {notes.map((row) => (
                <EventRow key={row.key} {...props(row)} note />
              ))}
            </ol>
          </div>
        </details>
      )}
    </>
  );
}
