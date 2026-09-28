/**
 * Editor — the wiki's editor, and a new page (WIKI-7, WIKI-8, lane 8 PR P3,
 * #734). `/campaigns/:id/wiki/new` and `/campaigns/:id/wiki/:entryId/edit`.
 *
 * **The one rule this file exists to get right (IS-049's other half, and the
 * whole reason PR 3 is not just "a bigger textarea"):** a save is never built
 * from more than the writer's own view.
 *
 * On load, the buffer this component edits is `entry.text` —
 * `GET /lore/:id`'s rendered body **for this reader**
 * (`wiki_text.render_for`, PR 1). A player's `text` already has every GM
 * block and every `:::for` block that doesn't name her removed, without a
 * trace. On save, this component sends that same buffer back, edited,
 * verbatim, as `text` — it never re-adds a marker, never reaches for a block
 * it did not receive, and never has the raw stored body in memory to build
 * one from even by accident (`GET /lore/:id` never sends it to anyone but a
 * GM, and this page never asks for it). The server's `wiki_text.merge_edit`
 * (`PATCH /lore/:id`) is what puts the hidden blocks back, each after the
 * visible line it followed; this component's only job is to not try to do
 * that itself. See `Editor.test.jsx` for the contract this enforces: the
 * saved payload is deep-equal to "what GET returned, with the edit applied",
 * for a GM and for a player, and the two are asserted to differ (so the test
 * cannot pass by accident on an unfiltered fixture).
 *
 * **Autosave** (IS-047): a second after typing stops, the same way the prep
 * sheet saves itself (D40) — no Save button, `SaveState` in the header says
 * where the document stands, and a failure keeps the text in the editor and
 * in this tab's `localStorage` backup (`draftKey`), read back on the next
 * mount of this same page if the server's copy is not newer.
 *
 * **Conflict** (IS-049): `base_version_id` is the version this edit started
 * from; a mismatch is a 409 carrying the page as it now is, for this reader.
 * "She sees both and chooses" — `Keep mine` re-saves over the new version
 * (still merged, never a raw overwrite: the server intersects the writer's
 * rights all over again); `Use the other version's` discards this tab's
 * edit and loads the other one.
 *
 * **D72** (name clash): creating or renaming to a name another page already
 * has is a 409 of its own shape (`body.clash`, not `body.current`); this
 * page offers the server's suggested qualified names as a one-click choice.
 *
 * **Folded in from the old edit page** (this PR): "Who plays them"
 * (`OwnerManager`) and outgoing/incoming relationships (`RelationshipManager`)
 * — both write straight through their own pre-lane-8 endpoints, unchanged.
 *
 * **Not built here, and said so rather than half-built:**
 * - Per-section save (`PATCH … {section, text}`, IS-048) has a server
 *   (`GET /lore/:id/sections/:index`) but no dedicated control on this page;
 *   the whole-page textarea is the only surface. A phone edits the whole
 *   page, same as desktop, until a follow-up wires the per-heading view.
 * - Pasting a picture from a document (Word/Docs HTML) is not converted —
 *   a native `<textarea>` only ever receives a paste as plain text, which is
 *   the drawing's fallback already and needs no code here. Pasting an actual
 *   image file (a screenshot) *is* wired: it uploads and inserts a Markdown
 *   image link, but only once the page exists (an unsaved new page has
 *   nowhere to attach it — paste an image after the first save).
 * - `:::party Name` (a named party, not the main one) is not offered by the
 *   ◐ picker; it inserts the main party's `:::party` only. A GM can still
 *   type the named form by hand — `check_writable` accepts it.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
  AudienceControl,
  Banner,
  Busy,
  Button,
  Doc,
  Field,
  Icon,
  InlineError,
  SaveState,
  Section,
  Select,
  toWire,
  useLeaveGuard,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { useRoster } from "../discussions/useTalk.js";
import {
  createLoreEntry,
  createRelationship,
  deleteRelationship,
  fetchLoreEntries,
  fetchLoreEntry,
  fetchLoreOwners,
  fetchMembers,
  fetchWikiTemplates,
  replaceLoreOwners,
  updateLoreEntry,
  updateRelationship,
  uploadLoreImage,
} from "../../api/campaigns.js";
import { ENTRY_TYPES, ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import "./Editor.css";

const DEBOUNCE = 1200;

function makeId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `tmp-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/* ── The audience picker turned into a ``:::`` marker (WIKI-7/8) ─────────── */

