/**
 * ADMIN-17 · Problems (#1396): what failed in the last 30 days or is stuck, in
 * every campaign, and the button that sets it going again. It shows no titles
 * and nothing people wrote (D426), so a session is its number.
 */

import { useState } from "react";
import { Banner, Busy, Button, useAsync } from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import { fetchProblems } from "../../api/sessions.js";
import { gap, MINUTE, plural, useMinute, whenText } from "../../utils/when.js";
import { AdminDoc } from "./AdminDoc.jsx";
import { ACTS, SupportDialog, sessionOf } from "./SupportDialog.jsx";

const WORK = {
  recording: (s) => `Processing the recording of ${s}`,
  summary: (s) => `Writing the summary of ${s} again`,
  wiki_suggestions: (s) => `Suggesting wiki updates from ${s}`,
  wiki_draft: () => "Drafting a wiki page",
  prep: () => "Using a Prep tool",
  map: () => "Preparing a map",
  story: (s) => `Updating the campaign’s story after ${s}`,
  titles: (s) => `Suggesting titles for ${s}`,
  recap_email: (s) => `Sending the recap email for ${s}`,
};

const FOR_GM = {
  upload: "A GM needs to upload the picture again.",
  retry: "A GM can try this again.",
};

/** "Nothing has happened for 2 hours." */
function quietFor(since, now) {
  const hours = Math.floor((now - Date.parse(since)) / (60 * MINUTE));
  if (!(hours >= 1)) return `Nothing has happened for ${gap(since, now) ?? "a while"}.`;
  return `Nothing has happened for ${hours < 48 ? plural(hours, "hour") : plural(Math.floor(hours / 24), "day")}.`;
}

function ProblemRow({ p, now, onAsk }) {
  const session = sessionOf(p.session_number);
  const why = p.stuck ? quietFor(p.since, now) : p.reason;
  return (
    <tr>
      <td>
        <b>{p.campaign_name}</b>
        {p.owner_name && <span className="atbl__sub2">{p.owner_name}</span>}
      </td>
      <td className="atbl__prose">
        <b>
          {WORK[p.kind](session)} {p.stuck ? "is stuck" : "failed"}
        </b>
        {why && <span className="atbl__sub2">{why}</span>}
      </td>
      <td>{whenText(p.since)}</td>
      <td>
        {p.actions.length > 0 ? (
          <span className="row-wrap probs__acts">
            {p.actions.map((act) => (
              <Button
                key={act}
                size="sm"
                aria-label={`${ACTS[act].label}: ${session}, ${p.campaign_name}`}
                onClick={() =>
                  onAsk({
                    act,
                    sessionId: p.session_id,
                    about: {
                      session,
                      campaign: p.campaign_name,
                      replaces: p.replaces,
                      summaryOnly: p.summary_only,
                    },
                  })
                }
              >
                {ACTS[act].label}
              </Button>
            ))}
          </span>
        ) : (
          <span className="faint">{FOR_GM[p.for_gm]}</span>
        )}
      </td>
    </tr>
  );
}

export default function AdminProblems() {
  const load = useAsync(fetchProblems, { immediate: true, keep: true });
  usePoll(load.retry, 30000, { on: true });
  const now = useMinute();
  const [asked, setAsked] = useState(null);
  const rows = load.result;

  return (
    <AdminDoc section="Problems" lead="Everything that failed in the last 30 days, or is stuck.">
      {load.failed && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the problems"
          actions={
            <Button size="sm" onClick={load.retry}>
              Try again
            </Button>
          }
        />
      )}
      {!rows ? (
        !load.failed && <Busy>Loading the problems…</Busy>
      ) : rows.length === 0 ? (
        <p style={{ margin: 0 }}>Nothing failed in the last 30 days, and nothing is stuck.</p>
      ) : (
        // A tab stop on the scrolling box is what lets a keyboard scroll it.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        <div className="tscroll" role="region" aria-label="Everything that failed or is stuck" tabIndex={0}>
          <table className="atbl atbl--probs">
            <thead>
              <tr>
                <th>Campaign</th>
                <th className="atbl__prose">Problem</th>
                <th>Since</th>
                <th>
                  <span className="sr-only">What you can do</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p, i) => (
                <ProblemRow key={`${p.kind}-${p.session_id ?? i}-${p.since}`} p={p} now={now} onAsk={setAsked} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <SupportDialog
        asked={asked}
        onClose={() => setAsked(null)}
        onDone={() => {
          setAsked(null);
          load.retry();
        }}
      />
    </AdminDoc>
  );
}
