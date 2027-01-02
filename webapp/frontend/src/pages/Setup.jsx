/**
 * Setting up a new server — `/setup` (PUB-8; `IS-251`–`IS-258`, D70, #1848).
 *
 * Six steps and Finish. Nothing here blocks (D70): a step can be skipped,
 * Finish is reachable from any of them, and what was skipped waits in Admin.
 *
 * **Each step is an address.** `?step=backups` is the step, so the browser's
 * back button works and the list of steps is a row of real links. With no
 * `step` the page opens on the first one the server has not recorded. A step's
 * outcome is written as the person leaves it, so a closed tab costs nothing.
 *
 * **Nothing here writes a setting of its own.** Every step drives the endpoint
 * that already owns what it configures. `/api/setup/*` records only which
 * steps were done and which were skipped.
 *
 * - **The key step shows no key material** (D88). `SECRET_KEY` is what every
 *   other secret is encrypted with, and no endpoint returns it.
 * - **The backup step reads the archive back, it does not restore it** (D87).
 *   With no local copy the server answers `verified: false` and says why.
 * - **The bot's key is made on request.** Making one when the step opens would
 *   replace the key of a bot that is already running.
 *
 * The layout is the page's own: the list of steps at the side, settings on the
 * left and the check that they work beside them. On a narrow screen the list
 * folds into one line.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Check,
  Field,
  Form,
  Icon,
  List,
  ListRow,
  Segmented,
  Select,
  cx,
  useAsync,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { CONTEXT_WINDOW_LIMITS, ContextWindowField } from "./admin/ContextWindowField.jsx";
import { TRANSCRIBERS, WRITERS, serviceFor } from "./setup/aiServices.js";
import { focusSoon } from "../utils/focusSoon.js";
import { readNumber, readNumbers } from "../utils/readNumber.js";
import { sameService } from "../utils/sameService.js";
import { pageTitle } from "../vocabulary.js";
import {
  READY,
  SETUP_STEPS,
  adminStepHref,
  setupStep,
  setupStepHref,
} from "../firstRun.js";
import { fetchSetupState, finishSetup, recordSetupStep } from "../api/setup.js";
import {
  fetchBackupConfig,
  fetchBackupLogs,
  fetchRetentionPolicy,
  saveBackupConfig,
  triggerBackup,
  updateRetentionPolicy,
  verifyBackup,
} from "../api/sessions.js";
import {
  fetchBotSettings,
  fetchSecretsHealth,
  getBotIdentity,
  regenerateBotApiKey,
  saveBotSettings,
  testLlm,
  testWhisper,
} from "../api/users.js";
import "./Setup.css";

const TITLE = "Set up this server";

/* ── Saying how big, and how long ago ─────────────────────────────────────── */

/** "1.1 GB". Decimal units, because that is what a disk and a dump report. */
export function bytes(n) {
  if (!Number.isFinite(n)) return null;
  const units = ["bytes", "kB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1000 && i < units.length - 1) {
    v /= 1000;
    i += 1;
  }
  return `${i === 0 ? v : v.toFixed(1)} ${units[i]}`;
}

const RELATIVE = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
const SPANS = [
  [60, 1, "second"],
  [3600, 60, "minute"],
  [86400, 3600, "hour"],
  [604800, 86400, "day"],
];

/** "4 minutes ago", from an instant the server sent. */
export function ago(iso, now = Date.now()) {
  const t = Date.parse(iso ?? "");
  if (!Number.isFinite(t)) return null;
  const seconds = (t - now) / 1000;
  for (const [limit, div, unit] of SPANS) {
    if (Math.abs(seconds) < limit) return RELATIVE.format(Math.round(seconds / div), unit);
  }
  return RELATIVE.format(Math.round(seconds / 604800), "week");
}

/* ── The pieces every step shares ─────────────────────────────────────────── */

/**
 * The list of steps, and the way to any of them.
 *
 * The current one carries `aria-current="step"`, and done and skipped are said
 * in words as well as drawn. After Finish the steps are no longer places to go
 * (D108): the server refuses their writes, so the links become plain text.
 */
