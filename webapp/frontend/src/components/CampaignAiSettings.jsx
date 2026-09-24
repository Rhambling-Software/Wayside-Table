/**
 * CampaignAiSettings — this group's own AI providers, if the instance allows it (#128).
 *
 * One Quest Board instance often hosts several groups who share nothing but a
 * host, and "whose OpenAI bill is this" is a question those groups have to be
 * able to answer separately. This is where a GM points their campaign at their
 * own transcription and summarisation endpoints and pays for them.
 *
 * ## Three things this panel is careful about
 *
 * **It renders only when the instance allows overrides.** The caller passes
 * `enabled`, read from `/api/settings/instance` — not inferred from a 403 on
 * the settings route. A 403 is an answer to a request; a feature switch is UI
 * state, and conflating them makes "the admin turned it off" and "you are not
 * the GM" look identical.
 *
 * **A key is never shown, in any form.** The API returns `llm_api_key_set` and
 * nothing else about it, so the field is always empty and says "a key is set"
 * beside it. Leaving it blank keeps what is stored; removing one is an explicit
 * Clear, because "I did not retype my key" and "delete my key" must not be the
 * same gesture.
 *
 * **Each side says whether it is overridden, separately.** Bringing your own
 * LLM while transcribing on the instance's Whisper is an ordinary
 * configuration, and one combined "using defaults" line would be false about
 * half of it.
 *
 * Blanking an endpoint returns that side to the instance default. Clear
 * everything removes the row outright, keys included, which is what a group
 * leaving a provider wants.
 */

import { useCallback, useEffect, useState } from "react";

import {
  clearCampaignAiSettings,
  fetchCampaignAiSettings,
  saveCampaignAiSettings,
  testCampaignAsr,
  testCampaignLlm,
} from "../api/campaigns.js";

const EMPTY_FORM = {
  llm_endpoint_url: "",
  llm_api_key: "",
  llm_model: "",
  llm_provider: "",
  llm_context_tokens: "",
  asr_endpoint_url: "",
  asr_api_key: "",
  asr_provider: "",
  asr_model: "",
};

function formFrom(settings) {
  return {
    ...EMPTY_FORM,
    llm_endpoint_url: settings.llm_endpoint_url || "",
    llm_model: settings.llm_model || "",
    llm_provider: settings.llm_provider || "",
    llm_context_tokens:
      settings.llm_context_tokens == null ? "" : String(settings.llm_context_tokens),
    asr_endpoint_url: settings.asr_endpoint_url || "",
    asr_provider: settings.asr_provider || "",
    asr_model: settings.asr_model || "",
  };
}

const INPUT_CLASS =
  "w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500";
const LABEL_CLASS = "block text-xs text-gray-600 dark:text-gray-400 mb-1";

function SideStatus({ usingDefault }) {
  return usingDefault ? (
    <span className="ml-2 rounded-full bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400 px-2 py-0.5 text-xs font-normal normal-case">
      Using instance default
    </span>
  ) : (
    <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 text-xs font-normal normal-case">
      This campaign&rsquo;s own
    </span>
  );
}

function TestResult({ status }) {
  if (!status) return null;
  return (
    <span className="text-xs">
      {status.ok ? (
        <span className="text-green-400">
          &#10003; Reachable{status.elapsed_ms != null ? ` — ${status.elapsed_ms} ms` : ""}
        </span>
      ) : (
        <span className="text-red-400">&#10007; {status.error}</span>
      )}
      {status.provider && (
        <span className="text-gray-400"> · provider: {status.provider}</span>
      )}
      {status.gaps?.length ? (
        <span className="text-amber-400">
          {" "}
          · {status.gaps.length} capability gap{status.gaps.length === 1 ? "" : "s"}
        </span>
      ) : null}
    </span>
  );
}

