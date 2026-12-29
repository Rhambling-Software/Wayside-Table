/**
 * Home — what needs you, then your campaigns (HOME-1, HOME-3, HOME-4; #727).
 *
 * Design A's first screen, and the page `/dashboard` has become. It replaces
 * `Dashboard.jsx` and `components/NeedsYou.jsx`, which are gone; the address is
 * unchanged, because paths are contracts (build plan §2.4).
 *
 * Three things about it are decisions rather than layout:
 *
 * - **Needs you is absent when there is nothing** (SH-040). Not an empty box,
 *   not "you're all caught up": a section that is on the page every day is a
 *   section people stop reading, and nothing pending is the ordinary state.
 *   A kind this build does not know about is dropped rather than drawn wrong
 *   (SH-048), so a server that learns a new one does not put a blank row here.
 * - **The two halves load separately** (SH-049). Needs you failing says so, in
 *   words, with a way to try again, and the campaigns below it carry on — it
 *   used to vanish without a word, which read as "nothing is waiting on you".
 * - **Nothing here is a toast.** Every outcome — joined, asked to join,
 *   already a member, restored — is a banner in the place the action was
 *   taken, and stays until it is acted on.
 *
 * The campaigns come from `GET /api/me/home` (one read), rather than the
 * campaign list plus a next-session request per campaign: that could not say
 * "being played now" or "voting on a time" at all, and cost N+2 round trips to
 * find out.
 */

import { useCallback, useId, useState } from "react";
import { Link, useNavigate } from "react-router";
import {
  Banner,
  Busy,
  Button,
  CampCard,
  CampGrid,
  Card,
  Chip,
  Doc,
  Field,
  Fold,
  FormActions,
  Icon,
  InlineError,
  List,
  ListRow,
  Section,
  SectionBoundary,
  Toggle,
  useAsync,
} from "../ui/index.js";
import AddonNotices from "../components/AddonNotices.jsx";
import { useAddonNotices } from "../hooks/useAddonNotices.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useFirstRunOffer } from "../firstRun.js";
import { fetchAttention, fetchHome } from "../api/users.js";
import { whyNot } from "../utils/plainError.js";
import { dismissStarWish, fetchStarWish, sendStarWish } from "../api/feedback.js";
import { dismissArchiveSuggestion, joinCampaign, restoreCampaign, undeleteCampaign } from "../api/campaigns.js";
import { inviteCodeFrom } from "../api/invites.js";
import {
  HOME,
  JOIN_A_CAMPAIGN,
  NEEDS_YOU,
  NEW_CAMPAIGN,
  SUGGESTED_WIKI_UPDATES,
  YOUR_CAMPAIGNS,
  sessionLabel,
} from "../vocabulary.js";
/* The words for a time, shared with This week and the sessions list (lane 3):
   two pages printing the same session's time must print the same string. */
import { dayText, gap, MINUTE, plural, useMinute, whenText } from "../utils/when.js";
import { focusIfLost } from "../utils/focusSoon.js";
import "./Home.css";

/** How long a campaign wears its "New" chip. */
const FRESHLY_MADE = 60 * MINUTE;

/* ── Needs you (HOME-1, IS-004) ───────────────────────────────────────────── */

/**
 * What each kind is called, which icon it wears, and what its button says.
 *
 * Every row names its kind in words beside its icon (IS-295): the icon is the
 * second way of saying it, never the only one. A kind that is not in here is
 * dropped (SH-048) — a forward-compatibility rule, not an error path.
 *
 * Discussions' four (IS-152, lane 7): a GM's question put to you by name, or to
 * the party; and for a GM, the rumours still to decide and the players'
 * questions no GM has answered, one row each per campaign with a count. The
 * last is #654's and is not drawn in lane 1b; it takes the rumours' shape.
 *
 * The offer of the server itself (D141, #1759) belongs to no campaign, so its
 * row is the kind and "This server". The kinds here are held against the
 * server's own list by the backend's `tests/test_attention.py`.
 */
