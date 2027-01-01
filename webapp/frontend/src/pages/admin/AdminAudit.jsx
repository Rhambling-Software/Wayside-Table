/**
 * ADMIN-10 · Audit log (AD-134 to AD-141).
 *
 * Who did what, and when — filtered by names rather than the ids the legacy
 * page asked for (AD-134), grouped by "What happened" into the same
 * categories the server now groups by (`audit_service.CATEGORY_EVENT_PREFIXES`),
 * and a row's detail as labelled lines, with the stored record one click
 * further (AD-140). A row with no detail has no arrow: that is a state, not
 * a fault.
 *
 * **Departure (AD-139's description column).** The drawing writes a bespoke
 * sentence per row, computed from what changed ("Audio kept 90 days.", "Now
 * anyone on this server."). What the server actually carries is one
 * `description` string authored at the call site that logged the event —
 * true and specific to *that* event, but not reconstructed from `context`
 * here, since `context`'s shape is different for every event and guessing at
 * it from the client would be inventing meaning the server never promised.
 * This page shows that `description` verbatim in the last column instead.
 *
 * **Departure (D148.4, already true).** The drawing's "Priya · Signed in"
 * row is not built: sign-ins are not audited, and D148 settled that they
 * should not be, so there is nothing here to depart from — it simply never
 * appears.
 */

import { useEffect, useState } from "react";
import { Banner, Busy, Button, Field, Form, FormActions, KV, Section, Select, useAsync } from "../../ui/index.js";
import { fetchAuditLog } from "../../api/sessions.js";
import { dayEndIso, dayStartIso } from "../../utils/datetime.js";
import { AdminDoc } from "./AdminDoc.jsx";

const PAGE_SIZE = 50;

const CATEGORIES = [
  { value: "", label: "Anything" },
  { value: "accounts", label: "Accounts" },
  { value: "ai", label: "AI requests" },
  { value: "content", label: "Content packs and notices" },
  { value: "retention_and_backup", label: "Retention and backups" },
  { value: "settings", label: "Settings" },
];

/** Event prefix → the short, bold "What happened" (AD-139/AD-140). Longest
 *  matching prefix wins, so an exact event ("admin.backup.run_queued") can
 *  sit beside a coarser group ("admin.settings.") without the coarser one
 *  winning by accident. Anything unlisted falls back to a humanised guess
 *  from the event's own first segment, rather than showing nothing. */
const WHAT_HAPPENED = {
  "ai.request_failed": "AI request failed",
  "admin.role.": "Administrator changed",
  "admin.server_owner.": "Server ownership changed",
  "admin.about.": "About this server changed",
  "admin.member_search_scope.": "Setting changed",
  "admin.sign_ups.": "New accounts paused or allowed",
  "admin.settings.retention.": "Retention changed",
  "admin.settings.audio_retention.": "Retention changed",
  "admin.settings.backup.": "Backup settings changed",
  "admin.backup.run_queued": "Backup queued",
  "admin.backup.verified": "Backup checked",
  "admin.settings.notifications.test_email_sent": "Test email sent",
  "admin.settings.notifications.": "Email settings changed",
  "admin.settings.bot.": "AI/bot settings changed",
  "admin.bot_key.": "Bot key made",
  "admin.audio.restored": "Audio restored",
  "admin.audio.retry_queued": "Transcription retried",
  "admin.audio.reprocess_queued": "Recording processed again",
  "admin.audio.summary_queued": "New summary asked for",
  "admin.audio.stopped": "Processing stopped",
  "admin.audio.suggestions_queued": "Wiki suggestions asked for",
  "session.audio.retry_queued": "Transcription retried",
  "session.summary_from_transcript_queued": "New summary asked for",
  "admin.settings.lore_pipeline.": "Wiki pipeline changed",
  "admin.settings.summarisation.": "Summary mode changed",
  "admin.setup.": "Setup step recorded",
  "campaign.owner.": "Campaign handed on",
  "campaign.ownership.": "Campaign ownership changed",
  "campaign.member.": "Member changed",
  "campaign.analytics_share.": "Public analytics link changed",
  "campaign.archived": "Campaign archived",
  "campaign.trashed": "Campaign moved to the trash",
  "campaign.untrashed": "Campaign restored",
  "campaign.restored": "Campaign restored",
  "campaign.trash_purged": "Campaign purged",
  "campaign.invite.": "Invite changed",
  "campaign.join_": "Join request",
  "content_pack.": "Content pack changed",
  "content_notice.": "Content notice changed",
  "user.deleted": "Account deleted",
  "member.recordings_erased": "Recordings erased",
  "lore.": "Wiki entry changed",
  "session.": "Session changed",
  "retention.enforced": "Retention enforced",
  "audio.deletion_warned": "Deletion warning sent",
  "audio.orphans_reconciled": "Orphaned audio reconciled",
  "tasks.unstuck": "Stuck task cleared",
};

