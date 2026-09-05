/**
 * AdminHardwareProfile — what this deployment's AI hardware can actually do
 * (#353, #354).
 *
 * The capability panel above it says what the configured providers *can*
 * express; the usage panel below says what they have *cost*. Neither answers
 * the question a self-hoster asks before they buy anything: how fast is this,
 * and how long will an evening's recording take? Until this panel the only way
 * to find out was to record a three-hour session and wait.
 *
 * ## Why there is a button
 *
 * Measuring costs a real generation against a possibly-metered provider, and on
 * the hardware this exists to describe it is slow — which is the finding, not a
 * bug. So it runs when someone asks, the result is stored with the date it was
 * taken, and the panel says "as measured on <date>" rather than pretending to
 * be live. A stale number that knows it is stale is more useful than a fresh
 * one nobody waited for.
 *
 * ## Absence is rendered, not hidden
 *
 * Real-time factor comes from runs that have actually happened (#357). A fresh
 * deployment has none, and this says "not yet measured" in the place the number
 * would go — the same choice the backend makes. An empty slot invites the
 * operator to process a session; a fabricated 0.0 would not.
 */

import { useEffect, useState } from "react";
import { fetchAiPreflight, runAiPreflight } from "../api/users.js";

/** Seconds as something a human plans an evening around. */
function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined) return null;
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.round((total % 3600) / 60);
  if (hours) return `${hours}h ${minutes}m`;
  if (total >= 60) return `${Math.floor(total / 60)}m ${total % 60}s`;
  return `${total}s`;
}

function fmtDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

