/**
 * ADMIN-4 · AI models (AD-030 to AD-076, API-012, API-013; ADMIN-8's wiki
 * pipeline, AD-099 to AD-101).
 *
 * The first of `BotSettings`' forty-nine fields, split by address (§2.11):
 * what the two models can and cannot do, first, then the transcriber and the
 * summariser themselves, then how the work is done — the summary mode
 * (`API-012`/`API-013`, a server switch with no screen until now) beside the
 * wiki pipeline's (ADMIN-8, a tab of its own before) — and last, whether a
 * campaign may bring its own. AI usage & speed and Discord are their own
 * pages now; Instance health always was.
 *
 * **Test works on what is typed** (AD-062, AD-073, A10, D147), saved or not,
 * so it is shown unconditionally rather than only once a side is configured —
 * the whole reason to add it was testing an address before saving it.
 *
 * **Departure (A11.1).** The speech-to-text test sends a second of silence,
 * so it cannot show "a line of transcript". It shows "Answered in `n` ms ·
 * Whisper" — no transcript line — where the LLM test's line still quotes the
 * model's own reply, which is real content rather than a canned probe.
 *
 * **Departure ("who uses their own").** `uses_own_ai` says a campaign has its
 * own transcriber *or* summariser, not which; the drawing's "The Amberwake
 * Accord's summariser" claims a side the list endpoint does not carry, so
 * this names the campaign only.
 */

import { useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Choices,
  Field,
  Form,
  FormActions,
  Icon,
  Section,
  Select,
  Toggle,
  useAsync,
  useLeaveGuard,
} from "../../ui/index.js";
import {
  fetchAiCapabilities,
  fetchBotSettings,
  saveBotSettings,
  testLlm,
  testWhisper,
} from "../../api/users.js";
import { fetchAdminCampaigns } from "../../api/admin.js";
import { landSave } from "../../utils/landSave.js";
import { whyNot } from "../../utils/plainError.js";
import { readNumbers } from "../../utils/readNumber.js";
import { sameService } from "../../utils/sameService.js";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";
import { CONTEXT_WINDOW_LIMITS, ContextWindowField } from "./ContextWindowField.jsx";

const ASR_PROVIDER_LABELS = {
  local_whisper: "Bundled WhisperX (local)",
  openai: "OpenAI-compatible (OpenAI, Groq, …)",
  assemblyai: "AssemblyAI",
};

// Mirrored from the DEFAULT_MODEL(S) in app/providers/asr_*.py — a placeholder
// only, so the worst a drift here can do is show a stale hint.
const ASR_MODEL_DEFAULTS = [
  ["api.openai.com", "whisper-1"],
  ["api.groq.com", "whisper-large-v3-turbo"],
  ["assemblyai.com", "assemblyai-stt-3-7"],
];

function asrModelHint(endpointUrl) {
  let host;
  try {
    host = new URL(endpointUrl).hostname.toLowerCase();
  } catch {
    return "e.g. whisper-large-v3-turbo";
  }
  for (const [known, model] of ASR_MODEL_DEFAULTS) {
    if (host === known || host.endsWith(`.${known}`)) return `${model} (default)`;
  }
  return "e.g. whisper-large-v3-turbo";
}

// The server's limits (`VAD_MIN_SILENCE_MS_RANGE`, `VAD_NOISE_FLOOR_DB_RANGE`).
const VAD_LIMITS = {
  vad_min_silence_ms: { min: 100, max: 60000 },
  vad_noise_floor_db: { min: -60, max: -10 },
};

/** The server's limits (`ASK_DAILY_LIMIT_RANGE`). */
const ASK_LIMITS = { min: 0, max: 1000 };

const SEVERITY = {
  high: { label: "High impact", kind: "live" },
  medium: { label: "Worth knowing", kind: "warn" },
  low: { label: "Minor", kind: "default" },
};

/** One side's line in the capability panel: what it is, or why it is not
 *  configured. */