export default function CampaignAiSettings({ campaignId, enabled }) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  // Which campaign the settings in hand belong to. "Loading" is then the
  // comparison against the campaign being asked about, rather than a flag the
  // fetch effect has to raise before it starts (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== campaignId;
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [testing, setTesting] = useState(null);
  const [llmStatus, setLlmStatus] = useState(null);
  const [asrStatus, setAsrStatus] = useState(null);

  const applySettings = useCallback((data) => {
    setSettings(data);
    setForm(formFrom(data));
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    fetchCampaignAiSettings(campaignId)
      .then((data) => {
        if (!cancelled) applySettings(data);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoadedFor(campaignId);
      });
    return () => {
      cancelled = true;
    };
  }, [campaignId, enabled, applySettings]);

  // Nothing is rendered at all when the instance has the feature off — not a
  // disabled form, not an explanatory box. A GM on such an instance has no
  // decision to make here and no way to change it.
  if (!enabled) return null;

  const update = (patch) => setForm((f) => ({ ...f, ...patch }));

  const submit = async (event, extra = {}) => {
    event?.preventDefault?.();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const payload = {
        ...form,
        llm_context_tokens: form.llm_context_tokens
          ? Number(form.llm_context_tokens)
          : null,
        ...extra,
      };
      const updated = await saveCampaignAiSettings(campaignId, payload);
      applySettings(updated);
      setSuccess("AI settings saved.");
      // Both probes describe the configuration that was in effect a moment
      // ago; keeping them on screen after a save would report on an endpoint
      // that is no longer the one configured.
      setLlmStatus(null);
      setAsrStatus(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const removeAll = async () => {
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      await clearCampaignAiSettings(campaignId);
      const data = await fetchCampaignAiSettings(campaignId);
      applySettings(data);
      setSuccess("Removed — this campaign is back on the instance defaults.");
      setLlmStatus(null);
      setAsrStatus(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const runTest = async (side) => {
    setTesting(side);
    const setStatus = side === "llm" ? setLlmStatus : setAsrStatus;
    setStatus(null);
    try {
      setStatus(
        side === "llm"
          ? await testCampaignLlm(campaignId)
          : await testCampaignAsr(campaignId),
      );
    } catch (e) {
      setStatus({ ok: false, error: e.message });
    } finally {
      setTesting(null);
    }
  };

  if (loading) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
        <p className="text-sm text-gray-500">Loading AI settings…</p>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-4">
      <div>
        <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
          AI providers for this campaign
        </h3>
        <p className="mt-1 text-xs text-gray-500">
          Point this campaign at your own transcription and summarisation
          services and pay for them yourself. Leave a section blank to keep
          using the instance&rsquo;s. Keys are stored encrypted and are never
          shown again — including to you.
        </p>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}
      {success && <p className="text-sm text-green-400">{success}</p>}

      <form onSubmit={submit} className="space-y-5">
        {/* ── LLM ─────────────────────────────────────────────────────────── */}
        <div className="space-y-3">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
            Summarisation (LLM)
            <SideStatus usingDefault={settings?.llm_using_instance_default} />
          </p>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-llm-endpoint">
              Endpoint URL
            </label>
            <input
              id="campaign-llm-endpoint"
              type="url"
              value={form.llm_endpoint_url}
              onChange={(e) => update({ llm_endpoint_url: e.target.value })}
              placeholder="https://api.openai.com/v1"
              className={INPUT_CLASS}
            />
            <p className="mt-1 text-xs text-gray-500">
              Clear this to go back to the instance&rsquo;s LLM.
            </p>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-llm-key">
              API key{" "}
              {settings?.llm_api_key_set && (
                <span className="text-gray-500">
                  (a key is set — leave blank to keep it)
                </span>
              )}
            </label>
            <input
              id="campaign-llm-key"
              type="password"
              autoComplete="new-password"
              value={form.llm_api_key}
              onChange={(e) => update({ llm_api_key: e.target.value })}
              className={INPUT_CLASS}
            />
            {settings?.llm_api_key_set && (
              <button
                type="button"
                disabled={saving}
                onClick={(e) => submit(e, { clear_llm_key: true, llm_api_key: "" })}
                className="mt-1 text-xs text-gray-500 underline hover:text-gray-300 disabled:opacity-50"
              >
                Remove the stored LLM key
              </button>
            )}
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-llm-provider">
              Provider
            </label>
            <select
              id="campaign-llm-provider"
              value={form.llm_provider}
              onChange={(e) => update({ llm_provider: e.target.value })}
              className={INPUT_CLASS}
            >
              <option value="">Detect from the URL</option>
              {(settings?.llm_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">
              Which API dialect the endpoint speaks. Set it explicitly if you run
              a gateway or reverse proxy on your own domain — a wrong guess
              degrades summaries quietly rather than failing.
            </p>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-llm-model">
              Model
            </label>
            <input
              id="campaign-llm-model"
              type="text"
              value={form.llm_model}
              onChange={(e) => update({ llm_model: e.target.value })}
              placeholder="gpt-4o"
              className={INPUT_CLASS}
            />
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-llm-context">
              Context window (tokens)
            </label>
            <input
              id="campaign-llm-context"
              type="number"
              min="0"
              value={form.llm_context_tokens}
              onChange={(e) => update({ llm_context_tokens: e.target.value })}
              placeholder="Leave blank to infer from the model"
              className={INPUT_CLASS}
            />
            <p className="mt-1 text-xs text-gray-500">
              Needed explicitly for a self-hosted llama.cpp server, whose usable
              window is <code>--ctx-size</code> divided by <code>--parallel</code>.
              Guessing high truncates the prompt silently.
            </p>
          </div>
          {!settings?.llm_using_instance_default && (
            <div className="flex items-center gap-3">
              <button
                type="button"
                disabled={testing === "llm"}
                onClick={() => runTest("llm")}
                className="rounded-lg bg-gray-200 dark:bg-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-300 dark:hover:bg-gray-600 disabled:opacity-50 transition"
              >
                {testing === "llm" ? "Testing…" : "Test LLM connection"}
              </button>
              {testing !== "llm" && <TestResult status={llmStatus} />}
            </div>
          )}
        </div>

        {/* ── ASR ─────────────────────────────────────────────────────────── */}
        <div className="space-y-3 pt-2 border-t border-gray-200 dark:border-gray-800">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
            Transcription
            <SideStatus usingDefault={settings?.asr_using_instance_default} />
          </p>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-asr-endpoint">
              Endpoint URL
            </label>
            <input
              id="campaign-asr-endpoint"
              type="url"
              value={form.asr_endpoint_url}
              onChange={(e) => update({ asr_endpoint_url: e.target.value })}
              placeholder="https://api.groq.com/openai/v1"
              className={INPUT_CLASS}
            />
            <p className="mt-1 text-xs text-gray-500">
              Your session audio is uploaded to whatever this points at. Clear it
              to go back to the instance&rsquo;s transcription service.
            </p>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-asr-key">
              API key{" "}
              {settings?.asr_api_key_set && (
                <span className="text-gray-500">
                  (a key is set — leave blank to keep it)
                </span>
              )}
            </label>
            <input
              id="campaign-asr-key"
              type="password"
              autoComplete="new-password"
              value={form.asr_api_key}
              onChange={(e) => update({ asr_api_key: e.target.value })}
              className={INPUT_CLASS}
            />
            {settings?.asr_api_key_set && (
              <button
                type="button"
                disabled={saving}
                onClick={(e) => submit(e, { clear_asr_key: true, asr_api_key: "" })}
                className="mt-1 text-xs text-gray-500 underline hover:text-gray-300 disabled:opacity-50"
              >
                Remove the stored transcription key
              </button>
            )}
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-asr-provider">
              Provider
            </label>
            <select
              id="campaign-asr-provider"
              value={form.asr_provider}
              onChange={(e) => update({ asr_provider: e.target.value })}
              className={INPUT_CLASS}
            >
              <option value="">Detect from the URL</option>
              {(settings?.asr_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor="campaign-asr-model">
              Model
            </label>
            <input
              id="campaign-asr-model"
              type="text"
              value={form.asr_model}
              onChange={(e) => update({ asr_model: e.target.value })}
              placeholder="whisper-large-v3-turbo"
              className={INPUT_CLASS}
            />
          </div>
          {!settings?.asr_using_instance_default && (
            <div className="flex items-center gap-3">
              <button
                type="button"
                disabled={testing === "asr"}
                onClick={() => runTest("asr")}
                className="rounded-lg bg-gray-200 dark:bg-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-300 dark:hover:bg-gray-600 disabled:opacity-50 transition"
              >
                {testing === "asr" ? "Testing…" : "Test transcription connection"}
              </button>
              {testing !== "asr" && <TestResult status={asrStatus} />}
            </div>
          )}
        </div>

        <div className="flex justify-between items-center gap-2 pt-1">
          <button
            type="button"
            disabled={saving}
            onClick={removeAll}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-red-500 hover:text-red-400 disabled:opacity-50 transition"
          >
            Clear all and use instance defaults
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {saving ? "Saving…" : "Save AI settings"}
          </button>
        </div>
      </form>
    </section>
  );
}
