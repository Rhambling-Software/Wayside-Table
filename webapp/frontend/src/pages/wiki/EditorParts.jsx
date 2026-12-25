/**
 * EditorParts — the rest of the page below the text, in the wiki's editor
 * (WIKI-7, lane 8 PR P3): the facts and the timeline with "Who sees it" on
 * each row (WK-145 to WK-150), links you could add (WK-106 to WK-108), the
 * page's picture (D234), and — folded in from the old edit page, writing
 * through the same endpoints they always did — relationships and "Who plays
 * them".
 */

import { Fragment, useEffect, useId, useState } from "react";
import { AudienceControl, Button, Field, Icon, InlineError, Modal, Section, Select } from "../../ui/index.js";
import {
  createRelationship,
  deleteLoreImage,
  deleteRelationship,
  importLoreImageFromUrl,
  replaceLoreOwners,
  updateRelationship,
  uploadLoreImage,
} from "../../api/campaigns.js";
import { rowAudience, withAudience } from "../../wiki/editorText.js";
import { SOURCE_TAG, withArticle } from "../../wiki/infobox.js";
import { fetchAtlases, fetchMaps, mapImageUrl, mapThumbUrl } from "../../api/maps.js";
import { Picture } from "../../wiki/Picture.jsx";
import {
  applySuggestionToBody,
  applySuggestionsToBody,
  buildLinkSuggestions,
} from "../../utils/wikiLinkSuggestions.js";
import { newId } from "../../utils/newId.js";
import { focusSoon, rowPlace } from "../../utils/focusSoon.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";

/* ── Facts and the timeline ─────────────────────────────────────────────── */

// A new row starts at everyone at the table, in the wire shape the server stores.
const TABLE = { kind: "table" };

/**
 * One table of rows, each with its own "Who sees it". `columns` are
 * `[{key, label, wide}]`; `blank` is a new row's shape. A player may give a
 * row only an audience that includes her (the picker offers no "GMs only"
 * to her, and the server checks it again). `blanks` are the boxes a refused
 * save needs filled (`blankCells`): each is marked, with its reason in the row.
 */
export function RowsEditor({ title, noun, empty, rows, onChange, columns, roster, isGm, extra, after, sub, note, quiet, dice, valueNote, headActs, blanks = [] }) {
  const uid = useId();
  const set = (id, patch) => onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  return (
    <Section
      title={title}
      className="ed-rows"
      head={
        sub || headActs ? (
          <>
            {sub && <span className="ed-rows__sub">{sub}</span>}
            {headActs && <span className="ed-rows__acts">{headActs}</span>}
          </>
        ) : undefined
      }
    >
      {note && <p className="ed-rows__note" role="status">{note}</p>}
      {rows.length ? (
        <ul className="ed-rows__list">
          {rows.map((row, i) => {
            const aud = rowAudience(row, roster);
            const blank = blanks.find((b) => b.row === row.id);
            const blankId = `${uid}-${row.id ?? i}`;
            /** What a box carries to be found, and to say what it still needs. */
            const mark = (col, described) => ({
              "data-row": row.id,
              "data-col": col,
              "aria-invalid": blank?.col === col ? true : undefined,
              "aria-describedby": [described, blank?.col === col && blankId].filter(Boolean).join(" ") || undefined,
            });
            const known = row._known?.value && !String(row[columns[1]?.key] ?? "").trim() ? row._known : null;
            return (
              <Fragment key={row.id ?? i}>
              {row._split && (
                <li className="ed-rows__split" aria-hidden="true">
                  Suggested for {withArticle(row._split)}
                </li>
              )}
              <li className={`ed-rows__row${aud.kind === "gm" ? " ed-rows__row--gm" : ""}${dice ? " ed-rows__row--roll" : ""}${row._fill ? " ed-rows__row--rolled" : ""}`}>
                {columns.map((c, ci) => {
                  const withKnown = known && ci === 1;
                  const tagId = `ed-src-${row.id ?? i}`;
                  return (
                    <label key={c.key} className={`ed-rows__cell${c.wide ? " ed-rows__cell--wide" : ""}`}>
                      {(ci === 1 && valueNote?.(row)) || withKnown ? (
                        // Beside the label, not under the box, so the boxes in a row stay level.
                        <span className="ed-rows__labrow">
                          <span className="ed-rows__lab">{c.label}</span>
                          {withKnown && (
                            <span className="ed-rows__src" id={tagId}>
                              {SOURCE_TAG[known.source] ?? "from Wayside Table"}
                            </span>
                          )}
                          {ci === 1 && valueNote?.(row)}
                        </span>
                      ) : (
                        <span className="ed-rows__lab">{c.label}</span>
                      )}
                      <input
                        className="field"
                        value={row[c.key] ?? ""}
                        placeholder={withKnown ? known.value : undefined}
                        {...mark(c.key, withKnown ? tagId : null)}
                        onChange={(e) => set(row.id, { [c.key]: e.target.value })}
                      />
                    </label>
                  );
                })}
                {dice && <div className="ed-rows__dice">{dice(row)}</div>}
                <div className="ed-rows__cell ed-rows__aud">
                  <span className="ed-rows__lab">Who sees it</span>
                  <AudienceControl
                    value={aud}
                    onChange={(a) => onChange(rows.map((r) => (r.id === row.id ? withAudience(r, a) : r)))}
                    roster={roster}
                    gm={isGm}
                    use="article"
                    label={`Who sees this ${noun}`}
                  />
                </div>
                <button
                  type="button"
                  className="linkish ed-rows__rm"
                  data-rowact="remove"
                  onClick={(e) => {
                    const moveOn = rowPlace(e.currentTarget, `${uid}-add`);
                    onChange(rows.filter((r) => r.id !== row.id));
                    moveOn();
                  }}
                  aria-label={`Remove this ${noun}${row[columns[0].key] ? `: ${row[columns[0].key]}` : ""}`}
                >
                  Remove
                </button>
                {extra?.(row, (next) => onChange(rows.map((r) => (r.id === row.id ? next : r))), mark)}
                {blank && (
                  <p className="form__err ed-rows__blank" id={blankId}>
                    <Icon name="warning" /> {blank.words}
                  </p>
                )}
              </li>
              {after?.(row)}
              </Fragment>
            );
          })}
        </ul>
      ) : (
        <p className="muted ed-rows__empty">{empty}</p>
      )}
      {quiet && <p className="ed-rows__quiet">{quiet}</p>}
      <Button
        type="button"
        id={`${uid}-add`}
        variant="ghost"
        size="sm"
        onClick={() =>
          onChange([...rows, { id: newId(), ...Object.fromEntries(columns.map((c) => [c.key, ""])), audience: TABLE }])
        }
      >
        <Icon name="add" /> Add {noun === "event" ? "an event" : `a ${noun}`}
      </Button>
    </Section>
  );
}

