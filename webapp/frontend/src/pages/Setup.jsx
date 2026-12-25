/**
 * Setting up a new server — `/setup` (PUB-8; `IS-251`–`IS-258`, D70).
 *
 * Seven screens: the six the server records and Ready. Every one of them can
 * be skipped, every skip is remembered, and nothing here ever blocks — D70
 * settled that an unfinished setup **reminds**, and the whole surface is built
 * around it. `POST /api/setup/finish` does not care what is outstanding, Ready
 * is reachable from any step, and what was left waits as a list in Admin
 * rather than as a banner that nags (`IS-258`).
 *
 * **Each step is an address.** `?step=backups` is the step, so the browser's
 * back button works, the strip is a row of real links back to a step already
 * walked, and Admin's waiting list can point at the one thing it is about.
 * With no `step` the page opens on the first one the server has not recorded,
 * which is what makes a closed tab cost nothing: the outcome of a step is
 * written as the person leaves it, not at the end.
 *
 * **Nothing here writes a setting of its own.** Every step drives the endpoint
 * that already owns what it configures — Backups, Retention, Bot Settings and
 * the two AI test buttons, all of which already validate, audit and encrypt.
 * `/api/setup/*` records only which steps were done and which were skipped.
 *
 * Two departures from the drawing, both decided on #728 before building:
 *
 * 1. **The key step shows no key material.** The drawing prints
 *    `QB_SECRET_KEY=2f9c…a41e` with a Copy button beside it. `SECRET_KEY` is
 *    the key every other secret is encrypted *with*, the settings layer's rule
 *    is that a secret is never returned, and the operator put this one in the
 *    environment themselves — so there is no endpoint that could answer, and
 *    adding one would be the worst thing on this page. The step says where the
 *    key lives, says what a backup restored without it cannot read (the
 *    drawing's own sentence, and the one that matters), and confirms that the
 *    key this server is running with can still read what was stored under it,
 *    from `secrets-health`. The checkbox and the skip stay.
 * 2. **The backup step reads the archive back rather than restoring it.** The
 *    drawing says "check it restores"; what runs is `pg_restore --list`. A
 *    restore rehearsal from a web request is a far larger and riskier thing,
 *    so the words say "read it back" and claim no more. When the backup has
 *    been shipped off-host the server answers `verified: false` with a
 *    sentence saying there is no local copy to read — that is #753, a known
 *    defect, and this draws it rather than papering over it.
 *
 * And three smaller ones, all of them the build's rather than a redesign:
 *
 * - **The card is not `pub--wide`.** `wide` in a still means "fill the still";
 *   in the product it means up to 1560 px, and a form at that measure is
 *   unreadable. Help settled this, and Licences, Privacy and Accessibility
 *   followed it one PR ago.
 * - **"You" can be skipped too.** The drawing gives it only a Next, but the
 *   owner's decision is "seven steps, each skippable" and a step that is the
 *   only exception is the one somebody will be stuck on.
 * - **The bot's key is made on request, not on arrival.** The drawing shows it
 *   already made. Generating one the moment the step is opened would silently
 *   rotate the key of a bot that is already running, every time somebody
 *   looked at the page.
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
  Segmented,
  cx,
  useAsync,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { CONTEXT_WINDOW_LIMITS, ContextWindowField } from "./admin/ContextWindowField.jsx";
import { focusSoon } from "../utils/focusSoon.js";
import { readNumber, readNumbers } from "../utils/readNumber.js";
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

const TITLE = "Setting up this server";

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
 * The step strip: where this is in the seven, and the way back to any of them.
 *
 * An ordered list, because the steps are in an order. The current one carries
 * `aria-current="step"`, and done and skipped are said in words as well —
 * a colour and a glyph from a stylesheet are not a state anybody's screen
 * reader has to report.
 *
 * The words are an `aria-label` rather than a visually hidden span, and that
 * is not a preference. The drawing draws the tick and the turned arrow as
 * `::before` content (`Setup.css`), and **Chromium folds generated content
 * into the accessible name**: with a hidden span the name came out as
 * "✓ You — done" in a real browser and "You — done" under jsdom, so the unit
 * tests passed and the journeys did not. A label states the name outright and
 * both agree. It keeps the visible text inside it ("Backups" in "Backups,
 * skipped"), which is WCAG 2.5.3, and the glyph goes back to being decoration.
 */