const KINDS = {
  server_owner_offer: { icon: "owner", label: "You’ve been offered this server", cta: "Answer the offer" },
  in_progress: { icon: "live", label: "Being played now", cta: "Join the table" },
  vote: { icon: "vote", label: "Vote on a time", cta: "Vote on a time" },
  rsvp: { icon: "attendance", label: "Are you in?", cta: "Say if you’re in" },
  approve_transcript: { icon: "recap", label: "A transcript to review", cta: "Review transcript" },
  wiki_suggestions: { icon: "suggestions", label: SUGGESTED_WIKI_UPDATES, cta: "Review suggestions" },
  question_for_you: { icon: "discussions", label: "A question for you", cta: "Answer question" },
  question_for_party: { icon: "discussions", label: "A question for the party", cta: "Answer question" },
  rumours_to_decide: { icon: "quests", label: "Rumors to decide on", cta: "Decide on rumors" },
  questions_waiting: { icon: "discussions", label: "Questions waiting", cta: "Answer questions" },
  archive_one_shot: { icon: "shelf", label: "Archive it?", cta: "Archive one-shot" },
};

/**
 * The one thing each kind's `when` means. Said, rather than left as a date.
 *
 * Every time here is the reader's own, with its abbreviation (D17, and
 * `utils/when.js`). The live row is the only one drawn as a *time* rather than
 * a date, because what that line is for is how long ago the evening started —
 * but it carries the abbreviation like every other one, so somebody whose
 * laptop has moved can see that it has.
 *
 * `item.timezone` is the campaign's, and is deliberately not read: a row here
 * is one line and has nowhere to put D17's reconciling sentence. Keep the
 * field — it is what This week draws that sentence *from* (#762), and the page
 * and the row have to be able to agree about which Monday they mean.
 */
function needWhen(item, now) {
  if (!item.when) return null;
  if (item.kind === "in_progress") {
    return `started ${new Date(item.when).toLocaleTimeString(undefined, {
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short",
    })}`;
  }
  const when = whenText(item.when);
  if (item.kind === "vote") return `first option ${when}`;
  if (item.kind === "approve_transcript") return `transcribed ${dayText(item.when, now)}`;
  // A question is a day, as the drawing has it ("yesterday", "Tuesday"), not
  // a time to be at the table.
  if (item.kind === "question_for_you" || item.kind === "question_for_party") return dayText(item.when, now);
  return when;
}

function needTitle(item, meta) {
  if (item.kind === "archive_one_shot") return `${item.campaign_name} was a one-shot. Archive it?`;
  if (item.kind === "wiki_suggestions" && item.count) {
    return `${item.count} ${item.count === 1 ? "wiki suggestion" : "wiki suggestions"}`;
  }
  // "2 rumours to decide on" (lane1b's words); "3 questions waiting".
  if (item.kind === "rumours_to_decide" && item.count) {
    return `${item.count} ${item.count === 1 ? "rumor" : "rumors"} to decide on`;
  }
  if (item.kind === "questions_waiting" && item.count) {
    return `${item.count} ${item.count === 1 ? "question" : "questions"} waiting`;
  }
  return meta.label;
}

/**
 * Where the row goes. The server's `href` for every kind but the live one,
 * whose button says "Join the table" and so goes to the table — the same place
 * the frame's live bar sends you, rather than one step short of it.
 */
function needHref(item) {
  return item.kind === "in_progress" ? `${item.href}/table` : item.href;
}

/** "Don’t archive it" on the suggestion to archive a played one-shot (#125). */
function NotNow({ item, onGone }) {
  const dismiss = useAsync(async () => {
    await dismissArchiveSuggestion(item.campaign_id);
    onGone();
  });
  return (
    <>
      <Button size="sm" variant="ghost" busy={dismiss.busy} onClick={() => dismiss.run()}>
        Don’t archive it
      </Button>
      {dismiss.failed && <InlineError>Wayside Table couldn’t save that. Try again.</InlineError>}
    </>
  );
}