/**
 * The header line a chosen audience opens a block with, matching
 * `wiki_text.header_for`'s shape exactly (``:::for`` names characters, then
 * ``@player``, comma-joined). ``table``/``mine`` name no block: this picker
 * offers only `gm`, `party` and `chosen`.
 */
export function markerFor(audience) {
  if (!audience) return null;
  if (audience.kind === "gm") return ":::gm";
  if (audience.kind === "party") return ":::party";
  if (audience.kind === "chosen") {
    const people = audience.people ?? [];
    if (!people.length) return null;
    const names =
      audience.by === "characters"
        ? people.map((p) => p.name)
        : people.map((p) => `@${p.name}`);
    return `:::for ${names.join(", ")}`;
  }
  return null;
}

/* ── Format toolbar (bold/italic/heading/lists/link/table), + ◐ ──────────── */

function ToolbarButton({ title, onClick, children }) {
  return (
    <Button type="button" variant="ghost" size="sm" title={title} onClick={onClick}>
      {children}
    </Button>
  );
}

function EditorToolbar({ textareaRef, value, onChange, roster, isGm }) {
  const [audOpen, setAudOpen] = useState(false);
  const [audValue, setAudValue] = useState({ kind: "gm", people: [], by: "players", gms: roster?.gms ?? [] });

  function wrap(before, after = before, placeholder = "") {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const selected = value.slice(start, end) || placeholder;
    const next = value.slice(0, start) + before + selected + after + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + before.length, start + before.length + selected.length);
    });
  }

  function insertAtLineStart(prefix) {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const lineStart = value.lastIndexOf("\n", start - 1) + 1;
    const next = value.slice(0, lineStart) + prefix + value.slice(lineStart);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + prefix.length, start + prefix.length);
    });
  }

  function insertBlock(text) {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const needsNewline = start > 0 && value[start - 1] !== "\n";
    const insertion = (needsNewline ? "\n" : "") + text + "\n";
    const next = value.slice(0, start) + insertion + value.slice(start);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      const pos = start + insertion.length;
      el.setSelectionRange(pos, pos);
    });
  }

  function insertLink() {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const text = value.slice(start, end) || "link text";
    const next = value.slice(0, start) + `[${text}](https://)` + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      const urlStart = start + text.length + 3;
      el.setSelectionRange(urlStart, urlStart + "https://".length);
    });
  }

  function insertBlockAudience(audience) {
    setAudOpen(false);
    const marker = markerFor(audience);
    if (!marker) return;
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const selected = value.slice(start, end);
    const body = `${marker}\n${selected}\n:::`;
    const needsNewline = start > 0 && value[start - 1] !== "\n";
    const insertion = (needsNewline ? "\n" : "") + body + "\n";
    const next = value.slice(0, start) + insertion + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => el.focus());
  }

  return (
    <div className="ed-toolbar" role="toolbar" aria-label="Formatting">
      <ToolbarButton title="Bold" onClick={() => wrap("**", "**", "bold text")}>
        <strong>B</strong>
      </ToolbarButton>
      <ToolbarButton title="Italic" onClick={() => wrap("_", "_", "italic text")}>
        <em>I</em>
      </ToolbarButton>
      <ToolbarButton title="Strikethrough" onClick={() => wrap("~~", "~~", "struck text")}>
        <s>S</s>
      </ToolbarButton>
      <ToolbarButton title="Heading" onClick={() => insertAtLineStart("## ")}>
        H
      </ToolbarButton>
      <ToolbarButton title="Bullet list" onClick={() => insertAtLineStart("- ")}>
        • List
      </ToolbarButton>
      <ToolbarButton title="Numbered list" onClick={() => insertAtLineStart("1. ")}>
        1. List
      </ToolbarButton>
      <ToolbarButton title="Link" onClick={insertLink}>
        Link
      </ToolbarButton>
      <ToolbarButton
        title="Table"
        onClick={() => insertBlock("| Column 1 | Column 2 |\n| --- | --- |\n| Cell | Cell |")}
      >
        Table
      </ToolbarButton>
      <span className="anchor ed-toolbar__aud">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          title="Who can see this block"
          aria-haspopup="dialog"
          aria-expanded={audOpen}
          onClick={() => setAudOpen((v) => !v)}
        >
          ◐ Block for…
        </Button>
        {audOpen && (
          <AudienceControl
            open={audOpen}
            onOpen={() => setAudOpen(true)}
            onClose={() => setAudOpen(false)}
            value={audValue}
            onChange={setAudValue}
            onDone={insertBlockAudience}
            roster={roster}
            gm={isGm}
            use="article"
            options={isGm ? ["gm", "party", "chosen"] : ["party", "chosen"]}
            label="Who can see this block"
          />
        )}
      </span>
    </div>
  );
}