function Strip({ current, state }) {
  const done = state?.done ?? [];
  const skipped = state?.skipped ?? [];
  /* Once this visit has finished setup the steps are no longer places to go
     (D108): the server refuses their writes, so the strip becomes a record of
     what happened rather than a row of links into a closed wizard. The pill
     is a `span` then, styled as the links are (`Setup.css`), and the state
     words are text rather than a label, since a name is a link's to state. */
  const closed = Boolean(state?.completed_at);
  return (
    <ol className="wiz" aria-label="The steps of setting up">
      {[...SETUP_STEPS, READY].map((s) => {
        const on = s.id === current;
        const isDone = !on && done.includes(s.id);
        const isSkipped = !on && skipped.includes(s.id);
        const said = isDone ? `${s.chip}, done` : isSkipped ? `${s.chip}, skipped` : undefined;
        return (
          <li key={s.id} className={cx(on && "is-on", isDone && "is-done", isSkipped && "is-skip")}>
            {closed ? (
              <span className="wiz__step" aria-current={on ? "step" : undefined}>
                {s.chip}
                {said && <span className="sr-only">{isDone ? ", done" : ", skipped"}</span>}
              </span>
            ) : (
              <a
                href={setupStepHref(s.id)}
                aria-current={on ? "step" : undefined}
                aria-label={said}
              >
                {s.chip}
              </a>
            )}
          </li>
        );
      })}
    </ol>
  );
}

/**
 * The foot of a step: the way on, and the way past.
 *
 * `onNext` may be a promise — a step that has something to save saves it
 * first and does not move on if the save failed, which is why the failure is
 * drawn here rather than swallowed by the navigation.
 */
function StepFoot({ step, leave, disabledWhy }) {
  return (
    <div className="row-wrap">
      <Button
        variant="primary"
        busy={leave.busy && leave.outcome === "done"}
        why={disabledWhy}
        onClick={() => leave.go("done")}
      >
        {step.next}
      </Button>
      <Button
        variant="ghost"
        busy={leave.busy && leave.outcome === "skipped"}
        onClick={() => leave.go("skipped")}
      >
        {step.id === "key" ? "Skip" : "Skip for now"}
      </Button>
    </div>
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
  "Wayside Table hasn’t loaded this step’s settings, so there is nothing to save. Wait for them to appear, or skip this step.";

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
      {run.error?.message ?? "The server did not say why."}
    </Banner>
  );
}

/* ── You (IS-251) ─────────────────────────────────────────────────────────── */

