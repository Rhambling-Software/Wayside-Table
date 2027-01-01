/**
 * ADMIN-14 · Instance health (API-010, API-011).
 *
 * Split out of Bot Settings so "is something broken?" is not at the end of a
 * long form. "Right now" reads `GET /admin/ai/queue`, polled every 10 s while
 * the tab is visible (`usePoll`); the server already tells stuck from busy
 * (`verdict`, #356/#859), so this page only has to say it, not compute a
 * 40-minute threshold of its own. "Secrets this server can read" catches a
 * backup restored onto a host with a different `SECRET_KEY` (#428/#430).
 *
 * **#879 item 2.** The drawing's fifth secrets row, "Campaigns' own keys
 * (N)", is real now: `audit_encrypted_settings` also counts every
 * `campaign_ai_settings` key column that is set and reports how many of
 * those this host's SECRET_KEY can no longer read. It is one row, not one
 * per campaign — a GM's own key is that GM's business, not a list an admin
 * reads names off. Absent entirely when no campaign has brought its own,
 * same as the other rows only show when something is configured.
 */

import { Banner, Busy, Button, Icon, Section, useAsync } from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import { fetchAiQueue, fetchSecretsHealth } from "../../api/users.js";
import { fetchServerLoad, fetchWorkers } from "../../api/admin.js";
import { AdminDoc } from "./AdminDoc.jsx";

const KIND_LABEL = { asr: "Turning speech into text", llm: "Summaries, recaps and drafts" };

function fmtWait(seconds) {
  if (!seconds) return null;
  const minutes = Math.max(1, Math.round(seconds / 60));
  return `about ${minutes} minute${minutes === 1 ? "" : "s"}`;
}

function minutesSince(iso) {
  if (!iso) return null;
  return Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
}

function fmtAgo(iso) {
  const minutes = minutesSince(iso);
  if (minutes === null) return null;
  if (minutes < 1) return "under a minute ago";
  return `${minutes} minute${minutes === 1 ? "" : "s"} ago`;
}

function verdictLine(row) {
  const ago = fmtAgo(row.last_finished_at);
  if (row.verdict === "stuck") {
    const minutes = minutesSince(row.last_finished_at);
    return (
      <span className="bad">
        <Icon name="warning" />{" "}
        {minutes === null
          ? "Nothing has finished yet"
          : `Nothing has finished in ${minutes} minute${minutes === 1 ? "" : "s"}`}
        . This looks stuck, not busy.
      </span>
    );
  }
  if (row.verdict === "busy") {
    const wait = fmtWait(row.estimated_wait_seconds);
    return (
      <span>
        {wait ? `${wait} for the next. ` : ""}
        Busy, not stuck{ago ? `: 1 finished ${ago}` : ""}.
      </span>
    );
  }
  return "Free";
}