function whatHappened(event) {
  let best = null;
  for (const [prefix, label] of Object.entries(WHAT_HAPPENED)) {
    if (event === prefix || event.startsWith(prefix)) {
      if (!best || prefix.length > best[0].length) best = [prefix, label];
    }
  }
  if (best) return best[1];
  const [group] = event.split(".");
  const words = group.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function humanizeKey(key) {
  const s = key.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function formatValue(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function fmtWhen(iso) {
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

function AuditRow({ entry, open, onToggle }) {
  const hasContext = entry.context && Object.keys(entry.context).length > 0;
  const [showRaw, setShowRaw] = useState(false);
  return (
    <>
      <tr className={open ? "is-open" : ""}>
        <td className="atbl__date">
          {hasContext && (
            <button
              type="button"
              className="atbl__exp"
              aria-label={`Details for ${whatHappened(entry.event)}, ${fmtWhen(entry.created_at)}`}
              aria-expanded={open}
              onClick={onToggle}
            >
              <span aria-hidden="true">{open ? "▾" : "▸"}</span>
            </button>
          )}{" "}
          {fmtWhen(entry.created_at)}
        </td>
        <td className="atbl__nowrap">
          {entry.actor_id ? entry.actor_name : <span className="faint">{entry.actor_name}</span>}
        </td>
        <td>
          <b>{whatHappened(entry.event)}</b>
        </td>
        <td>{entry.target_label ?? ""}</td>
        <td>{entry.campaign_name ?? ""}</td>
        <td className="atbl__prose">{entry.description}</td>
      </tr>
      {open && hasContext && (
        <tr className="atbl__sub">
          <td colSpan={6}>
            <KV rows={Object.entries(entry.context).map(([k, v]) => [humanizeKey(k), formatValue(v)])} />
            <button type="button" className="linkish linkish--block" style={{ marginTop: "var(--sp-2)" }} onClick={() => setShowRaw((s) => !s)}>
              {showRaw ? "Hide the record as stored" : "The record as stored"}
            </button>
            {showRaw && (
              <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word", marginTop: "var(--sp-2)" }}>
                {JSON.stringify(entry.context, null, 2)}
              </pre>
            )}
          </td>
        </tr>
      )}
    </>
  );
}

export default function AdminAudit() {
  const [draft, setDraft] = useState({ category: "", actor: "", campaign: "", since: "", until: "" });
  const [applied, setApplied] = useState(draft);
  const [offset, setOffset] = useState(0);
  const [openId, setOpenId] = useState(null);

  const load = useAsync(fetchAuditLog);
  const { run } = load;

  useEffect(() => {
    run({
      limit: PAGE_SIZE,
      offset,
      category: applied.category || undefined,
      actor: applied.actor || undefined,
      campaign: applied.campaign || undefined,
      since: applied.since ? dayStartIso(applied.since) : undefined,
      until: applied.until ? dayEndIso(applied.until) : undefined,
    });
    // Only these — a fresh filter set always goes back to page 1 first, via
    // the form's own submit, which sets both together.
  }, [run, applied, offset]);

  const submit = () => {
    setOpenId(null);
    setOffset(0);
    setApplied(draft);
  };

  const entries = load.status === "done" ? load.result.entries : [];
  const total = load.status === "done" ? load.result.total : 0;

  return (
    <AdminDoc
      section="Audit log"
      lead="Who did what, and when. Changes to accounts, campaigns, content and this server are recorded here and nowhere else."
    >
      <Section first>
        <Form onSubmit={submit}>
          <Select
            label="What happened"
            value={draft.category}
            onChange={(e) => setDraft((f) => ({ ...f, category: e.target.value }))}
            options={CATEGORIES}
          />
          <Field
            label="Who"
            placeholder="Anyone, or a name"
            value={draft.actor}
            onChange={(e) => setDraft((f) => ({ ...f, actor: e.target.value }))}
          />
          <Field
            label="Campaign"
            placeholder="Any, or a name"
            value={draft.campaign}
            onChange={(e) => setDraft((f) => ({ ...f, campaign: e.target.value }))}
          />
          <Field
            label="From"
            type="date"
            value={draft.since}
            onChange={(e) => setDraft((f) => ({ ...f, since: e.target.value }))}
          />
          <Field
            label="To"
            type="date"
            value={draft.until}
            onChange={(e) => setDraft((f) => ({ ...f, until: e.target.value }))}
          />
          <FormActions>
            <Button type="submit" variant="primary">Show these</Button>
          </FormActions>
        </Form>
      </Section>
      <Section>
        {load.failed ? (
          <Banner kind="warn" title="Wayside Table couldn’t load the log" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
        ) : load.status !== "done" ? (
          <Busy>Loading the log…</Busy>
        ) : entries.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>Nothing matches these filters.</p>
        ) : (
          <>
            {/* A tab stop on the scrolling box is what lets a keyboard scroll it. */}
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
            <div className="tscroll" role="region" aria-label="The audit log" tabIndex={0}>
              <table className="atbl atbl--audit">
                <thead>
                  <tr>
                    <th className="atbl__date">When</th>
                    <th>Who</th>
                    <th>What happened</th>
                    <th>To</th>
                    <th>Campaign</th>
                    <th className="atbl__prose" />
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => (
                    <AuditRow
                      key={entry.id}
                      entry={entry}
                      open={openId === entry.id}
                      onToggle={() => setOpenId((id) => (id === entry.id ? null : entry.id))}
                    />
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pager">
              <span className="faint">
                {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total.toLocaleString()}
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((o) => o + PAGE_SIZE)}
              >
                Earlier
              </Button>
              <Button size="sm" variant="ghost" disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}>
                Later
              </Button>
            </div>
          </>
        )}
      </Section>
    </AdminDoc>
  );
}
