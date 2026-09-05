/**
 * AdminAiUsage — what the AI pipeline costs, per campaign and per month (#357).
 *
 * Nothing in Quest Board recorded what a session cost to process, so a hosted
 * price was a projection from public rate cards and a self-hoster had no figure
 * at all for the question they actually ask, which is how much GPU time an
 * evening of play occupies. This is where the measured answer is read.
 *
 * ## Two currencies, never mixed
 *
 * A managed provider is billed in dollars; a local one is paid for in
 * electricity and a GPU that could have been doing something else. The API
 * distinguishes them — a self-hosted run carries `est_cost_usd: null` and
 * `compute_seconds` — and this component keeps that distinction visible rather
 * than rendering "$0.00", which reads as "free" when what it means is "not
 * priced here". Every dollar figure carries an "est." badge and the whole panel
 * says which day's rate card it came from, because a number with a currency
 * symbol is read as authoritative unless it visibly says otherwise.
 *
 * ## Why the VAD saving is a column
 *
 * ASR dominates the cost of a managed session, so the pre-pass that drops
 * silence before transcription is the single biggest lever there is. It is
 * shown as a percentage per campaign because that is the claim worth checking
 * against a real deployment rather than against the estimate in the review.
 */

import { useEffect, useState } from "react";
import { fetchAiUsage } from "../api/users.js";

/** Dollars, or null for anything with no list rate behind it. */
function fmtUsd(value) {
  if (value === null || value === undefined) return null;
  // Sub-cent sessions are the normal case on a small model, so two decimals
  // would render most of a month as $0.00.
  return value >= 1 ? `$${value.toFixed(2)}` : `$${value.toFixed(3)}`;
}

