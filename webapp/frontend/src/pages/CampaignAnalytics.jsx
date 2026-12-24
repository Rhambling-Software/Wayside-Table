/**
 * Analytics — numbers about the table, not the story (CAMP-7, #729).
 *
 * Every member may open it. **D14** decides what they get: the campaign-wide
 * numbers are everybody's, and the table of who comes is the GM's — a player
 * sees their own line and nothing else. The share link is the GM's too, and
 * what it opens is the GM's view, which is more than a player sees in the app,
 * so its panel says so rather than leaving that to be discovered.
 *
 * Two things here are rules rather than layout:
 *
 * - **A rate is never the colour alone** (IS-295, #367). Every cell prints the
 *   percentage *and* the fraction it came from, so the number is there whether
 *   or not the green is; the colour is redundant with text already in the
 *   cell. The public share page settled this shape first
 *   (`PublicAnalytics.jsx`) and this page follows it, because the two are the
 *   same table read by different people. The one cell where a number would be
 *   a lie is the one nobody has a rate for, and it stays the drawing's dash —
 *   with the words behind it, so it is a fact to a screen reader and not a
 *   punctuation mark.
 * - **A destructive share action asks first** (D12). Making a new link and
 *   turning the link off each break an address somebody may already be
 *   holding, so each states what happens and waits. Making the first link
 *   breaks nothing and asks nothing.
 *
 * What the drawing has and this does not: "3 h 38 m a session, on average".
 * `GET /api/campaigns/{id}/analytics` does not report an average session
 * length and nothing else on the page can be made to stand in for one, so the
 * stat is absent rather than invented. It wants a server change.
 */

import { useEffect, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Icon,
  InlineError,
  Modal,
  Section,
  SectionBoundary,
  StatRow,
  useAsync,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useIsGm } from "../hooks/useCampaignRole.js";
import {
  fetchCampaign,
  fetchCampaignAnalytics,
  generateAnalyticsShareToken,
  revokeAnalyticsShareToken,
} from "../api/campaigns.js";
import { whyNot } from "../utils/plainError.js";
import "./CampaignAnalytics.css";

const ANALYTICS = "Analytics";
/** How long "Copied" stays before the button says Copy again. */
const COPIED_FOR = 2000;

/* ── A rate ───────────────────────────────────────────────────────────────── */

/**
 * ≥80 good, ≥50 warn, below that bad — and the number beside it, always.
 *
 * The fraction is the point: it is what makes the band redundant, and it is
 * also the answer to "four of what?", which a percentage on its own never
 * gives. Nobody's rate is the drawing's dash with its meaning said in words
 * behind it: a person who has been eligible for nothing has not attended
 * nought sessions.
 */
export function Rate({ rate, done, eligible }) {
  if (rate === null || rate === undefined) {
    return (
      <>
        <span className="faint" aria-hidden="true">
          —
        </span>
        <span className="sr-only">Nothing counted yet</span>
      </>
    );
  }
  const pct = Math.round(rate * 100);
  const band = pct >= 80 ? "hi" : pct >= 50 ? "mid" : "lo";
  return (
    <>
      <span className={`rate rate--${band} tnum`}>{pct}%</span>{" "}
      <span className="faint tnum">
        {done ?? 0} of {eligible ?? 0}
      </span>
    </>
  );
}

/**
 * Who comes, as a table.
 *
 * A real `<table>` with real scopes: the two column names are `th scope="col"`
 * and each person's name is the `th scope="row"` of their own line, so a
 * reader moving cell by cell is told whose 91% they are on. The sideways
 * scroll is a labelled region with a tab stop, because a box that scrolls and
 * cannot be focused is content a keyboard simply cannot reach (WCAG 2.1.1).
 */
