/**
 * ADMIN-4 · AI usage & speed (AD-033 to AD-047).
 *
 * The second half of `BotSettings`' one form: how long a session takes to
 * become a summary on this hardware (the preflight, ported from
 * `components/AdminHardwareProfile.jsx`, #353/#354), and what the pipeline
 * has actually used (ported from `components/AdminAiUsage.jsx`, #357). Both
 * components had only ever been mounted inside the legacy Bot Settings tab
 * (#353, #357); this is the address of their own the survey found they never
 * had.
 *
 * **Departure (A11.2).** The drawing's "measured on a 30-second clip" is not
 * what the preflight does — it sends one short generation and a `/health`
 * round trip, not a timed clip. The reference numbers and their basis are
 * whatever `result.asr.basis` names, so this page shows that instead of
 * inventing a duration the server does not measure.
 */

import { Banner, Busy, Button, Chip, Icon, Section, useAsync } from "../../ui/index.js";
import { fetchAiPreflight, fetchAiUsage, runAiPreflight } from "../../api/users.js";
import { whyNot } from "../../utils/plainError.js";
import { AdminDoc } from "./AdminDoc.jsx";

/** Seconds as something a human plans an evening around. */
function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined) return null;
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (hours) return `${hours}h ${minutes}m`;
  if (total >= 60) return `${Math.floor(total / 60)}m ${total % 60}s`;
  return `${total}s`;
}

function fmtDate(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

function fmtUsd(value) {
  if (value === null || value === undefined) return null;
  return value >= 1 ? `$${value.toFixed(2)}` : `$${value.toFixed(3)}`;
}

function fmtTokens(count) {
  const n = count ?? 0;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return `${n}`;
}

function fmtMonth(key) {
  const [year, month] = (key ?? "").split("-");
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, 1));
  return Number.isNaN(date.getTime())
    ? key
    : date.toLocaleDateString(undefined, { year: "numeric", month: "long", timeZone: "UTC" });
}

/** A dollar figure, or the compute time that stands in for one — a self-hosted
 *  run has no list rate, and "$0.00" there would read as "free" rather than
 *  "not priced here". */
function Cost({ usd, computeSeconds }) {
  const money = fmtUsd(usd);
  if (money === null) {
    return <span title="This model runs on your own hardware, so there is no bill; this is the time it took.">{fmtDuration(computeSeconds)} of compute</span>;
  }
  return (
    <span>
      {money} <Chip>est.</Chip>
    </span>
  );
}

