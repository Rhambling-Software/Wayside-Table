/**
 * This week — the page a campaign is opened on (CAMP-1; #729, lane 3).
 *
 * Design A's screen 2, and the address `/campaigns/:id` has become: the
 * campaign's landing role moves here from `CampaignDetail`, whose remaining
 * parts — members, settings, milestones, the new-session form — keep working
 * at `/campaigns/:id/manage` until the PRs that own them land. Paths are
 * contracts (build plan §2.4), so the address people have bookmarked still
 * opens the campaign; what they read there is what changed.
 *
 * The drawing's caption is the specification: *it answers three questions in
 * the order people ask them — **when**, **who is coming**, and **what still
 * needs doing**.* The right-hand column is the doing; the left is the reading.
 *
 * Five things about it are decisions rather than layout:
 *
 * - **One read, and nothing derivable is asked for twice.** `GET
 *   /api/campaigns/{id}/this-week` answers all three questions together. The
 *   tally ("6 of 6 have answered"), the member count and the reader's own
 *   answer are *not* fields on it: they are the roster read one way, and two
 *   copies of a fact can disagree.
 * - **One clock (D17).** A session's time is printed once, in the *reader's
 *   own* zone, always carrying its abbreviation — because the abbreviation is
 *   what tells a traveller their device has moved. The campaign's zone is
 *   reconciled *to*, not displayed: when the reader's **day** is not the
 *   table's, a line says what the table calls it. Only then; otherwise there
 *   is nothing to reconcile and the line is noise.
 * - **The page changes its mind once the session starts.** The answer buttons,
 *   the roster, what is still needed and the calendar all go: none of them is
 *   any use after eight o'clock, and the first drawing kept all four.
 * - **Not answering is not the same as saying no.** A "no" is a decision and
 *   gets a coloured dot; silence gets a grey disc, a grey dot and the words
 *   "No answer" — a GM chasing an answer has to be able to tell them apart.
 * - **A player's pronouns are not their character's** (IS-231). The bold name
 *   on a roster row is the *character* for a player and the *person* for
 *   whoever runs the table, and the pronouns follow whichever noun is on the
 *   line.
 *
 * Four things on the drawing are not built, each because nothing behind it
 * exists and D36 says a target is drawn only when it can work:
 *
 * - **"Nudge on Discord"** — there is no nudge endpoint.
 * - **The Table rules & safety card and its "Flag a concern"** — there is no
 *   safety registry at all; D2 is drawn and unbuilt on both sides.
 * - **"four at the table"** on the live header — who is present belongs to
 *   Table mode (lane 5), and no endpoint here can answer it.
 * - **The "Prep this session" card** — what it holds is the GM's own line
 *   about what the session is for, and no endpoint carries one. Drawn without
 *   it, it is a second button to where "Prep sheet in progress · Continue"
 *   already goes.
 */

import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
  Banner,
  Banners,
  Busy,
  Button,
  Card,
  Chip,
  Doc,
  Icon,
  List,
  ListRow,
  PersonDisc,
  Section,
  SectionBoundary,
  useAsync,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import {
  fetchCampaign,
  fetchCampaignLive,
  fetchOwnershipOffer,
  fetchThisWeek,
  restoreCampaign,
} from "../api/campaigns.js";
import { setMyRsvp } from "../api/sessions.js";
import { fetchShelfColdOpen } from "../api/shelf.js";
import { usePoll } from "../shell/usePoll.js";
import { dayKey, gap, tableDay, useMinute, whenText, zoneShift } from "../utils/when.js";
import { THIS_WEEK, sessionLabel } from "../vocabulary.js";
import "./ThisWeek.css";

/** How often the recording state is asked for, and only while a session is on. */
const LIVE_EVERY = 30_000;

/* ── Small readings of the one response ───────────────────────────────────── */

/** What a roster row's `status` is called, and which dot it wears. */
const ANSWER = {
  yes: { word: "In", dot: "yes" },
  maybe: { word: "Maybe", dot: "maybe" },
  no: { word: "Out", dot: "no" },
  none: { word: "No answer", dot: "none" },
};

const answerOf = (row) => ANSWER[row.status ?? "none"];

/**
 * The tally, and the counter above the roster. Both are the roster read one
 * way — the endpoint deliberately does not carry either (`this_week.py`).
 */
export function tallyOf(roster) {
  const count = (s) => roster.filter((r) => r.status === s).length;
  const answered = roster.filter((r) => r.status != null).length;
  return { yes: count("yes"), maybe: count("maybe"), no: count("no"), answered, of: roster.length };
}

/** The GM's row first — they run the table — then everybody else, as given. */
const rosterOrder = (roster) => [
  ...roster.filter((r) => r.role === "gm"),
  ...roster.filter((r) => r.role !== "gm"),
];