function NeedsYou({ items: all, failed, onRetry, routed, now }) {
  // Suggestions the person has answered this visit, by campaign.
  const [gone, setGone] = useState(() => new Set());
  const items = all.filter((item) => !(item.kind === "archive_one_shot" && gone.has(item.campaign_id)));
  if (failed) {
    return (
      <>
        <h1 id="needs-you">{NEEDS_YOU}</h1>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load what needs you"
          actions={
            <Button size="sm" onClick={onRetry}>
              Try again
            </Button>
          }
        >
          Your campaigns are below.
        </Banner>
      </>
    );
  }
  if (items.length === 0) return null;
  return (
    <>
      <h1 id="needs-you">{NEEDS_YOU}</h1>
      <List className="qb-home__needs">
        {items.map((item, i) => {
          const meta = KINDS[item.kind];
          // A session by its number (D86, "Session 14 · The Amberwake
          // Accord"); anything else by its title, unless that is only the
          // campaign's name again.
          const subject = item.session_id
            ? sessionLabel({ number: item.session_number, title: item.title })
            : item.title && item.title !== item.campaign_name
              ? item.title
              : null;
          const sub =
            item.kind === "archive_one_shot"
              ? ""
              : [subject, item.campaign_name, needWhen(item, now)].filter(Boolean).join(" · ");
          return (
            <ListRow
              // The address as well: a campaign can put two questions to you.
              key={`${item.kind}-${item.session_id ?? item.campaign_id}-${item.href}`}
              leading={<Icon name={meta.icon} />}
              title={needTitle(item, meta)}
              sub={sub}
              end={
                <span className="row-wrap">
                  <Button
                    size="sm"
                    variant={i === 0 ? "primary" : "default"}
                    {...routed(needHref(item))}
                  >
                    {meta.cta}
                  </Button>
                  {item.kind === "archive_one_shot" && (
                    <NotNow
                      item={item}
                      onGone={() => setGone((prev) => new Set(prev).add(item.campaign_id))}
                    />
                  )}
                </span>
              }
            />
          );
        })}
      </List>
    </>
  );
}

/* ── One star, one wish (IS-213, IS-216) ──────────────────────────────────── */

/**
 * Asked once, on Home, the day after a session, and gone tomorrow either way.
 * Never a blocker: a failure is one line inside the card, and the campaigns
 * below it are untouched.
 *
 * One card per campaign that played (#980), all at once: a player in two
 * campaigns that both played last night is asked about both side by side,
 * not about the second only after answering the first and reloading. With
 * more than one on the page each says which campaign it is about (`many`),
 * because two cards reading "Session 13, last night" would be the same
 * question twice.
 */
function StarWish({ prompt, many = false, onDone }) {
  const [star, setStar] = useState("");
  const [wish, setWish] = useState("");
  const [signed, setSigned] = useState(false);
  const [sent, setSent] = useState(false);

  const send = useAsync(async () => {
    try {
      await sendStarWish(prompt.session_id, { star, wish, signed });
    } catch (e) {
      // Already sent, from another tab: that is thanked for, not failed.
      if (e?.status !== 409) throw e;
    }
    setSent(true);
  });
  const dismiss = useAsync(async () => {
    await dismissStarWish(prompt.session_id);
    onDone();
  });

  const session = prompt.session_title || "your last session";
  const gm = prompt.gm_name || "your GM";
  const where = many && prompt.campaign_name ? ` in ${prompt.campaign_name}` : "";
  const askId = useId();

  if (sent) {
    return (
      <Banner kind="quiet" title="Thank you" className="qb-home__thanks">
        {`${gm} sees them with ${session}’s recap, unnamed unless you signed.`}
      </Banner>
    );
  }

  return (
    <Card className="qb-home__starwish" role="group" aria-labelledby={askId}>
      <div>
        <b id={askId}>{`${session}${where}, last night: 1 star, 1 wish?`}</b>
        <p className="form__hint">Optional.</p>
      </div>
      <Field
        label="A star: what shone"
        placeholder="The bit where…"
        value={star}
        onChange={(e) => setStar(e.target.value)}
      />
      <Field
        label="A wish: what you’d change"
        placeholder="Next time…"
        value={wish}
        onChange={(e) => setWish(e.target.value)}
      />
      <Toggle
        label="Sign it with my name"
        checked={signed}
        onChange={setSigned}
        hint={`When this is off, ${gm} can’t see who wrote them.`}
      />
      {send.failed && (
        <InlineError onRetry={send.retry}>Wayside Table couldn’t send your star and wish.</InlineError>
      )}
      {dismiss.failed && <InlineError>Wayside Table couldn’t skip this. Try again.</InlineError>}
      <FormActions>
        <Button
          variant="primary"
          size="sm"
          busy={send.busy}
          why={star.trim() || wish.trim() ? undefined : "Write a star or a wish first."}
          onClick={() => send.run()}
        >
          Send star and wish
        </Button>
        <Button variant="ghost" size="sm" busy={dismiss.busy} onClick={() => dismiss.run()}>
          Skip the star and wish
        </Button>
      </FormActions>
    </Card>
  );
}