function YouStep({ user, foot }) {
  const name = user?.effective_display_name || user?.display_name || "this account";
  return (
    <>
      <p className="pub__lead">
        You signed in as <b>{name}</b>
        {user?.email ? ` (${user.email})` : ""}. This account becomes this server’s first
        administrator: it can see every account and every campaign’s settings, and nothing
        inside a campaign it is not in.
      </p>
      <p className="pub__small">Another administrator can be made later, in Admin → Users.</p>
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
    if (keep.error) throw new Error(`Keep the last: ${keep.error}`);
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
        "The backup is still running. It will be in Admin → Backup when it finishes.",
      );
    }
    if (row.status !== "success") {
      throw new Error(row.error_message || "The backup did not finish, and said no more.");
    }
    return verifyBackup(row.id);
  });

  const result = check.status === "done" ? check.result : null;
  const noRclone = c?.rclone_available === false && Boolean(form?.remote);

  return (
    <>
      <p className="pub__lead">
        Where a copy of everything goes, and how often. A backup that only lives on this
        machine dies with it.
      </p>

      {config.busy && <Busy>Reading this server’s backup settings…</Busy>}
      {config.failed && <Failed title="The backup settings would not load" run={config} />}

      {form && (
        <Form noValidate onSubmit={() => check.run()}>
          <div className="form__two">
            <Field
              label="On this machine, in"
              value={form.destination_path}
              hint={c?.backup_root ? `A folder under ${c.backup_root}.` : undefined}
              onChange={(e) => edit({ destination_path: e.target.value })}
            />
            <Field
              label="Keep the last"
              type="number"
              min="1"
              inputMode="numeric"
              value={form.retention_count}
              hint="Older ones are removed as new ones are taken."
              error={keepError}
              onChange={(e) => {
                setKeepError(null);
                edit({ retention_count: e.target.value });
              }}
            />
          </div>
          <Field
            label="And somewhere else"
            value={form.remote}
            placeholder="An rclone destination, if you have one"
            hint="Credentials belong in rclone’s own config, not here."
            error={
              noRclone
                ? "rclone is not installed in this image, so the copy off-host will fail. The backup itself is still written and kept."
                : undefined
            }
            onChange={(e) => edit({ remote: e.target.value })}
          />

          <div className="row-wrap">
            <Button type="submit" busy={check.busy}>
              Take one now, and read it back
            </Button>
            {check.busy && (
              <Busy since={check.since} usually="usually under a minute">
                Taking a backup and reading it back…
              </Busy>
            )}
            {result?.verified && (
              <Said ok>
                Took a backup and read it back
                {result.entries ? `: ${result.entries} tables` : ""}
                {result.size_bytes ? `, ${bytes(result.size_bytes)}` : ""}
                {ago(result.taken_at) ? `, ${ago(result.taken_at)}` : ""}.
              </Said>
            )}
            {result && !result.verified && (
              <Said>
                Took a backup, and could not read it back. {result.detail}
              </Said>
            )}
          </div>

          {check.failed && <Failed title="The backup did not run" run={check} />}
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
  whisper_config: "the transcriber’s key",
  llm_config: "the summarizer’s key",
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
      <p className="pub__lead">
        Wayside Table encrypts the bot’s token, the AI keys and the mail password with this
        key. <b>A backup restored without it cannot read any of them.</b>
      </p>
      <p>
        The key is <code>SECRET_KEY</code> in this server’s environment — the <code>.env</code>{" "}
        file beside <code>docker-compose.yml</code>. You set it; Wayside Table never shows it
        back, here or anywhere else, because it is the key everything else is encrypted with.
      </p>
      <p className="pub__small">
        Put a copy wherever you keep passwords, and not in the backup itself.
      </p>

      {health.busy && <Busy>Checking what this key can read…</Busy>}
      {health.failed && <Failed title="The check would not run" run={health} />}
      {h && total === 0 && (
        <Said ok>
          Nothing on this server is encrypted yet, so there is nothing to check. The moment
          you set the bot’s token or an AI key, this is the key that protects it.
        </Said>
      )}
      {h && total > 0 && unreadable.length === 0 && (
        <Said ok>
          All {total} encrypted settings can be read with the key this server is running
          with.
        </Said>
      )}
      {h && unreadable.length > 0 && (
        <Said>
          {unreadable.length} of {total} cannot be read with the key this server is running
          with: {listOf(unreadable)}. They were saved under a different key, and will have to
          be set again.
        </Said>
      )}
      {h && (h.plaintext?.length ?? 0) > 0 && (
        <p className="pub__small">
          {h.plaintext.length} of them are still stored in clear text and will be encrypted
          at the next restart: {listOf(h.plaintext)}.
        </p>
      )}

      <Check
        label="I have kept a copy somewhere safe"
        hint="Somewhere that is not this machine, and not the backup."
        checked={kept}
        onChange={setKept}
      />
      {/* The gate is the step's, not the page's: the box is the only thing
          that knows. The button stays in the tab order and says why it will
          not fire (`Button why`), and Skip is beside it either way — D70 is
          that nothing here blocks, and a gate you cannot walk past would. */}
      {foot(kept ? null : "Tick the box once you have a copy of the key.")}
    </>
  );
}

/* ── What is kept (IS-254) ────────────────────────────────────────────────── */

const AUDIO_MODES = [
  { value: "trash_after_approval", label: "Move it to the trash once approved" },
  { value: "retain_days", label: "Keep for" },
  { value: "retain_indefinitely", label: "Keep it" },
];

const TRANSCRIPT_MODES = [
  { value: "retain_indefinitely", label: "Keep them" },
  { value: "retain_months", label: "Keep for" },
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
      <p className="pub__lead">
        Every campaign starts from these. The consequence of each is beside it.
      </p>

      {policy.busy && <Busy>Reading what this server keeps…</Busy>}
      {policy.failed && <Failed title="The retention settings would not load" run={policy} />}

      {form && (
        <div>
          <div className="ret">
            <div className="ret__h">
              <b>Recordings</b>
              <span className="faint">the audio itself</span>
            </div>
            <Segmented
              label="What happens to a recording"
              options={AUDIO_MODES}
              value={form.audio_mode}
              onChange={(audio_mode) => edit({ audio_mode })}
            />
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
            <p className="form__hint">
              <Icon name="warning" /> Audio is the most personal thing this server will hold:
              it is everyone at the table, in their own voice.
            </p>
          </div>

          <div className="ret">
            <div className="ret__h">
              <b>Transcripts</b>
              <span className="faint">the words</span>
            </div>
            <Segmented
              label="What happens to a transcript"
              options={TRANSCRIPT_MODES}
              value={form.transcript_mode}
              onChange={(transcript_mode) => edit({ transcript_mode })}
            />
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
              A transcript that goes waits in the trash first, as audio does. Where audio has already
              gone, it is the only record of a session.
            </p>
          </div>
        </div>
      )}

      {/* The drawing says "A GM can be stricter, never looser", and the code
          does not do that: a campaign's override is validated but not clamped
          against the instance default, so a GM can set a longer span as easily
          as a shorter one. D24 makes this two numbers — a default and a cap —
          in lanes 3 and 9; until both land, the privacy page says what is true
          instead of what is intended, and so does this. */}
      <p className="pub__small">
        A campaign’s GM can set a different span for their own campaign. This is what this
        server does otherwise.
      </p>
      {foot()}
    </>
  );
}

