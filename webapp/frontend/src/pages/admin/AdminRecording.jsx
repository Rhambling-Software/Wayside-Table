/**
 * ADMIN-5/6 · Recording & retention (AD-077 to AD-088, IS-311).
 *
 * Two tabs on the legacy page — a policy on Data retention, and on Recordings
 * the number of days binned audio lasts — become one section (D8): they are
 * one setting seen from two sides. D24 splits each kind of record into a
 * **default** a campaign starts from and a **cap** no campaign may pass
 * (`IS-311`), and IS-311's own confirm — naming which campaigns a tighter cap
 * would newly catch — runs against `GET /admin/settings/retention/preview`
 * before every save, not just a save that visibly tightens something: the
 * endpoint's own diff already returns nothing when a proposed cap changes no
 * campaign's outcome, so asking every time costs nothing and never misses a
 * case where a *default* change moves a campaign's effective policy across
 * the existing cap.
 *
 * **D179 (A1).** Each choice now means what it says: the default choice bins
 * on approval, "Keeping it for" keeps audio a fixed number of days from
 * transcription whether or not anyone approves, and "Keeping it" keeps it
 * until somebody removes it — the server side of this (#834) already
 * shipped in lane 9's server PRs; this page only has to say it correctly.
 *
 * **D148 (A11.5).** The drawing's "The campaign's GM is told three days
 * before" comes off the bin's own field: nothing warns a GM before binned
 * audio goes for good, so the sentence would have promised something that
 * does not happen.
 *
 * **On disk now** names a session by its number, never its title: an
 * administrator sees no content here (D426). When its audio goes is
 * `audio_expires_at`, the date the nightly sweep itself acts on (#872). A
 * session that worked can be processed again, or given a new summary (#1396).
 */

import { useId, useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Chip,
  ChipButton,
  Choices,
  Field,
  Form,
  FormActions,
  Icon,
  Modal,
  Section,
  useAsync,
  useLeaveGuard,
} from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import {
  adminRestoreAudio,
  fetchAdminRecordings,
  fetchAudioRetention,
  fetchRetentionPolicy,
  previewRetentionCap,
  setAudioRetention,
  updateRetentionPolicy,
} from "../../api/sessions.js";
import { readNumbers } from "../../utils/readNumber.js";
import { whyNot } from "../../utils/plainError.js";
import { MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS } from "../../utils/retentionLimits.js";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";
import { ACTS, SupportDialog, sessionOf } from "./SupportDialog.jsx";

const AUDIO_DEFAULT_OPTIONS = [
  {
    value: "trash_after_approval",
    title: "Moving it to the trash once approved",
    description: "Stays until the GM approves the session’s summary. A limit in days still applies.",
  },
  {
    value: "retain_days",
    title: "Keeping it for",
    description: "A fixed number of days from when it is transcribed, whether or not anyone approves it.",
  },
  { value: "retain_indefinitely", title: "Keeping it", description: "Until somebody removes it." },
];

const TRANSCRIPT_DEFAULT_OPTIONS = [
  { value: "retain_indefinitely", title: "Keeping them", description: "Until somebody removes them." },
  {
    value: "retain_months",
    title: "Keeping them for",
    description: "A fixed number of months, then the nightly clean-up removes them.",
  },
];

const RECORDING_STATUS = {
  processing: { label: "Processing", kind: "warn" },
  ready: { label: "Ready", kind: "default" },
  failed: { label: "Failed", kind: "live" },
  trashed: { label: "In the trash", kind: "default" },
};