function sideLine(side) {
  if (!side) return null;
  if (!side.configured) {
    return <span className="faint">Nothing set{side.detail ? ` — ${side.detail}` : ""}</span>;
  }
  return (
    <>
      <code>{side.provider}</code>
      {side.provider_pinned === false && <span className="faint"> (worked out from the address)</span>}
      {side.model ? ` · ${side.model}` : ""}
      {side.context_tokens ? ` · reads ${side.context_tokens.toLocaleString()} tokens at once` : ""}
    </>
  );
}

function CapabilityPanel() {
  const load = useAsync(fetchAiCapabilities, { immediate: true });
  return (
    <Section
      first
      title={<><Icon name="settings" /> What your AI can and can’t do</>}
    >
      {load.failed ? (
        <Banner kind="warn" title="Could not work it out" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          The models themselves may be fine; the check didn’t finish.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Working out what your models can do…</Busy>
      ) : (
        <div className="caps">
          {/* `.kv` stacks label and value at phone width (#879 item 3), so a
              long value like "local_whisper · large-v3" gets its own line
              instead of being squeezed into a sliver beside a long label. */}
          <dl className="kv">
            <dt>Turning speech into text</dt>
            <dd>{sideLine(load.result.asr)}</dd>
            <dt>Summaries, recaps and drafts</dt>
            <dd>{sideLine(load.result.llm)}</dd>
          </dl>
          {load.result.gaps.length === 0 ? (
            <p style={{ margin: "var(--sp-3) 0 0" }}>
              <Icon name="good" /> Everything Wayside Table asks of them, they can do.
            </p>
          ) : (
            <ul>
              {load.result.gaps.map((gap) => {
                const sev = SEVERITY[gap.severity] ?? SEVERITY.low;
                return (
                  <li key={gap.code}>
                    <Chip kind={sev.kind}>{sev.label}</Chip>
                    <span>
                      <b>{gap.title}</b> {gap.consequence}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </Section>
  );
}

/** A Test button and its answer — what is typed, saved or not (A10, D147).
 *  `run` calls the typed endpoint; `silent` drops the reply's own words
 *  (A11.1, for the transcript a silent probe cannot produce). */
function TestRow({ run, silent = false }) {
  const test = useAsync(run);
  return (
    <>
      <div className="row-wrap">
        <Button type="button" size="sm" busy={test.busy} onClick={() => test.run()}>
          {test.busy ? "Testing…" : "Test it"}
        </Button>
        <span role="status">
          {test.status === "done" && test.result.ok && (
            <span className="verdict faint">
              <Icon name="good" />
              Answered in {test.result.elapsed_ms} ms
              {!silent && test.result.response && ` · “${test.result.response}”`}
              {test.result.provider && ` · ${test.result.provider}`}
              {test.result.provider_pinned === false && " (worked out from the address)"}
              {test.result.gaps?.length > 0 && (
                <>
                  {" · "}
                  <b>
                    {test.result.gaps.length} thing{test.result.gaps.length === 1 ? "" : "s"} worth knowing, above
                  </b>
                </>
              )}
            </span>
          )}
        </span>
        {test.status === "done" && !test.result.ok && (
          <span className="verdict bad" role="alert">
            <Icon name="warning" />
            {test.result.error}
          </span>
        )}
        {test.failed && (
          <span className="verdict bad" role="alert">
            <Icon name="warning" />
            {whyNot(test.error, "run the test")}
          </span>
        )}
      </div>
      {test.status === "done" && test.result.detail && <p className="form__hint">{test.result.detail}</p>}
      <p className="form__hint">Tests what is in the form now, saved or not.</p>
    </>
  );
}

/** One side's key. It is kept only while its address is the same service, so
 *  the box says so as soon as the address above it changes (#1623). */
function KeyField({ value, onChange, isSet, moved, removeLabel, onRemove, removing }) {
  return (
    <>
      <Field
        label="Key"
        type="password"
        autoComplete="new-password"
        placeholder={isSet && !moved ? "A key is set. Leave blank to keep it." : "No key set"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        hint={isSet && moved ? "The saved key is for the old address. Saving removes it, so type a key if this one needs it." : undefined}
      />
      {isSet && (
        <div className="row-wrap">
          <Button type="button" variant="ghost" size="sm" busy={removing} onClick={onRemove}>
            {removeLabel}
          </Button>
        </div>
      )}
    </>
  );
}

function WhisperSection({ form, set, settings, errors, removeKey }) {
  const asrOptions = [
    {
      value: "auto",
      label:
        settings.asr_provider_resolved && !settings.asr_provider
          ? `Work it out from the address (now ${ASR_PROVIDER_LABELS[settings.asr_provider_resolved] ?? settings.asr_provider_resolved})`
          : "Work it out from the address",
    },
    ...(settings.asr_provider_choices ?? []).map((p) => ({ value: p, label: ASR_PROVIDER_LABELS[p] ?? p })),
  ];

  return (
    <Section
      title={<><Icon name="record" /> Turning speech into text</>}
      head={settings.whisper_configured ? <Chip kind="on">Set up</Chip> : <Chip>Not set up</Chip>}
    >
      <Field
        label="Where it runs"
        type="url"
        placeholder="http://…"
        value={form.whisper_endpoint_url}
        onChange={(e) => set("whisper_endpoint_url")(e.target.value)}
        hint={<><Icon name="warning" /> Every recording on this server is uploaded here unless its campaign brings its own.</>}
      />
      <Select
        label="Kind of server"
        value={form.asr_provider}
        onChange={(e) => set("asr_provider")(e.target.value)}
        options={asrOptions}
        hint="Worked out from the address’s name, which can be wrong. Choose one if it is."
      />
      <Field
        label="Model"
        placeholder={asrModelHint(form.whisper_endpoint_url)}
        value={form.asr_model}
        onChange={(e) => set("asr_model")(e.target.value)}
      />
      <KeyField
        value={form.whisper_api_key}
        onChange={set("whisper_api_key")}
        isSet={settings.whisper_api_key_set}
        moved={!sameService(form.whisper_endpoint_url, settings.whisper_endpoint_url)}
        removeLabel="Remove the transcriber key"
        onRemove={() => removeKey.run({ clear_whisper_key: true })}
        removing={removeKey.busy}
      />
      <TestRow
        silent
        run={() =>
          testWhisper({
            endpoint_url: form.whisper_endpoint_url,
            provider: form.asr_provider,
            model: form.asr_model,
            api_key: form.whisper_api_key,
          })
        }
      />
      <Toggle
        label="Trim silence before transcribing"
        hint="Sends less audio, so it is faster and cheaper. Turn it off if quiet speakers go missing from transcripts."
        checked={form.vad_trim_enabled}
        onChange={set("vad_trim_enabled")}
      />
      {form.vad_trim_enabled && (
        <>
          <Field
            label="Silence longer than"
            type="number"
            style={{ maxWidth: "7rem" }}
            value={form.vad_min_silence_ms}
            error={errors?.vad_min_silence_ms}
            onChange={(e) => set("vad_min_silence_ms")(e.target.value)}
            hint="ms is cut."
          />
          <Field
            label="Anything quieter than"
            type="number"
            style={{ maxWidth: "7rem" }}
            value={form.vad_noise_floor_db}
            error={errors?.vad_noise_floor_db}
            onChange={(e) => set("vad_noise_floor_db")(e.target.value)}
            hint="dB counts as silence."
          />
        </>
      )}
    </Section>
  );
}

function LlmSection({ form, set, settings, errors, removeKey }) {
  const llmOptions = [
    {
      value: "auto",
      label:
        settings.llm_provider_resolved && !settings.llm_provider
          ? `Work it out from the address (now ${settings.llm_provider_resolved})`
          : "Work it out from the address",
    },
    ...(settings.llm_provider_choices ?? []).map((p) => ({ value: p, label: p })),
  ];

  return (
    <Section
      title={<><Icon name="recap" /> Summaries, recaps and drafts</>}
      head={settings.llm_configured ? <Chip kind="on">Set up</Chip> : <Chip>Not set up</Chip>}
    >
      <Field
        label="Where it runs"
        type="url"
        placeholder="https://api.openai.com/v1"
        value={form.llm_endpoint_url}
        onChange={(e) => set("llm_endpoint_url")(e.target.value)}
      />
      <Select
        label="Kind of server"
        value={form.llm_provider}
        onChange={(e) => set("llm_provider")(e.target.value)}
        options={llmOptions}
        hint="Detection matches on the URL and falls back to llama.cpp otherwise. Set this explicitly for a gateway or reverse proxy on your own domain."
      />
      <Field
        label="Model"
        placeholder="gpt-6-luna"
        value={form.llm_model}
        onChange={(e) => set("llm_model")(e.target.value)}
      />
      <KeyField
        value={form.llm_api_key}
        onChange={set("llm_api_key")}
        isSet={settings.llm_api_key_set}
        moved={!sameService(form.llm_endpoint_url, settings.llm_endpoint_url)}
        removeLabel="Remove the summarizer key"
        onRemove={() => removeKey.run({ clear_llm_key: true })}
        removing={removeKey.busy}
      />
      <ContextWindowField
        value={form.llm_context_tokens}
        onChange={set("llm_context_tokens")}
        error={errors?.llm_context_tokens}
        current={settings.llm_context_tokens}
      />
      <TestRow
        run={() =>
          testLlm({
            endpoint_url: form.llm_endpoint_url,
            provider: form.llm_provider,
            model: form.llm_model,
            api_key: form.llm_api_key,
          })
        }
      />
    </Section>
  );
}

const SUMMARY_MODES = [
  {
    value: "beats",
    title: "From checked events (recommended)",
    description:
      "Lists what happened, checks each event against the transcript, then writes. Slower, and far fewer invented details.",
  },
  {
    value: "prose",
    title: "Straight to prose",
    description: "The older way, kept to fall back on for 1 release. About a third of the time; checks nothing.",
  },
];

const WIKI_MODES = [
  {
    value: "multi_pass",
    title: "Several passes (recommended)",
    description: "Finds the people, places and things first, then drafts each. Better suggestions, more calls.",
  },
  {
    value: "single_pass",
    title: "1 pass",
    description: "1 call per session. For a slow or small model that struggles with several.",
  },
];

function WorkModes({ form, set, errors }) {
  return (
    <Section title={<><Icon name="settings" /> How the work is done</>}>
      <Choices
        legend="Summaries"
        name="summary-mode"
        options={SUMMARY_MODES}
        value={form.summarisation_mode}
        onChange={set("summarisation_mode")}
      />
      <Choices
        legend="Wiki suggestions"
        name="wiki-mode"
        options={WIKI_MODES}
        value={form.lore_pipeline_mode}
        onChange={set("lore_pipeline_mode")}
      />
      <Field
        label="Questions a day for each person"
        type="number"
        style={{ maxWidth: "7rem" }}
        value={form.ask_daily_limit}
        error={errors?.ask_daily_limit}
        onChange={(e) => set("ask_daily_limit")(e.target.value)}
        hint="With /ask in Discord. 0 is no limit."
      />
    </Section>
  );
}

function OwnModels({ form, set }) {
  const campaigns = useAsync(fetchAdminCampaigns, { immediate: true });
  const usingOwn = campaigns.status === "done" ? campaigns.result.filter((c) => c.uses_own_ai) : [];
  return (
    <Section title={<><Icon name="campaigns" /> Campaigns’ own models</>}>
      <Toggle
        label="Let campaigns bring their own"
        hint="A GM can then point their campaign at their own transcriber or summarizer, in its Recording settings."
        checked={form.allow_campaign_ai_overrides}
        onChange={set("allow_campaign_ai_overrides")}
      />
      {usingOwn.length > 0 && (
        <p className="form__hint">
          {form.allow_campaign_ai_overrides ? (
            <>
              {usingOwn.length === 1 ? "1 campaign uses its own now" : `${usingOwn.length} campaigns use their own now`}:{" "}
              {usingOwn.map((c) => c.name).join(", ")}.
            </>
          ) : (
            <>
              Off. <b>
                {usingOwn.length === 1 ? "1 campaign has its own" : `${usingOwn.length} campaigns have their own`} set
              </b>
              : {usingOwn.map((c) => c.name).join(", ")}. Kept, not used, and applies again if this goes back on.
            </>
          )}
        </p>
      )}
    </Section>
  );
}

/** The form for what the server says is stored. Numbers are kept as typed, so
 *  an emptied box is an error on that box and never a 0 (#1622). */
const formFor = (settings) => ({
  whisper_endpoint_url: settings.whisper_endpoint_url || "",
  whisper_api_key: "",
  llm_endpoint_url: settings.llm_endpoint_url || "",
  llm_api_key: "",
  llm_model: settings.llm_model || "",
  llm_context_tokens: String(settings.llm_context_tokens ?? 0),
  llm_provider: settings.llm_provider || "auto",
  asr_provider: settings.asr_provider || "auto",
  asr_model: settings.asr_model || "",
  vad_trim_enabled: settings.vad_trim_enabled ?? true,
  vad_min_silence_ms: String(settings.vad_min_silence_ms ?? 2000),
  vad_noise_floor_db: String(settings.vad_noise_floor_db ?? -45),
  allow_campaign_ai_overrides: settings.allow_campaign_ai_overrides ?? false,
  ask_daily_limit: String(settings.ask_daily_limit ?? 20),
  summarisation_mode: settings.summarisation_mode ?? "beats",
  lore_pipeline_mode: settings.lore_pipeline_mode ?? "multi_pass",
});

function ModelsForm({ initial }) {
  const [settings, setSettings] = useState(initial);
  const [form, setForm] = useState(() => formFor(initial));
  const [dirty, settle] = useUnsavedForm(form);
  useLeaveGuard(dirty, "AI models");
  const [errors, setErrors] = useState(null);
  const set = (key) => (value) => {
    // "Saved" isn't true of a form edited since.
    if (save.status === "done") save.reset();
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((e) => (e?.[key] ? { ...e, [key]: undefined } : e));
  };

  // One request, so a refusal leaves everything as it was, and the form is
  // redrawn from the answer rather than from what was sent (#1679).
  const save = useAsync(async (body) => {
    const updated = await saveBotSettings(body);
    setSettings(updated);
    setForm((now) => landSave(now, form, formFor(updated)));
    settle(formFor(updated));
  });
  // Its own request: only the key goes, and unsaved edits stay in the form.
  const removeKey = useAsync(async (body) => {
    setSettings(await saveBotSettings(body));
  });

  const submit = () => {
    const boxes = { ask_daily_limit: [form.ask_daily_limit, ASK_LIMITS] };
    // Shown as what is in effect, which may only be worked out from the
    // model's name. Sent back untouched it would be pinned.
    if (form.llm_context_tokens !== formFor(settings).llm_context_tokens) {
      boxes.llm_context_tokens = [form.llm_context_tokens, CONTEXT_WINDOW_LIMITS];
    }
    // Hidden while the trim is off, so not sent and not a reason to refuse.
    if (form.vad_trim_enabled) {
      for (const [key, limits] of Object.entries(VAD_LIMITS)) boxes[key] = [form[key], limits];
    }
    const read = readNumbers(boxes);
    setErrors(read.errors);
    if (read.errors) {
      save.reset();
      return;
    }
    const body = { ...form, ...read.values };
    for (const key of ["llm_context_tokens", ...Object.keys(VAD_LIMITS)]) {
      if (!(key in boxes)) delete body[key];
    }
    save.run(body);
  };

  return (
    <Form onSubmit={submit}>
      <CapabilityPanel />
      <WhisperSection form={form} set={set} settings={settings} errors={errors} removeKey={removeKey} />
      <LlmSection form={form} set={set} settings={settings} errors={errors} removeKey={removeKey} />
      <WorkModes form={form} set={set} errors={errors} />
      <OwnModels form={form} set={set} />
      {save.status === "done" && <Banner kind="quiet" title="Saved">The next recording uses these.</Banner>}
      {save.failed && (
        <Banner kind="warn" title="Not saved">
          {whyNot(save.error, "save this")}
        </Banner>
      )}
      {removeKey.failed && (
        <Banner kind="warn" title="Key not removed">
          {whyNot(removeKey.error, "remove the key")} The key is still set.
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function AdminAi() {
  const load = useAsync(fetchBotSettings, { immediate: true });

  return (
    <AdminDoc
      section="AI models"
      lead="The 2 models every campaign uses unless it brings its own: one turns speech into text, the other writes summaries, recaps and drafts."
    >
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <ModelsForm initial={load.result} />
      )}
    </AdminDoc>
  );
}