/* ── "Who plays them" (owners) ────────────────────────────────────────────── */

function OwnerManager({ members, owners, onChange, saving, error }) {
  const [selectedUserId, setSelectedUserId] = useState("");
  const [selectedRole, setSelectedRole] = useState("secondary");
  const memberOptions = members.filter((m) => m.role !== "gm");
  const assignedIds = new Set(owners.map((o) => o.user_id));

  function handleAdd() {
    if (!selectedUserId || assignedIds.has(selectedUserId)) return;
    const member = memberOptions.find((m) => m.user_id === selectedUserId);
    if (!member) return;
    onChange([...owners, { user_id: member.user_id, display_name: member.display_name, owner_role: selectedRole }]);
    setSelectedUserId("");
    setSelectedRole("secondary");
  }

  return (
    <Section title="Who plays them">
      <p className="faint">Primary owners can read the page's private notes. Secondary owners can also edit it.</p>
      {owners.length > 0 ? (
        <ul className="ed-owners">
          {owners.map((owner) => (
            <li key={owner.user_id} className="ed-owners__row">
              <span>{owner.display_name}</span>
              <Select
                label="Role"
                className="sr-only-label"
                value={owner.owner_role}
                disabled={saving}
                onChange={(e) =>
                  onChange(owners.map((o) => (o.user_id === owner.user_id ? { ...o, owner_role: e.target.value } : o)))
                }
                options={[
                  { value: "primary", label: "Primary" },
                  { value: "secondary", label: "Secondary" },
                ]}
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={saving}
                onClick={() => onChange(owners.filter((o) => o.user_id !== owner.user_id))}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="faint">Nobody explicitly owns this page.</p>
      )}
      <div className="ed-owners__add">
        <Select
          label="Add a member"
          value={selectedUserId}
          disabled={saving}
          onChange={(e) => setSelectedUserId(e.target.value)}
          options={[
            { value: "", label: "Choose…" },
            ...memberOptions.filter((m) => !assignedIds.has(m.user_id)).map((m) => ({ value: m.user_id, label: m.display_name })),
          ]}
        />
        <Select
          label="As"
          value={selectedRole}
          disabled={saving}
          onChange={(e) => setSelectedRole(e.target.value)}
          options={[
            { value: "secondary", label: "Secondary" },
            { value: "primary", label: "Primary" },
          ]}
        />
        <Button type="button" onClick={handleAdd} disabled={saving || !selectedUserId}>
          Add
        </Button>
      </div>
      {error && <InlineError>{error}</InlineError>}
    </Section>
  );
}

/* ── Relationships ─────────────────────────────────────────────────────────── */

const BLANK_REL_FORM = { to_entry_id: "", relation_label: "", inverse_label: "" };

function RelationshipManager({ entryId, campaignId, relationships, entries, canEdit, onChanged }) {
  const [editing, setEditing] = useState(null); // "new" | relationship id | null
  const [form, setForm] = useState(BLANK_REL_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const outgoing = relationships.filter((r) => r.from_entry_id === entryId);
  const incoming = relationships.filter((r) => r.to_entry_id === entryId);
  const targets = entries.filter((e) => e.id !== entryId).sort((a, b) => a.title.localeCompare(b.title));

  const startEdit = (rel) => {
    setEditing(rel.id);
    setForm({ to_entry_id: rel.to_entry_id, relation_label: rel.relation_label, inverse_label: rel.inverse_label ?? "" });
  };
  const startAdd = () => {
    setEditing("new");
    setForm(BLANK_REL_FORM);
  };
  const cancel = () => {
    setEditing(null);
    setError(null);
  };

  const submit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      if (editing === "new") {
        await createRelationship(campaignId, { from_entry_id: entryId, ...form });
      } else {
        await updateRelationship(campaignId, editing, form);
      }
      setEditing(null);
      onChanged();
    } catch (err) {
      setError(err.message ?? "That didn't save.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (rel) => {
    await deleteRelationship(campaignId, rel.id);
    onChanged();
  };

  return (
    <Section title="Relationships">
      {canEdit && !editing && (
        <Button type="button" variant="ghost" size="sm" onClick={startAdd}>
          <Icon name="add" /> Add a relationship
        </Button>
      )}
      <ul className="ed-rels">
        {outgoing.map((rel) => (
          <li key={rel.id} className="ed-rels__row">
            {editing === rel.id ? (
              <form onSubmit={submit} className="ed-rels__form">
                <Select
                  label="Points at"
                  value={form.to_entry_id}
                  onChange={(e) => setForm({ ...form, to_entry_id: e.target.value })}
                  options={[{ value: "", label: "Choose…" }, ...targets.map((t) => ({ value: t.id, label: t.title }))]}
                  required
                />
                <Field
                  label="Label"
                  value={form.relation_label}
                  onChange={(e) => setForm({ ...form, relation_label: e.target.value })}
                  placeholder="member of"
                  required
                />
                <Field
                  label="Inverse label"
                  value={form.inverse_label}
                  onChange={(e) => setForm({ ...form, inverse_label: e.target.value })}
                  placeholder="has member"
                />
                {error && <InlineError>{error}</InlineError>}
                <div className="row-wrap">
                  <Button type="button" variant="ghost" onClick={cancel}>
                    Cancel
                  </Button>
                  <Button type="submit" variant="primary" busy={saving}>
                    Save
                  </Button>
                </div>
              </form>
            ) : (
              <>
                <span>
                  <span className="faint">{rel.relation_label}:</span> {rel.to_entry_title}
                </span>
                {canEdit && (
                  <span className="row-wrap">
                    <Button type="button" variant="ghost" size="sm" onClick={() => startEdit(rel)}>
                      Edit
                    </Button>
                    <Button type="button" variant="ghost" size="sm" onClick={() => remove(rel)}>
                      Delete
                    </Button>
                  </span>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {editing === "new" && (
        <form onSubmit={submit} className="ed-rels__form">
          <Select
            label="Points at"
            value={form.to_entry_id}
            onChange={(e) => setForm({ ...form, to_entry_id: e.target.value })}
            options={[{ value: "", label: "Choose…" }, ...targets.map((t) => ({ value: t.id, label: t.title }))]}
            required
          />
          <Field
            label="Label"
            value={form.relation_label}
            onChange={(e) => setForm({ ...form, relation_label: e.target.value })}
            placeholder="member of"
            required
          />
          <Field
            label="Inverse label"
            value={form.inverse_label}
            onChange={(e) => setForm({ ...form, inverse_label: e.target.value })}
            placeholder="has member"
          />
          {error && <InlineError>{error}</InlineError>}
          <div className="row-wrap">
            <Button type="button" variant="ghost" onClick={cancel}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" busy={saving}>
              Add relationship
            </Button>
          </div>
        </form>
      )}
      {incoming.length > 0 && (
        <>
          <h3 className="faint">Incoming</h3>
          <ul className="ed-rels">
            {incoming.map((rel) => (
              <li key={`in-${rel.id}`}>
                <span className="faint">{rel.inverse_label || `← ${rel.relation_label}`}:</span> {rel.from_entry_title}
              </li>
            ))}
          </ul>
        </>
      )}
    </Section>
  );
}

/* ── Facts and Timeline, each row with "Who sees it" (IS-046's tables) ───── */

function blankFact() {
  return { id: makeId(), label: "", value: "", audience: { kind: "table" } };
}
function blankEvent() {
  return { id: makeId(), title: "", details: "", audience: { kind: "table" } };
}

function FactsTable({ title, rows, onChange, fields, roster, isGm, use }) {
  const set = (id, patch) => onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  const remove = (id) => onChange(rows.filter((r) => r.id !== id));
  return (
    <Section title={title}>
      <ul className="ed-facts">
        {rows.map((row) => (
          <li key={row.id} className="ed-facts__row">
            {fields.map((f) => (
              <Field
                key={f.key}
                label={f.label}
                className="sr-only-label"
                placeholder={f.label}
                value={row[f.key] ?? ""}
                onChange={(e) => set(row.id, { [f.key]: e.target.value })}
              />
            ))}
            <AudienceControl
              value={row.audience}
              onChange={(a) => set(row.id, { audience: a })}
              roster={roster}
              gm={isGm}
              use={use}
              label="Who sees it"
            />
            <Button type="button" variant="ghost" size="sm" onClick={() => remove(row.id)}>
              Remove
            </Button>
          </li>
        ))}
      </ul>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={() => onChange([...rows, use === "article" && title === "Timeline" ? blankEvent() : blankFact()])}
      >
        <Icon name="add" /> Add a row
      </Button>
    </Section>
  );
}

/* ── The page itself ──────────────────────────────────────────────────────── */

/** Facts/timeline rows for the wire: each row's read-shape `audience`
 * (the picker's own value, extra fields and all) reduced to what the server
 * accepts. */
function onWire(rows) {
  return (rows ?? []).map((r) => ({ ...r, audience: r.audience ? toWire(r.audience) : undefined }));
}

function draftKey(campaignId, entryId) {
  return `qb:wiki-draft:${campaignId}:${entryId ?? "new"}`;
}

export default function Editor() {
  const { id: campaignId, entryId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const me = user?.id ?? null;
  const { gm: isGm } = useIsGm(campaignId);
  const roster = useRoster(campaignId, me);
  const isNew = !entryId;

  const [status, setStatus] = useState("loading"); // loading | ready | failed
  const [error, setError] = useState(null);
  const [entry, setEntry] = useState(null); // the last-loaded server entry, for diffing/version_id
  const [members, setMembers] = useState([]);
  const [entries, setEntries] = useState([]);
  const [owners, setOwners] = useState([]);
  const [relationships, setRelationships] = useState([]);
  const [templates, setTemplates] = useState(null);

  const [entryType, setEntryType] = useState("npc");
  const [title, setTitle] = useState("");
  const [pronouns, setPronouns] = useState("");
  const [text, setText] = useState("");
  const [sidebarFields, setSidebarFields] = useState([]);
  const [timelineEvents, setTimelineEvents] = useState([]);
  const [audience, setAudience] = useState(null);
  const [rewriteLinks, setRewriteLinks] = useState(true);

  const [saveState, setSaveState] = useState("saved"); // saving | saved | failed | conflict
  const [savedAt, setSavedAt] = useState(null);
  const [conflict, setConflict] = useState(null); // {current, mine}
  const [nameClash, setNameClash] = useState(null);
  const [creating, setCreating] = useState(false);
  const [restoreOffer, setRestoreOffer] = useState(null);

  const textareaRef = useRef(null);
  const dirtyRef = useRef(false);

  /* ── Load ──────────────────────────────────────────────────────────────── */

  const load = useCallback(async () => {
    setStatus("loading");
    setError(null);
    try {
      const [memberList, entriesPage] = await Promise.all([
        fetchMembers(campaignId),
        fetchLoreEntries(campaignId),
      ]);
      setMembers(memberList);
      setEntries(entriesPage ?? []);
      if (isNew) {
        setEntry(null);
        setStatus("ready");
        return;
      }
      const data = await fetchLoreEntry(campaignId, entryId);
      const e = data.entry;
      setEntry(e);
      setEntryType(e.entry_type);
      setTitle(e.title);
      setPronouns(e.pronouns ?? "");
      setText(e.text ?? "");
      setSidebarFields(e.sidebar_fields ?? []);
      setTimelineEvents(e.timeline_events ?? []);
      setAudience(e.audience ?? { kind: "table" });
      setRelationships(data.relationships ?? []);
      if (e.can_edit) {
        try {
          setOwners(await fetchLoreOwners(campaignId, entryId));
        } catch {
          setOwners([]);
        }
      }
      // The backup left on this device (IS-047): only offered when it looks
      // like an edit that never made it to the server — the same version the
      // page just loaded, and different text.
      try {
        const raw = localStorage.getItem(draftKey(campaignId, entryId));
        const saved = raw ? JSON.parse(raw) : null;
        if (saved && saved.baseVersionId === e.version_id && saved.text !== e.text) {
          setRestoreOffer(saved);
        } else if (saved) {
          localStorage.removeItem(draftKey(campaignId, entryId));
        }
      } catch {
        /* a corrupt backup is simply ignored */
      }
      setSavedAt(new Date(e.updated_at));
      setStatus("ready");
      dirtyRef.current = false;
    } catch (err) {
      setError(err);
      setStatus("failed");
    }
  }, [campaignId, entryId, isNew]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!isNew) return;
    fetchWikiTemplates(campaignId)
      .then(setTemplates)
      .catch(() => setTemplates([]));
  }, [campaignId, isNew]);

  // A brand-new page starts from its kind's template — only while the writer
  // has not yet typed anything of their own, so picking a kind twice never
  // clobbers what they wrote.
  useEffect(() => {
    if (!isNew || !templates || text) return;
    const t = templates.find((x) => x.entry_type === entryType);
    if (t?.text) setText(t.text);
  }, [isNew, templates, entryType, text]);

  /* ── Autosave (existing pages only; a new page is created once, by hand) ── */

  const dirtyKey = isNew
    ? ""
    : JSON.stringify([title, pronouns, text, sidebarFields, timelineEvents]);

  const doSave = useCallback(
    async (forceVersion, extra) => {
      if (isNew || !entry) return;
      setSaveState("saving");
      try {
        const payload = {
          title,
          pronouns,
          text,
          sidebar_fields: onWire(sidebarFields),
          timeline_events: onWire(timelineEvents),
          base_version_id: forceVersion ?? entry.version_id,
          ...extra,
        };
        if (entryType !== entry.entry_type) payload.entry_type = entryType;
        if (isGm && audience) payload.audience = toWire(audience);
        if (title !== entry.title && !("rewrite_links" in payload)) payload.rewrite_links = rewriteLinks;
        const updated = await updateLoreEntry(campaignId, entryId, payload);
        setEntry(updated);
        setSaveState("saved");
        setSavedAt(new Date());
        setConflict(null);
        setNameClash(null);
        dirtyRef.current = false;
        localStorage.removeItem(draftKey(campaignId, entryId));
      } catch (err) {
        if (err.status === 409 && err.body?.clash) {
          setNameClash(err.body.clash);
          setSaveState("failed");
          return;
        }
        if (err.status === 409) {
          setConflict({ current: err.body?.current ?? null, mine: text });
          setSaveState("conflict");
          return;
        }
        setSaveState("failed");
      }
    },
    [isNew, entry, title, pronouns, text, sidebarFields, timelineEvents, entryType, isGm, audience, rewriteLinks, campaignId, entryId],
  );

  useEffect(() => {
    if (isNew || status !== "ready" || !dirtyKey) return undefined;
    dirtyRef.current = true;
    // The device backup: written on every keystroke's settle, read back only
    // if the server never got it (see `load`).
    try {
      localStorage.setItem(
        draftKey(campaignId, entryId),
        JSON.stringify({ text, title, pronouns, baseVersionId: entry?.version_id, at: Date.now() }),
      );
    } catch {
      /* storage full or unavailable: the tab still holds the text */
    }
    if (saveState === "conflict") return undefined;
    const timer = setTimeout(() => doSave(), DEBOUNCE);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dirtyKey, status]);

  useLeaveGuard(saveState === "failed" || saveState === "conflict", "this page");

  /* ── Conflict resolution ──────────────────────────────────────────────── */

  const keepMine = () => {
    const theirVersion = conflict?.current?.version_id;
    setConflict(null);
    doSave(theirVersion);
  };
  const useTheirs = () => {
    const current = conflict?.current;
    setConflict(null);
    if (!current) {
      // Deleted, or gone out of this reader's audience while editing.
      navigate(`/campaigns/${campaignId}/wiki`);
      return;
    }
    setEntry(current);
    setTitle(current.title);
    setPronouns(current.pronouns ?? "");
    setText(current.text ?? "");
    setSidebarFields(current.sidebar_fields ?? []);
    setTimelineEvents(current.timeline_events ?? []);
    setSaveState("saved");
    dirtyRef.current = false;
  };

  /* ── Create ────────────────────────────────────────────────────────────── */

  const submitNew = async (e) => {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      const payload = {
        entry_type: entryType,
        title,
        pronouns,
        body: text,
        sidebar_fields: onWire(sidebarFields),
        timeline_events: onWire(timelineEvents),
      };
      // `audience` (who sees the whole page) is the GM's alone to set on
      // create (the server 403s a player who sends one at all).
      if (isGm && audience) payload.audience = toWire(audience);
      const created = await createLoreEntry(campaignId, payload);
      if (created?.suggested) {
        navigate(`/campaigns/${campaignId}/wiki/proposals`);
        return;
      }
      navigate(`/campaigns/${campaignId}/wiki/${created.id}`);
    } catch (err) {
      if (err.status === 409 && err.body?.clash) {
        setNameClash(err.body.clash);
      } else {
        setError(err);
      }
    } finally {
      setCreating(false);
    }
  };

  const applyNameClash = (choice) => {
    setNameClash(null);
    if (isNew) {
      setCreating(true);
      createLoreEntry(campaignId, {
        entry_type: entryType,
        title,
        pronouns,
        body: text,
        name_clash: choice,
      })
        .then((created) => navigate(`/campaigns/${campaignId}/wiki/${created.id}`))
        .catch(setError)
        .finally(() => setCreating(false));
    } else {
      // The same retry `doSave` would have made, with the writer's choice
      // added: one request, not the save-then-rename race two would be.
      doSave(undefined, { name_clash: choice });
    }
  };

  /* ── Render ────────────────────────────────────────────────────────────── */

  if (status === "loading") {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Loading the editor…</Busy>
      </Doc>
    );
  }

  if (status === "failed") {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Banner kind="warn" title="This didn't load" actions={<Button onClick={load}>Try again</Button>}>
          {error?.status === 403 ? "This page isn't shared with you." : "Nothing has changed."}
        </Banner>
      </Doc>
    );
  }

  const canEdit = isNew || entry?.can_edit;
  if (!canEdit) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title="You can't edit this page">
        <p className="muted">Ask a GM, or use Suggest if this campaign has it on.</p>
      </Doc>
    );
  }

  return (
    <Doc
      className="qb qb-wiki ed"
      label={WIKI}
      title={isNew ? "New page" : `Editing ${entry?.title ?? ""}`}
      meta={!isNew && <SaveState state={saveState} at={savedAt} />}
    >
      {restoreOffer && (
        <Banner
          kind="info"
          title="You had an unsaved change to this page on this device"
          actions={
            <>
              <Button
                size="sm"
                onClick={() => {
                  setText(restoreOffer.text);
                  setTitle(restoreOffer.title);
                  setPronouns(restoreOffer.pronouns);
                  setRestoreOffer(null);
                }}
              >
                Restore it
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  localStorage.removeItem(draftKey(campaignId, entryId));
                  setRestoreOffer(null);
                }}
              >
                Discard it
              </Button>
            </>
          }
        >
          It never reached the server.
        </Banner>
      )}

      {saveState === "conflict" && conflict && (
        <Banner
          kind="warn"
          title={conflict.current ? "This page changed while you were editing" : "This page is gone"}
          actions={
            conflict.current ? (
              <>
                <Button size="sm" onClick={keepMine}>
                  Keep mine
                </Button>
                <Button size="sm" variant="ghost" onClick={useTheirs}>
                  Use the other version's
                </Button>
              </>
            ) : (
              <Button size="sm" onClick={useTheirs}>
                Back to the wiki
              </Button>
            )
          }
        >
          Your edits since then are still here, and not saved.
        </Banner>
      )}

      {nameClash && (
        <Banner
          kind="warn"
          title={`Another page is already called ${nameClash.title}`}
          actions={
            <Button size="sm" onClick={() => applyNameClash({ title: nameClash.suggested_title, other_title: nameClash.suggested_other_title })}>
              Call this one "{nameClash.suggested_title}"
            </Button>
          }
        >
          {nameClash.suggested_other_title
            ? `The other page becomes "${nameClash.suggested_other_title}".`
            : "You don't have rights to rename the other page, so only this one changes."}
        </Banner>
      )}

      {error && !nameClash && <InlineError>{error.message ?? "That didn't save."}</InlineError>}

      <form onSubmit={isNew ? submitNew : (e) => e.preventDefault()} className="ed-form">
        <div className="ed-head">
          <Select
            label="Kind"
            value={entryType}
            disabled={!isNew && !isGm}
            onChange={(e) => setEntryType(e.target.value)}
            options={ENTRY_TYPES.map((t) => ({ value: t, label: ENTRY_TYPE_LABELS[t] }))}
          />
          <Field label="Name" value={title} onChange={(e) => setTitle(e.target.value)} required />
          <Field label="Pronouns" value={pronouns} onChange={(e) => setPronouns(e.target.value)} />
          {isGm && !isNew && (
            <div className="ed-head__audience">
              <span className="faint">Who can see this page</span>
              <AudienceControl
                value={audience}
                onChange={setAudience}
                onDone={() => {
                  dirtyRef.current = true;
                  doSave();
                }}
                roster={roster}
                gm
                use="article"
                options={["table", "party", "gm", "chosen"]}
                label="Who can see this page"
              />
            </div>
          )}
        </div>

        {!isNew && title !== entry?.title && (
          <label className="ed-rewrite">
            <input type="checkbox" checked={rewriteLinks} onChange={(e) => setRewriteLinks(e.target.checked)} />{" "}
            Also update the pages that link to the old name
          </label>
        )}

        <div className="ed-body">
          <div className="ed-write">
            <EditorToolbar textareaRef={textareaRef} value={text} onChange={setText} roster={roster} isGm={isGm} />
            <label className="form__lab sr-only" htmlFor="ed-body-text">
              The page
            </label>
            <textarea
              id="ed-body-text"
              ref={textareaRef}
              className="field ed-textarea"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onPaste={async (e) => {
                if (!entryId) return; // nowhere to attach an image on an unsaved page
                const file = [...(e.clipboardData?.items ?? [])]
                  .filter((it) => it.kind === "file" && it.type.startsWith("image/"))
                  .map((it) => it.getAsFile())[0];
                if (!file) return;
                e.preventDefault();
                try {
                  const { image_url } = await uploadLoreImage(campaignId, entryId, file);
                  const el = textareaRef.current;
                  const pos = el?.selectionStart ?? text.length;
                  setText(text.slice(0, pos) + `![](${image_url})` + text.slice(pos));
                } catch {
                  setError({ message: "That picture was too big to paste." });
                }
              }}
              rows={20}
            />
          </div>
        </div>

        {/* Anyone who may edit this page may set its facts and timeline (the
            server's `allowed_fields` includes both for a player); only the
            audience a row may be given narrows by `isGm`, inside
            `AudienceControl` itself. */}
        <FactsTable
          title="Facts"
          rows={sidebarFields}
          onChange={setSidebarFields}
          fields={[
            { key: "label", label: "Label" },
            { key: "value", label: "Value" },
          ]}
          roster={roster}
          isGm={isGm}
          use="article"
        />
        <FactsTable
          title="Timeline"
          rows={timelineEvents}
          onChange={setTimelineEvents}
          fields={[
            { key: "title", label: "What happened" },
            { key: "details", label: "Details" },
          ]}
          roster={roster}
          isGm={isGm}
          use="article"
        />

        {isNew ? (
          <div className="ed-actions">
            <Button type="submit" variant="primary" busy={creating}>
              Create page
            </Button>
          </div>
        ) : (
          <>
            <OwnerManager members={members} owners={owners} saving={false} error={null} onChange={async (next) => {
              setOwners(next);
              try {
                await replaceLoreOwners(campaignId, entryId, {
                  owners: next.map((o) => ({ user_id: o.user_id, owner_role: o.owner_role })),
                });
              } catch (err) {
                setError(err);
              }
            }} />
            <RelationshipManager
              entryId={entryId}
              campaignId={campaignId}
              relationships={relationships}
              entries={entries}
              canEdit={Boolean(entry?.can_edit_relationships)}
              onChanged={load}
            />
          </>
        )}
      </form>
    </Doc>
  );
}