/* ── The models (IS-255) ──────────────────────────────────────────────────── */

function AiStep({ foot, registerSave }) {
  const settings = useAsync(fetchBotSettings, { immediate: true });
  const s = settings.status === "done" ? settings.result : null;
  const [edits, setEdits] = useState({});
  const edit = (patch) => setEdits((e) => ({ ...e, ...patch }));
  const form = useMemo(
    () =>
      s && {
        whisper_endpoint_url: s.whisper_endpoint_url ?? "",
        llm_endpoint_url: s.llm_endpoint_url ?? "",
        llm_context_tokens: String(s.llm_context_tokens ?? 0),
        ...edits,
      },
    [s, edits],
  );

  const [windowError, setWindowError] = useState(null);

  const save = useCallback(async () => {
    if (!form) throw new Error(NOT_LOADED);
    const body = {
      whisper_endpoint_url: form.whisper_endpoint_url,
      llm_endpoint_url: form.llm_endpoint_url,
    };
    // Only when it was changed: it is shown as what is in effect, which may
    // only be worked out from the model's name, and sending that pins it.
    if (edits.llm_context_tokens !== undefined) {
      const read = readNumber(form.llm_context_tokens, CONTEXT_WINDOW_LIMITS);
      setWindowError(read.error ?? null);
      if (read.error) throw new Error(`How much it can read at once: ${read.error}`);
      body.llm_context_tokens = read.value;
    }
    await saveBotSettings(body);
  }, [form, edits]);

  useEffect(() => registerSave(save), [registerSave, save]);

  // The same two buttons Instance health uses (ADMIN-14), not a second set —
  // a test that drifts from the path it claims to test is worse than none.
  const test = useAsync(async () => {
    await save();
    const [asr, llm] = await Promise.all([testWhisper(), testLlm()]);
    return { asr, llm };
  });
  const said = test.status === "done" ? test.result : null;

  return (
    <>
      <p className="pub__lead">
        One turns speech into text, the other writes summaries. Without the first, sessions
        can be recorded but nothing is made from them.
      </p>

      {settings.busy && <Busy>Reading this server’s model settings…</Busy>}
      {settings.failed && <Failed title="The model settings would not load" run={settings} />}

      {form && (
        <Form onSubmit={() => test.run()}>
          <Field
            label="Transcriber"
            value={form.whisper_endpoint_url}
            placeholder="http://whisper:9000"
            onChange={(e) => edit({ whisper_endpoint_url: e.target.value })}
          />
          <Field
            label="Summarizer"
            value={form.llm_endpoint_url}
            placeholder="http://ollama:11434/v1"
            onChange={(e) => edit({ llm_endpoint_url: e.target.value })}
          />
          <ContextWindowField
            value={form.llm_context_tokens}
            error={windowError}
            onChange={(text) => {
              setWindowError(null);
              edit({ llm_context_tokens: text });
            }}
            current={s.llm_context_tokens}
          />

          <div className="row-wrap">
            <Button type="submit" busy={test.busy}>
              Test both
            </Button>
            {test.busy && (
              <Busy since={test.since} usually="usually a few seconds">
                Asking both of them…
              </Busy>
            )}
          </div>

          {said && (
            <>
              <Said ok={Boolean(said.asr?.ok)}>
                {said.asr?.ok
                  ? `Transcribed a test clip${
                      said.asr.elapsed_ms ? ` in ${(said.asr.elapsed_ms / 1000).toFixed(1)} s` : ""
                    }.`
                  : `The transcriber did not answer: ${said.asr?.error ?? "no reason given"}.`}
              </Said>
              <Said ok={Boolean(said.llm?.ok) && (said.llm?.gaps?.length ?? 0) === 0}>
                {said.llm?.ok
                  ? `The summarizer answered${
                      said.llm.elapsed_ms ? ` in ${(said.llm.elapsed_ms / 1000).toFixed(1)} s` : ""
                    }.`
                  : `The summarizer did not answer: ${said.llm?.error ?? "no reason given"}.`}
                {(said.llm?.gaps ?? []).map((gap) => (
                  <span key={gap.code}>
                    {" "}
                    {gap.title}: {gap.consequence}
                  </span>
                ))}
              </Said>
            </>
          )}

          {test.failed && <Failed title="The test would not run" run={test} />}
        </Form>
      )}

      {foot()}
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
      <p className="pub__lead">
        The bot records voice and posts what happens. Without it, a campaign can still be
        scheduled by email.
      </p>

      {settings.busy && <Busy>Reading this server’s bot settings…</Busy>}
      {settings.failed && <Failed title="The bot settings would not load" run={settings} />}

      {form && (
        <Form onSubmit={() => check.run()}>
          <Field
            label="Where the bot runs"
            value={form.bot_url}
            placeholder="http://bot:8081"
            onChange={(e) => edit({ bot_url: e.target.value })}
          />

          {madeKey ? (
            <>
              <div className="keyshow">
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
              <p className="pub__small" role="status">
                {copied === "no" ? "This browser didn’t copy it: select it and copy it yourself." : `Made for you${copied ? ", and copied" : ""}.`} Put it in the bot’s environment; it
                is not shown again.
              </p>
            </>
          ) : (
            <div className="row-wrap">
              <Button busy={make.busy} onClick={() => make.run()}>
                {hasKey ? "Make a new key" : "Make the bot’s key"}
              </Button>
              <span className="faint">
                {hasKey
                  ? "This server already shares a key with the bot. A new one stops the running bot until its environment has the new one."
                  : "The bot and this server share a key. It is shown once, here."}
              </span>
            </div>
          )}
          {make.failed && <Failed title="The key was not made" run={make} />}

          <div className="row-wrap">
            <Button type="submit" busy={check.busy}>
              Check the bot is signed in
            </Button>
            {check.busy && (
              <Busy since={check.since} usually="five seconds at most">
                Asking the bot…
              </Busy>
            )}
            {answer && (
              <Said ok={Boolean(answer.key_ok && answer.discord === "ready")}>
                {answer.key_ok && answer.discord === "ready"
                  ? `Signed in as ${answer.user}${
                      answer.guild_count != null
                        ? `, in ${answer.guild_count} server${answer.guild_count === 1 ? "" : "s"}`
                        : ""
                    }.`
                  : (answer.detail ??
                    (answer.discord === "disabled"
                      ? "The bot answered, but it is not signed in to Discord."
                      : "The bot did not answer."))}
              </Said>
            )}
          </div>
          {check.failed && <Failed title="The check would not run" run={check} />}
        </Form>
      )}

      {foot()}
    </>
  );
}