/* ── Join a campaign, in place on Home (HOME-3, IS-357) ───────────────────── */

/**
 * One field that takes the bare code or the whole link a GM pasted — a link
 * goes the same way as clicking it, so joined, asked-to-join and already-a-
 * member read the same however you arrived (IS-357).
 *
 * The refusal says one thing for every dead invite, because the server does:
 * unknown, revoked, expired and used-up share one message on purpose (#643),
 * so that a stranger with a guessed code learns nothing from which one they
 * got. The prototype's "That code has expired" would have told them. Only that
 * refusal says it: a server that didn't answer, or one asked too often, says
 * nothing about the link (#1764).
 */
function JoinForm({ onClose, onJoined, routed }) {
  const [code, setCode] = useState("");
  const join = useAsync(async (typed) => {
    const result = await joinCampaign(inviteCodeFrom(typed));
    if (result.outcome === "joined") await onJoined();
    return result;
  });

  const outcome = join.status === "done" ? join.result : null;
  const refused = join.error?.status === 400 || join.error?.status === 404;
  const open = (id) => (
    <Button size="sm" {...routed(`/campaigns/${id}`)}>
      Open it
    </Button>
  );

  return (
    <Card className="qb-home__join">
      {outcome?.outcome === "joined" && (
        <Banner
          kind="quiet"
          title={`You’re in ${outcome.campaign_name}`}
          actions={open(outcome.campaign_id)}
        >
          It’s in your campaigns.
        </Banner>
      )}
      {outcome?.outcome === "requested" && (
        <Banner kind="quiet" title={`You asked to join ${outcome.campaign_name}`}>
          It appears here once its GM approves.
        </Banner>
      )}
      {outcome?.outcome === "already_member" && (
        <Banner
          kind="quiet"
          title={`You’re already in ${outcome.campaign_name}`}
          actions={open(outcome.campaign_id)}
        >
          Nothing has changed.
        </Banner>
      )}
      {!outcome && (
        <>
          <Field
            label="Invite link or code"
            placeholder="Paste the link or code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          {join.failed && (
            <Banner
              kind="warn"
              title={refused ? "That link is no longer valid" : "Wayside Table couldn’t use that link"}
              actions={
                <Button size="sm" onClick={join.retry}>
                  Try again
                </Button>
              }
            >
              {refused ? "Ask the GM for a new link." : whyNot(join.error, "join the campaign")}
            </Banner>
          )}
          <FormActions>
            <Button
              variant="primary"
              size="sm"
              busy={join.busy}
              why={code.trim() ? undefined : "Paste the link or code first."}
              onClick={() => join.run(code)}
            >
              {join.busy ? "Joining…" : "Join the campaign"}
            </Button>
            <Button variant="ghost" size="sm" onClick={onClose}>
              Cancel
            </Button>
          </FormActions>
        </>
      )}
    </Card>
  );
}

/* ── A campaign, as a card (HOME-1) ───────────────────────────────────────── */

const members = (n) => plural(n ?? 0, "member");

function campaignMeta(c, past = false) {
  const role = c.my_role === "gm" ? (past ? "you ran it" : "you run it") : past ? "you played" : "you play";
  return (
    <>
      {c.game_system || "No game set"}
      {c.rules_linked && (
        <>
          {" "}
          <Chip icon="rules">Rules linked</Chip>
        </>
      )}
      {` · ${members(c.member_count)} · ${role}`}
    </>
  );
}

/**
 * Both links in "This week" are `.linkish` — underlined, as the drawing has
 * them — and that is a requirement rather than a style. A link sitting inside a
 * sentence has to be distinguishable from the text around it by something
 * other than its colour (WCAG 1.4.1): the accent on the ink is 2.23:1 where
 * 3:1 is the bar, so the underline is what carries it. The journeys' axe scan
 * caught this one.
 */