function fmtDuration(seconds) {
  const total = Math.max(0, Math.round(seconds ?? 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m ${total % 60}s`;
  return `${total}s`;
}

function fmtTokens(count) {
  const n = count ?? 0;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return `${n}`;
}

function fmtMonth(key) {
  // "2026-09" — parsed as UTC deliberately, matching the backend's bucketing.
  const [year, month] = (key ?? "").split("-");
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, 1));
  return Number.isNaN(date.getTime())
    ? key
    : date.toLocaleDateString(undefined, { year: "numeric", month: "long", timeZone: "UTC" });
}

/**
 * A dollar figure, or the compute time that stands in for one.
 *
 * The fallback is the whole point: a row with no cost is not a row that cost
 * nothing. Rendering "$0.00" there would tell a self-hoster their GPU is free.
 */
function Cost({ usd, computeSeconds }) {
  const money = fmtUsd(usd);
  if (money === null) {
    return (
      <span className="text-gray-600 dark:text-gray-400" title="Self-hosted — no list rate applies, so this is compute time rather than a bill">
        {fmtDuration(computeSeconds)} compute
      </span>
    );
  }
  return (
    <span className="text-gray-900 dark:text-gray-100">
      {money}
      <span
        className="ml-1 rounded-full bg-amber-200 px-1.5 py-0.5 text-[10px] font-medium text-amber-900 dark:bg-amber-900/60 dark:text-amber-200"
        title="Estimated from published list rates — no provider reports what it actually charged"
      >
        est.
      </span>
    </span>
  );
}

export default function AdminAiUsage({ days = 30 }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let aborted = false;
    fetchAiUsage(days)
      .then((result) => { if (!aborted) { setData(result); setError(null); } })
      .catch((e) => { if (!aborted) setError(e?.message || "Request failed"); });
    return () => { aborted = true; };
  }, [days]);

  const campaigns = data?.campaigns ?? [];
  const months = data?.months ?? [];
  const sessions = data?.sessions ?? [];

  return (
    <div
      data-testid="ai-usage-panel"
      className="rounded-xl border border-gray-200 dark:border-gray-800 bg-white/60 dark:bg-gray-950/40 p-4 space-y-4"
    >
      <div>
        <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
          What the AI pipeline is consuming
        </p>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          The last {days} days of transcription and summarisation, per campaign and
          per month. Dollar figures are <strong>estimates</strong> from published
          list rates
          {data?.pricing_as_of ? <> as of {data.pricing_as_of}</> : null}
          {" "}— no provider reports what it actually charged. A self-hosted
          endpoint has no list rate, so its runs show the compute time they
          occupied instead.
        </p>
      </div>

      {error && <p className="text-xs text-red-400">Could not read usage — {error}</p>}
      {!data && !error && <p className="text-xs text-gray-500">Reading usage…</p>}

      {data && sessions.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Nothing has been processed in this window yet.
        </p>
      )}

      {months.length > 0 && (
        <div data-testid="ai-usage-months" className="space-y-1">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400">By month</p>
          {months.map((m) => (
            <p key={m.month} className="text-xs text-gray-600 dark:text-gray-400">
              <span className="font-medium text-gray-800 dark:text-gray-200">{fmtMonth(m.month)}</span>
              {" · "}{m.sessions} run{m.sessions === 1 ? "" : "s"}
              {" · "}<Cost usd={m.est_cost_usd} computeSeconds={m.compute_seconds} />
            </p>
          ))}
        </div>
      )}

      {campaigns.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400">By campaign</p>
          <div className="overflow-x-auto">
            <table data-testid="ai-usage-campaigns" className="w-full text-xs">
              <thead className="text-gray-500 dark:text-gray-500">
                <tr className="text-left">
                  <th className="py-1 pr-3 font-medium">Campaign</th>
                  <th className="py-1 pr-3 font-medium">Runs</th>
                  <th className="py-1 pr-3 font-medium" title="Total per-speaker audio, before the silence pre-pass">
                    Audio hours
                  </th>
                  <th className="py-1 pr-3 font-medium" title="How much of that audio the silence pre-pass removed before transcription">
                    Saved by VAD
                  </th>
                  <th className="py-1 pr-3 font-medium">Tokens in / out</th>
                  <th className="py-1 pr-3 font-medium">Cost</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.map((c) => (
                  <tr key={c.campaign_id} className="border-t border-gray-200 dark:border-gray-800">
                    <td className="py-1 pr-3 text-gray-900 dark:text-gray-100">{c.name ?? "—"}</td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">{c.sessions}</td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {c.audio_hours_submitted?.toFixed(1)}
                    </td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {c.vad_reduction_pct?.toFixed(0)}%
                    </td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {fmtTokens(c.llm_prompt_tokens)} / {fmtTokens(c.llm_completion_tokens)}
                      {c.llm_cached_tokens > 0 && (
                        <span className="text-gray-500" title="Prompt tokens billed at the provider's cached rate">
                          {" "}({fmtTokens(c.llm_cached_tokens)} cached)
                        </span>
                      )}
                    </td>
                    <td className="py-1 pr-3">
                      <Cost usd={c.est_cost_usd} computeSeconds={c.compute_seconds} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {sessions.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-400">Recent runs</p>
          <div className="overflow-x-auto">
            <table data-testid="ai-usage-sessions" className="w-full text-xs">
              <thead className="text-gray-500 dark:text-gray-500">
                <tr className="text-left">
                  <th className="py-1 pr-3 font-medium">Session</th>
                  <th className="py-1 pr-3 font-medium">When</th>
                  <th className="py-1 pr-3 font-medium">Result</th>
                  <th className="py-1 pr-3 font-medium">Transcription</th>
                  <th className="py-1 pr-3 font-medium">LLM</th>
                  <th className="py-1 pr-3 font-medium">Cost</th>
                </tr>
              </thead>
              <tbody>
                {sessions.slice(0, 25).map((s) => (
                  <tr key={s.id} className="border-t border-gray-200 dark:border-gray-800">
                    <td className="py-1 pr-3 text-gray-900 dark:text-gray-100">
                      {s.session_title || "Untitled session"}
                      <span className="block text-gray-500">{s.campaign_name}</span>
                    </td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {s.started_at ? new Date(s.started_at).toLocaleString() : "—"}
                    </td>
                    <td className="py-1 pr-3">
                      <span className={s.status === "succeeded" ? "text-green-500" : "text-red-400"}>
                        {s.status}
                      </span>
                      {s.retry_count > 0 && (
                        <span className="text-gray-500" title="Celery retry number — each attempt is charged separately">
                          {" "}(retry {s.retry_count})
                        </span>
                      )}
                    </td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {fmtDuration(s.asr_seconds)}
                      <span className="text-gray-500">
                        {" "}· {(s.audio_seconds_submitted / 3600).toFixed(1)}h in
                        {s.vad_reduction_pct > 0 && <>, {s.vad_reduction_pct.toFixed(0)}% trimmed</>}
                        {/* Which model transcribed it, the same way the LLM
                            column names its own (#508). Absent on rows written
                            before the bundled server's reported model was
                            recorded, and on an endpoint that never answered —
                            unknown, so nothing is shown rather than a blank
                            separator. */}
                        {s.asr_model ? ` · ${s.asr_model}` : ""}
                      </span>
                    </td>
                    <td className="py-1 pr-3 text-gray-600 dark:text-gray-400">
                      {s.llm_calls} call{s.llm_calls === 1 ? "" : "s"}
                      <span className="text-gray-500">
                        {" "}· {fmtTokens(s.llm_prompt_tokens)}/{fmtTokens(s.llm_completion_tokens)}
                        {s.llm_model ? ` · ${s.llm_model}` : ""}
                      </span>
                    </td>
                    <td className="py-1 pr-3">
                      <Cost usd={s.est_cost_usd} computeSeconds={s.compute_seconds} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
