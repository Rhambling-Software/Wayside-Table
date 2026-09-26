/**
 * Admin — site administration panel.
 *
 * Sections:
 *  1. Users — list all users with last-login, expandable rows showing
 *             campaign memberships and attendance stats.
 *  2. Notification Settings — configure global Discord webhook fallback
 *             and SMTP for email notifications.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import AdminAiUsage from "../components/AdminAiUsage.jsx";
import AdminHardwareProfile from "../components/AdminHardwareProfile.jsx";
import ContentPacks from "../components/ContentPacks.jsx";
import { adminDeleteUser, fetchAdminUsers, setAdminStatus } from "../api/auth.js";
import { importCampaign } from "../api/campaigns.js";
import {
  adminRestoreAudio,
  adminRetryAudio,
  fetchAdminRecordings,
  fetchAdminUserDetail,
  fetchAudioRetention,
  fetchAuditLog,
  fetchBackupConfig,
  fetchBackupLogs,
  fetchNotificationSettings,
  fetchRetentionPolicy,
  saveBackupConfig,
  saveNotificationSettings,
  sendTestEmail,
  setAudioRetention,
  triggerBackup,
  fetchLorePipelineMode,
  setLorePipelineMode,
  updateRetentionPolicy,
} from "../api/sessions.js";
import { fetchAiCapabilities, fetchBotSettings, pingBot, regenerateBotApiKey, saveBotSettings, sendTestNotify, testLlm, testWhisper } from "../api/users.js";
import { fetchSetupState } from "../api/setup.js";
import { adminStepHref, namesOf, setupStep } from "../firstRun.js";
import { Banner, Button } from "../ui/index.js";
import { CONTENT_PACKS, HOME } from "../vocabulary.js";

function fmt(iso) {
  if (!iso) return "Never";
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

// ── User drill-down row ────────────────────────────────────────────────────────

function UserDetailPanel({ userId }) {
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetchAdminUserDetail(userId)
      .then(setDetail)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [userId]);

  if (loading) return <p className="text-xs text-gray-500 py-2">Loading…</p>;
  if (error) return <p className="text-xs text-red-400 py-2">{error}</p>;
  if (!detail || detail.campaigns.length === 0) {
    return <p className="text-xs text-gray-600 py-2">No campaign memberships.</p>;
  }

  return (
    <table className="w-full text-xs mt-2">
      <thead>
        <tr className="text-left text-gray-500 border-b border-gray-300 dark:border-gray-700">
          <th className="py-1 pr-4 font-medium">Campaign</th>
          <th className="py-1 pr-4 font-medium">Role</th>
          <th className="py-1 pr-4 font-medium">Joined</th>
          <th className="py-1 font-medium">Attendance</th>
        </tr>
      </thead>
      <tbody>
        {detail.campaigns.map((c) => (
          <tr key={c.campaign_id} className="border-b border-gray-200/50 dark:border-gray-800/50">
            <td className="py-1.5 pr-4 text-gray-700 dark:text-gray-300">{c.campaign_name}</td>
            <td className="py-1.5 pr-4 text-gray-600 dark:text-gray-400 capitalize">{c.role}</td>
            <td className="py-1.5 pr-4 text-gray-500">{fmt(c.joined_at)}</td>
            <td className="py-1.5 text-gray-600 dark:text-gray-400">
              {c.attended_count}/{c.session_count}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ── Notification settings section ─────────────────────────────────────────────

function NotificationSettings() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testBusy, setTestBusy] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  const [smtpForm, setSmtpForm] = useState({
    host: "", port: 587, username: "", password: "", from_address: "", use_tls: true,
  });
  const [webhookUrl, setWebhookUrl] = useState("");

  useEffect(() => {
    fetchNotificationSettings()
      .then((s) => {
        setSettings(s);
        setSmtpForm({
          host: s.smtp.host || "",
          port: s.smtp.port || 587,
          username: s.smtp.username || "",
          password: "",  // never pre-filled
          from_address: s.smtp.from_address || "",
          use_tls: s.smtp.use_tls !== false,
        });
        setWebhookUrl(s.discord_webhook_url || "");
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await saveNotificationSettings({
        smtp: smtpForm,
        discord_webhook_url: webhookUrl || null,
      });
      setSettings(updated);
      setSuccess("Settings saved.");
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleTestEmail = async () => {
    setTestBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await sendTestEmail();
      setSuccess("Test email queued — check your inbox.");
    } catch (e) {
      setError(e.message);
    } finally {
      setTestBusy(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading settings…</p>;

  return (
    <form onSubmit={handleSave} className="space-y-6">
      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {success && (
        <p className="rounded-lg bg-green-50 border border-green-200 px-4 py-2 text-sm text-green-800 dark:bg-green-900/30 dark:border-green-800 dark:text-green-300">
          {success}
        </p>
      )}

      {/* Discord webhook */}
      <div>
        <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 mb-1.5">
          Global Discord Webhook URL (fallback for campaigns without a webhook set)
        </label>
        <input
          type="url"
          value={webhookUrl}
          onChange={(e) => setWebhookUrl(e.target.value)}
          placeholder="https://discord.com/api/webhooks/…"
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </div>

      {/* SMTP */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          SMTP (Email Notifications)
          {settings?.smtp?.configured && (
            <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 normal-case font-normal">
              Configured
            </span>
          )}
        </p>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Host</label>
            <input
              type="text"
              value={smtpForm.host}
              onChange={(e) => setSmtpForm((f) => ({ ...f, host: e.target.value }))}
              placeholder="smtp.example.com"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Port</label>
            <input
              type="number"
              value={smtpForm.port}
              onChange={(e) => setSmtpForm((f) => ({ ...f, port: parseInt(e.target.value) || 587 }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Username</label>
            <input
              type="text"
              value={smtpForm.username}
              onChange={(e) => setSmtpForm((f) => ({ ...f, username: e.target.value }))}
              autoComplete="off"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              Password {settings?.smtp?.configured && <span className="text-gray-500 dark:text-gray-600">(leave blank to keep current)</span>}
            </label>
            <input
              type="password"
              value={smtpForm.password}
              onChange={(e) => setSmtpForm((f) => ({ ...f, password: e.target.value }))}
              autoComplete="new-password"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">From Address</label>
            <input
              type="email"
              value={smtpForm.from_address}
              onChange={(e) => setSmtpForm((f) => ({ ...f, from_address: e.target.value }))}
              placeholder="questboard@example.com"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>

        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={smtpForm.use_tls}
            onChange={(e) => setSmtpForm((f) => ({ ...f, use_tls: e.target.checked }))}
            className="accent-indigo-500"
          />
          <span className="text-xs text-gray-600 dark:text-gray-400">Use STARTTLS</span>
        </label>

        {settings?.smtp?.configured && (
          <div>
            <button
              type="button"
              onClick={handleTestEmail}
              disabled={testBusy}
              className="text-xs text-indigo-400 hover:text-indigo-300 transition disabled:opacity-50"
            >
              {testBusy ? "Sending…" : "Send test email to my address"}
            </button>
          </div>
        )}
      </div>

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {saving ? "Saving…" : "Save Settings"}
        </button>
      </div>
    </form>
  );
}

// ── AI capability gaps (#358) ─────────────────────────────────────────────────
//
// The provider abstraction has declared all of this since #350/#351 and nothing
// read it, so a self-hoster whose endpoint cannot enforce a JSON schema or
// return word timestamps saw only the consequences — approximate quote timings,
// events missing from a summary — with nothing naming the cause. Severity is
// carried in the colour as well as the badge because the schema gap is
// categorically worse than the rest and should not have to be read to be seen.

const GAP_SEVERITY_STYLES = {
  high: "border-red-400 bg-red-50 dark:border-red-700/70 dark:bg-red-900/25 ring-1 ring-red-400/50",
  medium: "border-amber-300 bg-amber-50 dark:border-amber-700/60 dark:bg-amber-900/20",
  low: "border-gray-300 bg-gray-100/60 dark:border-gray-700 dark:bg-gray-800/40",
};

const GAP_SEVERITY_LABELS = {
  high: "High impact",
  medium: "Worth knowing",
  low: "Minor",
};

const GAP_SEVERITY_BADGES = {
  high: "bg-red-200 text-red-900 dark:bg-red-900/60 dark:text-red-200",
  medium: "bg-amber-200 text-amber-900 dark:bg-amber-900/60 dark:text-amber-200",
  low: "bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-300",
};

function CapabilityGap({ gap }) {
  const severity = GAP_SEVERITY_STYLES[gap.severity] ? gap.severity : "low";
  return (
    <li
      data-testid={`capability-gap-${gap.code}`}
      data-severity={severity}
      className={`rounded-md border px-3 py-2 ${GAP_SEVERITY_STYLES[severity]}`}
    >
      <div className="flex items-start justify-between gap-3">
        <p
          className={`text-xs ${severity === "high" ? "font-semibold" : "font-medium"} text-gray-900 dark:text-gray-100`}
        >
          {gap.title}
        </p>
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${GAP_SEVERITY_BADGES[severity]}`}
        >
          {GAP_SEVERITY_LABELS[severity]}
        </span>
      </div>
      <p className="mt-1 text-xs text-gray-600 dark:text-gray-400">{gap.consequence}</p>
    </li>
  );
}

/** One resolved side of the pipeline, or the reason there isn't one. */
function CapabilitySide({ label, side }) {
  if (!side) return null;
  if (!side.configured) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-500">
        <span className="font-medium">{label}:</span> not configured
        {side.detail ? <> — {side.detail}</> : null}
      </p>
    );
  }
  return (
    <p className="text-xs text-gray-600 dark:text-gray-400">
      <span className="font-medium">{label}:</span>{" "}
      <code className="text-gray-800 dark:text-gray-200">{side.provider}</code>
      {side.provider_pinned === false && <span className="text-gray-500"> (detected from the URL)</span>}
      {side.model ? <> · {side.model}</> : null}
      {side.context_tokens ? <> · {side.context_tokens.toLocaleString()}-token window</> : null}
    </p>
  );
}

function AiCapabilityPanel({ capabilities, error }) {
  return (
    <div
      data-testid="ai-capability-panel"
      className="rounded-xl border border-gray-200 dark:border-gray-800 bg-white/60 dark:bg-gray-950/40 p-4 space-y-3"
    >
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          What your AI configuration can and cannot do
        </p>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Providers differ in ways that change the result, not just the speed.
          Anything Quest Board has to work around is listed here with what you
          will notice, so a limitation of the endpoint does not read as a
          limitation of Quest Board.
        </p>
      </div>

      {error && <p className="text-xs text-red-400">Could not read capabilities — {error}</p>}

      {capabilities && (
        <>
          <div className="space-y-1">
            <CapabilitySide label="Transcription" side={capabilities.asr} />
            <CapabilitySide label="LLM" side={capabilities.llm} />
          </div>

          {capabilities.gaps?.length ? (
            <ul className="space-y-2">
              {capabilities.gaps.map((gap) => (
                <CapabilityGap key={gap.code} gap={gap} />
              ))}
            </ul>
          ) : (
            <p className="text-xs text-green-500 dark:text-green-400">
              No gaps — your providers support everything Quest Board asks of them.
            </p>
          )}
        </>
      )}

      {!capabilities && !error && (
        <p className="text-xs text-gray-500">Reading provider capabilities…</p>
      )}
    </div>
  );
}

// ── Bot settings section ───────────────────────────────────────────────────────

// Plain-language names for the registry's ASR provider keys. The *list* still
// comes from the backend, so a new adapter appears here without a frontend
// change — it just shows its raw key until someone writes it a label, which is
// the right way round: a missing label is cosmetic, a missing option is not.
const ASR_PROVIDER_LABELS = {
  local_whisper: "Bundled WhisperX (local)",
  openai: "OpenAI-compatible (OpenAI, Groq, …)",
};

// What the model field will fall back to for a given endpoint, mirrored from
// app/providers/asr_openai.py::DEFAULT_MODELS. Shown as a placeholder only —
// the backend is the authority and rejects a save it cannot resolve, so the
// worst a drift here can do is show a stale hint.
const ASR_MODEL_DEFAULTS = [
  ["api.openai.com", "whisper-1"],
  ["api.groq.com", "whisper-large-v3-turbo"],
];

function asrModelHint(endpointUrl) {
  let host;
  try {
    host = new URL(endpointUrl).hostname.toLowerCase();
  } catch {
    // Half-typed or empty. The field is edited character by character, so an
    // unparseable URL is the normal state rather than an error worth reporting.
    return "e.g. whisper-large-v3-turbo";
  }
  for (const [known, model] of ASR_MODEL_DEFAULTS) {
    if (host === known || host.endsWith(`.${known}`)) return `${model} (default)`;
  }
  return "e.g. whisper-large-v3-turbo";
}

function BotSettings() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [newKey, setNewKey] = useState(null);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [pingStatus, setPingStatus] = useState(null); // null | {reachable, latency_ms?, error?}
  const [pinging, setPinging] = useState(false);
  const [testGuildId, setTestGuildId] = useState("");
  const [testChannelId, setTestChannelId] = useState("");
  const [testNotifyStatus, setTestNotifyStatus] = useState(null); // null | {ok, error?}
  const [testNotifying, setTestNotifying] = useState(false);
  const [testLlmStatus, setTestLlmStatus] = useState(null); // null | {ok, response?, elapsed_ms?, error?}
  const [testingLlm, setTestingLlm] = useState(false);
  const [testWhisperStatus, setTestWhisperStatus] = useState(null); // null | {ok, transcript?, elapsed_ms?, error?, provider?, gaps?}
  const [testingWhisper, setTestingWhisper] = useState(false);
  const [capabilities, setCapabilities] = useState(null); // null | {asr, llm, gaps}
  const [capabilitiesError, setCapabilitiesError] = useState(null);

  // Re-read after anything that can change the answer: a save, or a test that
  // may have been run precisely because the operator just changed a provider.
  // A promise chain rather than async/await, deliberately: the mount effect
  // below calls this, and every state change it makes has to be reachable only
  // from a callback for that to be a well-formed effect (#182).
  const refreshCapabilities = () =>
    fetchAiCapabilities()
      .then((caps) => {
        setCapabilities(caps);
        setCapabilitiesError(null);
      })
      .catch((e) => setCapabilitiesError(e?.message || "Request failed"));

  const [form, setForm] = useState({
    bot_token: "",
    bot_url: "",
    whisper_endpoint_url: "",
    whisper_api_key: "",
    llm_endpoint_url: "",
    llm_api_key: "",
    llm_model: "",
    llm_context_tokens: 0,
    // "" posts as "leave unchanged"; the "auto" sentinel clears a pinned
    // provider back to detecting it from the URL (#351).
    llm_provider: "",
    asr_provider: "",
    asr_model: "",
    vad_trim_enabled: false,
    vad_min_silence_ms: 2000,
    vad_noise_floor_db: -30,
    allow_campaign_ai_overrides: false,
  });

  const checkConnection = async () => {
    setPinging(true);
    setPingStatus(null);
    try {
      const result = await pingBot();
      setPingStatus(result);
    } catch {
      setPingStatus({ reachable: false, error: "Request failed" });
    } finally {
      setPinging(false);
    }
  };

  const handleTestNotify = async () => {
    setTestNotifying(true);
    setTestNotifyStatus(null);
    try {
      const result = await sendTestNotify(testGuildId.trim(), testChannelId.trim());
      setTestNotifyStatus(result);
    } catch (e) {
      setTestNotifyStatus({ ok: false, error: e.message });
    } finally {
      setTestNotifying(false);
    }
  };

  useEffect(() => {
    fetchBotSettings()
      .then((s) => {
        setSettings(s);
        setForm((f) => ({
          ...f,
          bot_url: s.bot_url || "",
          whisper_endpoint_url: s.whisper_endpoint_url || "",
          llm_endpoint_url: s.llm_endpoint_url || "",
          llm_model: s.llm_model || "",
          llm_context_tokens: s.llm_context_tokens ?? 0,
          // A pinned provider round-trips; an unpinned one shows as "auto" so
          // the select has a value and re-saving does not silently pin the
          // current guess.
          llm_provider: s.llm_provider || "auto",
          asr_provider: s.asr_provider || "auto",
          asr_model: s.asr_model || "",
          vad_trim_enabled: s.vad_trim_enabled ?? false,
          vad_min_silence_ms: s.vad_min_silence_ms ?? 2000,
          vad_noise_floor_db: s.vad_noise_floor_db ?? -30,
          allow_campaign_ai_overrides: s.allow_campaign_ai_overrides ?? false,
        }));
        if (s.bot_url) {
          // Auto-check on load if a URL is configured
          pingBot()
            .then(setPingStatus)
            .catch(() => setPingStatus({ reachable: false, error: "Request failed" }));
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    refreshCapabilities();
  }, []);

  const asrModelPlaceholder = asrModelHint(form.whisper_endpoint_url);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await saveBotSettings(form);
      setSettings(updated);
      setSuccess("Settings saved.");
      setForm((f) => ({ ...f, bot_token: "", whisper_api_key: "", llm_api_key: "" }));
      // The panel describes the saved configuration, so it is stale the moment
      // a save lands — including when the save is what fixed a gap.
      refreshCapabilities();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleRegenerate = async () => {
    if (!confirm("Regenerate the bot API key? The current key will stop working immediately.")) return;
    setRegenerating(true);
    setError(null);
    setNewKey(null);
    try {
      const result = await regenerateBotApiKey();
      setNewKey(result.api_key);
      setSettings((s) => s ? { ...s, api_key_configured: true } : s);
    } catch (e) {
      setError(e.message);
    } finally {
      setRegenerating(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading settings…</p>;

  return (
    <form onSubmit={handleSave} className="space-y-6">
      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {success && (
        <p className="rounded-lg bg-green-50 border border-green-200 px-4 py-2 text-sm text-green-800 dark:bg-green-900/30 dark:border-green-800 dark:text-green-300">
          {success}
        </p>
      )}

      {/* First, not last: someone opening this page because summaries look
          wrong should read what their providers cannot do before they read the
          fields (#358). */}
      <AiCapabilityPanel capabilities={capabilities} error={capabilitiesError} />

      {/* What that configuration can do per second, and what a session will
          therefore cost in wall-clock time (#353, #354). */}
      <AdminHardwareProfile />

      {/* What that configuration has actually consumed (#357). Next to the
          capability panel because they answer adjacent questions — what your
          providers can do, and what they are costing you to do it. */}
      <AdminAiUsage />

      {/* Bot API key */}
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-2">
          Bot API Key
          {settings?.api_key_configured && (
            <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 normal-case font-normal">
              Configured
            </span>
          )}
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-500 mb-3">
          The Discord bot uses this key in every request it makes to Questboard (X-Bot-Key header).
          The key is only shown once when generated.
        </p>
        {newKey && (
          <div className="rounded-lg bg-yellow-50 border border-yellow-300 px-4 py-3 mb-3 dark:bg-yellow-900/30 dark:border-yellow-700">
            <p className="text-xs text-yellow-800 dark:text-yellow-300 font-medium mb-1">New API key — copy it now, it won't be shown again:</p>
            <code className="text-xs font-mono text-yellow-900 dark:text-yellow-200 break-all">{newKey}</code>
          </div>
        )}
        <button
          type="button"
          onClick={handleRegenerate}
          disabled={regenerating}
          className="rounded-lg bg-gray-200 dark:bg-gray-700 px-4 py-2 text-sm font-medium hover:bg-gray-200 dark:hover:bg-gray-600 disabled:opacity-50 transition"
        >
          {regenerating ? "Generating…" : settings?.api_key_configured ? "Regenerate Key" : "Generate Key"}
        </button>
      </div>

      {/* Bot URL */}
      <div>
        <label className="block text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-2">
          Bot URL
        </label>
        <p className="text-xs text-gray-500 dark:text-gray-500 mb-2">
          HTTP base URL of the questboard-bot server (e.g. <span className="font-mono">http://questboard-bot:8080</span>).
          When set, campaigns with a Discord Server ID configured will send notifications to the bot
          instead of the Discord webhook.
        </p>
        <input
          type="url"
          value={form.bot_url}
          onChange={(e) => setForm((f) => ({ ...f, bot_url: e.target.value }))}
          placeholder="http://questboard-bot:8080"
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
        <div className="mt-2 flex items-center gap-3">
          <button
            type="button"
            onClick={checkConnection}
            disabled={pinging || !form.bot_url}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 disabled:opacity-50 transition"
          >
            {pinging ? "Checking…" : "Check connection"}
          </button>
          {pingStatus && !pinging && (
            pingStatus.reachable ? (
              <span className="flex items-center gap-1.5 text-xs text-green-600 dark:text-green-400">
                <span className="inline-block h-2 w-2 rounded-full bg-green-500" />
                Connected
                {pingStatus.latency_ms != null && (
                  <span className="text-gray-500">({pingStatus.latency_ms} ms)</span>
                )}
              </span>
            ) : (
              <span className="flex items-center gap-1.5 text-xs text-red-600 dark:text-red-400">
                <span className="inline-block h-2 w-2 rounded-full bg-red-500" />
                Unreachable
                {pingStatus.error && (
                  <span className="text-gray-500">— {pingStatus.error}</span>
                )}
              </span>
            )
          )}
        </div>
        {/* Test notification */}
        <div className="mt-4 border-t border-gray-200 dark:border-gray-700 pt-4">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400 mb-2">
            Send test notification
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-500 mb-3">
            Posts a confirmation message to a Discord channel to verify the bot can reach it.
          </p>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={testGuildId}
              onChange={(e) => { setTestGuildId(e.target.value); setTestNotifyStatus(null); }}
              placeholder="Discord Server ID"
              className="flex-1 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-1.5 text-xs placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <input
              type="text"
              value={testChannelId}
              onChange={(e) => { setTestChannelId(e.target.value); setTestNotifyStatus(null); }}
              placeholder="Channel ID"
              className="flex-1 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-1.5 text-xs placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <button
              type="button"
              onClick={handleTestNotify}
              disabled={testNotifying || !testGuildId.trim() || !testChannelId.trim() || !form.bot_url}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 disabled:opacity-50 transition whitespace-nowrap"
            >
              {testNotifying ? "Sending…" : "Send test message"}
            </button>
          </div>
          {testNotifyStatus && !testNotifying && (
            <div className="mt-2">
              {testNotifyStatus.ok ? (
                <span className="flex items-center gap-1.5 text-xs text-green-600 dark:text-green-400">
                  <span className="inline-block h-2 w-2 rounded-full bg-green-500" />
                  Message sent successfully
                </span>
              ) : (
                <span className="flex items-center gap-1.5 text-xs text-red-600 dark:text-red-400">
                  <span className="inline-block h-2 w-2 rounded-full bg-red-500" />
                  Failed
                  {testNotifyStatus.error && (
                    <span className="text-gray-500">— {testNotifyStatus.error}</span>
                  )}
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Discord bot token */}
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-2">
          Discord Bot Token
          {settings?.bot_token_configured && (
            <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 normal-case font-normal">
              Configured
            </span>
          )}
        </p>
        <input
          type="password"
          value={form.bot_token}
          onChange={(e) => setForm((f) => ({ ...f, bot_token: e.target.value }))}
          placeholder={settings?.bot_token_configured ? "Leave blank to keep current" : "Discord bot token"}
          autoComplete="new-password"
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </div>

      {/* Whisper */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          Whisper (Transcription)
          {settings?.whisper_configured && (
            <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 normal-case font-normal">
              Configured
            </span>
          )}
        </p>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Endpoint URL</label>
            <input
              type="url"
              value={form.whisper_endpoint_url}
              onChange={(e) => setForm((f) => ({ ...f, whisper_endpoint_url: e.target.value }))}
              placeholder="https://whisper.example.com"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              API Key {settings?.whisper_configured && <span className="text-gray-500 dark:text-gray-600">(leave blank to keep)</span>}
            </label>
            <input
              type="password"
              value={form.whisper_api_key}
              onChange={(e) => setForm((f) => ({ ...f, whisper_api_key: e.target.value }))}
              autoComplete="new-password"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              Provider
            </label>
            <select
              value={form.asr_provider}
              onChange={(e) => setForm((f) => ({ ...f, asr_provider: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="auto">
                Detect from the URL
                {settings?.asr_provider_resolved && !settings?.asr_provider
                  ? ` — currently ${ASR_PROVIDER_LABELS[settings.asr_provider_resolved] ?? settings.asr_provider_resolved}`
                  : ""}
              </option>
              {/* From the registry, never hardcoded: adding an adapter must not
                  need a matching change here. */}
              {(settings?.asr_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {ASR_PROVIDER_LABELS[p] ?? p}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
              Which transcription API this endpoint speaks. Detection only
              recognises <code>api.openai.com</code> and <code>api.groq.com</code>;
              everything else is treated as the bundled server, so{" "}
              <strong>
                set this explicitly if you run your own OpenAI-compatible
                transcription server
              </strong>
              . A managed provider means your session audio leaves your machine —
              see OPERATIONS.md before switching if that is why you self-host.
            </p>
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Model</label>
            <input
              type="text"
              value={form.asr_model}
              onChange={(e) => setForm((f) => ({ ...f, asr_model: e.target.value }))}
              placeholder={asrModelPlaceholder}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
              Only used by the OpenAI-compatible provider — the bundled server
              loads its own model and ignores this. OpenAI and Groq have defaults;
              any other host needs one naming the model it serves.
            </p>
          </div>
        </div>
        {settings?.whisper_configured && (
          <div className="flex items-center gap-3 pt-1">
            <button
              type="button"
              disabled={testingWhisper}
              onClick={async () => {
                setTestingWhisper(true);
                setTestWhisperStatus(null);
                try {
                  setTestWhisperStatus(await testWhisper());
                  await refreshCapabilities();
                }
                finally { setTestingWhisper(false); }
              }}
              className="rounded-lg bg-gray-200 dark:bg-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-300 dark:hover:bg-gray-600 disabled:opacity-50 transition"
            >
              {testingWhisper ? "Testing…" : "Test connection"}
            </button>
            {testWhisperStatus && !testingWhisper && (
              <span className="text-xs">
                {testWhisperStatus.ok ? (
                  <span className="text-green-400">
                    ✓ Reachable — {testWhisperStatus.elapsed_ms} ms
                    {testWhisperStatus.transcript && <span className="text-gray-400"> · transcript: "{testWhisperStatus.transcript}"</span>}
                  </span>
                ) : (
                  <span className="text-red-400">✗ {testWhisperStatus.error}</span>
                )}
                {/* Reachability was only ever half the answer (#358). */}
                {testWhisperStatus.provider && (
                  <span className="text-gray-400"> · provider: {testWhisperStatus.provider}</span>
                )}
                {testWhisperStatus.gaps?.length ? (
                  <span className="text-amber-400"> · {testWhisperStatus.gaps.length} capability gap{testWhisperStatus.gaps.length === 1 ? "" : "s"}, listed above</span>
                ) : null}
              </span>
            )}
          </div>
        )}
        {/* VAD silence trimming */}
        <div className="pt-2 border-t border-gray-200 dark:border-gray-700 space-y-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={form.vad_trim_enabled}
              onChange={(e) => setForm((f) => ({ ...f, vad_trim_enabled: e.target.checked }))}
              className="rounded border-gray-300 dark:border-gray-600 text-indigo-500 focus:ring-indigo-500"
            />
            <span>Trim silence before transcription (VAD)</span>
          </label>
          <p className="text-xs text-gray-500 dark:text-gray-500 -mt-1">
            Detects speech spans in each per-speaker track and sends only those to Whisper,
            cutting transcription time and cost. Off by default.
          </p>
          {form.vad_trim_enabled && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                  Min silence (ms)
                </label>
                <input
                  type="number"
                  min="1"
                  value={form.vad_min_silence_ms}
                  onChange={(e) => setForm((f) => ({ ...f, vad_min_silence_ms: Number(e.target.value) }))}
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
              <div>
                <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                  Noise floor (dB)
                </label>
                <input
                  type="number"
                  max="0"
                  value={form.vad_noise_floor_db}
                  onChange={(e) => setForm((f) => ({ ...f, vad_noise_floor_db: Number(e.target.value) }))}
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* LLM */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          LLM (Summarisation)
          {settings?.llm_configured && (
            <span className="ml-2 rounded-full bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-400 px-2 py-0.5 normal-case font-normal">
              Configured
            </span>
          )}
        </p>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Endpoint URL</label>
            <input
              type="url"
              value={form.llm_endpoint_url}
              onChange={(e) => setForm((f) => ({ ...f, llm_endpoint_url: e.target.value }))}
              placeholder="https://api.openai.com/v1"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              API Key {settings?.llm_configured && <span className="text-gray-500 dark:text-gray-600">(leave blank to keep)</span>}
            </label>
            <input
              type="password"
              value={form.llm_api_key}
              onChange={(e) => setForm((f) => ({ ...f, llm_api_key: e.target.value }))}
              autoComplete="new-password"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              Provider
            </label>
            <select
              value={form.llm_provider}
              onChange={(e) => setForm((f) => ({ ...f, llm_provider: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="auto">
                Detect from the URL
                {settings?.llm_provider_resolved && !settings?.llm_provider
                  ? ` — currently ${settings.llm_provider_resolved}`
                  : ""}
              </option>
              {(settings?.llm_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
              Which API dialect the endpoint speaks. Detection matches on the URL
              — <code>anthropic.com</code>, <code>openai.com</code>,{" "}
              <code>:11434</code> — and falls back to llama.cpp for everything
              else, so{" "}
              <strong>
                set this explicitly if you run a gateway or reverse proxy on your
                own domain
              </strong>
              . The provider decides the JSON-schema format, how truncation is
              detected, and the default context window; a wrong guess degrades
              summaries quietly rather than failing.
            </p>
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Model</label>
            <input
              type="text"
              value={form.llm_model}
              onChange={(e) => setForm((f) => ({ ...f, llm_model: e.target.value }))}
              placeholder="gpt-4o"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div className="col-span-2">
            <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
              Context window (tokens)
            </label>
            <input
              type="number"
              min="0"
              value={form.llm_context_tokens}
              onChange={(e) =>
                // Coerce here: the whole form object is posted as-is, and an
                // empty string would fail validation on an int field.
                setForm((f) => ({
                  ...f,
                  llm_context_tokens: Number(e.target.value) || 0,
                }))
              }
              placeholder="0 — infer from the model"
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
              How much the session summariser may send in one prompt. Leave at 0
              to infer it from the model name, which works for hosted providers.
              {" "}
              <strong>Set it explicitly for a self-hosted llama.cpp server:</strong>{" "}
              its usable window is <code>--ctx-size</code> divided by{" "}
              <code>--parallel</code>, and generation shares that same budget — so
              a server started with <code>--ctx-size 131072 --parallel 2</code> has
              65536, not 131072. Guessing high causes the prompt to be silently
              truncated rather than rejected.
              {settings?.llm_context_tokens ? (
                <> Currently in effect: <strong>{settings.llm_context_tokens.toLocaleString()}</strong> tokens.</>
              ) : null}
            </p>
          </div>
        </div>
        {settings?.llm_configured && (
          <div className="flex items-center gap-3 pt-1">
            <button
              type="button"
              disabled={testingLlm}
              onClick={async () => {
                setTestingLlm(true);
                setTestLlmStatus(null);
                try {
                  setTestLlmStatus(await testLlm());
                  await refreshCapabilities();
                }
                finally { setTestingLlm(false); }
              }}
              className="rounded-lg bg-gray-200 dark:bg-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-300 dark:hover:bg-gray-600 disabled:opacity-50 transition"
            >
              {testingLlm ? "Testing…" : "Test connection"}
            </button>
            {testLlmStatus && !testingLlm && (
              <span className="text-xs">
                {testLlmStatus.ok ? (
                  <span className="text-green-400">
                    ✓ Reachable — {testLlmStatus.elapsed_ms} ms
                    {testLlmStatus.response && <span className="text-gray-400"> · replied: "{testLlmStatus.response}"</span>}
                  </span>
                ) : (
                  <span className="text-red-400">✗ {testLlmStatus.error}</span>
                )}
                {/* An endpoint can answer in 300 ms and still be unable to hold
                    a session in one prompt or enforce a schema (#358). */}
                {testLlmStatus.provider && (
                  <span className="text-gray-400">
                    {" "}· provider: {testLlmStatus.provider}
                    {testLlmStatus.provider_pinned === false ? " (detected)" : ""}
                  </span>
                )}
                {testLlmStatus.gaps?.length ? (
                  <span className="text-amber-400"> · {testLlmStatus.gaps.length} capability gap{testLlmStatus.gaps.length === 1 ? "" : "s"}, listed above</span>
                ) : null}
              </span>
            )}
          </div>
        )}
      </div>

      {/* Per-campaign AI providers (#128). One switch, and it is the admin's:
          an override lets a non-admin cause this instance to make outbound
          requests to a host of their choosing. Turning it off makes every
          campaign's override inert without deleting any of them. */}
      <div className="space-y-3 pt-2 border-t border-gray-200 dark:border-gray-700">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.allow_campaign_ai_overrides}
            onChange={(e) => setForm((f) => ({ ...f, allow_campaign_ai_overrides: e.target.checked }))}
            className="rounded border-gray-300 dark:border-gray-600 text-indigo-500 focus:ring-indigo-500"
          />
          <span>Let campaigns bring their own AI providers</span>
        </label>
        <p className="text-xs text-gray-500 dark:text-gray-500 -mt-1">
          Adds a panel to each campaign&apos;s settings where its GM can point
          transcription and summarisation at their own endpoints and pay for them
          with their own key. Their session audio then leaves this server for
          whatever service they choose. Keys are stored encrypted with the same
          key as your own. Turning this off disables every campaign&apos;s
          override at once without deleting anything, so you can switch it back
          on and each group keeps what it had.
        </p>
      </div>

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {saving ? "Saving…" : "Save Settings"}
        </button>
      </div>
    </form>
  );
}


// ── Data retention section (#119) ──────────────────────────────────────────────

const AUDIO_RETENTION_MODES = [
  { value: "trash_after_processing", label: "Move to trash after processing (recommended)" },
  { value: "retain_days", label: "Keep for N days" },
  { value: "retain_indefinitely", label: "Keep indefinitely" },
];

const TRANSCRIPT_RETENTION_MODES = [
  { value: "retain_indefinitely", label: "Keep indefinitely" },
  { value: "retain_months", label: "Keep for N months" },
];

function RetentionSection() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [form, setForm] = useState({
    audio_mode: "trash_after_processing",
    audio_days: 30,
    transcript_mode: "retain_indefinitely",
    transcript_months: 6,
  });

  useEffect(() => {
    fetchRetentionPolicy()
      .then((data) => {
        setForm({
          audio_mode: data.audio_mode,
          audio_days: data.audio_days ?? 30,
          transcript_mode: data.transcript_mode,
          transcript_months: data.transcript_months ?? 6,
        });
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const audioDays = Math.max(1, parseInt(form.audio_days, 10) || 1);
      const transcriptMonths = Math.max(1, parseInt(form.transcript_months, 10) || 1);
      const updated = await updateRetentionPolicy({
        audio_mode: form.audio_mode,
        audio_days: audioDays,
        transcript_mode: form.transcript_mode,
        transcript_months: transcriptMonths,
      });
      setForm({
        audio_mode: updated.audio_mode,
        audio_days: updated.audio_days ?? audioDays,
        transcript_mode: updated.transcript_mode,
        transcript_months: updated.transcript_months ?? transcriptMonths,
      });
      setSuccess("Retention policy saved.");
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading settings…</p>;

  return (
    <form onSubmit={handleSave} className="space-y-6">
      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {success && (
        <p className="rounded-lg bg-green-50 border border-green-200 px-4 py-2 text-sm text-green-800 dark:bg-green-900/30 dark:border-green-800 dark:text-green-300">
          {success}
        </p>
      )}

      {/* Audio retention */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          Audio Retention
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Controls what happens to a session's raw recording after transcription completes.
        </p>
        <div>
          <label htmlFor="audio_mode" className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Mode</label>
          <select
            id="audio_mode"
            value={form.audio_mode}
            onChange={(e) => setForm((f) => ({ ...f, audio_mode: e.target.value }))}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {AUDIO_RETENTION_MODES.map((m) => (
              <option key={m.value} value={m.value}>{m.label}</option>
            ))}
          </select>
        </div>
        {form.audio_mode === "retain_days" && (
          <div>
            <label htmlFor="audio_days" className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Days</label>
            <input
              id="audio_days"
              type="number"
              min="1"
              value={form.audio_days}
              onChange={(e) => setForm((f) => ({ ...f, audio_days: e.target.value }))}
              className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        )}
        {form.audio_mode === "trash_after_processing" && (
          <p className="rounded-lg bg-gray-100 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 px-3 py-2 text-xs text-gray-600 dark:text-gray-400">
            Raw audio moves to the trash once a transcript exists, and stays recoverable there for at least
            7 days before it's deleted. You can restore a recording from Admin during that window if you need
            to re-process it.
          </p>
        )}
      </div>

      {/* Transcript retention */}
      <div className="space-y-3">
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          Transcript Retention
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Controls how long session transcripts and summaries are kept.
        </p>
        <div>
          <label htmlFor="transcript_mode" className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Mode</label>
          <select
            id="transcript_mode"
            value={form.transcript_mode}
            onChange={(e) => setForm((f) => ({ ...f, transcript_mode: e.target.value }))}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {TRANSCRIPT_RETENTION_MODES.map((m) => (
              <option key={m.value} value={m.value}>{m.label}</option>
            ))}
          </select>
        </div>
        {form.transcript_mode === "retain_months" && (
          <div>
            <label htmlFor="transcript_months" className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Months</label>
            <input
              id="transcript_months"
              type="number"
              min="1"
              value={form.transcript_months}
              onChange={(e) => setForm((f) => ({ ...f, transcript_months: e.target.value }))}
              className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        )}
      </div>

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {saving ? "Saving…" : "Save Settings"}
        </button>
      </div>
    </form>
  );
}


// ── Recordings section ─────────────────────────────────────────────────────────

const AUDIO_STATUS_LABELS = {
  processing: { label: "Processing", cls: "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/50 dark:text-yellow-300" },
  ready:      { label: "Ready",      cls: "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300" },
  failed:     { label: "Failed",     cls: "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300" },
  trashed:    { label: "In trash",   cls: "bg-gray-800 text-gray-400" },
  approved:   { label: "Approved",   cls: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300" },
};

function RecordingsSection() {
  const [recordings, setRecordings] = useState(null);
  const [, setRetention] = useState(null);
  const [retentionInput, setRetentionInput] = useState("");
  const [savingRetention, setSavingRetention] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [busyId, setBusyId] = useState(null);

  const read = () =>
    Promise.all([fetchAdminRecordings(), fetchAudioRetention()])
      .then(([recs, ret]) => {
        setRecordings(recs);
        setRetention(ret.days);
        setRetentionInput(String(ret.days));
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));

  // Raising the flag belongs to the actions that re-read, not to the first
  // read: `loading` already starts true, so the mount effect has nothing to
  // set and can just fetch (#182).
  const load = () => {
    setLoading(true);
    read();
  };

  useEffect(() => {
    read();
    // Mount only; the actions below call `load` when they need a re-read.
  }, []);

  const handleRestore = async (sessionId) => {
    setBusyId(sessionId + ":restore");
    setError(null);
    setSuccess(null);
    try {
      await adminRestoreAudio(sessionId);
      setSuccess("Audio restored to 'ready' state.");
      load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleRetry = async (sessionId) => {
    setBusyId(sessionId + ":retry");
    setError(null);
    setSuccess(null);
    try {
      await adminRetryAudio(sessionId);
      setSuccess("Audio processing re-queued.");
      load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveRetention = async (e) => {
    e.preventDefault();
    const days = parseInt(retentionInput, 10);
    if (!days || days < 1) return;
    setSavingRetention(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await setAudioRetention(days);
      setRetention(result.days);
      setSuccess(`Retention period updated to ${result.days} days.`);
    } catch (e) {
      setError(e.message);
    } finally {
      setSavingRetention(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading recordings…</p>;

  return (
    <div className="space-y-6">
      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {success && (
        <p className="rounded-lg bg-green-50 border border-green-200 px-4 py-2 text-sm text-green-800 dark:bg-green-900/30 dark:border-green-800 dark:text-green-300">
          {success}
        </p>
      )}

      {/* Retention setting */}
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-2">
          Audio Trash Retention
        </p>
        <p className="text-xs text-gray-500 dark:text-gray-500 mb-3">
          After a GM approves a transcript, the MP3 stays in trash for this many days before permanent deletion.
          Admins can restore it from the table below during this window.
        </p>
        <form onSubmit={handleSaveRetention} className="flex items-center gap-3">
          <input
            type="number"
            min="1"
            value={retentionInput}
            onChange={(e) => setRetentionInput(e.target.value)}
            className="w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
          <span className="text-sm text-gray-600 dark:text-gray-400">days</span>
          <button
            type="submit"
            disabled={savingRetention}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {savingRetention ? "Saving…" : "Save"}
          </button>
        </form>
      </div>

      {/* Recordings table */}
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-3">
          Sessions with Audio on Disk ({recordings?.length ?? 0})
        </p>
        {!recordings || recordings.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-600">No recordings on disk.</p>
        ) : (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-gray-200 dark:border-gray-800 text-left text-gray-600 dark:text-gray-400">
                  <th className="px-4 py-3 font-medium">Campaign / Session</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Trashed by</th>
                  <th className="px-4 py-3 font-medium">Deletes at</th>
                  <th className="px-4 py-3 font-medium"></th>
                </tr>
              </thead>
              <tbody>
                {recordings.map((r) => {
                  const st = AUDIO_STATUS_LABELS[r.audio_processing_status] ?? { label: r.audio_processing_status, cls: "bg-gray-800 text-gray-400" };
                  return (
                    <tr key={r.session_id} className="border-b border-gray-200/50 dark:border-gray-800/50">
                      <td className="px-4 py-3">
                        <div className="font-medium text-gray-800 dark:text-gray-200">{r.campaign_name}</div>
                        <div className="text-gray-500">{r.session_title || "Untitled Session"}</div>
                        {r.audio_processing_error && (
                          <div className="text-red-400 mt-0.5 text-xs">{r.audio_processing_error}</div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>
                          {st.label}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-gray-500">
                        {r.audio_trashed_by_display_name || "—"}
                        {r.audio_trashed_at && (
                          <div className="text-gray-600 dark:text-gray-600">
                            {fmt(r.audio_trashed_at)}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-gray-500">
                        {r.permanent_deletion_at ? fmt(r.permanent_deletion_at) : "—"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex justify-end gap-2">
                          {r.audio_processing_status === "trashed" && (
                            <button
                              onClick={() => handleRestore(r.session_id)}
                              disabled={busyId === r.session_id + ":restore"}
                              className="text-indigo-400 hover:text-indigo-300 transition disabled:opacity-50"
                            >
                              {busyId === r.session_id + ":restore" ? "…" : "Restore"}
                            </button>
                          )}
                          {r.audio_processing_status === "failed" && (
                            <button
                              onClick={() => handleRetry(r.session_id)}
                              disabled={busyId === r.session_id + ":retry"}
                              className="text-yellow-400 hover:text-yellow-300 transition disabled:opacity-50"
                            >
                              {busyId === r.session_id + ":retry" ? "…" : "Retry"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}


// ── What setting up this server left out (`IS-258`, D70) ──────────────────────
//
// The last still of PUB-8: the steps somebody skipped, where an administrator
// would look for them. D70 settled that an unfinished setup **reminds and
// never blocks**, so this is a banner and a way back to the step — not a gate,
// not a modal, and nothing that has to be dismissed.
//
// This is deliberately the smallest honest thing. Admin is lane 9's page and
// is not being rebuilt here, so the banner is the kit's (inside a `.qb`, which
// this page's Tailwind markup is not) and sits above the tabs, where it is
// read once rather than hiding inside one of ten.
//
// **Only after setup has been finished.** Every instance that predates the
// wizard has an untouched setup state, and drawing "this server is not
// finished, all six are waiting" on the Admin page of a server that has been
// running for a year is exactly the nag D70 rules out. `completed_at` is what
// says somebody went through it and left these out on purpose.

/** Admin's tabs, in order: `?tab=` names one (R1-8). */
const ADMIN_TABS = [
  ["users", "Users"],
  ["settings", "Notification Settings"],
  ["bot", "Bot Settings"],
  ["retention", "Data retention"],
  ["recordings", "Recordings"],
  ["backup", "Backup"],
  ["lore", "Wiki pipeline"],
  ["packs", CONTENT_PACKS],
  ["import", "Import Campaign"],
  ["auditlog", "Audit log"],
];

// **Each step links to the tab that does it, not back into the wizard (R1-8,
// D108).** Once setup is finished `/setup` goes to Admin and the server
// refuses its writes, so "Finish setting up" led in a circle. Saving in the
// tab is what takes a step off this list (`settle_setup_step` on the server).
// The two steps only the wizard ever asks — confirming who you are, and the
// key's checkbox — are not listed: nothing here does them, and a row nobody
// can clear is the nag D70 rules out.

function SetupWaiting({ onGo }) {
  const [state, setState] = useState(null);

  useEffect(() => {
    let alive = true;
    fetchSetupState()
      .then((s) => alive && setState(s))
      // An older backend without the endpoint. Nothing to report: this banner
      // is about something that was skipped, and nothing was.
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!state?.completed_at) return null;
  const skipped = (state.skipped ?? []).filter((id) => setupStep(id) && adminStepHref(id));
  if (skipped.length === 0) return null;

  return (
    <div className="qb mb-6">
      <Banner
        kind="warn"
        title="This server is not finished"
        actions={skipped.map((id) => (
          <Button key={id} size="sm" href={adminStepHref(id)} onClick={onGo}>
            Set up {setupStep(id).short}
          </Button>
        ))}
      >
        Skipped when this server was set up: {namesOf(skipped)}.
      </Banner>
    </div>
  );
}

// ── Backup section ─────────────────────────────────────────────────────────────

const BACKUP_STATUS_LABELS = {
  pending: { label: "Pending",  cls: "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/50 dark:text-yellow-300" },
  success: { label: "Success",  cls: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300" },
  failed:  { label: "Failed",   cls: "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300" },
};

function fmtBytes(bytes) {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function BackupSection() {
  const [, setConfig] = useState(null);
  const [logs, setLogs] = useState(null);
  const [form, setForm] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  const read = () =>
    Promise.all([fetchBackupConfig(), fetchBackupLogs()])
      .then(([cfg, lg]) => {
        setConfig(cfg);
        setForm({ ...cfg, retention_count: String(cfg.retention_count) });
        setLogs(lg);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));

  // Nothing re-reads this section after mount, and `loading` already starts
  // true, so there is no flag for the effect to raise on its way past (#182).
  useEffect(() => {
    read();
  }, []);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await saveBackupConfig({
        enabled: form.enabled,
        destination_path: form.destination_path,
        retention_count: parseInt(form.retention_count, 10) || 5,
        remote: form.remote ?? "",
        include_audio: !!form.include_audio,
      });
      setConfig(updated);
      setSuccess("Backup settings saved.");
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const handleRunNow = async () => {
    if (!confirm("Run a backup now?")) return;
    setRunning(true);
    setError(null);
    setSuccess(null);
    try {
      await triggerBackup();
      setSuccess("Backup queued — check the log below in a moment.");
      setTimeout(() => {
        fetchBackupLogs().then(setLogs).catch(() => {});
      }, 3000);
    } catch (err) {
      setError(err.message);
    } finally {
      setRunning(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading backup settings…</p>;

  return (
    <div className="space-y-6">
      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}
      {success && (
        <p className="rounded-lg bg-green-50 border border-green-200 px-4 py-2 text-sm text-green-800 dark:bg-green-900/30 dark:border-green-800 dark:text-green-300">
          {success}
        </p>
      )}

      {/* Config form */}
      {form && (
        <form onSubmit={handleSave} className="space-y-4">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
            Database Backup
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-500">
            Runs a <code className="font-mono">pg_dump</code> to the destination path daily. The
            Celery worker must have write access to that path.
          </p>

          <label className="flex items-center gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm((f) => ({ ...f, enabled: e.target.checked }))}
              className="w-4 h-4 rounded accent-indigo-500"
            />
            <span className="text-sm text-gray-700 dark:text-gray-300">Enable scheduled backups</span>
          </label>

          <div className="grid grid-cols-2 gap-3">
            <div className="col-span-2">
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Destination path (inside the worker container)
              </label>
              <input
                type="text"
                value={form.destination_path}
                onChange={(e) => setForm((f) => ({ ...f, destination_path: e.target.value }))}
                placeholder="/app/backups"
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Retention (number of backups to keep)
              </label>
              <input
                type="number"
                min="1"
                value={form.retention_count}
                onChange={(e) => setForm((f) => ({ ...f, retention_count: e.target.value }))}
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
          </div>

          <div className="rounded-lg border border-gray-200 dark:border-gray-800 p-3 space-y-3">
            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Off-host remote (rclone destination)
              </label>
              <input
                type="text"
                value={form.remote ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, remote: e.target.value }))}
                placeholder="s3backups:my-bucket/questboard"
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
                Backups are written to the same host they protect, so a lost host
                takes the database and every backup of it together. Set a remote
                and each backup is copied off-host too. If it carries credentials,
                they are write-only: this field only ever shows them redacted, and
                leaving it as shown keeps them unchanged.
              </p>
              {form.credentials_set && (
                <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
                  Credentials are set on this remote. Leave the field as shown to
                  keep them, or clear it to remove the remote entirely.
                </p>
              )}
              {form.remote && form.rclone_available === false && (
                <p className="mt-1 text-xs text-amber-600 dark:text-amber-500">
                  rclone is not installed in this image, so backups will fail
                  until it is. The local dump is still written and kept.
                </p>
              )}
            </div>

            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                checked={!!form.include_audio}
                onChange={(e) =>
                  setForm((f) => ({ ...f, include_audio: e.target.checked }))
                }
                className="mt-0.5 rounded border-gray-300 dark:border-gray-700"
              />
              <span>
                Include audio recordings
                <span className="block text-xs text-gray-500 dark:text-gray-500">
                  The database dump cannot contain recordings. A session whose
                  transcription failed has its audio as the only record it
                  happened. Off by default because audio is much larger than a
                  dump &mdash; check your disk before enabling.
                </span>
              </span>
            </label>
          </div>

          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={handleRunNow}
              disabled={running}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 transition"
            >
              {running ? "Queuing…" : "Run backup now"}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              {saving ? "Saving…" : "Save Settings"}
            </button>
          </div>
        </form>
      )}

      {/* Log table */}
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide mb-3">
          Recent Backup Runs ({logs?.length ?? 0})
        </p>
        {!logs || logs.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-600">No backup runs recorded yet.</p>
        ) : (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-gray-200 dark:border-gray-800 text-left text-gray-600 dark:text-gray-400">
                  <th className="px-4 py-3 font-medium">Started</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Size</th>
                  <th className="px-4 py-3 font-medium">Destination</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => {
                  const st = BACKUP_STATUS_LABELS[log.status] ?? { label: log.status, cls: "bg-gray-800 text-gray-400" };
                  return (
                    <tr key={log.id} className="border-b border-gray-200/50 dark:border-gray-800/50">
                      <td className="px-4 py-3 text-gray-600 dark:text-gray-400">{fmt(log.started_at)}</td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>
                          {st.label}
                        </span>
                        {log.error_message && (
                          <div className="text-red-400 mt-0.5">{log.error_message}</div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-gray-500">{fmtBytes(log.size_bytes)}</td>
                      <td className="px-4 py-3 text-gray-500 font-mono break-all">
                        {/* The local path and the (redacted) remote are two facts (#753). */}
                        {log.destination || (log.remote_destination ? null : "—")}
                        {log.remote_destination && (
                          <div className={log.destination ? "mt-0.5" : undefined}>
                            Shipped to {log.remote_destination}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}


// ── Wiki suggestion pipeline section ────────────────────────────────────────

function LorePipelineSection() {
  const [mode, setMode] = useState(null); // "multi_pass" | "single_pass"
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  useEffect(() => {
    fetchLorePipelineMode()
      .then((data) => setMode(data.mode))
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (newMode) => {
    setSaving(true);
    setError(null);
    setSuccess(null);
    try {
      const data = await setLorePipelineMode(newMode);
      setMode(data.mode);
      setSuccess("Pipeline mode saved.");
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <p className="text-sm text-gray-500">Loading…</p>;

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300">Wiki suggestion pipeline</h3>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Multi-pass (default) chunks the transcript, extracts candidates per chunk in parallel, deduplicates,
          then matches each category against existing wiki articles. More resilient and scales to long sessions.
          Single-pass sends everything to the LLM in one prompt — faster but less reliable for large sessions.
        </p>
      </div>

      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">{error}</p>
      )}
      {success && (
        <p className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-900/30 dark:border-emerald-800 dark:text-emerald-300">{success}</p>
      )}

      <div className="flex gap-3 flex-wrap">
        {[
          { value: "multi_pass", label: "Multi-pass (recommended)", desc: "Chunked extract → dedup → per-category match" },
          { value: "single_pass", label: "Single-pass (fallback)", desc: "One prompt with full context — use for debugging" },
        ].map(({ value, label, desc }) => (
          <button
            key={value}
            type="button"
            disabled={saving}
            onClick={() => handleSave(value)}
            className={`flex-1 min-w-[200px] rounded-xl border px-4 py-3 text-left transition ${
              mode === value
                ? "border-indigo-500 bg-indigo-950/40 text-white"
                : "border-gray-300 dark:border-gray-700 hover:border-indigo-400 text-gray-700 dark:text-gray-300"
            } disabled:opacity-50`}
          >
            <p className="text-sm font-medium">{label}</p>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-500">{desc}</p>
          </button>
        ))}
      </div>
    </div>
  );
}


// ── Admin import section ───────────────────────────────────────────────────────

function AdminImportSection() {
  const [importFile, setImportFile] = useState(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState(null);
  const [importResult, setImportResult] = useState(null);
  const fileRef = useRef(null);

  const handleImport = async (e) => {
    e.preventDefault();
    if (!importFile) return;
    setImporting(true);
    setImportError(null);
    setImportResult(null);
    try {
      const result = await importCampaign(importFile);
      setImportResult(result);
      setImportFile(null);
      if (fileRef.current) fileRef.current.value = "";
    } catch (err) {
      setImportError(err.message);
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold">Import Campaign from Backup</h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          Upload a Quest Board export zip to restore it as a new campaign.
          You (the admin) become the GM. Existing members import as unlinked stubs
          — the GM assigns them to accounts from campaign settings.
        </p>
      </div>

      {importResult && (
        <div className="rounded-lg bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 px-4 py-3 space-y-1">
          <p className="text-sm font-medium text-green-700 dark:text-green-300">
            Import successful: <span className="font-bold">{importResult.name}</span>
          </p>
          {importResult.unlinked_member_count > 0 && (
            <p className="text-xs text-green-600 dark:text-green-400">
              {importResult.unlinked_member_count} member stub{importResult.unlinked_member_count !== 1 ? "s" : ""} imported — assign them in campaign settings.
            </p>
          )}
        </div>
      )}

      <form onSubmit={handleImport} className="space-y-3">
        <input
          ref={fileRef}
          type="file"
          accept=".zip"
          required
          onChange={(e) => { setImportFile(e.target.files?.[0] ?? null); setImportResult(null); setImportError(null); }}
          className="block w-full text-sm text-gray-600 dark:text-gray-400
            file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0
            file:text-sm file:font-medium
            file:bg-gray-200 dark:file:bg-gray-700
            file:text-gray-700 dark:file:text-gray-200
            hover:file:bg-gray-300 dark:hover:file:bg-gray-600 file:cursor-pointer"
        />
        {importError && <p className="text-sm text-red-400">{importError}</p>}
        <button
          type="submit"
          disabled={importing || !importFile}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {importing ? "Importing..." : "Import Campaign"}
        </button>
      </form>
    </div>
  );
}


// ── Audit log section (#120) ────────────────────────────────────────────────────

const AUDIT_PAGE_SIZE = 50;

const EMPTY_AUDIT_FILTERS = { event: "", actorId: "", campaignId: "", since: "", until: "" };

function AuditLogSection() {
  const [draftFilters, setDraftFilters] = useState(EMPTY_AUDIT_FILTERS);
  const [queryParams, setQueryParams] = useState({ ...EMPTY_AUDIT_FILTERS, offset: 0 });
  const [entries, setEntries] = useState([]);
  const [total, setTotal] = useState(0);
  // Which query the rows in hand answer. "Loading" is that comparison, and the
  // error belongs to the query it came from, so neither has to be pushed by
  // the effect before it starts (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const loading = loadedFor !== queryParams;
  const error = loading ? null : loadError;
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchAuditLog(
      {
        limit: AUDIT_PAGE_SIZE,
        offset: queryParams.offset,
        event: queryParams.event || undefined,
        actorId: queryParams.actorId || undefined,
        campaignId: queryParams.campaignId || undefined,
        since: queryParams.since || undefined,
        until: queryParams.until || undefined,
      },
      { signal: controller.signal },
    )
      .then(({ entries: rows, total: count }) => {
        setEntries(rows ?? []);
        setTotal(count ?? 0);
        setLoadError(null);
        setLoadedFor(queryParams);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setLoadError(e.message);
        setLoadedFor(queryParams);
      });
    return () => controller.abort();
  }, [queryParams]);

  const handleApply = (e) => {
    e.preventDefault();
    setExpandedId(null);
    setQueryParams({ ...draftFilters, offset: 0 });
  };

  const handlePrev = () => {
    setExpandedId(null);
    setQueryParams((p) => ({ ...p, offset: Math.max(0, p.offset - AUDIT_PAGE_SIZE) }));
  };

  const handleNext = () => {
    setExpandedId(null);
    setQueryParams((p) => ({ ...p, offset: p.offset + AUDIT_PAGE_SIZE }));
  };

  const rangeStart = total === 0 ? 0 : queryParams.offset + 1;
  const rangeEnd = Math.min(queryParams.offset + AUDIT_PAGE_SIZE, total);

  return (
    <div className="space-y-6">
      <form onSubmit={handleApply} className="grid grid-cols-2 sm:grid-cols-3 gap-3">
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Event prefix</label>
          <input
            type="text"
            value={draftFilters.event}
            onChange={(e) => setDraftFilters((f) => ({ ...f, event: e.target.value }))}
            placeholder="campaign."
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Actor ID</label>
          <input
            type="text"
            value={draftFilters.actorId}
            onChange={(e) => setDraftFilters((f) => ({ ...f, actorId: e.target.value }))}
            placeholder="UUID"
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Campaign ID</label>
          <input
            type="text"
            value={draftFilters.campaignId}
            onChange={(e) => setDraftFilters((f) => ({ ...f, campaignId: e.target.value }))}
            placeholder="UUID"
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-500 dark:placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Since</label>
          <input
            type="datetime-local"
            value={draftFilters.since}
            onChange={(e) => setDraftFilters((f) => ({ ...f, since: e.target.value }))}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div>
          <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Until</label>
          <input
            type="datetime-local"
            value={draftFilters.until}
            onChange={(e) => setDraftFilters((f) => ({ ...f, until: e.target.value }))}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div className="flex items-end">
          <button
            type="submit"
            className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium hover:bg-indigo-500 transition"
          >
            Filter
          </button>
        </div>
      </form>

      {error && (
        <p className="rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-sm text-gray-500">Loading audit log…</p>
      ) : entries.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-600">No audit log entries match these filters.</p>
      ) : (
        <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-gray-200 dark:border-gray-800 text-left text-gray-600 dark:text-gray-400">
                <th className="px-4 py-3 font-medium">Time</th>
                <th className="px-4 py-3 font-medium">Actor</th>
                <th className="px-4 py-3 font-medium">Event</th>
                <th className="px-4 py-3 font-medium">Target</th>
                <th className="px-4 py-3 font-medium">Campaign</th>
                <th className="px-4 py-3 font-medium">Description</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <>
                  <tr
                    key={entry.id}
                    className="border-b border-gray-200/50 dark:border-gray-800/50 hover:bg-gray-200/30 dark:hover:bg-gray-800/30 cursor-pointer"
                    onClick={() => entry.context != null && setExpandedId((prev) => (prev === entry.id ? null : entry.id))}
                  >
                    <td className="px-4 py-3 text-gray-600 dark:text-gray-400 whitespace-nowrap">
                      {entry.context != null && (
                        <span className="text-gray-500 dark:text-gray-500 select-none mr-1">
                          {expandedId === entry.id ? "▾" : "▸"}
                        </span>
                      )}
                      {fmt(entry.created_at)}
                    </td>
                    <td className="px-4 py-3 text-gray-600 dark:text-gray-400 font-mono">
                      {entry.actor_id ?? "system"}
                    </td>
                    <td className="px-4 py-3 text-gray-700 dark:text-gray-300">{entry.event}</td>
                    <td className="px-4 py-3 text-gray-500">
                      {entry.target_type ? `${entry.target_type}:${entry.target_id}` : "—"}
                    </td>
                    <td className="px-4 py-3 text-gray-500 font-mono">{entry.campaign_id ?? "—"}</td>
                    <td className="px-4 py-3 text-gray-600 dark:text-gray-400">{entry.description}</td>
                  </tr>
                  {expandedId === entry.id && entry.context != null && (
                    <tr key={`${entry.id}-context`} className="border-b border-gray-200/50 dark:border-gray-800/50">
                      <td colSpan={6} className="px-4 py-3 bg-gray-100 dark:bg-gray-950">
                        <pre className="text-xs whitespace-pre-wrap break-all text-gray-600 dark:text-gray-400">
                          {JSON.stringify(entry.context, null, 2)}
                        </pre>
                      </td>
                    </tr>
                  )}
                </>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex items-center justify-between text-xs text-gray-500 dark:text-gray-500">
        <span>
          {total === 0 ? "0 of 0" : `${rangeStart}–${rangeEnd} of ${total}`}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={handlePrev}
            disabled={loading || queryParams.offset === 0}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 transition"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={handleNext}
            disabled={loading || queryParams.offset + AUDIT_PAGE_SIZE >= total}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 transition"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}


// ── Main Admin page ────────────────────────────────────────────────────────────

export default function Admin() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [expandedUser, setExpandedUser] = useState(null);
  /* Which tab is open is the address's `?tab=` (R1-8, D108), so a tab can be
     linked to: the list of what setting up skipped sends each step to the tab
     that does its job. An unknown or missing tab is Users, as before. */
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const activeTab = ADMIN_TABS.some(([key]) => key === asked) ? asked : "users";
  const setActiveTab = useCallback(
    (key) => setParams(key === "users" ? {} : { tab: key }, { replace: true }),
    [setParams],
  );

  // Who imported a content pack, by id (#553). The pack API returns
  // `imported_by` as a bare uuid, and this page has already fetched every
  // account on the instance — so the names are free here, and would be a
  // second request anywhere else.
  const importerNames = Object.fromEntries(
    users.map((u) => [u.id, u.effective_display_name]),
  );

  // Delete user (#117)
  const [deleteTarget, setDeleteTarget] = useState(null); // user obj or null
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState(null);
  const [blockingCampaigns, setBlockingCampaigns] = useState(null);

  // Redirect non-admins
  useEffect(() => {
    if (user && !user.is_admin) navigate("/dashboard", { replace: true });
  }, [user, navigate]);

  useEffect(() => {
    fetchAdminUsers()
      .then(setUsers)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const handleToggleAdmin = async (target) => {
    const newValue = !target.is_admin;
    const verb = newValue ? "grant admin to" : "revoke admin from";
    if (!confirm(`${verb} ${target.effective_display_name}?`)) return;
    setActionError(null);
    try {
      const updated = await setAdminStatus(target.id, newValue);
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));
    } catch (e) {
      setActionError(e.message);
    }
  };

  const toggleExpand = (userId) => {
    setExpandedUser((prev) => (prev === userId ? null : userId));
  };

  const openDeleteModal = (target) => {
    setDeleteTarget(target);
    setDeleteConfirmText("");
    setDeleteError(null);
    setBlockingCampaigns(null);
  };

  const closeDeleteModal = () => {
    setDeleteTarget(null);
    setDeleteConfirmText("");
    setDeleteError(null);
    setBlockingCampaigns(null);
  };

  const handleDeleteUser = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    setBlockingCampaigns(null);
    try {
      await adminDeleteUser(deleteTarget.id);
      setUsers((prev) => prev.filter((u) => u.id !== deleteTarget.id));
      closeDeleteModal();
    } catch (e) {
      if (e.status === 409 && e.body?.campaigns) {
        setBlockingCampaigns(e.body.campaigns);
        setDeleteError(e.message);
      } else {
        setDeleteError(e.message);
      }
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to="/dashboard" className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">
            ← {HOME}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Admin</span>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-8">
        {/* What setting this server up left out (`IS-258`). Above the tabs,
            because it is about the server rather than about one of them. */}
        <SetupWaiting
          onGo={(e) => {
            if (e.defaultPrevented) return;
            if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            // The tab the step's link names, in this page (`?tab=`).
            navigate(e.currentTarget.getAttribute("href"));
          }}
        />

        {/* Tabs */}
        <div className="flex gap-1 mb-6 border-b border-gray-200 dark:border-gray-800">
          {ADMIN_TABS.map(([key, label]) => (
            <button
              key={key}
              onClick={() => setActiveTab(key)}
              className={`px-4 py-2 text-sm font-medium transition border-b-2 -mb-px ${
                activeTab === key
                  ? "border-indigo-500 text-gray-900 dark:text-white"
                  : "border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Users tab */}
        {activeTab === "users" && (
          <>
            {actionError && (
              <p className="mb-4 rounded-lg bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-800 dark:bg-red-900/40 dark:border-red-800 dark:text-red-300">
                {actionError}
              </p>
            )}

            {loading && <p className="text-gray-500 text-sm">Loading users…</p>}
            {error && <p className="text-red-400 text-sm">{error}</p>}

            {!loading && !error && (
              <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 dark:border-gray-800 text-left text-gray-600 dark:text-gray-400 text-xs">
                      <th className="px-4 py-3 font-medium">Name</th>
                      <th className="px-4 py-3 font-medium">Email</th>
                      <th className="px-4 py-3 font-medium">Last login</th>
                      <th className="px-4 py-3 font-medium">Joined</th>
                      <th className="px-4 py-3 font-medium">Role</th>
                      <th className="px-4 py-3 font-medium"></th>
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => (
                      <>
                        <tr
                          key={u.id}
                          className="border-b border-gray-200/50 dark:border-gray-800/50 hover:bg-gray-200/30 dark:hover:bg-gray-800/30 cursor-pointer"
                          onClick={() => toggleExpand(u.id)}
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-2">
                              <span className="text-gray-500 dark:text-gray-500 text-xs select-none">
                                {expandedUser === u.id ? "▾" : "▸"}
                              </span>
                              <div>
                                <div className="font-medium">{u.effective_display_name}</div>
                                {u.display_name_override && (
                                  <div className="text-xs text-gray-500">{u.display_name}</div>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="px-4 py-3 text-gray-600 dark:text-gray-400">{u.email ?? "—"}</td>
                          <td className="px-4 py-3 text-gray-600 dark:text-gray-400">{fmt(u.last_login_at)}</td>
                          <td className="px-4 py-3 text-gray-600 dark:text-gray-400">{fmt(u.created_at)}</td>
                          <td className="px-4 py-3">
                            {u.is_admin ? (
                              <span className="rounded-full bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300 px-2 py-0.5 text-xs font-medium">Admin</span>
                            ) : (
                              <span className="rounded-full bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400 px-2 py-0.5 text-xs font-medium">User</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                            {u.id !== user?.id && (
                              <div className="flex items-center justify-end gap-3">
                                <button
                                  onClick={() => handleToggleAdmin(u)}
                                  className={`text-xs transition ${
                                    u.is_admin
                                      ? "text-red-400 hover:text-red-300"
                                      : "text-indigo-400 hover:text-indigo-300"
                                  }`}
                                >
                                  {u.is_admin ? "Revoke admin" : "Make admin"}
                                </button>
                                <button
                                  onClick={() => openDeleteModal(u)}
                                  className="text-xs text-red-500 hover:text-red-400 transition"
                                >
                                  Delete
                                </button>
                              </div>
                            )}
                          </td>
                        </tr>
                        {expandedUser === u.id && (
                          <tr key={`${u.id}-detail`} className="bg-gray-50/50 dark:bg-gray-900/50 border-b border-gray-200/50 dark:border-gray-800/50">
                            <td colSpan={6} className="px-8 py-3">
                              <UserDetailPanel userId={u.id} />
                            </td>
                          </tr>
                        )}
                      </>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}

        {/* Notification settings tab */}
        {activeTab === "settings" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <NotificationSettings />
          </div>
        )}

        {/* Bot settings tab */}
        {activeTab === "bot" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <BotSettings />
          </div>
        )}

        {/* Data retention tab */}
        {activeTab === "retention" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <RetentionSection />
          </div>
        )}

        {/* Recordings tab */}
        {activeTab === "recordings" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <RecordingsSection />
          </div>
        )}

        {/* Backup tab */}
        {activeTab === "backup" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <BackupSection />
          </div>
        )}

        {/* Wiki suggestion pipeline tab */}
        {activeTab === "lore" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <LorePipelineSection />
          </div>
        )}

        {/* Content packs tab (#553) — instance scope: the packs every campaign
            on this instance can search. A campaign's own are on its page. */}
        {activeTab === "packs" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <ContentPacks scope="instance" isAdmin importerNames={importerNames} />
          </div>
        )}

        {/* Import campaign tab */}
        {activeTab === "import" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <AdminImportSection />
          </div>
        )}

        {/* Audit log tab */}
        {activeTab === "auditlog" && (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <AuditLogSection />
          </div>
        )}
      </main>

      {/* ── Delete user modal (#117) ────────────────────────────────────────── */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 shadow-xl p-6 space-y-5">
            <div>
              <h2 className="text-base font-semibold mb-1 text-red-400">
                Delete {deleteTarget.effective_display_name}'s account
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-500">
                Permanently deletes this account and removes them from all campaigns. Their
                recorded contributions are anonymized to "Deleted user". This cannot be undone.
              </p>
            </div>

            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Type <span className="font-semibold text-gray-700 dark:text-gray-300">{deleteTarget.effective_display_name}</span> to confirm
              </label>
              <input
                autoFocus
                type="text"
                aria-label="Type user name to confirm deletion"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
              />
            </div>

            {blockingCampaigns && blockingCampaigns.length > 0 ? (
              <p className="text-sm text-red-400">
                They own: {blockingCampaigns.map((c) => c.name).join(", ")} — ownership of
                each must move to another member first (they can transfer it, or an admin
                can reassign it with PUT /api/admin/campaigns/&#123;id&#125;/owner).
              </p>
            ) : (
              deleteError && <p className="text-sm text-red-400">{deleteError}</p>
            )}

            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={closeDeleteModal}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteUser}
                disabled={deleting || deleteConfirmText.trim() !== deleteTarget.effective_display_name}
                className="rounded-lg bg-red-700 px-4 py-2 text-sm font-medium hover:bg-red-600 disabled:opacity-50 transition"
              >
                {deleting ? "Deleting…" : "Delete permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