/** One measured figure, or the reason there isn't one. */
function Figure({ label, value, hint, missing = "not yet measured" }) {
  return (
    <div className="min-w-0">
      <p className="text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-500">
        {label}
      </p>
      {value === null || value === undefined ? (
        <p className="text-sm text-gray-500 dark:text-gray-500 italic">{missing}</p>
      ) : (
        <p className="text-sm font-medium text-gray-900 dark:text-gray-100">{value}</p>
      )}
      {hint && <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-500">{hint}</p>}
    </div>
  );
}

const SEVERITY_STYLES = {
  high: "bg-red-900/40 text-red-300 border-red-900",
  medium: "bg-amber-900/40 text-amber-200 border-amber-900",
  low: "bg-gray-800/60 text-gray-300 border-gray-700",
};

export default function AdminHardwareProfile() {
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    let aborted = false;
    fetchAiPreflight()
      .then((data) => {
        if (!aborted) setResult(data?.ran_at ? data : null);
      })
      .catch((e) => {
        if (!aborted) setError(e?.message || "Request failed");
      });
    return () => {
      aborted = true;
    };
  }, []);

  async function onRun() {
    setRunning(true);
    setError(null);
    try {
      setResult(await runAiPreflight());
    } catch (e) {
      setError(e?.message || "Preflight failed");
    } finally {
      setRunning(false);
    }
  }

  const expected = result?.expected_session;
  const rtf = result?.asr?.realtime_factor;
  const health = result?.asr?.health;
  const gaps = result?.gaps ?? [];
  const probe = result?.llm?.probe;
  // A rate measured from a generation that ran out of room before it answered
  // is still a rate (#507) — but only worth explaining when there *is* one.
  // Without the second clause this would reassure an operator about a probe
  // that genuinely measured nothing, which the "probe failed" figure reports.
  const rateWithoutAnAnswer =
    probe?.visible_text === false &&
    probe?.tokens_per_second !== null &&
    probe?.tokens_per_second !== undefined;

  return (
    <div
      data-testid="hardware-profile-panel"
      className="rounded-xl border border-gray-200 dark:border-gray-800 bg-white/60 dark:bg-gray-950/40 p-4 space-y-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
            Hardware profile
          </p>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
            How fast the configured transcription and LLM endpoints actually are, and
            roughly how long a 3.5-hour, five-player session will take on them. See
            docs/OPERATIONS.md → &ldquo;Hardware profiles&rdquo; for the reference
            numbers each profile was measured against.
          </p>
        </div>
        <button
          type="button"
          onClick={onRun}
          disabled={running}
          className="shrink-0 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-800 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-900 disabled:opacity-50"
        >
          {running ? "Measuring…" : "Run preflight"}
        </button>
      </div>

      {error && (
        <p className="text-xs text-red-400" role="alert">
          {error}
        </p>
      )}

      {running && (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          One health check and one short generation — two, if the model turns out to
          think before it answers. On a CPU-only deployment this can take a couple of
          minutes — that is the measurement, not a hang.
        </p>
      )}

      {!result && !running && !error && (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Nothing measured yet. Run the preflight to find out what this deployment can
          do before a real session depends on it.
        </p>
      )}

      {result && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span
              data-testid="profile-label"
              className="rounded-full border border-gray-300 dark:border-gray-700 px-2.5 py-0.5 text-xs font-medium text-gray-900 dark:text-gray-100"
            >
              {result.profile_label}
            </span>
            <span className="text-[11px] text-gray-500 dark:text-gray-500">
              as measured on {fmtDate(result.ran_at)}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Figure
              label="Generation"
              value={
                result.tokens_per_second === null || result.tokens_per_second === undefined
                  ? null
                  : `${result.tokens_per_second} tok/s`
              }
              hint={result.llm?.model || undefined}
              missing="probe failed"
            />
            <Figure
              label="Transcription (RTF)"
              value={rtf === null || rtf === undefined ? null : `${rtf}× real time`}
              hint={result.asr?.basis}
            />
            <Figure
              label="Expected session"
              value={fmtDuration(expected?.total_seconds)}
              hint={
                expected?.complete
                  ? `${expected.hours}h, ${expected.speakers} speakers`
                  : "partial — one half is not yet measured"
              }
            />
            <Figure
              label="Endpoint health"
              value={
                health
                  ? health.reachable
                    ? `${health.status_code} in ${health.elapsed_ms} ms`
                    : "unreachable"
                  : null
              }
              hint={health?.error || undefined}
              missing="no transcription endpoint set"
            />
          </div>

          {probe?.retried_with_reasoning_budget && (
            <p
              data-testid="reasoning-retry-note"
              className="text-[11px] text-gray-500 dark:text-gray-500"
            >
              The first attempt spent its whole output budget thinking before it wrote
              anything, so the probe was measured again with a larger one — which is why
              it took longer than usual. The rate counts those reasoning tokens, because
              a real summarisation pays for them too.
            </p>
          )}

          {rateWithoutAnAnswer && (
            <p
              data-testid="no-answer-note"
              className="text-[11px] text-gray-500 dark:text-gray-500"
            >
              The model was still thinking when it reached the probe&rsquo;s output
              limit, so it never wrote a visible answer. The rate above is measured from
              the tokens it did produce — the same decoding a real summarisation pays
              for — so it is a fair figure for this deployment&rsquo;s throughput, not a
              failed measurement.
            </p>
          )}

          {(expected?.asr_seconds !== null && expected?.asr_seconds !== undefined) ||
          (expected?.llm_seconds !== null && expected?.llm_seconds !== undefined) ? (
            <p className="text-[11px] text-gray-500 dark:text-gray-500">
              Of that: {fmtDuration(expected?.asr_seconds) ?? "?"} transcribing and{" "}
              {fmtDuration(expected?.llm_seconds) ?? "?"} summarising. {expected?.llm_basis}.
            </p>
          ) : null}

          {result.timeouts?.effective_profile === "gpu" && result.profile === "cpu" && (
            <p
              data-testid="pin-profile-hint"
              className="rounded-lg border border-amber-900 bg-amber-900/30 px-3 py-2 text-[11px] text-amber-200"
            >
              This deployment measured CPU-class but is running on the GPU timeouts. Set{" "}
              <code>QB_AI_PROFILE=cpu</code> in your <code>.env</code> and restart the
              backend and worker so the Celery time limits move with them.
            </p>
          )}

          {gaps.length > 0 && (
            <ul className="space-y-1">
              {gaps.map((gap) => (
                <li
                  key={gap.code}
                  className={`rounded-lg border px-3 py-2 text-[11px] ${
                    SEVERITY_STYLES[gap.severity] || SEVERITY_STYLES.low
                  }`}
                >
                  <span className="font-medium">{gap.title}</span> — {gap.consequence}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
