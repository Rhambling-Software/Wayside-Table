/**
 * ADMIN-13 · Content notices (API-017 to API-022).
 *
 * The server has had all of this since #555 and nothing has shown it: where a
 * rightsholder writes, each notice and its history, and acting on one —
 * turning a pack off, removing it, or removing just the records named, all or
 * nothing and audited (`notice_service.apply_actions`, `app/routers/
 * content_notices.py`). Today's only mechanism, before this page, was the
 * free-text reason on turning a pack off directly from Content packs; that
 * stays as it was (AD-151: the shared `PackRow` already shows a disabled
 * pack's `status_detail`, which names the notice when one drove it).
 *
 * **The five statuses, in the drawing's four words** (survey §2.10):
 * `received` and `reviewing` are both "Open", `actioned` is "Acted on",
 * `rejected` is "Dismissed", and `counter-noticed` is "Countered". The list
 * filters client-side by that mapping rather than the server's `status`
 * query, which narrows to exactly one stored value and cannot ask for two at
 * once — the notice count on one instance is never large enough for that to
 * cost anything.
 *
 * **Acting on a notice targets the pack(s) it names.** A notice's `targets`
 * carries `pack_ids` from whoever recorded it; this page offers "Act on
 * it…" only when at least one is present; a notice about nothing so precise
 * is turned into pack action from Content packs directly instead, the same
 * as before this page existed.
 */

import { Fragment, useMemo, useState } from "react";
import { Banner, Busy, Button, Chip, Choices, Field, Form, FormActions, FormTwo, InlineError, Modal, Section, Select, Textarea, Toggle, useAsync } from "../../ui/index.js";
import {
  actOnNotice,
  createNotice,
  fetchNoticeContact,
  fetchNotices,
  saveNoticeContact,
  updateNotice,
} from "../../api/contentNotices.js";
import { listPacks } from "../../api/contentPacks.js";
import { fetchAdministrators } from "../../api/auth.js";
import { todayInput } from "../../utils/datetime.js";
import { plainError, whyNot } from "../../utils/plainError.js";
import { UnsavedParts, useUnsavedPart } from "../../hooks/UnsavedParts.jsx";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";

const STATUS = {
  received: { label: "Open", kind: "warn" },
  reviewing: { label: "Open", kind: "warn" },
  actioned: { label: "Acted on", kind: "on" },
  rejected: { label: "Dismissed", kind: "default" },
  "counter-noticed": { label: "Countered", kind: "live" },
};

const FILTERS = [
  { key: "all", label: "All", statuses: null },
  { key: "open", label: "Open", statuses: ["received", "reviewing"] },
  { key: "acted", label: "Acted on", statuses: ["actioned"] },
  { key: "dismissed", label: "Dismissed", statuses: ["rejected"] },
  { key: "countered", label: "Countered", statuses: ["counter-noticed"] },
];

const STATUS_OPTIONS = [
  { value: "received", label: "Open (received)" },
  { value: "reviewing", label: "Open (looking at it)" },
  { value: "actioned", label: "Acted on" },
  { value: "rejected", label: "Dismissed" },
  { value: "counter-noticed", label: "Countered" },
];

function fmtDate(iso) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" }) : "";
}

/* ── Where they write to ─────────────────────────────────────────────────── */