function thisWeekText(c, now) {
  const week = c.this_week;
  if (!week) return "Nothing scheduled yet";
  // "Session 14 · Mon 22 Sep…" — the card's line is one of D86's tight places.
  const title = sessionLabel(week);
  if (week.live) {
    return (
      <>
        {title} · <b>being played now</b> ·{" "}
        <Link className="linkish" to={`/sessions/${week.session_id}/table`}>
          Join the table
        </Link>
      </>
    );
  }
  if (week.vote) {
    const n = week.vote.options;
    return `${title} · voting on a time, ${n} ${n === 1 ? "option" : "options"}`;
  }
  const until = gap(week.confirmed_time, now);
  return (
    <>
      {`${title} · ${whenText(week.confirmed_time)} · `}
      <Link className="linkish" to={`/sessions/${week.session_id}`}>
        {until ? `in ${until}` : "due now"}
      </Link>
    </>
  );
}

/**
 * The last session played, as the card names it: `Session 13, “The Drowned
 * Halls”` — the number and the title both, as the drawing has it (D86). Either
 * alone when that is all there is.
 */
function lastTimeName(last) {
  if (last.number == null) return last.title || "A session";
  return last.title ? `${sessionLabel(last)}, “${last.title}”` : sessionLabel(last);
}

/* A card can take the keyboard: the button that brings a campaign back leaves
   with its row, and the campaign is what the reader wants next (#1761). */
const cardId = (id) => `campaign-${id}`;
const cardPlace = (campaign) => ({
  id: cardId(campaign.id),
  tabIndex: -1,
  "aria-label": campaign.name,
});

function Campaign({ campaign, now, routed }) {
  const fresh = !campaign.this_week && !campaign.last_time;
  const last = campaign.last_time;
  const week = [["This week", thisWeekText(campaign, now)]];
  if (!fresh) {
    /* Three states, not two: a campaign that has played nothing, one whose
       last session has no summary yet, and one with a recap to read. The
       middle one is the ordinary case for a day or so after a session, and
       saying only the title there would leave "Read the last recap" pointing
       at a page with no recap on it. */
    week.push([
      "Last time",
      last ? (
        <>
          {lastTimeName(last)}
          {!last.recap_line && <span className="faint"> · no recap yet</span>}
        </>
      ) : (
        <span className="faint">No recap yet</span>
      ),
    ]);
  }
  const at = `/campaigns/${campaign.id}`;
  return (
    <CampCard
      {...cardPlace(campaign)}
      name={campaign.name}
      chips={
        <>
          {now - Date.parse(campaign.created_at) < FRESHLY_MADE && <Chip>New</Chip>}
          {campaign.is_one_shot && <Chip>One-shot</Chip>}
        </>
      }
      meta={campaignMeta(campaign)}
      week={week}
      last={campaign.last_time?.recap_line}
      actions={
        // The two next steps are the GM's, and each goes straight to the page
        // that does it (B12). A player in a campaign nobody has scheduled yet
        // gets the ordinary Open instead: both pages would only tell them it
        // is not theirs.
        fresh && campaign.my_role === "gm" ? (
          <>
            <Button size="sm" variant="primary" {...routed(`${at}/sessions/new`)}>
              Schedule the first session
            </Button>
            <Button size="sm" variant="ghost" {...routed(`${at}/settings/invites`)}>
              Invite players
            </Button>
          </>
        ) : (
          <>
            <Button size="sm" {...routed(at)}>
              Open campaign
            </Button>
            {campaign.this_week?.vote ? (
              <Button
                size="sm"
                variant="ghost"
                {...routed(`/sessions/${campaign.this_week.session_id}`)}
              >
                Vote
              </Button>
            ) : last?.recap_line ? (
              <Button size="sm" variant="ghost" {...routed(`/sessions/${last.session_id}`)}>
                Read the last recap
              </Button>
            ) : null}
          </>
        )
      }
    />
  );
}

/* ── Put away: archived and the bin (HOME-4, IS-367) ──────────────────────── */