function WhoComes({ members, label }) {
  return (
    // The rule is right about a tab stop on something inert; it does not know
    // about the one shape that needs one — see above.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="tscroll" role="region" aria-label={label} tabIndex={0}>
      <table className="atbl">
        <thead>
          <tr>
            <th scope="col">Who</th>
            <th scope="col">Came</th>
            <th scope="col">Voted on times</th>
          </tr>
        </thead>
        <tbody>
          {members.map((m) => (
            <tr key={m.user_id}>
              <th scope="row">
                <b>{m.display_name}</b>
                {m.role === "gm" && <Chip>GM</Chip>}
              </th>
              <td>
                <Rate
                  rate={m.attendance_rate}
                  done={m.sessions_attended}
                  eligible={m.sessions_eligible}
                />
              </td>
              <td>
                <Rate
                  rate={m.vote_participation_rate}
                  done={m.vote_sessions_participated}
                  eligible={m.vote_sessions_eligible}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ── Sharing the numbers ──────────────────────────────────────────────────── */

function Share({ campaignId, token, setToken }) {
  const [asking, setAsking] = useState(null);
  const [copied, setCopied] = useState(false);

  const make = useAsync(async () => {
    const result = await generateAnalyticsShareToken(campaignId);
    setToken(result?.share_token ?? null);
    setAsking(null);
  });
  const turnOff = useAsync(async () => {
    await revokeAnalyticsShareToken(campaignId);
    setToken(null);
    setAsking(null);
  });
  const copy = useAsync(async (url) => {
    await navigator.clipboard.writeText(url);
    setCopied(true);
  });

  useEffect(() => {
    if (!copied) return undefined;
    const t = setTimeout(() => setCopied(false), COPIED_FOR);
    return () => clearTimeout(t);
  }, [copied]);

  // Each question is asked fresh: what went wrong last time is not said again.
  const ask = (what, action) => {
    action.reset();
    setAsking(what);
  };

  const url = token ? `${window.location.origin}/analytics/share/${token}` : null;

  return (
    <Section title="Share these numbers">
      {!url ? (
        <>
          <p className="muted qb-an__share">
            No link yet. Anyone with a link can see this page without signing in.
          </p>
          <Button busy={make.busy} onClick={() => make.run()}>
            {make.busy ? "Making it…" : "Make a link"}
          </Button>
          {make.failed && (
            <InlineError onRetry={make.retry}>Quest Board couldn’t make the link.</InlineError>
          )}
        </>
      ) : (
        <>
          <p className="muted qb-an__share">
            Anyone with this link can see this page without signing in.
          </p>
          <div className="row-wrap qb-an__link">
            <input className="field" readOnly value={url} aria-label="The share link" />
            {copied ? (
              <span className="qb-an__copied" role="status">
                <Icon name="good" />
                Copied
              </span>
            ) : (
              <Button busy={copy.busy} onClick={() => copy.run(url)}>
                Copy
              </Button>
            )}
            <Button variant="ghost" onClick={() => ask("rotate", make)}>
              Make a new link…
            </Button>
            <Button variant="ghost" onClick={() => ask("revoke", turnOff)}>
              Turn it off…
            </Button>
          </div>
          {copy.failed && (
            <InlineError>Select the link above and copy it yourself.</InlineError>
          )}
        </>
      )}

      <Modal
        open={asking === "rotate"}
        onClose={() => setAsking(null)}
        tier="confirm"
        title="Make a new link?"
        consequence="The current link stops working at once. Anyone who had it needs the new one."
        confirmLabel="Make a new link"
        busy={make.busy}
        onConfirm={() => make.run()}
      >
        {make.failed && (
          <InlineError>{whyNot(make.error, "make a new link")} The current link still works.</InlineError>
        )}
      </Modal>
      <Modal
        open={asking === "revoke"}
        onClose={() => setAsking(null)}
        tier="confirm"
        title="Turn off the link?"
        consequence="Anyone with the current link loses access at once. You can make another later."
        confirmLabel="Turn it off"
        busy={turnOff.busy}
        onConfirm={() => turnOff.run()}
      >
        {turnOff.failed && (
          <InlineError>{whyNot(turnOff.error, "turn the link off")} It still works.</InlineError>
        )}
      </Modal>
    </Section>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function CampaignAnalytics() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const { gm } = useIsGm(campaignId);
  const [token, setToken] = useState(null);

  const load = useAsync(async () => {
    const [campaign, analytics] = await Promise.all([
      fetchCampaign(campaignId),
      fetchCampaignAnalytics(campaignId),
    ]);
    // GM-only on the server: a player is told whether a link exists, never
    // what it is (#671).
    setToken(campaign?.analytics_share_token ?? null);
    return analytics;
  });

  /* Read on the campaign in the address, not once on mount: the route keeps
     this component alive when the id under it changes, so an `immediate` run
     would leave one campaign's numbers over another's. `run` is stable and
     reads the latest function, so it picks up the new id. */
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);

  const a = load.status === "done" ? load.result : null;
  const members = Array.isArray(a?.members) ? a.members : [];
  const mine = members.filter((m) => m.user_id === user?.id);
  const played = Number(a?.completed_sessions) || 0;
  const gap = Number.isFinite(a?.average_gap_days) ? Math.round(a.average_gap_days) : null;

  return (
    <Doc
      className="qb qb-an"
      label={ANALYTICS}
      title={ANALYTICS}
      lead="Numbers about the table, not the story."
    >
      {(load.status === "idle" || load.busy) && <Busy>Loading the numbers…</Busy>}

      {load.failed && (
        <Banner
          kind="warn"
          title="Quest Board couldn’t load the numbers"
          actions={
            <Button size="sm" onClick={load.retry}>
              Try again
            </Button>
          }
        >
          Try again in a moment.
        </Banner>
      )}

      {a && (
        <>
          <SectionBoundary name="The numbers">
            <StatRow
              className="qb-an__top"
              stats={[
                { value: a.total_sessions ?? 0, label: "sessions" },
                { value: played, label: "played" },
                { value: a.confirmed_sessions ?? 0, label: "coming up" },
                { value: a.cancelled_sessions ?? 0, label: "cancelled" },
              ]}
            />
            <StatRow
              className="qb-an__how"
              stats={[
                {
                  value: gap === null ? "—" : `${gap} ${gap === 1 ? "day" : "days"}`,
                  label: gap === null ? "between sessions" : "between sessions, on average",
                },
                { value: a.sessions_last_30_days ?? 0, label: "played in the last 30 days" },
              ]}
            />
            {played < 2 && (
              <p className="form__hint">The gap between sessions needs at least 2 played.</p>
            )}
          </SectionBoundary>

          <SectionBoundary name={gm ? "Who comes" : "You"}>
            <Section title={gm ? "Who comes" : "You"}>
              {(gm ? members : mine).length === 0 ? (
                <p className="muted">
                  {gm ? "Nobody has been in a session yet." : "Quest Board hasn’t counted you yet."}
                </p>
              ) : (
                <WhoComes members={gm ? members : mine} label={gm ? "Who comes" : "You"} />
              )}
              <p className="form__hint">Only sessions after each person joined count.</p>
            </Section>
          </SectionBoundary>

          {gm && (
            <SectionBoundary name="Share these numbers">
              <Share campaignId={campaignId} token={token} setToken={setToken} />
            </SectionBoundary>
          )}
        </>
      )}
    </Doc>
  );
}
