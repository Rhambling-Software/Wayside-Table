/**
 * The shared analytics page — what a share link opens (PUB-4, CA-242).
 *
 * Public and unauthenticated: the address is the secret, the same model the
 * invite code uses. Whoever holds it sees the campaign's numbers and nothing
 * that identifies anybody beyond the display names the table already shares
 * with each other.
 *
 * Three things here are decisions rather than layout:
 *
 * - **The wordmark goes home** (SH-122, D109) — the front door, or Home for
 *   somebody signed in, as on every public page now. It used to point at `/`,
 *   which was not a route: the catch-all sent an anonymous visitor to
 *   `/dashboard` and from there to a sign-in page for an account they have not
 *   got. `/` is the front door now (PUB-11, D62), so the one link on this page
 *   out of it works, which for the reader most likely to be here — somebody
 *   who has never used Quest Board — is the whole point of having it.
 * - **A rate is never the colour alone** (IS-295, #367). Every cell prints the
 *   percentage *and* the fraction, so the number is there whether or not the
 *   green is; the colour is redundant with text already on the page. The one
 *   cell where that would not be true is the unknown one, and it is why it
 *   says "— never asked" in words rather than leaving a grey dash: a person
 *   who joined after the last vote is not somebody who voted nought times.
 * - **A failure has somewhere to go** (SH-121). It used to be a line of red
 *   text in the middle of an otherwise empty page. It is a warn banner that
 *   says which two things it might be and offers the run again, because a
 *   share link that is merely slow is the commonest of them.
 *
 * The page is wide (`pub--wide`): four tiles across and a three-column table
 * are the content, and one markup carries both a phone and a desktop — the
 * tiles are an `auto-fit` grid and the table scrolls sideways in a region a
 * keyboard can reach.
 */

import { useEffect } from "react";
import { useParams } from "react-router";
import { Banner, Busy, Button, Chip, Icon, useAsync } from "../ui/index.js";
import { PublicPage, Wordmark } from "../shell/PublicPage.jsx";
import { fetchPublicAnalytics } from "../api/campaigns.js";
import "./PublicAnalytics.css";

const EYEBROW = "Campaign analytics";

/**
 * The wordmark, as a way home (SH-122, D109).
 *
 * The frame's own crumb head would say "Quest Board › Campaign analytics" and
 * take the eyebrow with it; the drawing keeps the eyebrow over the campaign's
 * name, where it names what you are reading. So this is the frame's wordmark,
 * which since D109 is a link on every public page rather than on this one.
 */
const HEAD = <Wordmark />;

/* ── Pieces ───────────────────────────────────────────────────────────────── */

/** ≥80 good, ≥50 warn, below that bad — and the number beside it, always. */
function Rate({ rate, done, eligible }) {
  if (rate === null || rate === undefined) {
    return (
      <>
        <span className="faint" aria-hidden="true">
          —
        </span>{" "}
        <span className="faint">never asked</span>
      </>
    );
  }
  const pct = Math.round(rate * 100);
  const band = pct >= 80 ? "good" : pct >= 50 ? "warn" : "bad";
  return (
    <>
      <span className={`rt rt--${band} tnum`}>{pct}%</span>{" "}
      <span className="faint tnum">
        {done ?? 0} of {eligible ?? 0}
      </span>
    </>
  );
}

/**
 * Who was there, as a table.
 *
 * A real `<table>` with real scopes: the three column names are
 * `th scope="col"` and each person's name is the `th scope="row"` of their
 * own line, so a reader moving cell by cell is told whose 92% they are on.
 * The sideways scroll is a labelled region with a tab stop, because a
 * scrollable box a keyboard cannot reach is a keyboard trap in reverse — the
 * content past the edge is simply unreachable (WCAG 2.1.1).
 */
function WhoWasThere({ members }) {
  return (
    // The rule is right about a tab stop on something inert; it does not know
    // about the one shape that needs one. A box that scrolls and cannot be
    // focused is content a keyboard simply cannot reach (WCAG 2.1.1), which is
    // why a named, focusable region is the documented pattern for one.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="tscroll" role="region" aria-label="Who was there" tabIndex={0}>
      <table className="atbl">
        <thead>
          <tr>
            <th scope="col">Who</th>
            <th scope="col">Came to</th>
            <th scope="col">Voted</th>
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

/**
 * How often they play.
 *
 * The average gap is the server's and is absent until there are two played
 * sessions to measure between, which is what the note under it says. The
 * second clause is the drawing's own — "N sessions in the last 12 months"
 * (D89, owner, 2026-09-22, #728) — using `sessions_last_12_months` rather
 * than `sessions_last_30_days`, which is still reported for the authenticated
 * campaign analytics page and left untouched here.
 */
function HowOften({ a }) {
  const gap = Number.isFinite(a.average_gap_days) ? Math.round(a.average_gap_days) : null;
  const recent = Number(a.sessions_last_12_months) || 0;
  const played = Number(a.completed_sessions) || 0;

  return (
    <>
      <h2>How often they play</h2>
      <p>
        {gap !== null && (
          <>
            Every{" "}
            <b>
              {gap} {gap === 1 ? "day" : "days"}
            </b>{" "}
            on average ·{" "}
          </>
        )}
        <b>
          {recent} {recent === 1 ? "session" : "sessions"}
        </b>{" "}
        in the last 12 months.
      </p>
      {played < 2 && (
        <p className="pub__small">
          <Icon name="warning" /> Two played sessions are needed before an average means
          anything. This campaign has {played === 1 ? "one" : "none"}.
        </p>
      )}
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function PublicAnalytics() {
  const { token } = useParams();
  const load = useAsync((t) => fetchPublicAnalytics(t));
  const { run } = load;

  // Run on the token rather than on mount, so a share link followed from
  // another share link asks about the one in the address.
  useEffect(() => {
    run(token);
  }, [run, token]);

  if (load.status === "failed") {
    return (
      <PublicPage head={HEAD} wide className="pubshare">
        <span className="label">{EYEBROW}</span>
        <Banner
          kind="warn"
          title="It would not load"
          actions={
            <Button size="sm" onClick={load.retry}>
              Try again
            </Button>
          }
        >
          The link may have been withdrawn, or the server may be having trouble. Ask whoever
          shared it.
        </Banner>
      </PublicPage>
    );
  }

  const a = load.status === "done" ? load.result : null;
  if (!a) {
    return (
      <PublicPage head={HEAD} wide className="pubshare">
        <span className="label">{EYEBROW}</span>
        <Busy>Loading…</Busy>
      </PublicPage>
    );
  }

  const members = Array.isArray(a.members) ? a.members : [];
  const tiles = [
    ["Sessions", a.total_sessions],
    ["Played", a.completed_sessions],
    ["Ahead", a.confirmed_sessions],
    ["Cancelled", a.cancelled_sessions],
  ];

  return (
    <PublicPage head={HEAD} wide className="pubshare">
      <span className="label">{EYEBROW}</span>
      <h1>{a.campaign_name}</h1>

      <div className="stats">
        {tiles.map(([label, value]) => (
          <div className="stat" key={label}>
            <b className="tnum">{Number(value) || 0}</b>
            <span>{label}</span>
          </div>
        ))}
      </div>

      <HowOften a={a} />

      <h2>Who was there</h2>
      {members.length === 0 ? (
        <p className="muted">Nobody has been in a session yet.</p>
      ) : (
        <WhoWasThere members={members} />
      )}
      <p className="pub__small">
        Counted only from sessions made after each person joined, so nobody starts at
        nothing.
      </p>
    </PublicPage>
  );
}