function binWhen(row, now) {
  const deleted = dayText(row.deleted_at);
  const left = row.purge_at ? gap(row.purge_at, now) : null;
  return `Deleted ${deleted} · ${left ? `deleted permanently in ${left}` : "deleted permanently at the next cleanup"}`;
}

function PutAway({ archived, bin, openByDefault, now, routed, onChanged }) {
  const [pending, setPending] = useState(null);
  const [tried, setTried] = useState(null);
  const work = useAsync(async (kind, id) => {
    if (kind === "unarchive") await restoreCampaign(id);
    else await undeleteCampaign(id);
    // Re-fetched, not spliced: an un-archived campaign's card wants its next
    // session and its recap line, and this response carries neither.
    await onChanged();
    setPending(null);
    focusIfLost(cardId(id));
  });

  if (archived.length === 0 && bin.length === 0) return null;

  const summary = [
    archived.length ? `${archived.length} archived` : null,
    bin.length ? `${bin.length} in the trash` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  const run = (kind, id) => {
    setPending(id);
    setTried(kind);
    work.run(kind, id);
  };

  return (
    <Fold summary={summary} open={openByDefault}>
      {archived.length > 0 && (
        <>
          <h3>Archived</h3>
          <CampGrid>
            {archived.map((c) => (
              <CampCard
                key={c.id}
                {...cardPlace(c)}
                dim
                name={c.name}
                chips={<Chip>Archived</Chip>}
                meta={campaignMeta(c, true)}
                actions={
                  <>
                    <Button size="sm" {...routed(`/campaigns/${c.id}`)}>
                      Open campaign
                    </Button>
                    {c.can_unarchive && (
                      <Button
                        size="sm"
                        variant="ghost"
                        busy={work.busy && pending === c.id}
                        onClick={() => run("unarchive", c.id)}
                      >
                        Un-archive
                      </Button>
                    )}
                  </>
                }
              />
            ))}
          </CampGrid>
        </>
      )}

      {bin.length > 0 && (
        <>
          <h3>In the trash</h3>
          <List>
            {bin.map((row) => (
              <ListRow
                key={row.id}
                title={row.name}
                sub={binWhen(row, now)}
                end={
                  row.can_restore ? (
                    <Button
                      size="sm"
                      busy={work.busy && pending === row.id}
                      onClick={() => run("restore", row.id)}
                    >
                      {work.busy && pending === row.id ? "Restoring…" : "Restore campaign"}
                    </Button>
                  ) : (
                    `Only ${row.owner_name ?? "its owner"}, the owner, can restore it`
                  )
                }
              />
            ))}
          </List>
        </>
      )}

      {work.failed && (
        <Banner
          kind="warn"
          title={
            tried === "unarchive"
              ? "Wayside Table couldn’t un-archive the campaign"
              : "Wayside Table couldn’t restore the campaign"
          }
          actions={
            <Button size="sm" onClick={work.retry}>
              Try again
            </Button>
          }
        >
          Nothing in it has been lost.
        </Banner>
      )}
    </Fold>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Home() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const now = useMinute();
  const [joining, setJoining] = useState(false);
  // The prompts waved away this visit, by session: each card goes on its own.
  const [wishDone, setWishDone] = useState(() => new Set());

  // Kept while it is asked for again, so the list, and the control that was
  // just pressed in it, stay on the page (#1761).
  const home = useAsync(fetchHome, { immediate: true, keep: true });
  const notices = useAddonNotices("home");
  const attention = useAsync(fetchAttention, { immediate: true });
  const wish = useAsync(fetchStarWish, { immediate: true });

  /* A real href, routed on a plain left click — so a button is still a place
     you can copy the address of or open in a new tab. The shell does the same
     for the chrome; the Book's `<main>` is deliberately left to the page. */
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

  const refresh = home.run;
  const closeJoin = useCallback(() => setJoining(false), []);
  const onJoined = useCallback(async () => {
    await refresh();
  }, [refresh]);

  const data = home.result ?? null;
  const loading = !data && !home.failed;
  const campaigns = data?.campaigns ?? [];
  const archived = data?.archived ?? [];
  const bin = data?.bin ?? [];
  const nothingAnywhere =
    data !== null && campaigns.length === 0 && archived.length === 0 && bin.length === 0;

  /* A server nobody has set up yet (PUB-8, D70). An administrator with nothing
     on this page at all is what a first boot looks like — and the only thing
     that does, since the wizard's own state is untouched on every instance
     that predates it. Asked once per tab, and only then: this offers the
     setup, it does not insist on it. */
  useFirstRunOffer(Boolean(user?.is_admin) && nothingAnywhere);

  // A session being played goes to the top, above everything that can wait.
  const items = (attention.status === "done" ? (attention.result?.items ?? []) : [])
    .filter((item) => KINDS[item.kind])
    .sort((a, b) => (a.kind === "in_progress" ? -1 : 0) - (b.kind === "in_progress" ? -1 : 0));
  const needs = attention.failed || items.length > 0;

  // Every session being asked about, one per campaign (#980); `prompt` alone
  // is what a server from before that answers with.
  const asked =
    wish.status === "done"
      ? (wish.result?.prompts ?? (wish.result?.prompt ? [wish.result.prompt] : []))
      : [];
  const prompts = asked.filter((p) => !wishDone.has(p.session_id));

  const head = (
    <span className="row-wrap">
      <Button size="sm" variant={campaigns.length === 0 ? "primary" : "default"} {...routed("/campaigns/new")}>
        <Icon name="add" />
        {NEW_CAMPAIGN}
      </Button>
      <Button
        size="sm"
        variant={campaigns.length === 0 ? "default" : "ghost"}
        onClick={() => setJoining(true)}
      >
        {JOIN_A_CAMPAIGN}
      </Button>
    </span>
  );

  return (
    <Doc className="qb qb-home" label={HOME}>
      {!needs && (
        <h1 id="needs-you" className="sr-only">
          {HOME}
        </h1>
      )}
      <AddonNotices notices={notices} />
      <SectionBoundary name={NEEDS_YOU}>
        <NeedsYou
          items={items}
          failed={attention.failed}
          onRetry={attention.retry}
          routed={routed}
          now={now}
        />
      </SectionBoundary>

      {prompts.length > 0 && (
        <SectionBoundary name="1 star, 1 wish">
          {prompts.map((p) => (
            <StarWish
              key={p.session_id}
              prompt={p}
              many={asked.length > 1}
              onDone={() => setWishDone((done) => new Set(done).add(p.session_id))}
            />
          ))}
        </SectionBoundary>
      )}

      <Section
        title={YOUR_CAMPAIGNS}
        first={!needs}
        head={nothingAnywhere ? undefined : head}
      >
        <SectionBoundary name={YOUR_CAMPAIGNS}>
          {joining && <JoinForm onClose={closeJoin} onJoined={onJoined} routed={routed} />}

          {loading && <Busy>Loading your campaigns…</Busy>}

          {home.failed && (
            <Banner
              kind="warn"
              title="Wayside Table couldn’t load your campaigns"
              actions={
                <Button size="sm" onClick={home.retry}>
                  Try again
                </Button>
              }
            >
              Nothing has changed in them.
            </Banner>
          )}

          {nothingAnywhere && (
            <>
              <p className="muted">
                You aren’t in a campaign yet. Start one, or join with a link or code.
              </p>
              <div className="row-wrap">
                <Button variant="primary" {...routed("/campaigns/new")}>
                  <Icon name="add" />
                  Start a campaign
                </Button>
                <Button onClick={() => setJoining(true)}>{JOIN_A_CAMPAIGN}</Button>
              </div>
            </>
          )}

          {data && campaigns.length === 0 && !nothingAnywhere && (
            <p className="muted">
              No active campaigns. Archived ones and the trash are below.
            </p>
          )}

          {campaigns.length > 0 && (
            <CampGrid>
              {campaigns.map((c) => (
                <Campaign key={c.id} campaign={c} now={now} routed={routed} />
              ))}
            </CampGrid>
          )}
        </SectionBoundary>
      </Section>

      <SectionBoundary name="Archived campaigns and the trash">
        <PutAway
          archived={archived}
          bin={bin}
          openByDefault={campaigns.length === 0}
          now={now}
          routed={routed}
          onChanged={refresh}
        />
      </SectionBoundary>
    </Doc>
  );
}