/**
 * RSVPs are only open where answering means anything: a confirmed session, or
 * a tentative one still being decided. A vote-mode session's *vote* is its
 * RSVP, and the server refuses both — asking the same person the same question
 * twice with two places to store the answer is how they disagree.
 */
const rsvpOpen = (session) =>
  session?.status === "confirmed" ||
  (session?.status === "proposed" && session?.scheduling_mode === "tentative");

/** The name to print for a member: their character, or themselves. */
const nameOf = (row) => row.character_name || row.display_name;
/** …and the pronouns that go with whichever noun that was (IS-231). */
const pronounsOf = (row) => (row.character_name ? row.character_pronouns : row.pronouns);

/* ── The hero: when (D17) ─────────────────────────────────────────────────── */

/**
 * The time, once, in the reader's own zone — and, only when the reader's day
 * is not the table's, the line that reconciles the two (D17).
 *
 * Ines in London sees Tuesday; everybody else calls it Monday's session. That
 * is not a second time, it is a reconciliation, and the *day* is the test:
 * two zones three hours apart on the same date have nothing to reconcile, and
 * a line saying so on every visit is furniture.
 *
 * The campaign's zone is what the line is drawn from, which is why the payload
 * still carries it and why nothing here displays it.
 */
function Hero({ session, timezone, isGm, live, routed }) {
  const at = session.confirmed_time;
  const zone = session.timezone || timezone;
  const elsewhere = at && zone ? dayKey(at, zone) !== dayKey(at, undefined) : false;
  const theirs = elsewhere ? tableDay(at, zone) : null;
  const shift = elsewhere ? zoneShift(at, zone) : null;

  return (
    <Section first className="hero">
      {at ? (
        <div className="hero__when">
          <Icon name="clock" />{" "}
          <span className="qb-week__nowrap">{whenText(at)}</span>
        </div>
      ) : session.vote ? (
        <div className="hero__when">
          <Icon name="vote" /> No time agreed yet
        </div>
      ) : (
        <div className="hero__when">
          <Icon name="clock" /> No time set yet
        </div>
      )}

      {theirs && (
        <p className="hero__alt">
          <Icon name="warning" /> The table calls this <b>{theirs}’s</b> session
          {shift ? ` — you are ${shift}.` : "."}
        </p>
      )}
      {session.vote && (
        <p className="hero__alt">
          The table is voting on{" "}
          {session.vote.options === 1 ? "one time" : `${session.vote.options} times`}.
        </p>
      )}

      <div className="row-wrap qb-week__heroacts">
        {isGm && !live && (
          <Button size="sm" {...routed(`/sessions/${session.id}`)}>
            Change the time
          </Button>
        )}
        <Button variant="ghost" size="sm" {...routed(`/sessions/${session.id}`)}>
          <Icon name="sessions" />
          {session.vote ? "Vote on a time" : "Open the session"}
        </Button>
      </div>
    </Section>
  );
}

/* ── Are you in? (IS-011, SE-025, SE-026, SE-027, IS-231) ─────────────────── */

const PICKS = [
  ["yes", "Yes"],
  ["maybe", "Maybe"],
  ["no", "No"],
];
const SAID = {
  yes: "Saved — you are in.",
  maybe: "Saved — a maybe.",
  no: "Saved — you are out.",
};

/**
 * The same answer control the session page draws, in the same words, because
 * it is the same control (SE-025). A failure says it did not save and leaves
 * the answer the server still has on screen, rather than the one that did not
 * stick.
 */