function Preflight() {
  const load = useAsync(fetchAiPreflight, { immediate: true });
  const run = useAsync(runAiPreflight);
  const result = run.status === "done" ? run.result : load.status === "done" ? load.result : null;
  const ran = result?.ran_at ? result : null;

  const expected = ran?.expected_session;
  const rtf = ran?.asr?.realtime_factor;
  const health = ran?.asr?.health;
  const gaps = ran?.gaps ?? [];
  const probe = ran?.llm?.probe;
  const rateWithoutAnAnswer =
    probe?.visible_text === false && probe?.tokens_per_second !== null && probe?.tokens_per_second !== undefined;

  return (
    <Section first title={<><Icon name="clock" /> How fast this server is</>}>
      <p className="muted" style={{ marginTop: 0 }}>
        Measured, not guessed: an estimate for a 3½-hour session with 5 players.
      </p>
      {run.failed && (
        <Banner kind="warn" title="The measurement didn’t finish">
          {whyNot(run.error, "finish measuring")} Nothing else changed.
        </Banner>
      )}
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {run.busy ? (
        <Busy>Measuring: 1 health check and 1 short generation. On a CPU-only deployment this can take a couple of minutes. That’s the measurement, not a hang.</Busy>
      ) : load.status !== "done" && !load.failed ? (
        <Busy>Loading…</Busy>
      ) : !ran ? (
        <>
          <p className="muted" style={{ margin: 0 }}>
            Not measured yet. It takes about 2 minutes and sends a short prompt to each model.
          </p>
          <Button variant="primary" size="sm" onClick={() => run.run()} style={{ marginTop: "var(--sp-3)" }}>
            Measure it
          </Button>
        </>
      ) : (
        <>
          <div className="row-wrap">
            <Chip kind="on">{ran.profile_label}</Chip>
            <span className="faint">as measured on {fmtDate(ran.ran_at)}</span>
            <Button variant="ghost" size="sm" busy={run.busy} onClick={() => run.run()}>
              Measure again
            </Button>
          </div>
          {/* `.kv` stacks label and value at phone width (#879 item 3), so a
              long value stays readable beside a long label like "A 3½-hour
              session, five voices" instead of being squeezed to a sliver. */}
          <dl className="kv" style={{ marginTop: "var(--sp-3)" }}>
            <dt>Writing</dt>
            <dd>
              {ran.tokens_per_second == null ? (
                <span className="faint">probe failed</span>
              ) : (
                `${ran.tokens_per_second} tokens a second`
              )}
              {ran.llm?.model ? ` · ${ran.llm.model}` : ""}
            </dd>
            <dt>Transcribing</dt>
            <dd>
              {rtf == null ? <span className="faint">no transcription endpoint set</span> : `${rtf}× faster than real time`}
              {/* D148.2: whatever the server names as the basis for this figure
                  ("measured from the last recordings"), never "a 30-second
                  clip" — the preflight has never benchmarked a fixed clip. */}
              {rtf != null && ran.asr?.basis && <span className="faint"> · {ran.asr.basis}</span>}
              {health?.reachable === false && <span className="bad"> · unreachable{health.error ? ` — ${health.error}` : ""}</span>}
            </dd>
            <dt>A 3½-hour session, 5 voices</dt>
            <dd>
              {expected?.total_seconds != null ? (
                <>
                  <b>about {fmtDuration(expected.total_seconds)}</b> after it ends
                  {(expected?.asr_seconds != null || expected?.llm_seconds != null) && (
                    <> · {fmtDuration(expected?.asr_seconds) ?? "?"} transcribing, {fmtDuration(expected?.llm_seconds) ?? "?"} summarizing</>
                  )}
                </>
              ) : (
                <span className="faint">partial: 1 half isn’t measured yet</span>
              )}
            </dd>
          </dl>
          {probe?.retried_with_reasoning_budget && (
            <p className="form__hint">
              The first attempt spent its whole output budget thinking before it wrote anything, so Wayside Table
              measured the probe again with a larger one. That’s why it took longer than usual. The rate counts those
              reasoning tokens, because a real summarization pays for them too.
            </p>
          )}
          {rateWithoutAnAnswer && (
            <p className="form__hint">
              <Icon name="warning" /> The summarizer thought but never gave a visible answer, so the writing speed
              above is from its thinking. A real summary may be slower.
            </p>
          )}
          {ran.timeouts?.effective_profile === "gpu" && ran.profile === "cpu" && (
            <Banner kind="warn" title="This measured like a CPU, but runs with a GPU’s time limits">
              Long sessions will time out. Set <code>QB_AI_PROFILE=cpu</code> for the worker and restart it.
            </Banner>
          )}
          {gaps.length > 0 && (
            <ul className="caps">
              {gaps.map((gap) => (
                <li key={gap.code}>
                  <Chip kind="warn">Worth knowing</Chip>
                  <span>
                    <b>{gap.title}</b> {gap.consequence}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Section>
  );
}

const USAGE_WINDOW_DAYS = 30;

function Usage() {
  const days = USAGE_WINDOW_DAYS;
  const load = useAsync(() => fetchAiUsage(days), { immediate: true });
  const data = load.status === "done" ? load.result : null;
  const campaigns = data?.campaigns ?? [];
  const months = data?.months ?? [];
  const sessions = data?.sessions ?? [];

  return (
    <Section title={<><Icon name="analytics" /> What it has used</>}>
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load usage" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      ) : load.status !== "done" ? (
        <Busy>Loading what has been used…</Busy>
      ) : sessions.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>Nothing has run in the last {days} days.</p>
      ) : (
        <>
          <p className="faint" style={{ marginTop: 0 }}>
            The last {days} days. A model you run yourself has no bill, so what is shown is the time it took. A hosted
            model’s cost is an estimate from its list prices
            {data.pricing_as_of ? ` as of ${data.pricing_as_of}` : ""}.
          </p>

          {months.length > 0 && (
            <>
              <h3>By month</h3>
              <div className="tscroll" role="region" aria-label="Usage by month" tabIndex={0}>
                <table className="atbl">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Runs</th>
                      <th>Used</th>
                    </tr>
                  </thead>
                  <tbody>
                    {months.map((m) => (
                      <tr key={m.month}>
                        <td>{fmtMonth(m.month)}</td>
                        <td>{m.sessions}</td>
                        <td><Cost usd={m.est_cost_usd} computeSeconds={m.compute_seconds} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {campaigns.length > 0 && (
            <>
              <h3>By campaign</h3>
              <div className="tscroll" role="region" aria-label="Usage by campaign" tabIndex={0}>
                <table className="atbl">
                  <thead>
                    <tr>
                      <th>Campaign</th>
                      <th>Runs</th>
                      <th>Audio sent</th>
                      <th>Trimmed</th>
                      <th>Tokens in · out</th>
                      <th>Used</th>
                    </tr>
                  </thead>
                  <tbody>
                    {campaigns.map((c) => (
                      <tr key={c.campaign_id}>
                        <td>{c.name ?? "—"}</td>
                        <td>{c.sessions}</td>
                        <td>{c.audio_hours_submitted?.toFixed(1)} h</td>
                        <td>{c.vad_reduction_pct ? `${c.vad_reduction_pct.toFixed(0)}%` : "—"}</td>
                        <td>
                          {fmtTokens(c.llm_prompt_tokens)} · {fmtTokens(c.llm_completion_tokens)}
                          {c.llm_cached_tokens > 0 && <span className="faint"> ({fmtTokens(c.llm_cached_tokens)} cached)</span>}
                        </td>
                        <td><Cost usd={c.est_cost_usd} computeSeconds={c.compute_seconds} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {sessions.length > 0 && (
            <>
              <h3>The latest runs</h3>
              <div className="tscroll" role="region" aria-label="The latest runs" tabIndex={0}>
                <table className="atbl">
                  <thead>
                    <tr>
                      <th>What for</th>
                      <th>When</th>
                      <th>How it went</th>
                      <th>Transcribing</th>
                      <th>Writing</th>
                      <th>Used</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sessions.slice(0, 25).map((s) => (
                      <tr key={s.id}>
                        <td>
                          {s.purpose === "test" ? (
                            <>
                              Test the bot <Chip>test</Chip>
                            </>
                          ) : (
                            s.feature || s.session_title || "Untitled session"
                          )}
                          <span className="atbl__sub2">{s.campaign_name}</span>
                        </td>
                        <td className="atbl__date">{s.started_at ? new Date(s.started_at).toLocaleDateString() : "—"}</td>
                        <td>
                          <Chip kind={s.status === "succeeded" ? "on" : "live"}>{s.status}</Chip>
                          {s.retry_count > 0 && <span className="atbl__sub2 bad">after {s.retry_count + 1} tries</span>}
                        </td>
                        <td>
                          {s.feature ? (
                            "—"
                          ) : (
                            <>
                              {fmtDuration(s.asr_seconds)}
                              <span className="atbl__sub2">
                                {(s.audio_seconds_submitted / 3600).toFixed(1)} h in
                                {s.vad_reduction_pct > 0 && `, ${s.vad_reduction_pct.toFixed(0)}% trimmed`}
                                {s.asr_model ? ` · ${s.asr_model}` : ""}
                              </span>
                            </>
                          )}
                        </td>
                        <td>
                          {s.llm_calls} call{s.llm_calls === 1 ? "" : "s"}
                          <span className="atbl__sub2">
                            {fmtTokens(s.llm_prompt_tokens)}/{fmtTokens(s.llm_completion_tokens)}
                            {s.llm_model ? ` · ${s.llm_model}` : ""}
                          </span>
                        </td>
                        <td><Cost usd={s.est_cost_usd} computeSeconds={s.compute_seconds} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </Section>
  );
}

export default function AdminUsage() {
  return (
    <AdminDoc
      section="AI usage & speed"
      lead="How long a session takes to become a summary on this hardware, and what the models have used."
    >
      <Preflight />
      <Usage />
    </AdminDoc>
  );
}