/* ── Links you could add (WK-106 to WK-108) ─────────────────────────────── */

export function LinkSuggestions({ text, entries, entryId, onChange }) {
  const [shown, setShown] = useState(null); // { text, list }
  const [dismissed, setDismissed] = useState(() => new Set());
  const [note, setNote] = useState(null); // { text, words }
  const lookId = useId();

  /** The text with links put in, and what was put in, said with the keyboard back on "Look again". */
  const link = (next, words) => {
    onChange(next);
    setShown(null);
    setNote({ text: next, words });
    focusSoon(lookId);
  };

  const look = () => {
    const all = buildLinkSuggestions({ body: text, entries, currentEntryId: entryId });
    const fresh = all.filter((s) => !dismissed.has(s.id));
    setShown({ text, list: fresh });
    setNote(
      fresh.length
        ? null
        : { text, words: all.length ? "None to add: you set the rest aside." : "None to add: no other page’s name is in the text." },
    );
  };
  // A result belongs to the text it was made from; once the text changes it
  // is out of date, and "Look again" is the way back to one.
  const list = shown && shown.text === text ? shown.list : [];
  const noteNow = note && note.text === text ? note.words : null;

  return (
    <Section
      title="Links you could add"
      head={
        <Button type="button" id={lookId} size="sm" variant="ghost" onClick={look}>
          {shown ? "Look again" : "Look for links"}
        </Button>
      }
    >
      {list.length > 0 && (
        <>
          <ul className="ed-sugg">
            {list.map((s) => (
              <li key={s.id} className="ed-sugg__row">
                <span>
                  <b>{s.matched_text}</b> → {s.entry_title}{" "}
                  <span className="faint">
                    {ENTRY_TYPE_LABELS[s.entry_type] ?? s.entry_type} · “{s.context_snippet}”
                  </span>
                </span>
                <span className="row-wrap">
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => link(applySuggestionToBody(text, s), `Linked “${s.matched_text}”.`)}
                  >
                    Link it
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    data-rowact="dismiss"
                    onClick={(e) => {
                      const moveOn = rowPlace(e.currentTarget, lookId);
                      setDismissed((d) => new Set([...d, s.id]));
                      setShown({ text, list: list.filter((x) => x.id !== s.id) });
                      moveOn();
                    }}
                  >
                    Not this one
                  </Button>
                </span>
              </li>
            ))}
          </ul>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() =>
              link(applySuggestionsToBody(text, list), list.length === 1 ? "Linked 1 name." : `Linked ${list.length} names.`)
            }
          >
            Link all {list.length}
          </Button>
        </>
      )}
      <div role="status">{noteNow && <p className="faint">{noteNow}</p>}</div>
    </Section>
  );
}