function AreYouIn({ session, roster, me, onSaved }) {
  const rows = rosterOrder(roster);
  const mine = roster.find((r) => r.user_id === me);
  const tally = tallyOf(roster);
  const open = rsvpOpen(session);

  // The answer the server has, until a save of our own lands — and, while one
  // is in flight, which button is the one doing the work.
  const [saved, setSaved] = useState(null);
  const [asking, setAsking] = useState(null);
  const pick = saved ?? mine?.status ?? null;

  const answer = useAsync(async (status) => {
    await setMyRsvp(session.id, status);
    setSaved(status);
    await onSaved();
    return status;
  });

  const say = (status) => {
    setAsking(status);
    answer.run(status);
  };

  return (
    <Section title="Are you in?" className="qb-week__rsvp">
      {open && mine && (
        <>
          <div className="rsvp" role="group" aria-label="Are you in?">
            {PICKS.map(([key, word]) => (
              <Button
                key={key}
                aria-pressed={pick === key}
                busy={answer.busy && asking === key}
                onClick={() => say(key)}
              >
                <Icon name={key} />
                {word}
              </Button>
            ))}
          </div>
          {answer.busy ? (
            <Busy className="qb-week__said">Saving…</Busy>
          ) : answer.failed ? (
            <Banner
              kind="warn"
              title="That did not save"
              className="qb-week__said"
              actions={
                <Button size="sm" onClick={answer.retry}>
                  Try again
                </Button>
              }
            >
              It still says what it said before.
            </Banner>
          ) : (
            <p className="qb-week__said">
              {pick ? (
                <>
                  <Icon name="good" /> {SAID[pick]}{" "}
                </>
              ) : (
                "Nobody has heard from you yet. "
              )}
              <b>
                {tally.answered} of {tally.of} have answered.
              </b>
            </p>
          )}
        </>
      )}

      {!open && (
        <p className="qb-week__said">
          <b>
            {tally.answered} of {tally.of} have answered.
          </b>{" "}
          {session.vote
            ? "The vote on a time is where you say whether you are coming."
            : "Answers open once the time is settled."}
        </p>
      )}

      <List>
        {rows.map((row, i) => {
          const a = answerOf(row);
          const gm = row.role === "gm";
          return (
            <ListRow
              key={row.user_id}
              leading={
                <PersonDisc
                  initial={(nameOf(row) || "?").trim().charAt(0).toUpperCase()}
                  gm={gm}
                  off={!gm && (row.status === "no" || row.status == null)}
                  pc={(i % 6) + 1}
                />
              }
              title={
                <span className="roster__char">
                  {nameOf(row)}
                  {pronounsOf(row) && <span className="mem__pron"> {pronounsOf(row)}</span>}
                </span>
              }
              sub={gm ? "runs the table" : row.character_name ? row.display_name : "no character yet"}
              end={
                <>
                  <span className={`dot dot--${a.dot}`} aria-hidden="true" />
                  {a.word}
                </>
              }
            />
          );
        })}
      </List>
    </Section>
  );
}

/* ── Previously on (IS-006, SE-006) ───────────────────────────────────────── */

const recapKey = (sessionId) => `qb:thisweek:recapHidden:${sessionId}`;

function readHidden(sessionId) {
  try {
    return localStorage.getItem(recapKey(sessionId)) === "1";
  } catch {
    return false;
  }
}

/**
 * The recap of the session before this one, from the cold open the shelf
 * already computes (#388) — which is why this is its own request and its own
 * failure. Loading and "nothing to recap" both render nothing at all: a
 * campaign with no last session has no section, rather than an empty one. A
 * failure says so and offers a retry, with no Hide — hiding an error is not
 * the same as hiding the recap, and it would come back next visit anyway.
 *
 * Hide is remembered against the *recapped* session, on this device, so next
 * week's recap turns up as usual. Like every other localStorage preference in
 * the app it may simply not persist in a private window, and then the section
 * comes back with nothing lost and nothing said.
 */
function Recap({ recap, routed }) {
  const [hidden, setHidden] = useState(() => readHidden(recap.session_id));
  if (hidden) return null;

  const hide = () => {
    setHidden(true);
    try {
      localStorage.setItem(recapKey(recap.session_id), "1");
    } catch {
      // Hidden for this page view either way; it will simply come back.
    }
  };

  return (
    <Section title={<><Icon name="recap" /> Previously on</>}>
      <div className="prose">
        <p>{recap.summary}</p>
      </div>
      <div className="row-wrap">
        <Button variant="ghost" size="sm" {...routed(`/sessions/${recap.session_id}`)}>
          Read the full recap
        </Button>
        <Button variant="ghost" size="sm" onClick={hide}>
          Hide this
        </Button>
      </div>
    </Section>
  );
}

function PreviouslyOn({ sessionId, routed }) {
  const cold = useAsync(fetchShelfColdOpen);
  const { run } = cold;

  useEffect(() => {
    if (sessionId) run(sessionId);
  }, [sessionId, run]);

  if (cold.failed) {
    return (
      <Section title={<><Icon name="recap" /> Previously on</>}>
        <Banner
          kind="warn"
          title="Last time’s recap would not load"
          actions={
            <Button size="sm" onClick={cold.retry}>
              Try again
            </Button>
          }
        >
          The rest of this page is fine.
        </Banner>
      </Section>
    );
  }

  const recap = cold.status === "done" ? cold.result?.previously_on : null;
  if (!recap) return null;
  // Keyed on the session being recapped: "Hide this" is about *this* recap,
  // so next week's turns up as usual and a second campaign's is its own.
  return <Recap key={recap.session_id} recap={recap} routed={routed} />;
}

/* ── Still needed (the right column's first block) ────────────────────────── */

