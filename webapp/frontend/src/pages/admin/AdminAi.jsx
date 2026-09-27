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
} from "../../ui/index.js";
import {
  fetchAiCapabilities,
  fetchBotSettings,
  fetchSummarisationMode,
  saveBotSettings,
  saveSummarisationMode,
  testLlm,
  testWhisper,
} from "../../api/users.js";
import { fetchAdminCampaigns } from "../../api/admin.js";
import { fetchLorePipelineMode, setLorePipelineMode } from "../../api/sessions.js";
import { AdminDoc } from "./AdminDoc.jsx";

const ASR_PROVIDER_LABELS = {
  local_whisper: "Bundled WhisperX (local)",
  openai: "OpenAI-compatible (OpenAI, Groq, …)",
};

// Mirrored from app/providers/asr_openai.py::DEFAULT_MODELS — a placeholder
// only, so the worst a drift here can do is show a stale hint.
const ASR_MODEL_DEFAULTS = [
  ["api.openai.com", "whisper-1"],
  ["api.groq.com", "whisper-large-v3-turbo"],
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
      title={<><Icon name="settings" /> What your AI can and cannot do</>}
    >
      {load.failed ? (
        <Banner kind="warn" title="Could not work it out" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          The models themselves may be fine; the check did not finish.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Working out what your models can do…</Busy>
      ) : (
        <div className="caps">
          {/* Not `<dl className="kv">`: its two-column grid squeezes the
              value column down to a sliver at 390px when the label is long,
              wrapping "local_whisper · large-v3" one character per line. A
              stacked line reads the same at every width. */}
          <p style={{ margin: 0 }}>
            <b>Turning speech into text:</b> {sideLine(load.result.asr)}
          </p>
          <p style={{ margin: "var(--sp-1) 0 0" }}>
            <b>Summaries, recaps and drafts:</b> {sideLine(load.result.llm)}
          </p>
          {load.result.gaps.length === 0 ? (
            <p style={{ margin: "var(--sp-3) 0 0" }}>
              <Icon name="good" /> Everything Quest Board asks of them, they can do.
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
        {test.status === "done" && (
          test.result.ok ? (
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
          ) : (
            <span className="verdict bad" role="alert">
              <Icon name="warning" />
              {test.result.error}
            </span>
          )
        )}
        {test.failed && (
          <span className="verdict bad" role="alert">
            <Icon name="warning" />
            {test.error?.message}
          </span>
        )}
      </div>
      {test.status === "done" && test.result.detail && <p className="form__hint">{test.result.detail}</p>}
      <p className="form__hint">Tests what is in the form now, saved or not.</p>
    </>
  );
}

function WhisperSection({ form, set, settings }) {
  const asrOptions = [
    {
      value: "auto",
      label:
        settings.asr_provider_resolved && !settings.asr_provider
          ? `Work it out from the address — currently ${ASR_PROVIDER_LABELS[settings.asr_provider_resolved] ?? settings.asr_provider_resolved}`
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
        hint="Worked out from the address's name, which can be wrong. Choose one if it is."
      />
      <Field
        label="Model"
        placeholder={asrModelHint(form.whisper_endpoint_url)}
        value={form.asr_model}
        onChange={(e) => set("asr_model")(e.target.value)}
      />
      <Field
        label="Key"
        type="password"
        autoComplete="new-password"
        placeholder={settings.whisper_configured ? "A key is set. Leave blank to keep it." : "No key set"}
        value={form.whisper_api_key}
        onChange={(e) => set("whisper_api_key")(e.target.value)}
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
        hint="Sends less audio, so it is faster and cheaper. Off until you have checked it keeps quiet speakers."
        checked={form.vad_trim_enabled}
        onChange={set("vad_trim_enabled")}
      />
      {form.vad_trim_enabled && (
        <>
          <Field
            label="Silence longer than"
            type="number"
            min="1"
            style={{ maxWidth: "7rem" }}
            value={form.vad_min_silence_ms}
            onChange={(e) => set("vad_min_silence_ms")(Number(e.target.value))}
            hint="ms is cut."
          />
          <Field
            label="Anything quieter than"
            type="number"
            max="0"
            style={{ maxWidth: "7rem" }}
            value={form.vad_noise_floor_db}
            onChange={(e) => set("vad_noise_floor_db")(Number(e.target.value))}
            hint="dB counts as silence."
          />
        </>
      )}
    </Section>
  );
}

function LlmSection({ form, set, settings }) {
  const llmOptions = [
    {
      value: "auto",
      label:
        settings.llm_provider_resolved && !settings.llm_provider
          ? `Work it out from the address — currently ${settings.llm_provider_resolved}`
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
        placeholder="gpt-4o"
        value={form.llm_model}
        onChange={(e) => set("llm_model")(e.target.value)}
      />
      <Field
        label="Key"
        type="password"
        autoComplete="new-password"
        placeholder={settings.llm_configured ? "A key is set. Leave blank to keep it." : "No key set"}
        value={form.llm_api_key}
        onChange={(e) => set("llm_api_key")(e.target.value)}
      />
      <Field
        label="How much it can read at once"
        type="number"
        min="0"
        value={form.llm_context_tokens}
        onChange={(e) => set("llm_context_tokens")(Number(e.target.value) || 0)}
        hint={
          <>
            Tokens. 0 works it out from the model's name. Set it explicitly for a self-hosted llama.cpp server: its
            usable window is <code>--ctx-size</code> divided by <code>--parallel</code>.
            {settings.llm_context_tokens ? (
              <> Currently in effect: <b>{settings.llm_context_tokens.toLocaleString()}</b> tokens.</>
            ) : null}
          </>
        }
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
    description: "The older way, kept to fall back on for one release. About a third of the time; checks nothing.",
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
    title: "One pass",
    description: "One call per session. For a slow or small model that struggles with several.",
  },
];

function WorkModes({ form, set }) {
  return (
    <Section title={<><Icon name="settings" /> How the work is done</>}>
      <Choices
        legend="Summaries"
        name="summary-mode"
        options={SUMMARY_MODES}
        value={form.summary_mode}
        onChange={set("summary_mode")}
      />
      <Choices
        legend="Wiki suggestions"
        name="wiki-mode"
        options={WIKI_MODES}
        value={form.wiki_mode}
        onChange={set("wiki_mode")}
      />
    </Section>
  );
}

function OwnModels({ form, set }) {
  const campaigns = useAsync(fetchAdminCampaigns, { immediate: true });
  const usingOwn = campaigns.status === "done" ? campaigns.result.filter((c) => c.uses_own_ai) : [];
  return (
    <Section title={<><Icon name="campaigns" /> Campaigns' own models</>}>
      <Toggle
        label="Let campaigns bring their own"
        hint="A GM can then point their campaign at their own transcriber or summariser, in its Recording settings."
        checked={form.allow_campaign_ai_overrides}
        onChange={set("allow_campaign_ai_overrides")}
      />
      {usingOwn.length > 0 && (
        <p className="form__hint">
          {form.allow_campaign_ai_overrides ? (
            <>
              {usingOwn.length === 1 ? "One campaign uses its own now" : `${usingOwn.length} campaigns use their own now`}:{" "}
              {usingOwn.map((c) => c.name).join(", ")}.
            </>
          ) : (
            <>
              Off. <b>
                {usingOwn.length === 1 ? "One campaign has its own" : `${usingOwn.length} campaigns have their own`} set
              </b>
              : {usingOwn.map((c) => c.name).join(", ")}. Kept, not used, and applies again if this goes back on.
            </>
          )}
        </p>
      )}
    </Section>
  );
}

function ModelsForm({ settings, summaryMode, wikiMode }) {
  const [form, setForm] = useState(() => ({
    whisper_endpoint_url: settings.whisper_endpoint_url || "",
    whisper_api_key: "",
    llm_endpoint_url: settings.llm_endpoint_url || "",
    llm_api_key: "",
    llm_model: settings.llm_model || "",
    llm_context_tokens: settings.llm_context_tokens ?? 0,
    llm_provider: settings.llm_provider || "auto",
    asr_provider: settings.asr_provider || "auto",
    asr_model: settings.asr_model || "",
    vad_trim_enabled: settings.vad_trim_enabled ?? false,
    vad_min_silence_ms: settings.vad_min_silence_ms ?? 2000,
    vad_noise_floor_db: settings.vad_noise_floor_db ?? -30,
    allow_campaign_ai_overrides: settings.allow_campaign_ai_overrides ?? false,
    summary_mode: summaryMode,
    wiki_mode: wikiMode,
  }));
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));

  const save = useAsync(async () => {
    await Promise.all([
      saveBotSettings({
        whisper_endpoint_url: form.whisper_endpoint_url,
        whisper_api_key: form.whisper_api_key,
        llm_endpoint_url: form.llm_endpoint_url,
        llm_api_key: form.llm_api_key,
        llm_model: form.llm_model,
        llm_context_tokens: form.llm_context_tokens,
        llm_provider: form.llm_provider,
        asr_provider: form.asr_provider,
        asr_model: form.asr_model,
        vad_trim_enabled: form.vad_trim_enabled,
        vad_min_silence_ms: form.vad_min_silence_ms,
        vad_noise_floor_db: form.vad_noise_floor_db,
        allow_campaign_ai_overrides: form.allow_campaign_ai_overrides,
      }),
      saveSummarisationMode(form.summary_mode),
      setLorePipelineMode(form.wiki_mode),
    ]);
    setForm((f) => ({ ...f, whisper_api_key: "", llm_api_key: "" }));
  });

  return (
    <Form onSubmit={() => save.run()}>
      <CapabilityPanel />
      <WhisperSection form={form} set={set} settings={settings} />
      <LlmSection form={form} set={set} settings={settings} />
      <WorkModes form={form} set={set} />
      <OwnModels form={form} set={set} />
      {save.status === "done" && <Banner kind="quiet" title="Saved">The next recording uses these.</Banner>}
      {save.failed && (
        <Banner kind="warn" title="Not saved">The server did not answer, so nothing changed. Try again.</Banner>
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
  const load = useAsync(
    async () => {
      const [settings, summary, wiki] = await Promise.all([
        fetchBotSettings(),
        fetchSummarisationMode(),
        fetchLorePipelineMode(),
      ]);
      return { settings, summaryMode: summary.mode, wikiMode: wiki.mode };
    },
    { immediate: true },
  );

  return (
    <AdminDoc
      section="AI models"
      lead="The two models every campaign uses unless it brings its own: one turns speech into text, the other writes summaries, recaps and drafts."
    >
      {load.failed ? (
        <Banner kind="warn" title="This could not be loaded" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed. Try again in a moment.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <ModelsForm
          settings={load.result.settings}
          summaryMode={load.result.summaryMode}
          wikiMode={load.result.wikiMode}
        />
      )}
    </AdminDoc>
  );
}