function fmtDay(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

/**
 * Whose setting a recording's retention is, said the way the drawing says it
 * ("as the campaign asks"). `cap` is a campaign whose own setting was longer
 * than the instance's cap, so the instance is the one asking.
 */
const ASKED_BY = {
  campaign: "as the campaign asks",
  instance: "as the instance asks",
  cap: "as the instance allows",
};

/**
 * What the audio row says about when the recording goes (ADMIN-6, #872). The
 * date is the server's `audio_expires_at` — the day the nightly sweep acts —
 * so the words never do their own arithmetic.
 */
export function keptLine(r) {
  const why = ASKED_BY[r.audio_retention_source];
  const until = fmtDay(r.audio_expires_at);
  if (r.audio_retention_mode === "trash_after_approval") {
    if (r.audio_processing_status !== "ready") return null;
    if (r.content_approved) return "Approved, so it goes to the trash at the next nightly clean-up.";
    // A date here is the instance's limit, which approval never coming doesn't move (D414).
    return until
      ? `Waiting to be approved. Goes to the trash on ${until} if nobody approves it.`
      : "Waiting to be approved.";
  }
  if (r.audio_retention_mode === "retain_indefinitely") {
    if (r.audio_processing_status === "processing") return null;
    return `Kept for good${why ? `, ${why}` : ""}.`;
  }
  return until ? `Wayside Table moves the audio to the trash on ${until}.` : null;
}

/** A number field paired with a "No limit" pill — D24's cap shape, for both
 *  the audio (days) and transcript (months) caps. */
function CapRow({ label, unit, mode, days, error, onMode, onDays, limitedMode, unlimitedMode }) {
  const auto = useId();
  const limited = mode === limitedMode;
  const bad = limited ? error : null;
  return (
    <div className="form__row">
      <span className="form__lab" id={auto}>{label}</span>
      <div className="row-wrap">
        <input
          className="field"
          type="number"
          min="1"
          style={{ maxWidth: "6rem" }}
          aria-labelledby={`${auto} ${auto}-u`}
          aria-invalid={bad ? true : undefined}
          aria-describedby={bad ? `${auto}-e` : undefined}
          disabled={!limited}
          value={limited ? days : ""}
          onChange={(e) => onDays(e.target.value)}
        />
        <span className="faint" id={`${auto}-u`}>{unit}</span>
        <ChipButton
          pressed={!limited}
          aria-describedby={auto}
          onClick={() => onMode(limited ? unlimitedMode : limitedMode)}
        >
          No limit
        </ChipButton>
      </div>
      {bad && (
        <span className="form__err" id={`${auto}-e`}>
          <Icon name="warning" /> {bad}
        </span>
      )}
    </div>
  );
}

// The least the nightly clean-up will wait, whatever is stored (#427).
const MIN_BIN_DAYS = 7;

function RetentionForm({ policy, trashDays }) {
  const [form, setForm] = useState(() => ({
    audio_mode: policy.audio_mode,
    audio_days: policy.audio_days,
    max_audio_mode: policy.max_audio_mode,
    max_audio_days: policy.max_audio_days ?? 180,
    transcript_mode: policy.transcript_mode,
    transcript_months: policy.transcript_months,
    max_transcript_mode: policy.max_transcript_mode,
    max_transcript_months: policy.max_transcript_months ?? 12,
    trash_days: trashDays,
  }));
  const [dirty, settle] = useUnsavedForm(form);
  useLeaveGuard(dirty, "Recording & retention");
  const [affected, setAffected] = useState(null);
  const preview = useAsync(previewRetentionCap);
  const save = useAsync(async ({ trash_days, ...numbers }) => {
    await Promise.all([
      updateRetentionPolicy({
        audio_mode: form.audio_mode,
        transcript_mode: form.transcript_mode,
        max_audio_mode: form.max_audio_mode,
        max_transcript_mode: form.max_transcript_mode,
        ...numbers,
      }),
      setAudioRetention(trash_days),
    ]);
    settle(form);
  });

  // Only a box on screen can be wrong. One that its choice has put away sends
  // what is stored, so it can't hold up a save that has nothing to do with it.
  const readForm = () => {
    const boxes = { trash_days: form.trash_days };
    if (form.audio_mode === "retain_days") boxes.audio_days = form.audio_days;
    if (form.transcript_mode === "retain_months") boxes.transcript_months = form.transcript_months;
    if (form.max_audio_mode === "retain_days") boxes.max_audio_days = form.max_audio_days;
    if (form.max_transcript_mode === "retain_months") boxes.max_transcript_months = form.max_transcript_months;
    const read = readNumbers(
      Object.fromEntries(
        Object.entries(boxes).map(([key, text]) => {
          const max = key.endsWith("_months") ? MAX_RETENTION_MONTHS : MAX_RETENTION_DAYS;
          return [key, [text, { min: key === "trash_days" ? MIN_BIN_DAYS : 1, max }]];
        }),
      ),
    );
    return {
      errors: read.errors,
      values: {
        audio_days: policy.audio_days,
        transcript_months: policy.transcript_months,
        max_audio_days: null,
        max_transcript_months: null,
        ...read.values,
      },
    };
  };

  const submit = async () => {
    const { values, errors: wrong } = readForm();
    setErrors(wrong ?? {});
    if (wrong) return;
    const list = await preview.run({
      audioMode: form.audio_mode,
      audioDays: values.audio_days ?? undefined,
      transcriptMode: form.transcript_mode,
      transcriptMonths: values.transcript_months ?? undefined,
      maxAudioMode: form.max_audio_mode,
      maxAudioDays: values.max_audio_days ?? undefined,
      maxTranscriptMode: form.max_transcript_mode,
      maxTranscriptMonths: values.max_transcript_months ?? undefined,
    });
    if (list && list.length > 0) {
      setAffected({ campaigns: list, values });
      return;
    }
    save.run(values);
  };

  const confirmCap = () => {
    setAffected(null);
    save.run(affected.values);
  };

  const [errors, setErrors] = useState({});
  const set = (key) => (value) => {
    // "Saved" isn't true of a form edited since.
    if (save.status === "done") save.reset();
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((was) => ({ ...was, [key]: undefined }));
  };

  return (
    <Form noValidate onSubmit={submit}>
      <Section first title={<><Icon name="record" /> Recordings</>}>
        <Choices
          legend="A new campaign starts by"
          name="audio_mode"
          options={AUDIO_DEFAULT_OPTIONS}
          value={form.audio_mode}
          onChange={set("audio_mode")}
        />
        {form.audio_mode === "retain_days" && (
          <Field
            label="Days"
            type="number"
            min="1"
            style={{ maxWidth: "6rem" }}
            value={form.audio_days}
            error={errors.audio_days}
            onChange={(e) => set("audio_days")(e.target.value)}
          />
        )}
        <p className="form__hint">A campaign that hasn’t chosen for itself follows this too, from tonight.</p>
        <CapRow
          label="No campaign may keep it longer than"
          unit="days"
          mode={form.max_audio_mode}
          days={form.max_audio_days}
          error={errors.max_audio_days}
          onMode={set("max_audio_mode")}
          onDays={set("max_audio_days")}
          limitedMode="retain_days"
          unlimitedMode="retain_indefinitely"
        />
        <p className="form__hint">
          A GM sees both numbers in their campaign’s settings, so they know the room they have.
        </p>
        <Field
          label="The trash keeps audio for"
          type="number"
          min={MIN_BIN_DAYS}
          style={{ maxWidth: "6rem" }}
          hint={`Days, ${MIN_BIN_DAYS} or more. You can restore anything in the trash, below.`}
          value={form.trash_days}
          error={errors.trash_days}
          onChange={(e) => set("trash_days")(e.target.value)}
        />
      </Section>

      <Section title={<><Icon name="recap" /> Transcripts</>}>
        <Choices
          legend="A new campaign starts by"
          name="transcript_mode"
          options={TRANSCRIPT_DEFAULT_OPTIONS}
          value={form.transcript_mode}
          onChange={set("transcript_mode")}
        />
        {form.transcript_mode === "retain_months" && (
          <Field
            label="Months"
            type="number"
            min="1"
            style={{ maxWidth: "6rem" }}
            value={form.transcript_months}
            error={errors.transcript_months}
            onChange={(e) => set("transcript_months")(e.target.value)}
          />
        )}
        <p className="form__hint">A campaign that hasn’t chosen for itself follows this too, from tonight.</p>
        <CapRow
          label="No campaign may keep them longer than"
          unit="months"
          mode={form.max_transcript_mode}
          days={form.max_transcript_months}
          error={errors.max_transcript_months}
          onMode={set("max_transcript_mode")}
          onDays={set("max_transcript_months")}
          limitedMode="retain_months"
          unlimitedMode="retain_indefinitely"
        />
        <p className="form__hint">
          A transcript that goes waits in the trash first, for as long as the trash keeps audio. A setting
          shorter than what a campaign keeps now asks before anything goes.
        </p>
      </Section>

      {save.status === "done" && !Object.values(errors).some(Boolean) && (
        <Banner kind="quiet" title="Saved">
          The nightly clean-up uses these from tonight.
        </Banner>
      )}
      {(save.failed || preview.failed) && (
        <Banner kind="warn" title={save.failed ? "Not everything was saved" : "Not saved"}>
          {preview.failed ? `${whyNot(preview.error, "check these")} Nothing changed.` : whyNot(save.error, "save all of these")}
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={preview.busy || save.busy}>
          {preview.busy ? "Checking…" : save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>

      <Modal
        open={Boolean(affected)}
        onClose={() => setAffected(null)}
        title="Shorten retention now?"
        tier="confirm"
        confirmLabel="Shorten it"
        confirmVariant="danger"
        onConfirm={confirmCap}
        busy={save.busy}
      >
        <p style={{ margin: 0 }}>
          <b className="modal__danger">
            {affected?.campaigns.length === 1 ? "1 campaign keeps more than this today." : `${affected?.campaigns.length} campaigns keep more than this today.`}
          </b>{" "}
          With these settings, the sessions below go to the trash the next time the nightly clean-up runs.
        </p>
        <ul className="ownlist">
          {affected?.campaigns.map((c) => (
            <li key={c.campaign_id}>
              <span>
                <b>{c.name}</b>
                <span className="faint"> · {c.owner_name ?? "no owner"}</span>
              </span>
              <span className="faint">
                {c.audio_sessions > 0 && `${c.audio_sessions} audio`}
                {c.audio_sessions > 0 && c.transcript_sessions > 0 && " · "}
                {c.transcript_sessions > 0 && `${c.transcript_sessions} transcript${c.transcript_sessions === 1 ? "" : "s"}`}
              </span>
            </li>
          ))}
        </ul>
      </Modal>
    </Form>
  );
}

/** The buttons of a session that failed or worked. */
function actsFor(r) {
  if (r.audio_processing_status === "failed") return ["process"];
  if (r.audio_processing_status !== "ready") return [];
  return [r.can_process_again && "transcribe", r.can_write_summary && "summary"].filter(Boolean);
}

/** Its reason, as a sentence. */
const whyFailed = (error) => {
  const said = error.trim();
  return /[.?!]$/.test(said) ? said : `${said}.`;
};

function RecordingRow({ r, busyId, onAsk, onRestore }) {
  const session = sessionOf(r.session_number);
  const st = RECORDING_STATUS[r.audio_processing_status] ?? { label: r.audio_processing_status, kind: "default" };
  const busy = busyId === r.session_id;
  return (
    <tr>
      <td className="atbl__prose">
        <b>{r.campaign_name}</b> · {session}
        {r.audio_processing_status === "failed" && r.audio_processing_error && (
          <span className="atbl__sub2 bad">
            <Icon name="warning" />{" "}
            {`${whyFailed(r.audio_processing_error)}${
              /recording is safe/i.test(r.audio_processing_error) ? "" : " The recording is safe."
            }`}
          </span>
        )}
        {r.audio_processing_status !== "trashed" && keptLine(r) && (
          <span className="atbl__sub2">{keptLine(r)}</span>
        )}
        {r.audio_processing_status === "trashed" && (
          <span className="atbl__sub2">
            {r.audio_trashed_by_display_name ? `Moved to the trash by ${r.audio_trashed_by_display_name}` : "Moved to the trash"}
            {fmtDay(r.audio_trashed_at) && `, ${fmtDay(r.audio_trashed_at)}`}
            {fmtDay(r.permanent_deletion_at) && ` · goes for good ${fmtDay(r.permanent_deletion_at)}`}
          </span>
        )}
      </td>
      <td className="atbl__nowrap">
        <Chip kind={st.kind}>{st.label}</Chip>
      </td>
      <td className="rowacts">
        {r.audio_processing_status === "ready" && r.content_approved && (
          <span className="faint atbl__note">
            A GM needs to withdraw the approval before you can change this session.
          </span>
        )}
        {actsFor(r).map((act) => (
          <Button
            key={act}
            size="sm"
            variant="ghost"
            aria-label={`${ACTS[act].label}: ${session}, ${r.campaign_name}`}
            onClick={() =>
              onAsk({
                act,
                sessionId: r.session_id,
                about: { session, campaign: r.campaign_name, replaces: r.audio_processing_status === "ready" },
              })
            }
          >
            {ACTS[act].label}
          </Button>
        ))}
        {r.audio_processing_status === "trashed" && (
          <Button size="sm" variant="ghost" busy={busy} onClick={() => onRestore(r.session_id)}>
            {busy ? "Restoring…" : "Restore"}
          </Button>
        )}
      </td>
    </tr>
  );
}

function RecordingsTable() {
  // Asked again while anything is processing, so the last answer stays drawn (#1682).
  const load = useAsync(fetchAdminRecordings, { immediate: true, keep: true });
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState(null);
  const [asked, setAsked] = useState(null);
  // A restore doesn't change the campaign's window, so it may last one night.
  const [goesBack, setGoesBack] = useState(null);
  const rows = load.result ?? [];
  const anyProcessing = rows.some((r) => r.audio_processing_status === "processing");
  usePoll(load.retry, 5000, { on: anyProcessing });

  const act = async (fn, sessionId, what) => {
    setBusyId(sessionId);
    setError(null);
    setGoesBack(null);
    try {
      const done = await fn(sessionId);
      if (done?.returns_to_bin) setGoesBack(done.detail);
      await load.retry();
    } catch (e) {
      setError(whyNot(e, what));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <Section title={<><Icon name="record" /> On disk now</>}>
      {error && <Banner kind="warn" title="It didn’t go">{error}</Banner>}
      {goesBack && <Banner kind="warn" title="Restored for tonight only">{goesBack}</Banner>}
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the recordings" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {!load.result ? (
        !load.failed && <Busy>Loading the recordings…</Busy>
      ) : rows.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>No recordings on disk.</p>
      ) : (
        // A tab stop on the scrolling box is what lets a keyboard scroll it.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div className="tscroll" role="region" aria-label="Every recording on disk" tabIndex={0}>
          <table className="atbl atbl--recs">
            <thead>
              <tr>
                <th className="atbl__prose">Recording</th>
                <th>Where it stands</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <RecordingRow
                  key={r.session_id}
                  r={r}
                  busyId={busyId}
                  onAsk={setAsked}
                  onRestore={(id) => act(adminRestoreAudio, id, "restore it")}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SupportDialog
        asked={asked}
        onClose={() => setAsked(null)}
        onDone={() => {
          setAsked(null);
          load.retry();
        }}
      />
    </Section>
  );
}

export default function AdminRecording() {
  const load = useAsync(
    async () => {
      const [policy, trash] = await Promise.all([fetchRetentionPolicy(), fetchAudioRetention()]);
      return { policy, trashDays: trash.days };
    },
    { immediate: true },
  );

  return (
    <AdminDoc
      section="Recording & retention"
      lead="How long the audio and the transcripts are kept, and every recording on disk now."
    >
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading the retention settings…</Busy>
      ) : (
        <RetentionForm policy={load.result.policy} trashDays={load.result.trashDays} />
      )}
      <RecordingsTable />
    </AdminDoc>
  );
}
