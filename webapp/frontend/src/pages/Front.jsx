/**
 * The front door — `/`, signed out (PUB-11; D62, IS-384, IS-385, IS-388).
 *
 * Until now `/` was not a route at all: the catch-all sent whoever typed the
 * bare address to `/dashboard`, which bounced them to a sign-in page for an
 * account they have not got. D62 made it a page about Quest Board — what it
 * is, how a night runs, what you get — with a few live numbers from this
 * server and who runs it. Sign in is a page behind it (PUB-1).
 *
 * Three things here are decisions rather than layout:
 *
 * - **The numbers are the server's**, never a campaign's and never a person's
 *   (IS-385). About this server (lane 7, ADMIN) can turn them off, and off
 *   means the block is not drawn — not zeroes, and not "hidden". A server too
 *   new to have any says so in a line, because three noughts read as a broken
 *   page rather than a new one.
 * - **Who runs it, or that nobody has said** (IS-388). A self-hosted server
 *   says who runs it and no more; the hosted service's front door would also
 *   carry the plans (D49), which is not this PR and not this instance.
 * - **`/public/site` failing is not an error to show.** It is a page a
 *   stranger reads, so a banner saying a request failed is worse than the two
 *   sections simply not being there — and the endpoint 404s outright on an
 *   instance whose backend has not caught up. The page is complete without it.
 *
 * A visitor who is already signed in is sent to Home, the way `Login` does it.
 * Unlike `Login` this does not wait for the session probe before drawing: the
 * front door is for everybody, its content does not depend on who is reading,
 * and PUB-11 has no "Checking" state to draw while a stranger waits for a 401.
 */

import { useEffect } from "react";
import { useNavigate } from "react-router";
import { Button, Icon, useAsync } from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { PublicPage } from "../shell/PublicPage.jsx";
import { PROJECT_URL } from "../shell/publicLinks.js";
import { fetchPublicSite } from "../api/site.js";
import { HELP, SIGN_IN } from "../vocabulary.js";
import "./Front.css";

/* ── The words ────────────────────────────────────────────────────────────── */

const STEPS = [
  [
    "Plan",
    "Say when you can play. The bot asks in Discord, counts the answers, and books the night.",
  ],
  [
    "Play",
    "Press record when you start. Everyone’s voice is kept on its own track, so the transcript knows who said what.",
  ],
  [
    "Keep",
    "The next morning there is a summary, the full transcript for the GM, and a wiki that fills itself in: names, places, loose ends.",
  ],
];

const GETS = [
  [
    "vote",
    "A night everyone can make",
    "Votes by reaction in Discord, reminders, a calendar that updates itself.",
  ],
  [
    "record",
    "A recording that knows who spoke",
    "One track per person, transcribed on your own server or one you choose.",
  ],
  [
    "lore",
    "A wiki that writes its first draft",
    "People, places and quests, suggested from the session for the GM to approve.",
  ],
  [
    "settings",
    "Prep without the paperwork",
    "Where you left off, what you meant to do, and a shelf of cards for the table.",
  ],
  [
    "lock",
    "Yours, on your server",
    "Free software. What is kept and for how long is set by whoever runs it, and written down on the privacy page.",
  ],
  [
    "members",
    "Works on a phone",
    "Players mostly check it on one; the GM runs the table from a laptop.",
  ],
];

/**
 * "Jan 2026" from "2026-01-14".
 *
 * Built from the date's own year and month rather than parsed as an instant:
 * an ISO date is midnight UTC, and a reader six hours west of it would be
 * told a server that started on the first of January has been running since
 * December.
 */
export function monthYear(iso) {
  const m = /^(\d{4})-(\d{2})/.exec(String(iso ?? ""));
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, 1).toLocaleDateString(undefined, {
    month: "short",
    year: "numeric",
  });
}

/* ── The page ─────────────────────────────────────────────────────────────── */