function Steps({ current, state }) {
  const [open, setOpen] = useState(false);
  const done = state?.done ?? [];
  const skipped = state?.skipped ?? [];
  const closed = Boolean(state?.completed_at);
  const all = [...SETUP_STEPS, READY];
  const here = all.findIndex((s) => s.id === current);
  return (
    <nav className="su__nav" aria-label="Setup steps">
      <button
        type="button"
        className="su__where"
        aria-expanded={open}
        onClick={() => setOpen((was) => !was)}
      >
        <span>
          <b>
            Step {here + 1} of {all.length}
          </b>{" "}
          {all[here].chip}
        </span>
        <span className="su__all">{open ? "Hide steps" : "All steps"}</span>
      </button>
      <ol className={cx("su__steps", open && "is-open")}>
        {all.map((s, i) => {
          const on = s.id === current;
          const isDone = !on && done.includes(s.id);
          const isSkipped = !on && skipped.includes(s.id);
          const became = isDone ? "done" : isSkipped ? "skipped" : null;
          const body = (
            <>
              <span className="su__n" aria-hidden="true">
                {isDone ? "✓" : i + 1}
              </span>
              <span>
                {/* The name in one piece: a hidden ", done" beside the words
                    is read with a space before the comma. */}
                <span aria-hidden={became ? "true" : undefined}>{s.chip}</span>
                {became && <span className="sr-only">{`${s.chip}, ${became}`}</span>}
                {isSkipped && <small aria-hidden="true">Skipped</small>}
              </span>
            </>
          );
          return (
            <li key={s.id} className={cx(on && "is-on", isDone && "is-done", isSkipped && "is-skip")}>
              {closed ? (
                <span className="su__step" aria-current={on ? "step" : undefined}>
                  {body}
                </span>
              ) : (
                <a
                  className="su__step"
                  href={setupStepHref(s.id)}
                  aria-current={on ? "step" : undefined}
                  onClick={() => setOpen(false)}
                >
                  {body}
                </a>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/**
 * The foot of a step: the way on, and the way past. A step with something to
 * save saves it first, and does not move on if that failed.
 */
function StepFoot({ step, leave, disabledWhy, children }) {
  return (
    <div className="su__foot">
      {children}
      <Button
        variant="primary"
        size="lg"
        busy={leave.busy && leave.outcome === "done"}
        why={disabledWhy}
        onClick={() => leave.go("done")}
      >
        {step.id === "you" ? "Continue" : "Save and continue"}
      </Button>
      {step.id !== "you" && (
        <Button
          variant="ghost"
          size="lg"
          busy={leave.busy && leave.outcome === "skipped"}
          onClick={() => leave.go("skipped")}
        >
          Skip this step
        </Button>
      )}
    </div>
  );
}

/** A box beside the settings: what is checked, or one of two things to set. */
function Box({ title, children }) {
  return (
    <section className="su__box">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

/** What a slow button answered with: a tick, a warning, and a sentence. */
function Said({ ok, children }) {
  return (
    <p className="said" role="status" aria-live="polite">
      <Icon name={ok ? "good" : "warning"} />
      <span>{children}</span>
    </p>
  );
}

/** Next on a step whose settings never arrived: there is nothing to save, and
 *  recording the step as done would say there had been (#1680). */
const NOT_LOADED =
  "This step’s settings haven’t loaded, so there is nothing to save. Wait for them, or skip this step.";

/** A call that failed, with the only thing worth offering: another go. */
function Failed({ title, run }) {
  return (
    <Banner
      kind="warn"
      title={title}
      actions={
        <Button size="sm" onClick={run.retry}>
          Try again
        </Button>
      }
    >
      {run.error?.message ?? "The server didn’t say why."}
    </Banner>
  );
}

/* ── Your account (IS-251) ────────────────────────────────────────────────── */

const NEW_FOLDER =
  "https://github.com/Rhambling-Software/Wayside-Table/blob/main/docs/OPERATIONS.md#upgrading-in-a-new-folder";

function YouStep({ user, foot }) {
  const name = user?.effective_display_name || user?.display_name || "this account";
  return (
    <>
      <div className="su__cols">
        <div>
          <p>
            You’re signed in as <b>{name}</b>
            {user?.email ? ` (${user.email})` : ""}. You’re this server’s first administrator. You
            can add others later in Admin → Users.
          </p>
          {/* A new folder gives Docker a new, empty database (#1881). */}
          <p className="pub__small">
            Did you expect your campaigns here? This server’s database is new and empty. Your old
            one is probably still on this machine.{" "}
            <a href={NEW_FOLDER} target="_blank" rel="noreferrer">
              How to connect it
            </a>
          </p>
        </div>
        <Box title="What an administrator can do">
          <ul>
            <li>Change this server’s settings</li>
            <li>Manage accounts</li>
            <li>See how much space each campaign uses</li>
          </ul>
          <p>An administrator can’t open a campaign they don’t belong to.</p>
        </Box>
      </div>
      {foot()}
    </>
  );
}

/* ── Backups (IS-252) ─────────────────────────────────────────────────────── */

/* Two minutes, asked every two seconds. A dump of a young database is quick
   and a dump of an old one is not, so the wait has an end rather than a guess:
   past it the page says the run is still going and where to find it, which is
   true, instead of spinning until the tab is closed. */
const POLL_EVERY_MS = 2000;
const POLL_UNTIL_MS = 120_000;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Wait for a backup run that was not already in the log when we started.
 *
 * Asks first and sleeps afterwards, rather than the other way round: the run
 * is queued on a worker, and on a small database it can be finished before the
 * first two seconds are up.
 */
async function waitForRun(known, deadline) {
  for (;;) {
    const logs = await fetchBackupLogs();
    const row = (logs ?? []).find((l) => !known.has(l.id));
    if (row && row.status !== "pending") return row;
    if (Date.now() > deadline) return null;
    await sleep(POLL_EVERY_MS);
  }
}

/*
 * Every step with a form derives it — what the server said, with what has been
 * typed over the top — rather than copying the answer into state when it
 * arrives. That copy is a `setState` inside an effect, which is a cascading
 * render and which this repo's lint refuses outright; deriving has the better
 * property anyway, since a field nobody has touched cannot hold a stale copy
 * of something the server has since been told.
 */

function BackupsStep({ foot, registerSave }) {
  const config = useAsync(fetchBackupConfig, { immediate: true });
  const c = config.status === "done" ? config.result : null;
  const [edits, setEdits] = useState({});
  const edit = (patch) => setEdits((e) => ({ ...e, ...patch }));
  const form = useMemo(
    () =>
      c && {
        enabled: c.enabled !== false,
        destination_path: c.destination_path ?? ".",
        retention_count: String(c.retention_count ?? 14),
        remote: c.remote ?? "",
        include_audio: Boolean(c.include_audio),
        ...edits,
      },
    [c, edits],
  );

  const [keepError, setKeepError] = useState(null);

  const save = useCallback(async () => {
    if (!form) throw new Error(NOT_LOADED);
    const keep = readNumber(form.retention_count, { min: 1 });
    setKeepError(keep.error ?? null);
    if (keep.error) throw new Error(`Number of backups to keep: ${keep.error}`);
    await saveBackupConfig({
      enabled: form.enabled,
      destination_path: form.destination_path,
      retention_count: keep.value,
      remote: form.remote,
      include_audio: form.include_audio,
    });
  }, [form]);

  useEffect(() => registerSave(save), [registerSave, save]);

  // Save, take one, wait for it, then read it back. One call from where the
  // person stands, four from here, and the one that matters is the last.
  const check = useAsync(async () => {
    await save();
    const before = await fetchBackupLogs();
    const known = new Set((before ?? []).map((l) => l.id));
    await triggerBackup();
    const row = await waitForRun(known, Date.now() + POLL_UNTIL_MS);
    if (!row) {
      throw new Error(
        "The backup is still running. You’ll find it in Admin → Backup when it finishes.",
      );
    }
    if (row.status !== "success") {
      throw new Error(row.error_message || "The server didn’t say why.");
    }
    return verifyBackup(row.id);
  });

  const result = check.status === "done" ? check.result : null;
  const noRclone = c?.rclone_available === false && Boolean(form?.remote);
  const facts = [
    result?.entries && `${result.entries} tables`,
    result?.size_bytes && bytes(result.size_bytes),
    ago(result?.taken_at),
  ].filter(Boolean);

  return (
    <>
      {config.busy && <Busy>Loading the backup settings…</Busy>}
      {config.failed && <Failed title="The backup settings didn’t load" run={config} />}

      {form && (
        <Form className="su__cols" noValidate onSubmit={() => check.run()}>
          <div>
            <Field
              label="Folder on this server"
              value={form.destination_path}
              hint={c?.backup_root ? `Inside ${c.backup_root}.` : undefined}
              onChange={(e) => edit({ destination_path: e.target.value })}
            />
            <Field
              label="Number of backups to keep"
              type="number"
              min="1"
              inputMode="numeric"
              value={form.retention_count}
              hint="Wayside Table deletes older ones."
              error={keepError}
              onChange={(e) => {
                setKeepError(null);
                edit({ retention_count: e.target.value });
              }}
            />
            <Field
              label="Copy each backup to"
              value={form.remote}
              placeholder="remote:folder"
              hint="An rclone destination. Without a copy somewhere else, you lose the backups if this server’s disk fails."
              error={
                noRclone
                  ? "rclone isn’t installed on this server, so this copy will fail. The backup on this server still works."
                  : undefined
              }
              onChange={(e) => edit({ remote: e.target.value })}
            />
          </div>
          <Box title="Check it">
            <p>Makes a backup with these settings and reads it back.</p>
            <div className="row-wrap">
              <Button type="submit" busy={check.busy}>
                Back up now
              </Button>
              {check.busy && (
                <Busy since={check.since} usually="usually under a minute">
                  Backing up…
                </Busy>
              )}
            </div>
            {result?.verified && (
              <Said ok>
                The backup works{facts.length > 0 && `: ${facts.join(", ")}`}.
              </Said>
            )}
            {result && !result.verified && (
              <Said>Wayside Table made a backup but couldn’t read it back. {result.detail}</Said>
            )}
            {check.failed && <Failed title="The backup didn’t finish" run={check} />}
          </Box>
        </Form>
      )}

      {foot()}
    </>
  );
}

/* ── The key (IS-253) ─────────────────────────────────────────────────────── */

/* The setting keys `secrets-health` reports, in the words the operator knows
   them by. A key this build has not heard of is printed as it came, which is
   better than dropping it: the one thing this step must never do is say
   everything is readable when something is not. */
const SECRET_NAMES = {
  discord_bot_token: "the bot’s Discord token",
  bot_api_key: "the bot’s key",
  whisper_config: "the transcription key",
  llm_config: "the summary key",
  smtp_config: "the mail password",
  backup_config: "the backup settings",
};

const secretName = (key) => SECRET_NAMES[key] ?? key;

/** "the bot's key and the mail password" */
function listOf(keys) {
  const names = keys.map(secretName);
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function KeyStep({ foot }) {
  const health = useAsync(fetchSecretsHealth, { immediate: true });
  const [kept, setKept] = useState(false);
  const h = health.status === "done" ? health.result : null;
  const readable = (h?.encrypted?.length ?? 0) + (h?.plaintext?.length ?? 0);
  const unreadable = h?.undecryptable ?? [];
  const total = readable + unreadable.length;

  return (
    <>
      <div className="su__cols">
        <div>
          <p>
            Wayside Table encrypts the passwords and keys it stores, such as the bot’s key and your
            AI keys. The encryption key is <code>SECRET_KEY</code> in the <code>.env</code> file,
            next to <code>docker-compose.yml</code>.
          </p>
          <p>
            <b>Without it, a restored backup can’t read those passwords and keys.</b> Keep a copy in
            your password manager, not with the backups.
          </p>
          <Check label="I saved a copy of the key" checked={kept} onChange={setKept} />
        </div>
        <Box title="Check it">
          {health.busy && <Busy>Checking…</Busy>}
          {health.failed && <Failed title="The check didn’t run" run={health} />}
          {h && total === 0 && (
            <Said ok>This server hasn’t stored any passwords or keys yet, so there is nothing to check.</Said>
          )}
          {h && total > 0 && unreadable.length === 0 && (
            <Said ok>
              {total === 1
                ? "This server can read its 1 encrypted setting with the key."
                : `This server can read all ${total} of its encrypted settings with the key.`}
            </Said>
          )}
          {h && unreadable.length > 0 && (
            <Said>
              This server can’t read {unreadable.length} of its {total} encrypted settings with the
              key: {listOf(unreadable)}. They were saved with a different key. Enter them again in
              Admin.
            </Said>
          )}
          {h && (h.plaintext?.length ?? 0) > 0 && (
            <p className="pub__small">
              Not encrypted yet: {listOf(h.plaintext)}. The next restart encrypts{" "}
              {h.plaintext.length === 1 ? "it" : "them"}.
            </p>
          )}
        </Box>
      </div>
      {/* Skip is beside it either way: nothing here blocks (D70). */}
      {foot(kept ? null : "Tick the box once you have a copy of the key.")}
    </>
  );
}

/* ── Recordings and transcripts (IS-254) ────────────────────────────────────────────────── */

const AUDIO_MODES = [
  { value: "trash_after_approval", label: "Until its summary is approved" },
  { value: "retain_days", label: "For some days" },
  { value: "retain_indefinitely", label: "Forever" },
];

const TRANSCRIPT_MODES = [
  { value: "retain_indefinitely", label: "Forever" },
  { value: "retain_months", label: "For some months" },
];

function RetentionStep({ foot, registerSave }) {
  const policy = useAsync(fetchRetentionPolicy, { immediate: true });
  const p = policy.status === "done" ? policy.result : null;
  const [edits, setEdits] = useState({});
  const edit = (patch) => setEdits((e) => ({ ...e, ...patch }));
  const form = useMemo(
    () =>
      p && {
        audio_mode: p.audio_mode,
        audio_days: String(p.audio_days ?? 7),
        transcript_mode: p.transcript_mode,
        transcript_months: String(p.transcript_months ?? 12),
        ...edits,
      },
    [p, edits],
  );

  const [errors, setErrors] = useState({});

  const save = useCallback(async () => {
    if (!form) throw new Error(NOT_LOADED);
    // A box its choice has put away isn't read: what is stored is sent.
    const boxes = {};
    if (form.audio_mode === "retain_days") boxes.audio_days = [form.audio_days, { min: 1 }];
    if (form.transcript_mode === "retain_months") {
      boxes.transcript_months = [form.transcript_months, { min: 1 }];
    }
    const { values, errors: wrong } = readNumbers(boxes);
    setErrors(wrong ?? {});
    if (wrong?.audio_days) throw new Error(`Days: ${wrong.audio_days}`);
    if (wrong?.transcript_months) throw new Error(`Months: ${wrong.transcript_months}`);
    await updateRetentionPolicy({
      audio_mode: form.audio_mode,
      audio_days: values.audio_days ?? p.audio_days ?? 7,
      transcript_mode: form.transcript_mode,
      transcript_months: values.transcript_months ?? p.transcript_months ?? 12,
    });
  }, [form, p]);

  useEffect(() => registerSave(save), [registerSave, save]);

  return (
    <>
      {policy.busy && <Busy>Loading the settings…</Busy>}
      {policy.failed && <Failed title="The settings didn’t load" run={policy} />}

      {form && (
        <>
          <div className="su__cols">
            <Box title="Recordings">
              <div className="su__set">
                <span className="form__lab" aria-hidden="true">
                  Keep a recording
                </span>
                <Segmented
                  label="Keep a recording"
                  options={AUDIO_MODES}
                  value={form.audio_mode}
                  onChange={(audio_mode) => edit({ audio_mode })}
                />
              </div>
              {form.audio_mode === "retain_days" && (
                <Field
                  label="Days"
                  type="number"
                  min="1"
                  inputMode="numeric"
                  value={form.audio_days}
                  error={errors.audio_days}
                  onChange={(e) => {
                    setErrors((was) => ({ ...was, audio_days: undefined }));
                    edit({ audio_days: e.target.value });
                  }}
                />
              )}
              <p className="form__hint">A recording is everyone at the table, in their own voice.</p>
            </Box>
            <Box title="Transcripts">
              <div className="su__set">
                <span className="form__lab" aria-hidden="true">
                  Keep a transcript
                </span>
                <Segmented
                  label="Keep a transcript"
                  options={TRANSCRIPT_MODES}
                  value={form.transcript_mode}
                  onChange={(transcript_mode) => edit({ transcript_mode })}
                />
              </div>
              {form.transcript_mode === "retain_months" && (
                <Field
                  label="Months"
                  type="number"
                  min="1"
                  inputMode="numeric"
                  value={form.transcript_months}
                  error={errors.transcript_months}
                  onChange={(e) => {
                    setErrors((was) => ({ ...was, transcript_months: undefined }));
                    edit({ transcript_months: e.target.value });
                  }}
                />
              )}
              <p className="form__hint">
                Once the recording is gone, the transcript is the only record of what was said.
              </p>
            </Box>
          </div>
          <p className="form__hint">
            Deleted recordings and transcripts wait in the trash first. A GM can choose differently
            for their own campaign.
          </p>
        </>
      )}

      {foot()}
    </>
  );
}

/* ── AI (IS-255) ──────────────────────────────────────────────────────────── */

const NONE = { value: "", label: "None" };

/** What the form holds for one side, from what the server says is stored. */
const sideOf = (services, { url, provider, model, window }) => ({
  service: serviceFor(services, url, provider)?.id ?? "",
  url: url ?? "",
  model: model ?? "",
  key: "",
  window,
});

/**
 * One of the two services: which, where, its model and its key.
 *
 * A hosted service's address is known, so it is filled in and not shown — unless
 * the saved one differs, such as AssemblyAI's address in the EU.
 */
function ServiceBox({ title, lead, services, side, edit, saved, children }) {
  const service = services.find((s) => s.id === side.service);
  const keyKept = saved.keySet && sameService(side.url, saved.url);
  const choose = (id) => {
    const next = services.find((s) => s.id === id);
    if (id === saved.side.service) return edit({ ...saved.side });
    return edit({
      service: id,
      url: next?.url ?? "",
      model: next?.model ?? "",
      key: "",
      ...(side.window !== undefined && { window: next?.window ?? "0" }),
    });
  };
  return (
    <Box title={title}>
      <p>{lead}</p>
      <Select
        label="Service"
        value={side.service}
        onChange={(e) => choose(e.target.value)}
        options={[NONE, ...services.map((s) => ({ value: s.id, label: s.label }))]}
      />
      {service && (
        <>
          {service.url !== side.url && (
            <Field
              label="Address"
              type="url"
              value={side.url}
              placeholder={service.address ?? service.url}
              onChange={(e) => edit({ url: e.target.value })}
            />
          )}
          <Field
            label="Model"
            value={side.model}
            placeholder={service.modelHint ?? "The service’s default"}
            onChange={(e) => edit({ model: e.target.value })}
          />
          <Field
            label="API key"
            type="password"
            autoComplete="new-password"
            value={side.key}
            placeholder={keyKept ? "Saved. Leave empty to keep it." : undefined}
            hint={service.needsKey ? undefined : "Only if the service needs one."}
            onChange={(e) => edit({ key: e.target.value })}
          />
        </>
      )}
      {service && children}
    </Box>
  );
}

/** How a test went, in a sentence. */
function Tested({ result, good }) {
  if (!result) return null;
  const took = result.elapsed_ms ? ` in ${(result.elapsed_ms / 1000).toFixed(1)} seconds` : "";
  const gaps = result.gaps ?? [];
  return (
    <>
      <Said ok={Boolean(result.ok)}>
        {result.ok ? `${good}${took}.` : (result.error ?? "The service didn’t say what went wrong.")}
      </Said>
      {result.ok &&
        gaps.map((gap) => (
          <Said key={gap.code}>
            <b>{gap.title}.</b> {gap.consequence}
          </Said>
        ))}
    </>
  );
}

function AiStep({ foot, registerSave }) {
  const settings = useAsync(fetchBotSettings, { immediate: true });
  const s = settings.status === "done" ? settings.result : null;
  const saved = useMemo(
    () =>
      s && {
        asr: sideOf(TRANSCRIBERS, {
          url: s.whisper_endpoint_url,
          provider: s.asr_provider_resolved,
          model: s.asr_model,
        }),
        llm: sideOf(WRITERS, {
          url: s.llm_endpoint_url,
          provider: s.llm_provider_resolved,
          model: s.llm_model,
          window: String(s.llm_context_tokens ?? 0),
        }),
      },
    [s],
  );
  const [edits, setEdits] = useState({ asr: {}, llm: {} });
  const [windowError, setWindowError] = useState(null);
  const form = useMemo(
    () => saved && { asr: { ...saved.asr, ...edits.asr }, llm: { ...saved.llm, ...edits.llm } },
    [saved, edits],
  );

  const provider = (services, side) => services.find((x) => x.id === side.service)?.provider ?? "auto";

  const save = useCallback(async () => {
    if (!form) throw new Error(NOT_LOADED);
    const body = {};
    // Only a side somebody changed: what the server worked out for itself from
    // an address stays worked out.
    if (Object.keys(edits.asr).length) {
      Object.assign(body, {
        whisper_endpoint_url: form.asr.url,
        asr_provider: provider(TRANSCRIBERS, form.asr),
        asr_model: form.asr.model,
        whisper_api_key: form.asr.key,
      });
    }
    if (Object.keys(edits.llm).length) {
      Object.assign(body, {
        llm_endpoint_url: form.llm.url,
        llm_provider: provider(WRITERS, form.llm),
        llm_model: form.llm.model,
        llm_api_key: form.llm.key,
      });
      if (form.llm.window !== saved.llm.window) {
        const read = readNumber(form.llm.window, CONTEXT_WINDOW_LIMITS);
        setWindowError(read.error ?? null);
        if (read.error) throw new Error(`Context window: ${read.error}`);
        body.llm_context_tokens = read.value;
      }
    }
    if (Object.keys(body).length) await saveBotSettings(body);
  }, [form, edits, saved]);

  useEffect(() => registerSave(save), [registerSave, save]);

  // Tests what is typed, saved or not, as Admin does (A10, D147).
  const test = useAsync(async () => {
    const ask = (run, services, side) =>
      side.url
        ? run({
            endpoint_url: side.url,
            provider: provider(services, side),
            model: side.model,
            api_key: side.key,
          })
        : null;
    const [asr, llm] = await Promise.all([
      ask(testWhisper, TRANSCRIBERS, form.asr),
      ask(testLlm, WRITERS, form.llm),
    ]);
    return { asr, llm };
  });
  const edit = (side) => (patch) => {
    // An answer about what was typed before isn't about this.
    if (test.status !== "idle") test.reset();
    setEdits((was) => ({ ...was, [side]: { ...was[side], ...patch } }));
  };
  const said = test.status === "done" ? test.result : null;
  const nothing = form && !form.asr.url && !form.llm.url;

  return (
    <>
      {settings.busy && <Busy>Loading the AI settings…</Busy>}
      {settings.failed && <Failed title="The AI settings didn’t load" run={settings} />}

      {form && (
        <Form className="su__cols" noValidate onSubmit={() => !nothing && test.run()}>
          <ServiceBox
            title="Transcription"
            lead="Turns recordings into text."
            services={TRANSCRIBERS}
            side={form.asr}
            edit={edit("asr")}
            saved={{ side: saved.asr, url: s.whisper_endpoint_url ?? "", keySet: s.whisper_api_key_set }}
          >
            <Tested result={said?.asr} good="It transcribed a test clip" />
          </ServiceBox>
          <ServiceBox
            title="Summaries and writing"
            lead="Writes summaries and wiki suggestions, and helps in Prep."
            services={WRITERS}
            side={form.llm}
            edit={edit("llm")}
            saved={{ side: saved.llm, url: s.llm_endpoint_url ?? "", keySet: s.llm_api_key_set }}
          >
            <ContextWindowField
              value={form.llm.window}
              error={windowError}
              onChange={(window) => {
                setWindowError(null);
                edit("llm")({ window });
              }}
              current={form.llm.service === saved.llm.service ? s.llm_context_tokens : null}
            />
            <Tested result={said?.llm} good="It answered" />
          </ServiceBox>
        </Form>
      )}
      {test.busy && (
        <Busy since={test.since} usually="usually a few seconds">
          Testing…
        </Busy>
      )}
      {test.failed && <Failed title="The test didn’t run" run={test} />}

      {foot(
        null,
        form && (
          <Button
            size="lg"
            busy={test.busy}
            why={nothing ? "Choose a service and enter its address first." : undefined}
            onClick={() => test.run()}
          >
            {form.asr.url && form.llm.url ? "Test both" : "Test it"}
          </Button>
        ),
      )}
    </>
  );
}

/* ── Discord (IS-256) ─────────────────────────────────────────────────────── */

function DiscordStep({ foot, registerSave }) {
  const settings = useAsync(fetchBotSettings, { immediate: true });
  const s = settings.status === "done" ? settings.result : null;
  /* The key the server made, for as long as this step is on screen and no
     longer. It is returned once and shown once; it is never put in the
     address, never saved anywhere here, and it goes when this component does. */
  const [madeKey, setMadeKey] = useState(null);
  const [copied, setCopied] = useState(null); // null, "yes" or "no"
  const [edits, setEdits] = useState({});
  const edit = (patch) => setEdits((e) => ({ ...e, ...patch }));
  const form = useMemo(
    () => s && { bot_url: s.bot_url ?? "", ...edits },
    [s, edits],
  );

  const save = useCallback(async () => {
    if (!form) throw new Error(NOT_LOADED);
    await saveBotSettings({ bot_url: form.bot_url });
  }, [form]);

  useEffect(() => registerSave(save), [registerSave, save]);

  const make = useAsync(async () => {
    const { api_key: key } = await regenerateBotApiKey();
    setCopied(null);
    setMadeKey(key);
    return true;
  });

  /* D139: there is no token field here any more — the bot signs in with its
     own environment, and this step settles once the server can prove it,
     not once an address was typed. */
  const check = useAsync(async () => {
    await save();
    return getBotIdentity();
  });
  const answer = check.status === "done" ? check.result : null;
  const hasKey = Boolean(s?.api_key_configured) || Boolean(madeKey);

  return (
    <>
      {settings.busy && <Busy>Loading the bot’s settings…</Busy>}
      {settings.failed && <Failed title="The bot’s settings didn’t load" run={settings} />}

      {form && (
        <Form className="su__cols" noValidate onSubmit={() => check.run()}>
          <div>
            <Field
              label="The bot’s address"
              value={form.bot_url}
              placeholder="http://bot:8081"
              onChange={(e) => edit({ bot_url: e.target.value })}
            />
            <div className="form__row">
              <span className="form__lab">The key that the bot and this server share</span>
              {madeKey ? (
                <>
                  <div className="su__key">
                    <code>BOT_API_KEY={madeKey}</code>
                    <Button
                      size="sm"
                      onClick={() => {
                        // There is no clipboard on a plain http address.
                        Promise.resolve()
                          .then(() => navigator.clipboard.writeText(madeKey))
                          .then(() => setCopied("yes"))
                          .catch(() => setCopied("no"));
                      }}
                    >
                      Copy
                    </Button>
                  </div>
                  <p className="form__hint" role="status">
                    {copied === "yes" && "Copied. "}
                    {copied === "no" && "Your browser didn’t copy it. Select it and copy it yourself. "}
                    Add it to the <code>.env</code> file and restart the bot. Wayside Table shows it
                    only once.
                  </p>
                </>
              ) : (
                <>
                  <div className="row-wrap">
                    <Button busy={make.busy} onClick={() => make.run()}>
                      {hasKey ? "Make a new key" : "Make a key"}
                    </Button>
                  </div>
                  <p className="form__hint">
                    {hasKey
                      ? "There is a key already. If you make a new one, the bot stops working until you add it to the .env file and restart the bot."
                      : "Wayside Table shows it only once."}
                  </p>
                </>
              )}
              {make.failed && <Failed title="Wayside Table couldn’t make a key" run={make} />}
            </div>
          </div>
          <Box title="Check it">
            <p>Asks the bot whether it’s signed in to Discord.</p>
            <div className="row-wrap">
              <Button type="submit" busy={check.busy}>
                Check the bot
              </Button>
              {check.busy && (
                <Busy since={check.since} usually="5 seconds at most">
                  Checking…
                </Busy>
              )}
            </div>
            {answer && (
              <Said ok={Boolean(answer.key_ok && answer.discord === "ready")}>
                {answer.key_ok && answer.discord === "ready"
                  ? `The bot is signed in as ${answer.user}${
                      answer.guild_count != null
                        ? `, in ${answer.guild_count} Discord server${answer.guild_count === 1 ? "" : "s"}`
                        : ""
                    }.`
                  : (answer.detail ??
                    (answer.discord === "disabled"
                      ? "The bot answered, but it isn’t signed in to Discord."
                      : "The bot didn’t answer."))}
              </Said>
            )}
            {check.failed && <Failed title="The check didn’t run" run={check} />}
          </Box>
        </Form>
      )}

      {foot()}
    </>
  );
}

/* ── Finish (IS-257, IS-258) ──────────────────────────────────────────────── */

function ReadyStep({ state, finish }) {
  const skipped = state?.skipped ?? [];
  // Your account needs nothing done, so it is not something left to do.
  const waiting = SETUP_STEPS.filter((s) => skipped.includes(s.id) && s.waiting);

  return (
    <>
      {finish.busy && <Busy>Finishing…</Busy>}
      {finish.failed && <Failed title="Wayside Table couldn’t finish the setup" run={finish} />}

      {waiting.length > 0 && (
        <List>
          {waiting.map((s) => (
            <ListRow
              key={s.id}
              title={s.title}
              sub={s.waiting}
              // To Admin, not back in here: setup has just closed (D108).
              // Nothing in Admin does the key's step.
              end={
                adminStepHref(s.id) && (
                  <Button size="sm" href={adminStepHref(s.id)}>
                    Set up {s.short}
                  </Button>
                )
              }
            />
          ))}
        </List>
      )}

      <div className="su__foot">
        <Button variant="primary" size="lg" href="/admin">
          Open Admin
        </Button>
      </div>
    </>
  );
}

/** The line under Finish's heading. */
function readyLead(state) {
  const n = SETUP_STEPS.filter((s) => s.waiting && state?.skipped?.includes(s.id)).length;
  if (n === 0) return "Everything is set up.";
  return `You skipped ${n} step${n === 1 ? "" : "s"}. You can do ${n === 1 ? "it" : "them"} any time in Admin.`;
}

/* ── The page ─────────────────────────────────────────────────────────────── */

/**
 * Which step to draw when the address does not say: the first one the server
 * has not recorded, so somebody who closed the tab comes back where they were
 * rather than at the beginning. Everything recorded means Ready.
 */
export function firstUnrecorded(state) {
  if (!state) return SETUP_STEPS[0].id;
  const seen = new Set([...(state.done ?? []), ...(state.skipped ?? [])]);
  return SETUP_STEPS.find((s) => !seen.has(s.id))?.id ?? READY.id;
}

export default function Setup() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();

  // As Admin does it. This page is about what a server is configured with, and
  // what was left undone, which is not a member's business.
  useEffect(() => {
    if (!loading && user && !user.is_admin) navigate("/dashboard", { replace: true });
  }, [user, loading, navigate]);

  /* The state as the server last gave it: read once on arrival, and replaced
     by the answer to every step recorded since — each of those endpoints
     returns the whole new state, so there is never a second read and never a
     moment where the page and the server disagree about what is done. */
  const load = useAsync(fetchSetupState, { immediate: true });
  const [recorded, setRecorded] = useState(null);

  /* D108 (R1-8): a server that is already set up has no setup page. Every
     address of it goes to Admin, where anything that was skipped is waiting —
     and the server refuses the wizard's writes too, so this is the courtesy
     half, not the lock. Judged on the state as it was on *arrival*: the visit
     that reaches Ready is the one that finishes it, and it stays on Ready to
     say what was left. */
  const alreadySetUp = load.status === "done" && Boolean(load.result?.completed_at);
  useEffect(() => {
    if (alreadySetUp) navigate("/admin", { replace: true });
  }, [alreadySetUp, navigate]);
  const state = recorded ?? (load.status === "done" ? load.result : null) ?? null;

  const asked = params.get("step");
  const current = useMemo(() => {
    if (asked === READY.id) return READY.id;
    if (setupStep(asked)) return asked;
    return state ? firstUnrecorded(state) : null;
  }, [asked, state]);

  /* The step's own save, handed up so the foot can run it before recording the
     step as done — a Next that moved on without saving what was typed would
     lose it, and a Next that moved on after a failed save would lose it
     quietly. A ref rather than state: it changes on every keystroke in the
     step's form, and a re-render of the whole page per character is a page
     that drops keystrokes. */
  const saveRef = useRef(null);
  const registerSave = useCallback((fn) => {
    saveRef.current = fn;
    return () => {
      if (saveRef.current === fn) saveRef.current = null;
    };
  }, []);

  const [outcome, setOutcome] = useState(null);

  const title = useRef(null);
  const leave = useAsync(async (step, how) => {
    if (how === "done" && saveRef.current) await saveRef.current();
    const next = await recordSetupStep(step, how);
    setRecorded(next);
    const here = SETUP_STEPS.findIndex((s) => s.id === step);
    navigate(setupStepHref(SETUP_STEPS[here + 1]?.id ?? READY.id));
    // The step's own buttons went with it; the next one starts at its title.
    focusSoon(() => title.current);
    return next;
  });

  const go = useCallback(
    (how) => {
      setOutcome(how);
      leave.run(current, how);
    },
    [leave, current],
  );

  /* Ready is where everything outstanding becomes a skip, and where setup is
     marked finished. Recording them is not a liberty: somebody who reached the
     end without doing a step *did* walk past it, and `skipped` is the list
     Admin reads (IS-258) — a step left in neither list would be waiting
     nowhere. `finish` never refuses because of them (D70). */
  const finish = useAsync(async (from) => {
    const seen = new Set([...(from.done ?? []), ...(from.skipped ?? [])]);
    for (const s of SETUP_STEPS) {
      if (!seen.has(s.id)) await recordSetupStep(s.id, "skipped");
    }
    const latest = await finishSetup();
    setRecorded(latest);
    return latest;
  });

  /* Finishing starts on the next tick rather than inside the effect itself,
     for the reason `useAsync`'s own `immediate` does it: the first thing it
     does is set state, and a render that starts a render is a cascade. */
  const finishing = useRef(false);
  const finishRun = finish.run;
  useEffect(() => {
    if (current !== READY.id || !state || state.completed_at || finishing.current) {
      return undefined;
    }
    finishing.current = true;
    const t = setTimeout(() => finishRun(state), 0);
    return () => clearTimeout(t);
  }, [current, state, finishRun]);

  const step = setupStep(current);
  /* What the heading says before the state has arrived: the page's own name.
     With `?step=` in the address the step is known at once and this is only
     the no-address case — but a heading that says "Ready" for a moment on a
     server that has done nothing is worse than one that repeats the crumb. */
  const heading = (current === READY.id ? READY : step)?.title ?? TITLE;
  // Same shape as a Settings section's tab title: the wizard's own name
  // first, then which of its seven steps, or just the wizard's name while
  // nothing is known yet — never "undefined" for a step not yet resolved.
  useDocumentTitle(heading === TITLE ? pageTitle(TITLE) : pageTitle(TITLE, heading));

  /* The foot is a function rather than an element, so the step that has a gate
     — the key's checkbox — can say why the way on will not fire without
     lifting that box's state to this page. */
  const foot = (disabledWhy, more) =>
    step ? (
      <StepFoot step={step} leave={{ busy: leave.busy, outcome, go }} disabledWhy={disabledWhy}>
        {more}
      </StepFoot>
    ) : null;

  /* A step's own state — the form it read, the key it made, the box it ticked
     — belongs to that step, so the key is the step id: moving on unmounts the
     old one rather than handing it a new set of props. */
  const body = !step ? null : step.id === "you" ? (
    <YouStep key="you" user={user} foot={foot} />
  ) : step.id === "backups" ? (
    <BackupsStep key="backups" foot={foot} registerSave={registerSave} />
  ) : step.id === "key" ? (
    <KeyStep key="key" foot={foot} />
  ) : step.id === "retention" ? (
    <RetentionStep key="retention" foot={foot} registerSave={registerSave} />
  ) : step.id === "ai" ? (
    <AiStep key="ai" foot={foot} registerSave={registerSave} />
  ) : (
    <DiscordStep key="discord" foot={foot} registerSave={registerSave} />
  );

  const lead = current === READY.id ? state && readyLead(state) : step?.lead;

  return (
    <PublicPage
      head={TITLE}
      wide
      className="setup"
      strip={<Steps current={current ?? SETUP_STEPS[0].id} state={state} />}
    >
      <h1 ref={title} tabIndex={-1}>
        {heading}
      </h1>
      {lead && <p className="pub__lead">{lead}</p>}

      {load.busy && !state && <Busy>Loading…</Busy>}
      {load.failed && !state && <Failed title="Setup didn’t start" run={load} />}
      {leave.failed && <Failed title="This step wasn’t saved" run={leave} />}

      {state && !alreadySetUp && (current === READY.id ? <ReadyStep state={state} finish={finish} /> : body)}
    </PublicPage>
  );
}