/**
 * What is outstanding, as rows with somewhere to go.
 *
 * "Still deciding" counts the maybes *and* the silent, because both are
 * answers the table has not got yet; the sub-line names them while there are
 * few enough to name. The GM's two rows — the session has no title, and the
 * prep sheet is part-written — are the `gm` block, which is absent for
 * everybody else rather than empty.
 */
function StillNeeded({ campaignId, session, roster, gm, routed }) {
  const undecided = roster.filter((r) => r.status == null || r.status === "maybe");
  const rows = [];

  if (undecided.length > 0) {
    const named = undecided
      .slice(0, 2)
      .map((r) => `${nameOf(r)} ${r.status === "maybe" ? "said maybe" : "has not answered"}`)
      .join(", ");
    rows.push({
      key: "undecided",
      icon: "maybe",
      title: `${undecided.length} still deciding`,
      sub: undecided.length > 2 ? `${named}, and ${undecided.length - 2} more` : named,
    });
  }

  if (gm && !session.title) {
    rows.push({
      key: "title",
      icon: "edit",
      title: "No title yet",
      sub: gm.title_suggestions > 0
        ? `${gm.title_suggestions === 1 ? "An idea is" : `${gm.title_suggestions} ideas are`} waiting`
        : "Nothing has been suggested yet",
      cta: { label: "Name it", href: `/sessions/${session.id}` },
    });
  }

  if (gm?.prep) {
    const { has_beat_notes: beats, generation_results: made, shelf_cards: cards } = gm.prep;
    const started = beats || made > 0 || cards > 0;
    rows.push({
      key: "prep",
      icon: "prep",
      title: started ? "Prep sheet in progress" : "Nothing prepped yet",
      sub: [
        beats ? "beat notes written" : null,
        made > 0 ? `${made} generated` : null,
        cards > 0 ? `${cards} ${cards === 1 ? "card" : "cards"} on the shelf` : null,
      ]
        .filter(Boolean)
        .join(" · ") || "The sheet is empty",
      cta: {
        label: started ? "Continue" : "Start",
        href: `/campaigns/${campaignId}/planning?tool=session_prep&session=${session.id}`,
      },
    });
  }

  if (rows.length === 0) return null;

  return (
    <div>
      <span className="label">
        <Icon name="needs-you" /> Still needed
      </span>
      <List>
        {rows.map((row) => (
          <ListRow
            key={row.key}
            leading={<Icon name={row.icon} />}
            title={row.title}
            sub={row.sub}
            end={
              row.cta ? (
                <Button size="sm" {...routed(row.cta.href)}>
                  {row.cta.label}
                </Button>
              ) : null
            }
          />
        ))}
      </List>
    </div>
  );
}

/* ── The right column's other blocks ──────────────────────────────────────── */

/** YYYYMMDDTHHMMSSZ, which is what Google's template URL wants. */
const gcalStamp = (date) => date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");