/* ── The page's picture (D234) ──────────────────────────────────────────── */

/** The campaign's maps this editor can see, flat (the server leaves out the ones she may not view). */
function useCampaignMaps(campaignId, enabled) {
  const [maps, setMaps] = useState(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    (async () => {
      const atlases = (await fetchAtlases(campaignId)) ?? [];
      const lists = await Promise.all(atlases.map((a) => fetchMaps(campaignId, a.id)));
      if (live) setMaps(lists.flat());
    })().catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [campaignId, enabled, attempt]);
  const retry = () => {
    setFailed(false);
    setAttempt((n) => n + 1);
  };
  return { maps, failed, retry };
}

function MapThumb({ campaignId, map }) {
  const [full, setFull] = useState(false);
  const [gone, setGone] = useState(false);
  if (!map.has_image || gone) return <span className="ed-maps__blank" aria-hidden="true" />;
  return (
    <img
      src={full ? mapImageUrl(campaignId, map) : mapThumbUrl(campaignId, map)}
      alt=""
      loading="lazy"
      onError={() => (full ? setGone(true) : setFull(true))}
    />
  );
}

/**
 * The page's picture (D234) and, since #1279, its other kind: one of the
 * campaign's maps (D321). The picture and its caption/map choice are written
 * differently: a picture uploads or goes the moment it is chosen, while the
 * kind, the map and the caption are the page's own fields, sent with Save
 * (`picture`, `onPicture` hold them in the editor's draft).
 */
export function PagePicture({ campaignId, entry, isGm, mayAdd = true, onChanged, picture, onPicture }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [url, setUrl] = useState("");
  const kind = picture?.kind ?? "pic";
  const { maps, failed: mapsFailed, retry: retryMaps } = useCampaignMaps(campaignId, kind === "map");
  const uid = useId();

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    try {
      const result = await fn();
      onChanged(result?.image_url ?? null);
      return true;
    } catch (err) {
      setError(err.message ?? "That didn’t work.");
      return false;
    } finally {
      setBusy(false);
    }
  };
  const takeAway = async () => {
    if (!(await run(() => deleteLoreImage(campaignId, entry.id)))) return;
    // Someone who may not add one is left at the words that say it is gone.
    focusSoon(() => document.getElementById(`${uid}-file`) ?? document.getElementById(`${uid}-none`));
  };

  return (
    <Section title="Picture" className="ed-picture">
      {onPicture && (
        <div className="ed-picture__kind" role="group" aria-label="The picture is">
          <button type="button" className="btn btn--sm" aria-pressed={kind === "pic"} onClick={() => onPicture({ kind: "pic" })}>
            A picture
          </button>
          <button type="button" className="btn btn--sm" aria-pressed={kind === "map"} onClick={() => onPicture({ kind: "map" })}>
            A map
          </button>
        </div>
      )}
      {kind === "map" ? (
        mapsFailed ? (
          <InlineError onRetry={retryMaps}>The maps didn’t load.</InlineError>
        ) : maps && maps.length === 0 ? (
          <p className="muted">No maps yet.</p>
        ) : (
          <ul className="ed-maps">
            {(maps ?? []).map((m) => (
              <li key={m.id}>
                <button
                  type="button"
                  className="ed-maps__btn"
                  aria-pressed={picture?.mapId === m.id}
                  onClick={() => onPicture({ mapId: m.id })}
                >
                  <MapThumb campaignId={campaignId} map={m} />
                  <span>{m.name}</span>
                </button>
              </li>
            ))}
          </ul>
        )
      ) : (
        <>
          {entry.image_url ? (
            <Picture className="ed-picture__img" src={entry.image_url} alt={entry.title} />
          ) : (
            <p className="muted" id={`${uid}-none`} tabIndex={-1}>
              No picture yet.
            </p>
          )}
          <div className="row-wrap">
            {/* Where only the GMs add pictures and files (#1181), the choosing is
                theirs; taking the picture away is not adding one. */}
            {mayAdd && (
              <label className="btn btn--sm ed-picture__choose">
                <Icon name="add" /> {entry.image_url ? "Change it" : "Choose a picture"}
                <input
                  type="file"
                  id={`${uid}-file`}
                  accept="image/*"
                  className="sr-only"
                  disabled={busy}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) run(() => uploadLoreImage(campaignId, entry.id, file));
                  }}
                />
              </label>
            )}
            {entry.image_url && (
              <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={takeAway}>
                Remove it
              </Button>
            )}
          </div>
          {/* D234: from a web address stays a GM's, since it makes the server
              fetch something. */}
          {isGm && (
            <form
              className="ed-picture__url"
              onSubmit={(e) => {
                e.preventDefault();
                if (url.trim()) run(() => importLoreImageFromUrl(campaignId, entry.id, url.trim()));
              }}
            >
              <Field label="Or from a web address" type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" />
              <Button type="submit" size="sm" disabled={busy || !url.trim()}>
                Use it
              </Button>
            </form>
          )}
        </>
      )}
      {onPicture && (
        <Field
          label="Caption"
          value={picture?.caption ?? ""}
          maxLength={200}
          onChange={(e) => onPicture({ caption: e.target.value })}
        />
      )}
      {error && <InlineError>{error}</InlineError>}
    </Section>
  );
}