/** The three numbers, the line a brand-new server gets, or nothing at all. */
function OnThisServer({ numbers }) {
  if (!numbers) return null;
  const running = Number(numbers.campaigns_running) || 0;
  const played = Number(numbers.sessions_played) || 0;
  const since = monthYear(numbers.running_since);

  return (
    <section aria-label="On this server">
      <span className="label">On this server</span>
      {running === 0 && played === 0 ? (
        <p className="pub__small">The first campaign has not started yet.</p>
      ) : (
        <div className="stats">
          <div className="stat">
            <b className="tnum">{running}</b>
            <span>campaigns running</span>
          </div>
          <div className="stat">
            <b className="tnum">{played}</b>
            <span>sessions played</span>
          </div>
          {since && (
            <div className="stat">
              <b>{since}</b>
              <span>running since</span>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

/**
 * Who runs this server, and how to reach them (IS-388).
 *
 * The drawing gives two shapes and no third: the server named, who runs it,
 * and a way to write to them — or the line for a server that has not said.
 * Anything short of all three of the first falls back to the second rather
 * than inventing a sentence the owner has not read; About this server (lane
 * 7) is where the gap is filled in.
 */
function ThisServer({ site }) {
  const reach = site?.contact_email
    ? { href: `mailto:${site.contact_email}`, label: site.contact_email }
    : site?.contact_url
      ? { href: site.contact_url, label: site.contact_url }
      : null;
  const named = site?.server_name && site?.operator_name && reach;
  const free = (
    <>
      {" "}
      Quest Board itself is <a href={PROJECT_URL}>free software</a>.
    </>
  );

  return (
    <section aria-label="This server">
      <span className="label">This server</span>
      {named ? (
        <p>
          <b>{site.server_name}</b> is run by {site.operator_name}, for a few groups of friends.
          Something to ask? Write to <a href={reach.href}>{reach.label}</a>.{free}
        </p>
      ) : (
        <p>
          Run privately. Whoever runs it has not said how to reach them yet.
          {free}
        </p>
      )}
    </section>
  );
}

export default function Front() {
  const { user, loading } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!loading && user) navigate("/dashboard", { replace: true });
  }, [user, loading, navigate]);

  const site = useAsync(fetchPublicSite, { immediate: true });
  const data = site.status === "done" ? site.result : null;

  const nav = (
    <header className="pnav">
      <div className="pbrand">
        Quest <b>Board</b>
      </div>
      <div className="pnav__links">
        <a href="/help">{HELP}</a>
        {/* The server's, not a route: it leaves for the provider. */}
        <Button variant="primary" size="sm" href="/auth/login" rel="external">
          {SIGN_IN}
        </Button>
      </div>
    </header>
  );

  return (
    <PublicPage head={nav} wide className="front">
      <div className="front__hero">
        <h1>Play the game. Keep the story.</h1>
        <p className="pub__lead">
          Quest Board is for tabletop groups that play over Discord. It finds a night everyone
          can make, records the session, and turns it into a summary, a transcript and a wiki
          the whole table can read.
        </p>
        <div className="row-wrap">
          <Button variant="primary" href="/auth/login" rel="external">
            {SIGN_IN}
          </Button>
          <Button variant="ghost" href="/help">
            Read the guides
          </Button>
        </div>
      </div>

      <section aria-label="How a night runs">
        <span className="label">How a night runs</span>
        <div className="steps">
          {STEPS.map(([name, what]) => (
            <div className="step" key={name}>
              <b>{name}</b>
              <p>{what}</p>
            </div>
          ))}
        </div>
      </section>

      <section aria-label="What you get">
        <span className="label">What you get</span>
        <ul className="gets">
          {GETS.map(([icon, title, what]) => (
            <li key={title}>
              <Icon name={icon} />
              <span>
                <b>{title}</b>
                {what}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {/* Both of these are the server's answer about itself, so both wait for
          one. Nothing to say is nothing drawn — never an empty block, and
          never a banner about a request the reader did not make. */}
      <OnThisServer numbers={data?.numbers} />
      {data && <ThisServer site={data} />}
    </PublicPage>
  );
}