function googleCalendarUrl(session) {
  const start = new Date(session.confirmed_time);
  const end = session.end_time
    ? new Date(session.end_time)
    : new Date(start.getTime() + 4 * 60 * 60 * 1000);
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: session.title || "Game session",
    dates: `${gcalStamp(start)}/${gcalStamp(end)}`,
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

/**
 * Add to your calendar (SE-147, SE-148, SE-150). Only while there is a time to
 * add and the evening has not started — "gone mid-session" is the drawing's
 * own rule, and an invitation to an event under way is no use to anyone.
 *
 * D20 retired the `.ics` compatibility note (SE-149): it is true, it is read
 * once, and on a page opened twice a week it is furniture from then on.
 *
 * The `.ics` is a plain download from the backend rather than a blob built
 * here, so the event's times are computed once, server-side, from the same
 * fields the subscription feed and the emailed invites use.
 */
function CalendarPanel({ session }) {
  return (
    <div>
      <span className="label">
        <Icon name="calendar-add" /> Add to your calendar
      </span>
      <div className="row-wrap">
        <Button
          size="sm"
          href={googleCalendarUrl(session)}
          target="_blank"
          rel="noopener noreferrer"
        >
          Google Calendar
        </Button>
        <Button size="sm" href={`/api/sessions/${session.id}/calendar.ics`} download>
          Download .ics
        </Button>
      </div>
    </div>
  );
}

/**
 * The table (TABLE-2's door). While a session is being played it is the only
 * thing on this page anybody wants, so it says so in the live colour and in
 * words — never the colour alone (IS-295) — and it only claims to be recording
 * when the bot says it is (IS-306).
 */
function TableCard({ session, live, recording, isGm, routed }) {
  // "Session 14 is being recorded right now." — by number, as the drawing has
  // it (D86); the title only for a response from before there were numbers.
  const what = session.number != null ? sessionLabel(session) : session.title || "This session";
  if (live) {
    return (
      <Card className="qb-week__live">
        <span className="label qb-week__liveLabel">
          <Icon name="live" /> In progress
        </span>
        <p>
          {recording === "recording"
            ? `${what} is being recorded right now.`
            : recording === "stale"
              ? `${what} is in progress. The recording has gone quiet.`
              : `${what} is in progress. Nothing is being recorded.`}
        </p>
        <Button variant="primary" block {...routed(`/sessions/${session.id}/table`)}>
          <Icon name="table" />
          Back to the table
        </Button>
      </Card>
    );
  }
  return (
    <Card>
      <span className="label">
        <Icon name="table" /> The table
      </span>
      <p>
        Opens by itself when recording starts.{" "}
        {isGm ? "Open it early to lay out the shelf." : "Open it early to check your notes."}
      </p>
      <Button block {...routed(`/sessions/${session.id}/table`)}>
        <Icon name="table" />
        Open the table
      </Button>
    </Card>
  );
}

/**
 * The last session, as Last time names it: "Session 13 · The Drowned Halls"
 * (D86) — the number and the title both, or whichever there is.
 */
function lastName(last) {
  if (last.number == null) return last.title || "A session";
  return last.title ? `${sessionLabel(last)} · ${last.title}` : sessionLabel(last);
}

function LastTime({ last, label, routed }) {
  return (
    <div>
      <span className="label">
        <Icon name="recap" /> {label}
      </span>
      <p className="camp__last">
        <b>{lastName(last)}.</b>{" "}
        {last.recap_line || <span className="faint">No recap yet.</span>}
      </p>
      <Button
        variant="ghost"
        size="sm"
        className="qb-week__after"
        {...routed(`/sessions/${last.session_id}`)}
      >
        <Icon name="recap" />
        Read the recap
      </Button>
    </div>
  );
}

/**
 * About the campaign (IS-355, D45): every member reads the campaign's name,
 * system and description here rather than in Settings, which stays the GM's.
 * At the **foot** of the right-hand column and not the top — it is read once,
 * and a page opened every week should not lead with something read once (D20).
 */
function AboutCampaign({ campaign, gmName, members }) {
  const line = [
    campaign.game_system,
    gmName ? `run by ${gmName}` : null,
    members ? `${members} at the table` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <div className="about">
      <span className="label">
        <Icon name="campaigns" /> About the campaign
      </span>
      <p className="about__name">{campaign.name}</p>
      {line && <p className="about__sys">{line}</p>}
      {campaign.description && <p className="about__d">{campaign.description}</p>}
    </div>
  );
}

/* ── Getting this campaign going (CA-010 … CA-015) ────────────────────────── */

const dismissKey = (campaignId) => `qb:firstRunDismissed:${campaignId}`;

function readDismissed(campaignId) {
  try {
    return localStorage.getItem(dismissKey(campaignId)) === "1";
  } catch {
    return false;
  }
}

/**
 * The four things a new campaign needs, each done when the campaign already
 * has the thing — so ticking one off is something the GM does elsewhere, not
 * here, and there is no checklist state on the server to drift out of step.
 *
 * `qb:firstRunDismissed:<id>` is the key `FirstRunChecklist` used, kept so a
 * GM who dismissed it before this page existed does not meet it again.
 */
export function checklistItems({ campaign, members, hasAnySession }) {
  return [
    {
      id: "timezone",
      label: "Set the campaign’s timezone",
      hint: "Until it is set, “Monday” can mean two different days to two people",
      done: Boolean(campaign?.timezone),
      action: "Set timezone",
    },
    {
      id: "invite",
      label: "Invite your players",
      hint: "A link they can open; nobody needs an account first",
      done: members > 1,
      action: "Get the invite link",
    },
    {
      id: "discord",
      label: "Connect Discord",
      hint: "Reminders, recaps and the recording bot all go through it",
      done: Boolean(campaign?.guild_id || campaign?.notification_channel_id),
      action: "Connect Discord",
    },
    {
      id: "session",
      label: "Schedule your first session",
      hint: "Pick a time, or let the table vote on three",
      done: Boolean(hasAnySession),
      action: "New session",
    },
  ];
}

function Checklist({ campaign, members, hasAnySession, first, routed }) {
  const [dismissed, setDismissed] = useState(() => readDismissed(campaign.id));
  const items = checklistItems({ campaign, members, hasAnySession });
  const left = items.filter((i) => !i.done).length;
  if (dismissed || left === 0) return null;

  const hide = () => {
    setDismissed(true);
    try {
      localStorage.setItem(dismissKey(campaign.id), "1");
    } catch {
      // Hidden for this page view either way; it will simply come back.
    }
  };

  return (
    <Section
      first={first}
      title={
        <>
          <Icon name="good" /> Getting this campaign going{" "}
          <span className="faint qb-week__left">· {left} left</span>
        </>
      }
    >
      <ul className="ck">
        {items.map((item) => (
          <li key={item.id} className={`ck__row${item.done ? " ck__row--done" : ""}`}>
            <Icon name={item.done ? "good" : "add"} />
            <div className="ck__what">
              <div>
                {item.label}
                <span className="sr-only">{item.done ? " (done)" : " (still to do)"}</span>
              </div>
              {!item.done && <div className="faint qb-week__hint">{item.hint}</div>}
            </div>
            {item.done ? (
              <span className="faint qb-week__hint">Done</span>
            ) : (
              <Button
                size="sm"
                {...routed(`/campaigns/${campaign.id}${CHECKLIST_DOORS[item.id]}`)}
              >
                {item.action}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <Button variant="ghost" size="sm" className="qb-week__after" onClick={hide}>
        Hide this
      </Button>
    </Section>
  );
}

/* ── The campaign's standing banners (SH-8) ───────────────────────────────── */

/**
 * The three conditions this page can read off the campaign it already loaded.
 * `Banners` draws one, worst first, and names the rest behind a fold.
 *
 * Plus one it has to ask for: **an ownership offer addressed to the reader.**
 * The bell's "has offered you this campaign" links here, to the campaign's own
 * address, so this is where it has to be answerable — and the answer itself is
 * still on the old campaign page (`OwnershipNotices`), which is the only place
 * that can accept or decline. A player has no other door to that page, so
 * without this banner an offer made to a player could not be answered at all.
 * An offer *from* the reader is Settings → Ownership's, not this page's.
 */
function campaignBanners({ campaign, canRestore, restore, offer, me, routed }) {
  const items = [];
  if (offer && me && offer.to_user?.id === me) {
    items.push({
      id: "offer",
      kind: "gm",
      icon: "owner",
      name: "an offer of this campaign",
      title: `${offer.from_user?.display_name ?? "The owner"} has offered you this campaign`,
      desc: "If you accept, you own it: its settings, who is in it, and whether it is kept.",
      actions: (
        <Button size="sm" variant="primary" {...routed(`/campaigns/${campaign.id}/manage`)}>
          Answer
        </Button>
      ),
    });
  }
  if (campaign.is_archived) {
    items.push({
      id: "archived",
      kind: "quiet",
      icon: "lock",
      rank: 0,
      name: "this campaign is archived",
      title: "This campaign is archived",
      desc: canRestore
        ? "Nothing can be scheduled and reminders have stopped. Everything in it is kept and still readable."
        : `Nothing can be scheduled and reminders have stopped. Restoring it takes ${campaign.owner?.display_name ?? "its owner"}, or an instance administrator.`,
      actions: canRestore ? (
        <Button size="sm" busy={restore.busy} onClick={() => restore.run()}>
          Restore campaign
        </Button>
      ) : null,
    });
  }
  if (campaign.has_gm === false) {
    items.push({
      id: "nogm",
      kind: "warn",
      name: "nobody is GM",
      title: "Nobody is GM",
      desc: `Sessions, prep and the wiki all need one. ${campaign.owner?.display_name ?? "The owner"} can give somebody the role.`,
    });
  }
  if (campaign.discord_delivery_status?.state === "failing") {
    items.push({
      id: "discord",
      kind: "warn",
      name: "Discord is not receiving notices",
      title: "Discord is not receiving notices",
      desc:
        campaign.discord_delivery_status.message ||
        "The bot could not post to this campaign’s notification channel. Everything else is working.",
    });
  }
  return items;
}

/**
 * Where each checklist item's button goes. All four have a page of their own
 * now — the session form (CAMP-3) and three Settings sections (CAMP-9, 10,
 * 12) — so none of them opens a panel on the old campaign page any more.
 */
const CHECKLIST_DOORS = {
  timezone: "/settings/general",
  invite: "/settings/invites",
  discord: "/settings/discord",
  session: "/sessions/new",
};

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function ThisWeek() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const now = useMinute();

  const week = useAsync(fetchThisWeek);
  const camp = useAsync(fetchCampaign);
  // Secondary: a failure here draws no banner and says nothing (only
  // `offer.result` is read, never its error). It must never cost the reader
  // the page, and the offer is still in the bell.
  const offer = useAsync(fetchOwnershipOffer);
  const { run: runWeek } = week;
  const { run: runCamp } = camp;
  const { run: runOffer } = offer;

  useEffect(() => {
    runWeek(id);
    runCamp(id);
    runOffer(id);
  }, [id, runWeek, runCamp, runOffer]);

  /* A real href, routed on a plain left click — so a button is still a place
     you can copy the address of or open in a new tab. */
  const routed = useCallback(
    (href) => ({
      href,
      onClick: (e) => {
        if (e.defaultPrevented) return;
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        navigate(href);
      },
    }),
    [navigate],
  );

  const data = week.status === "done" ? week.result : null;
  const campaign = camp.status === "done" ? camp.result : null;
  const session = data?.session ?? null;
  const roster = data?.roster ?? [];
  const gm = data?.gm ?? null;
  const isGm = Boolean(gm);
  const live = Boolean(session?.live);

  /* Whether the bot is recording is `/live`'s and nothing else's, so it is
     asked for on its own — and only while there is a session under way, which
     is the only time the answer changes anything. */
  const [recording, setRecording] = useState("none");
  const pollLive = useCallback(() => {
    fetchCampaignLive(id)
      .then((d) => setRecording(d?.recording?.state ?? "none"))
      .catch(() => setRecording("none"));
  }, [id]);
  usePoll(pollLive, LIVE_EVERY, { on: live });

  const restore = useAsync(async () => {
    await restoreCampaign(id);
    await Promise.all([runWeek(id), runCamp(id)]);
  });

  const refresh = useCallback(async () => {
    await runWeek(id);
  }, [id, runWeek]);

  const loading = week.status === "idle" || week.busy || camp.status === "idle" || camp.busy;

  if (loading && !data) {
    return (
      <Doc className="qb qb-week" label={THIS_WEEK}>
        <Busy>Loading this week…</Busy>
      </Doc>
    );
  }

  if (week.failed || camp.failed || !campaign) {
    return (
      <Doc className="qb qb-week" label={THIS_WEEK}>
        <h1>This week</h1>
        <Banner
          kind="warn"
          title="This campaign could not be loaded"
          actions={
            <Button size="sm" onClick={() => { runWeek(id); runCamp(id); }}>
              Try again
            </Button>
          }
        >
          Nothing in it has changed.
        </Banner>
      </Doc>
    );
  }

  const banners = campaignBanners({
    campaign,
    canRestore: Boolean(campaign.is_owner) || Boolean(user?.is_admin),
    restore,
    offer: offer.result,
    me: user?.id,
    routed,
  });
  const gmName = roster.find((r) => r.role === "gm")?.display_name ?? null;
  const about = (
    <AboutCampaign campaign={campaign} gmName={gmName} members={roster.length} />
  );
  const tally = tallyOf(roster);

  /* ── An archived campaign keeps its page ──────────────────────────────────
     Nothing can be scheduled, so the left column is what happened last rather
     than what happens next, and the banner above says why and who can undo it. */
  if (campaign.is_archived) {
    return (
      <Doc className="qb qb-week">
        {/* The banners are the campaign's chrome (SH-8) and belong above
            everything, including the eyebrow — which is why they are a child
            here and the label is written out rather than left to `Doc`. */}
        <Banners items={banners} />
        <span className="label">{THIS_WEEK}</span>
        <h1>Nothing this week</h1>
        <p className="doc__lead">
          The campaign is put away, so nothing can be scheduled. Everything that happened in it
          is here to read.
        </p>
        <div className="doc__grid">
          <div>
            <Section first title={<><Icon name="recap" /> The last session</>}>
              {data?.last_time ? (
                <>
                  <p className="camp__last">
                    <b>{lastName(data.last_time)}.</b>{" "}
                    {data.last_time.recap_line || <span className="faint">No recap yet.</span>}
                  </p>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="qb-week__after"
                    {...routed(`/sessions/${data.last_time.session_id}`)}
                  >
                    <Icon name="recap" />
                    Read the recap
                  </Button>
                </>
              ) : (
                <p className="muted">Nothing was ever played in this campaign.</p>
              )}
            </Section>
          </div>
          <aside className="aside">{about}</aside>
        </div>
      </Doc>
    );
  }

  /* ── Nothing scheduled: the page is what the campaign still needs ───────── */
  if (!session) {
    return (
      <Doc className="qb qb-week">
        <Banners items={banners} />
        <span className="label">{THIS_WEEK}</span>
        <h1>Nothing scheduled yet</h1>
        {isGm && (
          <SectionBoundary name="Getting this campaign going">
            <Checklist
              key={campaign.id}
              campaign={campaign}
              members={roster.length}
              hasAnySession={gm?.has_any_session}
              first
              routed={routed}
            />
          </SectionBoundary>
        )}
        <Section title={<><Icon name="sessions" /> Your first session</>}>
          {/* It cannot promise a day: nothing is scheduled, so "before Monday"
              names a Monday this campaign has never had. */}
          <p className="muted qb-week__say">
            Nothing is scheduled yet. Once there is a session, this page becomes it — the time,
            who is coming, and what still needs doing before you play.
          </p>
          {isGm && (
            <Button variant="primary" {...routed(`/campaigns/${id}/sessions/new`)}>
              <Icon name="add" />
              New session
            </Button>
          )}
        </Section>
        <Section>{about}</Section>
      </Doc>
    );
  }

  /* ── The ordinary page ──────────────────────────────────────────────────── */
  /* The title is the heading (D86). An untitled session is headed by its
     number, as the drawing's "Session 14 · no title yet" is — but without the
     "no title yet": that is a row in Still needed, with Name it beside it, and
     saying it twice would be the same sentence twice. A titled session's
     number rides in the label above its heading instead: "This week ·
     Session 14". */
  const title =
    session.title || (session.number != null ? sessionLabel(session) : "This week’s session");
  const label =
    session.title && session.number != null ? `${THIS_WEEK} · ${sessionLabel(session)}` : THIS_WEEK;
  /* The countdown sits in the meta row beside the chip, as the drawing has it,
     and not under the time: the time is the fact, "in 5 days" is a reading of
     it, and the two one under the other said the same thing twice. */
  const until = session.confirmed_time && !live ? gap(session.confirmed_time, now) : null;
  /* The reader's own clock, with its abbreviation, like every other time on
     the page (D17) — drawn as a time rather than a date because what this line
     answers is how long the evening has been going. */
  const startedAt = session.confirmed_time
    ? new Date(session.confirmed_time).toLocaleTimeString(undefined, {
        hour: "numeric",
        minute: "2-digit",
        timeZoneName: "short",
      })
    : null;

  const meta = live ? (
    <>
      <Chip kind="live" icon="live">
        Being played now
      </Chip>
      {startedAt && <span>started {startedAt}</span>}
    </>
  ) : (
    <>
      {session.vote ? (
        <Chip icon="vote">Voting on a time</Chip>
      ) : session.status === "confirmed" ? (
        <Chip kind="on" icon="good">
          Confirmed
        </Chip>
      ) : (
        <Chip icon="maybe">Pencilled in</Chip>
      )}
      {until && <span>in {until}</span>}
      <span>
        {tally.yes} in · {tally.maybe} maybe · {tally.no} out
      </span>
    </>
  );

  return (
    <Doc className="qb qb-week">
      <Banners items={banners} />
      <span className="label">{label}</span>
      <h1>{title}</h1>
      <div className="doc__meta">{meta}</div>

      {data.at_risk && (
        <Banner
          kind="warn"
          className="qb-week__risk"
          title={`At risk — below the ${isGm ? "quorum you set" : "minimum the campaign needs"}`}
        >
          {`${data.at_risk.likely_attendance} ${data.at_risk.likely_attendance === 1 ? "person is" : "are"} likely to come and this campaign needs ${data.at_risk.quorum_min_players}. It has not been cancelled; nobody has to do anything yet.`}
        </Banner>
      )}

      <div className="doc__grid">
        <div>
          <SectionBoundary name="The time">
            <Hero
              session={session}
              timezone={campaign.timezone}
              isGm={isGm}
              live={live}
              routed={routed}
            />
          </SectionBoundary>

          {!live && (
            <SectionBoundary name="Are you in?">
              <AreYouIn session={session} roster={roster} me={user?.id} onSaved={refresh} />
            </SectionBoundary>
          )}

          <SectionBoundary name="Previously on">
            <PreviouslyOn sessionId={session.id} routed={routed} />
          </SectionBoundary>
        </div>

        <aside className="aside">
          {!live && (
            <SectionBoundary name="Still needed">
              <StillNeeded
                campaignId={id}
                session={session}
                roster={roster}
                gm={gm}
                routed={routed}
              />
            </SectionBoundary>
          )}

          {/* The drawing's "Prep this session" card is not here, and could not
              be: what it holds is the GM's own line about what this session is
              for, and no endpoint has one — `ThisWeekPrep` carries three
              counts. Drawn without it the card is a second button to the place
              "Prep sheet in progress · Continue" above already goes. */}

          <TableCard
            session={session}
            live={live}
            recording={recording}
            isGm={isGm}
            routed={routed}
          />

          {!live && session.confirmed_time && <CalendarPanel session={session} />}

          {data.last_time && (
            <SectionBoundary name="Last time">
              <LastTime last={data.last_time} label="Last time" routed={routed} />
            </SectionBoundary>
          )}

          {about}
        </aside>
      </div>
    </Doc>
  );
}