/* ── "Who plays them" (a player's character; GM only) ───────────────────── */

export function OwnerManager({ campaignId, entryId, members, owners, onSaved }) {
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState("secondary");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const players = members.filter((m) => m.role !== "gm");
  const taken = new Set(owners.map((o) => o.user_id));
  const addId = useId();

  const save = async (next) => {
    setSaving(true);
    setError(null);
    try {
      const saved = await replaceLoreOwners(
        campaignId,
        entryId,
        next.map((o) => ({ user_id: o.user_id, owner_role: o.owner_role })),
      );
      onSaved(saved);
      return true;
    } catch (err) {
      setError(err.message ?? "That didn’t save.");
      return false;
    } finally {
      setSaving(false);
    }
  };

  return (
    <Section title="Who plays them">
      {owners.length ? (
        <ul className="ed-owners">
          {owners.map((o) => (
            <li key={o.user_id} className="ed-owners__row">
              <b>{o.display_name}</b>
              <Select
                label={`${o.display_name} is`}
                value={o.owner_role}
                disabled={saving}
                onChange={(e) => save(owners.map((x) => (x.user_id === o.user_id ? { ...x, owner_role: e.target.value } : x)))}
                options={[
                  { value: "primary", label: "Plays them" },
                  { value: "secondary", label: "Also edits" },
                ]}
              />
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={saving}
                data-rowact="remove"
                onClick={async (e) => {
                  const moveOn = rowPlace(e.currentTarget, addId);
                  if (await save(owners.filter((x) => x.user_id !== o.user_id))) moveOn();
                }}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">Nobody plays this character yet.</p>
      )}
      <div className="ed-owners__add">
        <Select
          label="Add a player"
          id={addId}
          value={userId}
          disabled={saving}
          onChange={(e) => setUserId(e.target.value)}
          options={[
            { value: "", label: "Choose…" },
            ...players.filter((m) => !taken.has(m.user_id)).map((m) => ({ value: m.user_id, label: m.display_name })),
          ]}
        />
        <Select
          label="As"
          value={role}
          disabled={saving}
          onChange={(e) => setRole(e.target.value)}
          options={[
            { value: "secondary", label: "Also edits" },
            { value: "primary", label: "Plays them" },
          ]}
        />
        <Button
          type="button"
          size="sm"
          disabled={saving || !userId}
          onClick={() => {
            const m = players.find((x) => x.user_id === userId);
            if (!m) return;
            setUserId("");
            save([...owners, { user_id: m.user_id, display_name: m.display_name, owner_role: role }]);
          }}
        >
          Add
        </Button>
      </div>
      {error && <InlineError>{error}</InlineError>}
    </Section>
  );
}

/* ── Relationships ──────────────────────────────────────────────────────── */

const BLANK_REL = { to_entry_id: "", relation_label: "", inverse_label: "" };

function RelationshipForm({ form, setForm, targets, saving, error, submitLabel, onSubmit, onCancel }) {
  return (
    <form onSubmit={onSubmit} className="ed-rels__form">
      <Select
        label="With"
        value={form.to_entry_id}
        onChange={(e) => setForm({ ...form, to_entry_id: e.target.value })}
        options={[{ value: "", label: "Choose a page…" }, ...targets.map((t) => ({ value: t.id, label: t.title }))]}
        required
      />
      <Field
        label="This page is its…"
        value={form.relation_label}
        onChange={(e) => setForm({ ...form, relation_label: e.target.value })}
        placeholder="member of"
        required
      />
      <Field
        label="…and it is this page’s"
        value={form.inverse_label}
        onChange={(e) => setForm({ ...form, inverse_label: e.target.value })}
        placeholder="has member"
      />
      {error && <InlineError>{error}</InlineError>}
      <div className="row-wrap">
        <Button type="submit" size="sm" variant="primary" busy={saving}>
          {submitLabel}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function RelationshipManager({ campaignId, entryId, relationships, entries, onChanged }) {
  const [editing, setEditing] = useState(null); // "new" | relationship id | null
  const uid = useId();
  const addId = `${uid}-add`;
  const [form, setForm] = useState(BLANK_REL);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [asking, setAsking] = useState(null); // the relationship to delete, and its button

  const outgoing = relationships.filter((r) => r.from_entry_id === entryId);
  const incoming = relationships.filter((r) => r.to_entry_id === entryId);
  const targets = entries.filter((e) => e.id !== entryId).sort((a, b) => a.title.localeCompare(b.title));

  /** The form goes, and the keyboard is back on the button that opened it. */
  const close = () => {
    focusSoon(editing === "new" ? addId : `${uid}-edit-${editing}`);
    setEditing(null);
  };

  const submit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    const payload = {
      to_entry_id: form.to_entry_id,
      relation_label: form.relation_label.trim(),
      inverse_label: form.inverse_label.trim() || null,
    };
    try {
      if (editing === "new") await createRelationship(campaignId, { from_entry_id: entryId, ...payload });
      else await updateRelationship(campaignId, editing, payload);
      close();
      onChanged();
    } catch (err) {
      setError(err.message ?? "That didn’t save.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    const { rel, button } = asking;
    setAsking(null);
    const moveOn = rowPlace(button, addId);
    setError(null);
    try {
      await deleteRelationship(campaignId, rel.id);
      await onChanged();
      moveOn();
    } catch (err) {
      setError(err.message ?? "That didn’t delete.");
    }
  };

  const formProps = {
    form,
    setForm,
    targets,
    saving,
    error,
    onSubmit: submit,
    onCancel: () => {
      close();
      setError(null);
    },
  };

  return (
    <Section
      title="Relationships"
      head={
        !editing && (
          <Button
            type="button"
            id={addId}
            size="sm"
            variant="ghost"
            onClick={() => {
              setEditing("new");
              setForm(BLANK_REL);
              setError(null);
            }}
          >
            <Icon name="add" /> Add one
          </Button>
        )
      }
    >
      {outgoing.length === 0 && incoming.length === 0 && editing !== "new" && (
        <p className="muted">No relationships yet.</p>
      )}
      {outgoing.length > 0 && (
        <ul className="ed-rels">
          {outgoing.map((rel) =>
            editing === rel.id ? (
              <li key={rel.id}>
                <RelationshipForm {...formProps} submitLabel="Save" />
              </li>
            ) : (
              <li key={rel.id} className="ed-rels__row">
                <span>
                  <span className="faint">{rel.relation_label}</span> {rel.to_entry_title}
                </span>
                <span className="row-wrap">
                  <Button
                    type="button"
                    id={`${uid}-edit-${rel.id}`}
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setEditing(rel.id);
                      setForm({
                        to_entry_id: rel.to_entry_id,
                        relation_label: rel.relation_label,
                        inverse_label: rel.inverse_label ?? "",
                      });
                      setError(null);
                    }}
                  >
                    Edit
                  </Button>
                  <Button type="button" size="sm" variant="ghost" data-rowact="delete" onClick={(e) => setAsking({ rel, button: e.currentTarget })}>
                    Delete
                  </Button>
                </span>
              </li>
            ),
          )}
        </ul>
      )}
      {editing === "new" && <RelationshipForm {...formProps} submitLabel="Add the relationship" />}
      {incoming.length > 0 && (
        <>
          <h3 className="ed-rels__in">From other pages</h3>
          <ul className="ed-rels">
            {incoming.map((rel) => (
              <li key={`in-${rel.id}`} className="ed-rels__row">
                <span>
                  <span className="faint">{rel.inverse_label || rel.relation_label}</span> {rel.from_entry_title}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {error && !editing && <InlineError>{error}</InlineError>}
      <Modal
        open={asking !== null}
        onClose={() => setAsking(null)}
        title="Delete this relationship?"
        tier="confirm"
        consequence={asking ? `“${asking.rel.relation_label} ${asking.rel.to_entry_title}” goes for good, from both pages.` : ""}
        confirmLabel="Delete it"
        confirmVariant="danger"
        onConfirm={remove}
      />
    </Section>
  );
}
