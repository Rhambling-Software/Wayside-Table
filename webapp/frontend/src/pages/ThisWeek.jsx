/**
 * This week — the page a campaign is opened on (CAMP-1; #729, lane 3).
 *
 * Design A's screen 2, and the address `/campaigns/:id` has become: the
 * campaign's landing role moves here from the old `CampaignDetail`, whose
 * parts went to pages of their own a lane at a time (the last, the quest log
 * and the loot ledger, to the wiki in lane 8 PR P5). Paths are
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
 *   tally ("4 of 5 players have answered"), the member count and the reader's own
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
 * The Table rules & safety card and its "Flag a concern" (IS-205) arrived
 * with lane 7 (#733): a player's, since a flag goes *to* the GMs.
 *
 * Three things on the drawing are not built, each because nothing behind it
 * exists and D36 says a target is drawn only when it can work:
 *
 * - **"Nudge on Discord"** — there is no nudge endpoint.
 * - **"four at the table"** on the live header — who is present belongs to
 *   Table mode (lane 5), and no endpoint here can answer it.
 * - **The "Prep this session" card** — what it holds is the GM's own line
 *   about what the session is for, and no endpoint carries one. Drawn without
 *   it, it is a second button to where "Prep sheet in progress · Continue"
 *   already goes.
 */

import { useCampaignAi } from "../hooks/useCampaignAi.js";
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
  Section,
  SectionBoundary,
  useAsync,
} from "../ui/index.js";
import AreYouIn from "../components/session/AreYouIn.jsx";
import RemindUnanswered from "../components/session/RemindUnanswered.jsx";
import { SafetyAside } from "./safety/SafetyAside.jsx";
import { gmNamesOf } from "./safety/words.js";
import PreviouslyOn from "../components/session/PreviouslyOn.jsx";
import OneShotPlayed from "./OneShotPlayed.jsx";
import { CalendarPanel } from "../components/session/calendar.jsx";
import { nameOf, playersOf, tallyOf } from "../components/session/roster.js";
import { useAuth } from "../hooks/useAuth.jsx";
import {
  acceptOwnershipOffer,
  declineOwnershipOffer,
  fetchCampaign,
  fetchCampaignLive,
  fetchOwnershipOffer,
  fetchThisWeek,
  restoreCampaign,
} from "../api/campaigns.js";
import { usePoll } from "../shell/usePoll.js";
import { dayKey, gap, tableDay, useMinute, whenText, zoneShift } from "../utils/when.js";
import { ARE_YOU_IN, THIS_WEEK, sessionLabel } from "../vocabulary.js";
import "./ThisWeek.css";

/** How often the recording state is asked for, and only while a session is on. */
const LIVE_EVERY = 30_000;