function ContactForm({ contact }) {
  const [form, setForm] = useState(() => ({
    name: contact.name,
    email: contact.email,
    url: contact.url,
    postal_address: contact.postal_address,
    instructions: contact.instructions,
    published: contact.published,
  }));
  const [dirty, settle] = useUnsavedForm(form);
  useUnsavedPart(dirty, "where they write to");
  const save = useAsync(async (body) => {
    const updated = await saveNoticeContact(body);
    settle(form);
    return updated;
  });
  // "Saved" isn't true of a form edited since.
  const edited = () => save.status === "done" && save.reset();
  const set = (key) => (e) => {
    edited();
    setForm((f) => ({ ...f, [key]: e.target.value }));
  };

  return (
    <Form onSubmit={() => save.run(form)}>
      <Field label="Name" value={form.name} onChange={set("name")} placeholder="Who a notice should be addressed to" />
      <Field label="Email" type="email" value={form.email} onChange={set("email")} />
      <Field label="Web address" type="url" value={form.url} onChange={set("url")} placeholder="A page with a takedown form, if there is one" />
      <Textarea label="Postal address" value={form.postal_address} onChange={set("postal_address")} rows={2} />
      <Textarea label="Further instructions" value={form.instructions} onChange={set("instructions")} rows={2} />
      <Toggle
        label="Show it on Licenses & notices"
        hint="The public page anyone can read. Withdraw it and the page says to use the server’s own contact instead."
        checked={form.published}
        onChange={(v) => {
          edited();
          setForm((f) => ({ ...f, published: v }));
        }}
      />
      {save.status === "done" && <Banner kind="quiet" title="Saved">The public page reads this from now.</Banner>}
      {save.failed && <Banner kind="warn" title="Not saved">{whyNot(save.error, "save the contact")}</Banner>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>{save.busy ? "Saving…" : "Save"}</Button>
      </FormActions>
    </Form>
  );
}

/* ── Recording one ────────────────────────────────────────────────────────── */

const emptyNotice = () => ({
  reporter_name: "",
  reporter_organisation: "",
  reporter_contact: "",
  claim: "",
  about: "",
  received_at: todayInput(),
});

function RecordNoticeModal({ open, onClose, onRecorded }) {
  const [form, setForm] = useState(emptyNotice);
  const [dirty] = useUnsavedForm(form);
  useUnsavedPart(dirty, "the new notice");
  const save = useAsync(async () => {
    await createNotice({
      reporter_name: form.reporter_name.trim(),
      reporter_organisation: form.reporter_organisation.trim() || null,
      reporter_contact: form.reporter_contact.trim(),
      claim: form.claim.trim(),
      targets: { text: form.about.trim() },
      received_at: form.received_at ? `${form.received_at}T00:00:00` : null,
    });
    // Recorded: the next one starts empty. One that was closed keeps its words.
    setForm(emptyNotice());
    onRecorded();
  });
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const missing = [
    !form.reporter_name.trim() && "who it is from",
    !form.reporter_contact.trim() && "how they can be reached",
    !form.claim.trim() && "what they say",
  ].filter(Boolean);

  return (
    <Modal
      open={open}
      onClose={() => !save.busy && onClose()}
      tier="confirm"
      title="Record a notice"
      confirmLabel={save.busy ? "Recording…" : "Record it"}
      busy={save.busy}
      confirmWhy={missing.length ? `Fill in ${missing.join(", ")}.` : undefined}
      onConfirm={() => save.run()}
    >
      <Field label="From" value={form.reporter_name} onChange={set("reporter_name")} placeholder="A name" required />
      <Field
        label="Their organization"
        value={form.reporter_organisation}
        onChange={set("reporter_organisation")}
        placeholder="Optional"
      />
      <Field
        label="How they can be reached"
        value={form.reporter_contact}
        onChange={set("reporter_contact")}
        placeholder="An email address"
        required
      />
      <Textarea label="What they say" value={form.claim} onChange={set("claim")} rows={3} required />
      <Field label="About" value={form.about} onChange={set("about")} placeholder="A pack, or which records" />
      <Field label="Received" type="date" value={form.received_at} onChange={set("received_at")} />
      {save.failed && <InlineError>{plainError(save.error, "Wayside Table couldn’t record it. Nothing changed. Try again.")}</InlineError>}
    </Modal>
  );
}

/* ── Acting on one ────────────────────────────────────────────────────────── */

const ACT_OPS = [
  { value: "disable", title: "Turn the pack off", description: "It stops being found. It can be turned back on." },
  { value: "remove_records", title: "Remove the records named", description: "The rest of the pack stays in use. They are gone for good." },
  { value: "remove_pack", title: "Remove the pack", description: "Every record in it, for good." },
];

function ActOnModal({ notice, packNames, open, onClose, onDone }) {
  const packIds = notice?.targets?.pack_ids ?? [];
  const recordIds = notice?.targets?.record_ids ?? [];
  const [packId, setPackId] = useState(packIds[0] ?? "");
  const [op, setOp] = useState(recordIds.length ? "remove_records" : "disable");
  const act = useAsync(async () => {
    await actOnNotice(notice.id, [{ op, pack_id: packId, record_ids: op === "remove_records" ? recordIds : [] }]);
    onDone();
  });

  if (!notice) return null;
  const label = `Act on ${notice.id.slice(0, 8)}`;

  return (
    <Modal
      open={open}
      onClose={() => !act.busy && onClose()}
      tier="confirm"
      title={label}
      confirmLabel={op === "remove_pack" ? "Remove the pack" : op === "remove_records" ? `Remove ${recordIds.length || ""} records`.trim() : "Turn it off"}
      confirmVariant={op === "disable" ? "primary" : "danger"}
      busy={act.busy}
      onConfirm={() => act.run()}
    >
      {packIds.length > 1 && (
        <Select
          label="Which pack"
          value={packId}
          onChange={(e) => setPackId(e.target.value)}
          options={packIds.map((id) => ({ value: id, label: packNames[id] ?? id }))}
        />
      )}
      <Choices legend="Action" name="notice-action" options={ACT_OPS} value={op} onChange={setOp} />
      <p className="form__hint">
        All or nothing: if any part fails, nothing changes. It goes in the audit log with this notice’s number, and
        the pack’s GMs are told why.
      </p>
      {act.failed && <InlineError>{plainError(act.error, "Nothing was applied. Nothing changed; try again.")}</InlineError>}
    </Modal>
  );
}

/* ── One notice, expanded ─────────────────────────────────────────────────── */

function NoticeDetail({ notice, admins, packNames, onChanged, onAct }) {
  const [status, setStatus] = useState(notice.status);
  const [reviewerId, setReviewerId] = useState(notice.reviewer_id ?? "");
  const [notes, setNotes] = useState(notice.notes ?? "");
  const [counterBody, setCounterBody] = useState(notice.counter_notice?.body ?? "");
  const form = { status, reviewerId, notes, counterBody };
  const [dirty, settle] = useUnsavedForm(form);
  useUnsavedPart(dirty, "the notice");
  const save = useAsync(async () => {
    await updateNotice(notice.id, {
      status,
      notes: notes.trim() || null,
      reviewer_id: reviewerId || null,
      counter_notice: counterBody.trim()
        ? { body: counterBody.trim(), received_at: notice.counter_notice?.received_at ?? new Date().toISOString() }
        : null,
    });
    settle(form);
    onChanged();
  });
  const edit = (put) => (e) => {
    if (save.status === "done") save.reset();
    put(e.target.value);
  };

  const packIds = notice.targets?.pack_ids ?? [];
  const reviewer = admins.find((a) => a.id === notice.reviewer_id);
  const canAct = packIds.length > 0 && notice.status !== "actioned";

  return (
    <div className="notice-detail">
      <dl className="kv">
        <dt>Received</dt>
        <dd>{fmtDate(notice.received_at)}</dd>
        <dt>From</dt>
        <dd>
          {notice.reporter_name}
          {notice.reporter_organisation ? `, ${notice.reporter_organisation}` : ""} · {notice.reporter_contact}
        </dd>
        <dt>They say</dt>
        <dd>{notice.claim}</dd>
        <dt>About</dt>
        <dd>
          {packIds.length > 0 ? packIds.map((id) => packNames[id] ?? id).join(", ") : notice.targets?.text || <span className="faint">Not said</span>}
        </dd>
        <dt>Looking at it</dt>
        <dd>{reviewer ? reviewer.effective_display_name : <span className="faint">Nobody yet</span>}</dd>
      </dl>

      {notice.actions_taken?.length > 0 && (
        <>
          <h3 style={{ marginTop: "var(--sp-4)" }}>What has happened</h3>
          <ol className="nhist">
            {notice.actions_taken.map((a, i) => (
              <li key={i}>
                <b>{fmtDate(a.at)}</b> {a.op?.replace(/_/g, " ")}
                {a.pack_id ? ` — ${a.pack_name ?? packNames[a.pack_id] ?? a.pack_id}` : ""}
                {a.records_removed > 0 ? ` (${a.records_removed} records)` : ""}
              </li>
            ))}
          </ol>
        </>
      )}

      <Form onSubmit={() => save.run()} style={{ marginTop: "var(--sp-4)" }}>
        <FormTwo>
          <Select label="Where it stands" value={status} onChange={edit(setStatus)} options={STATUS_OPTIONS} />
          <Select
            label="Looking at it"
            value={reviewerId}
            onChange={edit(setReviewerId)}
            options={[{ value: "", label: "Nobody yet" }, ...admins.map((a) => ({ value: a.id, label: a.effective_display_name }))]}
          />
        </FormTwo>
        <Textarea label="A note" value={notes} onChange={edit(setNotes)} rows={2} />
        <Textarea
          label="Counter-notice"
          value={counterBody}
          onChange={edit(setCounterBody)}
          rows={2}
          placeholder="If the pack’s importer disputes it, what they said."
        />
        {save.status === "done" && <Banner kind="quiet" title="Saved" />}
        {save.failed && <InlineError>{plainError(save.error, "Not saved. Try again.")}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>{save.busy ? "Saving…" : "Save"}</Button>
          {canAct && (
            <Button type="button" variant="ghost" onClick={onAct}>
              Act on it…
            </Button>
          )}
        </FormActions>
        {packIds.length === 0 && notice.status !== "actioned" && (
          <p className="form__hint">No pack was named on this notice. Act on the pack directly from Content packs instead.</p>
        )}
      </Form>
    </div>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function AdminNotices() {
  return (
    <UnsavedParts>
      <NoticesPage />
    </UnsavedParts>
  );
}

function NoticesPage() {
  const contact = useAsync(fetchNoticeContact, { immediate: true });
  const list = useAsync(() => fetchNotices({}), { immediate: true });
  const packs = useAsync(() => listPacks({ scope: "instance" }), { immediate: true });
  const admins = useAsync(fetchAdministrators, { immediate: true });

  const [filter, setFilter] = useState("all");
  const [openId, setOpenId] = useState(null);
  const [recording, setRecording] = useState(false);
  const [acting, setActing] = useState(null); // a notice

  const packNames = useMemo(
    () => Object.fromEntries((packs.status === "done" ? packs.result : []).map((p) => [p.id, p.name])),
    [packs.status, packs.result],
  );
  const adminList = admins.status === "done" ? admins.result.filter((u) => u.is_admin) : [];

  const notices = list.status === "done" ? list.result : [];
  const bucket = FILTERS.find((f) => f.key === filter);
  const shown = bucket?.statuses ? notices.filter((n) => bucket.statuses.includes(n.status)) : notices;

  const reload = () => {
    list.retry();
  };

  return (
    <AdminDoc
      section="Content notices"
      lead="When someone says content here is theirs: what they claimed, what was done, and why."
    >
      <Section first title="Where they write to">
        {contact.failed ? (
          <InlineError onRetry={contact.retry}>Wayside Table couldn’t load this.</InlineError>
        ) : contact.status !== "done" ? (
          <Busy>Loading…</Busy>
        ) : (
          <ContactForm contact={contact.result} />
        )}
      </Section>

      <Section
        title="Notices"
        head={
          <Button variant="ghost" size="sm" onClick={() => setRecording(true)}>
            Record a notice
          </Button>
        }
      >
        <div className="row-wrap" style={{ marginBottom: "var(--sp-3)" }}>
          {FILTERS.map((f) => (
            <Button key={f.key} size="sm" variant={filter === f.key ? "primary" : "ghost"} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
              {f.label}
            </Button>
          ))}
        </div>

        {list.failed ? (
          <Banner kind="warn" title="Wayside Table couldn’t load the notices" actions={<Button size="sm" onClick={list.retry}>Try again</Button>} />
        ) : list.status !== "done" ? (
          <Busy>Loading…</Busy>
        ) : shown.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            {notices.length === 0 ? "No notices have been filed." : "Nothing matches this filter."}
          </p>
        ) : (
          <div className="tscroll" role="region" aria-label="Notices" tabIndex={0}>
            <table className="atbl">
              <thead>
                <tr>
                  <th className="atbl__nowrap">Notice</th>
                  <th className="atbl__nowrap">From</th>
                  <th>About</th>
                  <th className="atbl__nowrap">Where it stands</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((n) => {
                  const status = STATUS[n.status] ?? { label: n.status, kind: "default" };
                  const open = openId === n.id;
                  const packIds = n.targets?.pack_ids ?? [];
                  return (
                    <Fragment key={n.id}>
                      <tr>
                        <td className="atbl__nowrap">
                          <button type="button" className="linkish linkish--block" onClick={() => setOpenId(open ? null : n.id)} aria-expanded={open}>
                            {n.id.slice(0, 8)}
                          </button>
                        </td>
                        <td className="atbl__nowrap">{n.reporter_name}</td>
                        <td>
                          <b>{packIds.length > 0 ? packIds.map((id) => packNames[id] ?? id).join(", ") : n.targets?.text || "—"}</b>
                          <span className="atbl__sub2">{n.claim}</span>
                        </td>
                        <td className="atbl__nowrap">
                          <Chip kind={status.kind}>{status.label}</Chip>
                          <span className="atbl__sub2">Received {fmtDate(n.received_at)}</span>
                        </td>
                      </tr>
                      {open && (
                        <tr className="atbl__sub">
                          <td colSpan={4}>
                            <NoticeDetail
                              notice={n}
                              admins={adminList}
                              packNames={packNames}
                              onChanged={reload}
                              onAct={() => setActing(n)}
                            />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <RecordNoticeModal
        open={recording}
        onClose={() => setRecording(false)}
        onRecorded={() => {
          setRecording(false);
          reload();
        }}
      />
      <ActOnModal
        // A fresh instance per notice: `packId`/`op` seed from `notice` once,
        // at mount, the same rule `AdminUsers.jsx`'s per-target modals follow
        // — without a key tied to which notice is open, re-rendering the same
        // instance on a different notice would keep the first one's initial
        // state instead of seeding fresh.
        key={acting ? `act-${acting.id}` : "act-closed"}
        notice={acting}
        packNames={packNames}
        open={Boolean(acting)}
        onClose={() => setActing(null)}
        onDone={() => {
          setActing(null);
          reload();
        }}
      />
    </AdminDoc>
  );
}