function Queue() {
  // Asked every 10 seconds, so the last answer stays drawn between (#1682).
  const load = useAsync(fetchAiQueue, { immediate: true, keep: true });
  usePoll(load.retry, 10000, { on: true });
  const rows = load.result ?? [];

  return (
    <Section first title={<><Icon name="live" /> Right now</>}>
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {!load.result ? (
        !load.failed && <Busy>Loading…</Busy>
      ) : rows.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>Nothing has run against any provider yet.</p>
      ) : (
        <>
          <div className="tscroll" role="region" aria-label="Provider health by model" tabIndex={0}>
            <table className="atbl">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>In use</th>
                  <th>Waiting</th>
                  <th>
                    <span className="sr-only">State</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={`${r.kind}-${r.provider}-${r.host}-${i}`}>
                    <td>
                      <b>{KIND_LABEL[r.kind] ?? r.kind}</b>
                      <span className="atbl__sub2">{r.provider} · {r.host}</span>
                    </td>
                    <td>{r.in_use}{r.limit != null ? ` of ${r.limit}` : ""} busy</td>
                    <td>{r.waiting === 0 ? "none waiting" : `${r.waiting} waiting`}</td>
                    <td>{verdictLine(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="form__hint">Refreshes every 10 seconds.</p>
        </>
      )}
    </Section>
  );
}

/** Each worker: what it does, and its name in docker-compose.yml. */
const WORKERS = [
  ["recordings", "Recordings", "Transcripts and summaries", "recordings"],
  ["everyday", "Everything else", "Reminders, emails, wiki suggestions and backups", "worker"],
];

/** A worker that isn't running is otherwise silent: its work only waits (#1877). */
function Workers() {
  const load = useAsync(fetchWorkers, { immediate: true, keep: true });
  usePoll(load.retry, 60000, { on: true });
  const state = load.result;
  const off = WORKERS.filter(([key]) => state?.[key] === false);
  const unknown = load.failed || state?.recordings === null;

  return (
    <Section title={<><Icon name="settings" /> Background work</>}>
      {!state && !load.failed && <Busy>Loading…</Busy>}
      {unknown ? (
        <Banner kind="warn" title="Wayside Table couldn’t check this" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      ) : (
        state && (
          <>
            <div className="tscroll" role="region" aria-label="Background work" tabIndex={0}>
              <table className="atbl">
                <thead>
                  <tr>
                    <th>Work</th>
                    <th>State</th>
                  </tr>
                </thead>
                <tbody>
                  {WORKERS.map(([key, name, what]) => (
                    <tr key={key}>
                      <td>
                        <b>{name}</b>
                        <span className="atbl__sub2">{what}</span>
                      </td>
                      <td>
                        {state[key] ? (
                          "Running"
                        ) : (
                          <span className="bad">
                            <Icon name="warning" /> Not running
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {off.length > 0 && (
              <p className="form__hint">
                This work waits until it runs again. To start it:{" "}
                <code>docker compose up -d {off.map(([, , , service]) => service).join(" ")}</code>
              </p>
            )}
          </>
        )
      )}
    </Section>
  );
}

const GB = 1024 ** 3;
const whole = (n) => Math.round(n).toLocaleString();
const gigabytes = (r) => `${whole(r.used / GB)} of ${whole(r.total / GB)} GB`;

/** Each part: its name, and what its percentage is of. */
const PARTS = {
  disk: ["Disk", gigabytes],
  memory: ["Memory", gigabytes],
  processor: ["Processor", (r) => `${r.total === 1 ? "1 core" : `${whole(r.total)} cores`}, over the last 15 minutes`],
  connections: ["Database connections", (r) => `${whole(r.used)} of ${whole(r.total)}`],
  games: ["Games being recorded", (r) => `${whole(r.used)} of ${whole(r.total)}`],
  waiting: [
    "Longest wait for a transcript",
    (r) => (r.used < 1 ? "Nothing is waiting" : `${whole(r.used)} of ${whole(r.total)} minutes`),
  ],
};

function Load() {
  const load = useAsync(fetchServerLoad, { immediate: true, keep: true });
  usePoll(load.retry, 60000, { on: true });
  const { rows = [], alert_at_percent: alertAt = 0 } = load.result ?? {};

  return (
    <Section title={<><Icon name="analytics" /> How full this server is</>}>
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t measure the server" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {!load.result ? (
        !load.failed && <Busy>Loading…</Busy>
      ) : (
        <>
          <div className="tscroll" role="region" aria-label="How full each part of the server is" tabIndex={0}>
            <table className="atbl">
              <thead>
                <tr>
                  <th>Part</th>
                  <th>In use</th>
                </tr>
              </thead>
              <tbody>
                {rows.filter((r) => PARTS[r.resource]).map((r) => {
                  const [name, of] = PARTS[r.resource];
                  const high = r.percent >= (alertAt || 90);
                  return (
                    <tr key={r.resource}>
                      <td>
                        <b>{name}</b>
                        <span className="atbl__sub2">{of(r)}</span>
                      </td>
                      <td>
                        {high ? (
                          <span className="bad">
                            <Icon name="warning" /> {r.percent}%
                          </span>
                        ) : (
                          `${r.percent}%`
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="form__hint">
            {alertAt > 0
              ? `Wayside Table tells every administrator when one of these reaches ${alertAt}%.`
              : "Wayside Table tells nobody when these fill up. ALERT_AT_PERCENT in .env turns that on."}
          </p>
        </>
      )}
    </Section>
  );
}

const SECRET_LABELS = {
  bot_api_key: "The bot’s key for Wayside Table",
  whisper_config: "The transcriber’s key",
  llm_config: "The summarizer’s key",
  smtp_config: "The mail server’s password",
};

function Secrets() {
  const load = useAsync(fetchSecretsHealth, { immediate: true });

  if (load.failed) {
    return (
      <Section title={<><Icon name="lock" /> Secrets this server can read</>}>
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      </Section>
    );
  }
  if (load.status !== "done") {
    return (
      <Section title={<><Icon name="lock" /> Secrets this server can read</>}>
        <Busy>Loading…</Busy>
      </Section>
    );
  }

  const {
    encrypted,
    plaintext,
    undecryptable,
    campaign_keys_total: campaignKeysTotal = 0,
    campaign_keys_undecryptable: campaignKeysUndecryptable = 0,
  } = load.result;
  const readable = new Set([...encrypted, ...plaintext]);
  const configured = [...readable, ...undecryptable];
  const rows = Object.keys(SECRET_LABELS)
    .filter((key) => configured.includes(key))
    .map((key) => ({ key, label: SECRET_LABELS[key], ok: readable.has(key) }));
  if (campaignKeysTotal > 0) {
    rows.push({
      key: "campaign_keys",
      label: `Campaigns’ own keys (${campaignKeysTotal})`,
      ok: campaignKeysUndecryptable === 0,
    });
  }

  return (
    <Section title={<><Icon name="lock" /> Secrets this server can read</>}>
      {rows.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>Nothing is stored here yet.</p>
      ) : (
        <ul className="caps">
          {rows.map((r) => (
            <li key={r.key}>
              <Icon name={r.ok ? "good" : "warning"} />
              <span>
                {r.label}
                {!r.ok && <span className="bad"> : can’t be read</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {(undecryptable.length > 0 || campaignKeysUndecryptable > 0) && (
        <Banner kind="warn" title="1 or more saved secrets can’t be read">
          They were saved under a different <code>SECRET_KEY</code>, which usually means a backup was restored onto
          a new server. Re-enter each where it’s set: the mail password in Email, the instance’s AI keys in AI
          models
          {campaignKeysUndecryptable > 0 &&
            `, and ${campaignKeysUndecryptable} campaign key${campaignKeysUndecryptable === 1 ? "" : "s"} in each campaign’s own AI settings`}
          .
        </Banner>
      )}
    </Section>
  );
}

export default function AdminHealth() {
  return (
    <AdminDoc
      section="Instance health"
      lead="Is anything broken? 3 questions the rest of Admin can’t answer at a glance."
    >
      <Queue />
      <Workers />
      <Load />
      <Secrets />
    </AdminDoc>
  );
}