/* ── Ready (IS-257, IS-258) ───────────────────────────────────────────────── */

const count = (n) => (n === 1 ? "One thing" : `${n} things`);

function ReadyStep({ state, finish }) {
  const skipped = state?.skipped ?? [];
  const waiting = SETUP_STEPS.filter((s) => skipped.includes(s.id));

  return (
    <>
      <p className="pub__lead">
        {waiting.length === 0
          ? "Wayside Table is running, and nothing was left out."
          : `Wayside Table is running. ${count(waiting.length)} ${
              waiting.length === 1 ? "was" : "were"
            } skipped, and ${waiting.length === 1 ? "it is" : "they are"} waiting in Admin.`}
      </p>

      {finish.busy && <Busy>Finishing…</Busy>}
      {finish.failed && <Failed title="Setup was not marked finished" run={finish} />}

      {waiting.length > 0 && (
        <ul className="skipped">
          {waiting.map((s) => (
            <li key={s.id}>
              <Icon name="warning" />
              <span>
                <b>{s.waiting[0]}</b> {s.waiting[1]}
              </span>
              {/* In Admin, not back in here: this visit has just finished
                  setup, and a finished setup is closed (D108). A step nothing
                  in Admin does — the key — is said, with nowhere to go. */}
              {adminStepHref(s.id) && <a href={adminStepHref(s.id)}>{s.fix}</a>}
            </li>
          ))}
        </ul>
      )}

      <div className="row-wrap">
        <Button variant="primary" href="/campaigns/new">
          Make the first campaign
        </Button>
      </div>
    </>
  );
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
  const foot = (disabledWhy) =>
    step ? (
      <StepFoot step={step} leave={{ busy: leave.busy, outcome, go }} disabledWhy={disabledWhy} />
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

  /* The drawing's head is the plain wordmark, and its body carries the eyebrow
     "Setting up this server" above each step's title. Here the head is the
     frame's crumb instead — `Wayside Table › Setting up this server`, whose
     wordmark is a real link to `/`, which for a signed-in administrator is
     Home. That is D70 in one link: this has to be a page somebody can walk
     away from, and under the plain wordmark the only doors on it were the
     footer's five, none of which leads back into the app. The eyebrow then
     goes, because it had become the same sentence twice one line apart —
     something looking at the built page showed and reading it did not. */
  return (
    <PublicPage head={TITLE} className="setup">
      <h1 ref={title} tabIndex={-1}>
        {heading}
      </h1>
      <Strip current={current ?? SETUP_STEPS[0].id} state={state} />

      {load.busy && !state && <Busy>Reading how far this server has got…</Busy>}
      {load.failed && !state && <Failed title="Setting up could not be started" run={load} />}
      {leave.failed && <Failed title="That step was not recorded" run={leave} />}

      {state && !alreadySetUp && (current === READY.id ? <ReadyStep state={state} finish={finish} /> : body)}
    </PublicPage>
  );
}