/* ── Small readings of the one response ───────────────────────────────────── */
/* The tally, the roster's order and names, and whether answers are open are
   `components/session/roster.js` — the session page reads the same roster the
   same way (#730), and the endpoint deliberately carries neither the tally nor
   the counter (`this_week.py`). */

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
          {shift ? `. You’re ${shift}.` : "."}
        </p>
      )}
      {session.vote && (
        <p className="hero__alt">
          The table is voting on{" "}
          {session.vote.options === 1 ? "1 time" : `${session.vote.options} times`}.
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

/* ── Are you in? and Previously on ────────────────────────────────────────── */
/* Both are `components/session/` now (#730): the session page asks the same
   question and reads the same recap, so there is one of each — `AreYouIn`
   counts everybody on the line it confirms the answer on, as this page always
   did, and `PreviouslyOn` draws this page's cut of the recap. */

/* ── Still needed (the right column's first block) ────────────────────────── */

/**
 * What is outstanding, as rows with somewhere to go.
 *
 * "Still deciding" counts players only, the same rule as the counter over
 * "Are you in?" (#1202): the GM who set the time is not who it is asked of. It
 * counts the maybes *and* the silent, because both are
 * answers the table has not got yet; the sub-line names them while there are
 * few enough to name. The GM's two rows — the session has no title, and the
 * prep sheet is part-written — are the `gm` block, which is absent for
 * everybody else rather than empty.
 */
function StillNeeded({ session, roster, gm, routed }) {
  const undecided = playersOf(roster).filter((r) => r.status == null || r.status === "maybe");
  const rows = [];

  if (undecided.length > 0) {
    const named = undecided
      .slice(0, 2)
      .map((r) => `${nameOf(r)} ${r.status === "maybe" ? "said maybe" : "hasn’t answered"}`)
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
        ? `${gm.title_suggestions === 1 ? "1 idea is" : `${gm.title_suggestions} ideas are`} waiting`
        : "Nothing has been suggested yet",
      cta: { label: "Name the session", href: `/sessions/${session.id}` },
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
        label: started ? "Continue prep" : "Start prep",
        href: `/sessions/${session.id}/prep`,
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
/* Add to your calendar is `components/session/calendar.jsx`'s `CalendarPanel`
   (#730), with the session page's menu beside it. */

/**
 * The table (TABLE-2's door). While a session is being played it is the only
 * thing on this page anybody wants, so it says so in the live colour and in
 * words — never the colour alone (IS-295) — and it only claims to be recording
 * when the bot or a microphone in the room is (IS-306, #1757).
 */
function TableCard({ session, live, recording, records, isGm, routed }) {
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
            ? `The bot is recording ${what}.`
            : recording === "stale"
              ? `${what} is in progress. The bot hasn’t received any audio for a while.`
              : recording === "mic"
                ? `A microphone in the room is recording ${what}.`
                : `${what} is in progress.${records ? " The bot isn’t recording." : ""}`}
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
        {/* D121: what is true. Nothing opens it by itself, and the players'
            face has what the GM shows, not notes. */}
        {isGm ? "Open it early to lay out the shelf." : "Open it to see what the GM shows."}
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
/** "Selûne full, Luna new": the moons on a day, as the API gives them. */
export function moonWords(moons) {
  return (moons ?? [])
    .map((m) => (typeof m === "string" ? m : `${m.name} ${m.phase}`))
    .join(", ");
}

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
      {campaign.world_today && (
        <p className="about__sys about__story">
          In the story: {campaign.world_today.label}
          {moonWords(campaign.world_today.moons) && ` · ${moonWords(campaign.world_today.moons)}`}
        </p>
      )}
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
      label: "Set the campaign’s time zone",
      hint: "Until it’s set, “Monday” can mean 2 different days to 2 people",
      done: Boolean(campaign?.timezone),
      action: "Set the time zone",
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
      hint: "Pick a time, or let the table vote on 3",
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
          <Icon name="good" /> Setting up this campaign{" "}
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
        Hide the checklist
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
 * address, so this is where it has to be answerable — Accept and Decline are
 * right on the banner (re-homed from the old `OwnershipNotices`, #734). A
 * player has no other door to this campaign's page, so without this banner an
 * offer made to a player could not be answered at all.
 * An offer *from* the reader is Settings → Ownership's, not this page's.
 */
function campaignBanners({ campaign, canRestore, restore, offer, me, answer }) {
  const items = [];
  if (offer && me && offer.to_user?.id === me) {
    items.push({
      id: "offer",
      kind: "gm",
      icon: "owner",
      name: "an offer of this campaign",
      title: `${offer.from_user?.display_name ?? "The owner"} has offered you this campaign`,
      desc: answer.error
        ? "Wayside Table couldn’t send your answer. Nothing has changed. Try again."
        : "If you accept, you own it: its settings, who’s in it, and whether it’s kept.",
      actions: (
        <>
          <Button
            size="sm"
            variant="primary"
            busy={answer.busy === "accept"}
            onClick={() => answer.run("accept")}
          >
            Accept the campaign
          </Button>
          <Button size="sm" busy={answer.busy === "decline"} onClick={() => answer.run("decline")}>
            Decline the campaign
          </Button>
        </>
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
        ? restore.failed
          ? "Wayside Table couldn’t restore it. Nothing has changed. Try again."
          : "No one can schedule sessions, and Wayside Table has stopped sending reminders. Wayside Table keeps everything, and it stays readable."
        : `No one can schedule sessions, and Wayside Table has stopped sending reminders. Only ${campaign.owner?.display_name ?? "its owner"} or an instance administrator can restore it.`,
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
      name: "Discord isn’t receiving notices",
      title: "Discord isn’t receiving notices",
      desc:
        campaign.discord_delivery_status.message ||
        "The bot couldn’t post to this campaign’s notification channel. Everything else is working.",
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
  const ai = useCampaignAi(id);

  // Kept while they are read again: an answer that has just been saved must not
  // take the page, and the button under the keyboard, away (#1733).
  const week = useAsync(async (cid) => ({ cid, data: await fetchThisWeek(cid) }), { keep: true });
  const camp = useAsync(async (cid) => ({ cid, data: await fetchCampaign(cid) }), { keep: true });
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

  /* Accept/Decline, right on the banner (#734 re-homes `OwnershipNotices`
     here). `busy` names which action is in flight, since the two buttons
     share one request. */
  const [offerBusy, setOfferBusy] = useState(null);
  const [offerError, setOfferError] = useState(null);
  const answerOffer = useCallback(
    async (action) => {
      setOfferBusy(action);
      setOfferError(null);
      try {
        if (action === "accept") {
          await acceptOwnershipOffer(id);
          await Promise.all([runCamp(id), runOffer(id)]);
        } else {
          await declineOwnershipOffer(id);
          await runOffer(id);
        }
      } catch (e) {
        setOfferError(e);
      } finally {
        setOfferBusy(null);
      }
    },
    [id, runCamp, runOffer],
  );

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

  const data = week.result?.cid === id ? week.result.data : null;
  const campaign = camp.result?.cid === id ? camp.result.data : null;
  const session = data?.session ?? null;
  const roster = data?.roster ?? [];
  const gm = data?.gm ?? null;
  const isGm = Boolean(gm);
  const live = Boolean(session?.live);

  /* Whether it is being recorded is `/live`'s and nothing else's, so it is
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

  if (loading && !(data && campaign)) {
    return (
      <Doc full className="qb qb-week" label={THIS_WEEK}>
        <Busy>Loading this week…</Busy>
      </Doc>
    );
  }

  if (!data || !campaign) {
    return (
      <Doc full className="qb qb-week" label={THIS_WEEK}>
        <h1>This week</h1>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load this campaign"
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

  const stale = week.failed || camp.failed;
  const banners = campaignBanners({
    campaign,
    canRestore: Boolean(campaign.is_owner) || Boolean(user?.is_admin),
    restore,
    offer: offer.result,
    me: user?.id,
    routed,
    answer: { busy: offerBusy, error: offerError, run: answerOffer },
  });
  if (stale) {
    banners.unshift({
      id: "stale",
      kind: "warn",
      name: "this page may be out of date",
      title: "Wayside Table couldn’t read this page again",
      desc: "What you changed is saved. What is below may be out of date.",
      actions: (
        <Button size="sm" onClick={() => { runWeek(id); runCamp(id); }}>
          Try again
        </Button>
      ),
    });
  }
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
      <Doc full className="qb qb-week">
        {/* The banners are the campaign's chrome (SH-8) and belong above
            everything, including the eyebrow — which is why they are a child
            here and the label is written out rather than left to `Doc`. */}
        <Banners items={banners} />
        <span className="label">{THIS_WEEK}</span>
        <h1>Nothing this week</h1>
        <p className="doc__lead">
          No one can schedule sessions. What happened is here to read.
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

  /* ── A played one-shot with nothing scheduled shows how it went (#1529) ──
     Rather than "Nothing scheduled yet" and the setup checklist, which read as
     though it had never started. The endpoint sends `one_shot` only then. */
  if (!session && data?.one_shot) {
    return (
      <Doc full className="qb qb-week">
        <Banners items={banners} />
        <OneShotPlayed
          one={data.one_shot}
          roster={roster}
          campaign={campaign}
          gmName={gmName}
          isGm={isGm}
          routed={routed}
        />
      </Doc>
    );
  }

  /* ── Nothing scheduled: the page is what the campaign still needs ───────── */
  if (!session) {
    return (
      <Doc full className="qb qb-week">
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
        {/* A one-shot's premise is its pitch: it leads the page (#1519). */}
        {campaign.is_one_shot && <Section>{about}</Section>}
        <Section title={<><Icon name="sessions" /> Your first session</>}>
          {/* It cannot promise a day: nothing is scheduled, so "before Monday"
              names a Monday this campaign has never had. */}
          <p className="muted qb-week__say">
            Once there’s a session, this page shows its time, who’s coming and what’s left to do.
          </p>
          {isGm && (
            <Button variant="primary" {...routed(`/campaigns/${id}/sessions/new`)}>
              <Icon name="add" />
              New session
            </Button>
          )}
        </Section>
        {!campaign.is_one_shot && <Section>{about}</Section>}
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
        <Chip icon="maybe">Penciled in</Chip>
      )}
      {until && <span>in {until}</span>}
      <span>
        {tally.yes} in · {tally.maybe} maybe · {tally.no} out
      </span>
    </>
  );

  return (
    <Doc full className="qb qb-week">
      <Banners items={banners} />
      <span className="label">{label}</span>
      <h1>{title}</h1>
      <div className="doc__meta">{meta}</div>

      {data.at_risk && (
        <Banner
          kind="warn"
          className="qb-week__risk"
          title={`At risk: below the ${isGm ? "minimum you set" : "minimum the campaign needs"}`}
        >
          {`${data.at_risk.likely_attendance} ${data.at_risk.likely_attendance === 1 ? "person is" : "are"} likely to come, and this campaign needs ${data.at_risk.quorum_min_players}. It hasn’t been canceled, and nobody needs to do anything yet.`}
        </Banner>
      )}

      {/* A one-shot's premise is its pitch, read before anyone says they're
          in: at the top, not the foot (#1519). A long campaign keeps it at
          the foot, where a page opened every week puts what is read once (D20). */}
      {campaign.is_one_shot && <div className="qb-week__premise">{about}</div>}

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
              <Section title={ARE_YOU_IN} className="qb-week__rsvp">
                <AreYouIn
                  session={session}
                  roster={roster}
                  me={user?.id}
                  onSaved={refresh}
                  saidClass="qb-week__said"
                />
                {/* The GM's own button: the session page's component and route.
                    `gm` is absent for a player, so it is too. */}
                {gm && (
                  <RemindUnanswered
                    session={{ ...session, rsvp_nudged_at: gm.rsvp_nudged_at }}
                    roster={roster}
                    unanswered={gm.unanswered_players}
                    isGm
                    className="qb-week__remind"
                    onSent={refresh}
                  />
                )}
              </Section>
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
            records={ai.on}
            isGm={isGm}
            routed={routed}
          />

          {!live && session.confirmed_time && <CalendarPanel session={session} />}

          {data.last_time && (
            <SectionBoundary name="Last time">
              <LastTime last={data.last_time} label="Last time" routed={routed} />
            </SectionBoundary>
          )}

          {/* IS-205 (lane 7): a flag from here is about no session (T2(a)).
              Not the GM's: the flag goes to the GMs, and on their own screens
              a GM is the one it reaches, not the one sending it (T4(a)). */}
          {!isGm && <SafetyAside campaignId={id} gmNames={gmNamesOf(roster)} />}

          {!campaign.is_one_shot && about}
        </aside>
      </div>
    </Doc>
  );
}
