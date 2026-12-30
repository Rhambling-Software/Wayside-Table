/**
 * The session page (#730, lane 4): `/sessions/:id`, one route, drawn by
 * status.
 *
 * **Every state is drawn here.** A session still finding its time (SESS-1) —
 * a **vote**, or one **pencilled in** (D50); a **confirmed** session and one
 * **being played** (SESS-2); a **cancelled** one (SESS-5); and a **played**
 * one's **Read** tab (SESS-3) and, for the GM, its **Review** tab at
 * `/sessions/:id/review` (D27, SESS-4) — a player who opens that is sent to
 * Read. The old `SessionDetail` that drew them before lane 4 is gone (7b,
 * after an audit of everything it offered); a status this page does not know
 * says it could not be drawn.
 *
 * What the page owns, whichever state it draws:
 *
 * - **Its place in the frame.** It tells the shell which campaign it is in,
 *   its number (the crumb's "Session 14", D86), and the headings it draws, so
 *   the Contents can hang them under Sessions and follow the scroll through
 *   them (`useDeclareCampaign`).
 * - **Its states**: loading; not here (a 404, or a 403 for somebody not in the
 *   campaign — both are "this is not somewhere you can be"); and a GM action
 *   that failed, which is a banner at the top naming what did not happen and
 *   what is unchanged, over a page that is still all there.
 * - **The GM's actions** that change what the session *is* — confirming,
 *   cancelling, moving, putting it to a vote — because each one can move it
 *   to another state, and another state may be another page.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, jumpTo, useAsync } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useDeclareCampaign } from "../../components/CampaignContext.jsx";
import { fetchMembers } from "../../api/campaigns.js";
import {
  cancelSession,
  completeSession,
  confirmSession,
  deleteSession,
  fetchSession,
  fetchSessionNotes,
  reopenForVoting,
  uncancelSession,
  updateSession,
} from "../../api/sessions.js";
import { TakeOut } from "../../components/SeriesManager.jsx";
import { hasRecap, useColdOpen } from "../../components/session/PreviouslyOn.jsx";
import {
  ARE_YOU_IN,
  BEING_PLAYED_NOW,
  CANCELLED,
  CONFIRMED,
  FINDING_A_TIME,
  NOTES,
  PENCILLED_IN,
  PLAYED,
  PREVIOUSLY_ON,
  READ,
  RECORDING,
  REVIEW,
  TALK,
  WHEN,
  YOUR_CAMPAIGNS,
  sessionLabel,
} from "../../vocabulary.js";
import TalkTab from "../discussions/TalkTab.jsx";
import { useTalkCount } from "../discussions/useTalk.js";
import SessionTabs from "../../components/session/SessionTabs.jsx";
import { SECTION_ALIASES } from "../../shell/useContents.js";
import { SessionHead } from "./SessionHead.jsx";
import { StoryDates } from "./StoryDates.jsx";
import VoteView, { VOTE_SECTIONS } from "./VoteView.jsx";
import PencilledView, { PENCILLED_SECTIONS, pencilledAt } from "./PencilledView.jsx";
import ConfirmedView from "./ConfirmedView.jsx";
import LiveView from "./LiveView.jsx";
import CancelledView, { cancelledSections } from "./CancelledView.jsx";
import ReadView, { leadFor, useReadData } from "./ReadView.jsx";
import ReviewView from "./ReviewView.jsx";
import { readSections, toDoCount } from "./read.js";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { reviewSections } from "./review.js";
import { CancelSession, DeleteSession, EditDetails, MarkPlayed, PutBack } from "./forms.jsx";
import { weekdayOf } from "./sessionText.js";
import { useRouted } from "./useRouted.js";
import { FlagConcern } from "../safety/FlagConcern.jsx";
import { gmNamesOf } from "../safety/words.js";
import "../../components/session/session.css";
import "./SessionPage.css";

/**
 * Which drawing a session gets: `vote`, `pencilled`, `confirmed`, `live`,
 * `cancelled` or `read` (played) — or null for a status this page does not
 * know, which it says it could not draw rather than guess at.
 *
 * A proposed session not put to a vote is pencilled in, whatever its mode: a
 * "direct" one is confirmed when it is made, so a proposed one comes only from
 * an import, and like a pencilled one it has one time waiting to be confirmed.
 */
export function viewOf(session) {
  switch (session?.status) {
    case "proposed":
      return session.scheduling_mode === "vote" ? "vote" : "pencilled";
    case "confirmed":
      return "confirmed";
    case "in_progress":
      return "live";
    case "cancelled":
      return "cancelled";
    case "completed":
      return "read";
    default:
      return null;
  }
}

const CHIPS = {
  vote: { kind: "warn", word: FINDING_A_TIME },
  pencilled: { kind: "warn", word: PENCILLED_IN },
  confirmed: { kind: "on", word: CONFIRMED },
  live: { kind: "live", word: BEING_PLAYED_NOW },
  cancelled: { kind: "default", word: CANCELLED },
  read: { kind: "default", word: PLAYED },
};

/**
 * A played session's tabs (D27): Read, the GM's Review with what is still to
 * do on it ("3 to do") — said on Read, where it is news, and not on Review
 * itself, which lists them — and Talk (SESS-6, lane 7), which everybody gets:
 * a player's bar is Read and Talk (IS-202).
 *
 * **T1(a): Talk on every session that is not cancelled.** Before it is played
 * the bar is "The session" and Talk — somebody asking "can I bring a guest?"
 * about next Monday has somewhere to ask it. A cancelled session has none.
 *
 * Talk's number is the **open** threads about the session (IS-156), on every
 * tab, Talk's own included: it is how a reader finds out there is a
 * conversation at all.
 */
export function afterTabs(session, active, { isGm = true, talk = null, played = true, ai = true } = {}) {
  const tabs = [
    {
      id: "read",
      label: played ? READ : THE_SESSION,
      icon: played ? "recap" : "sessions",
      href: `/sessions/${session.id}`,
    },
  ];
  if (played && isGm) {
    tabs.push({
      id: "review",
      label: REVIEW,
      icon: "edit",
      href: `/sessions/${session.id}/review`,
      count: active === "review" ? null : toDoCount(session, { ai }),
    });
  }
  tabs.push({
    id: "talk",
    label: TALK,
    icon: "discussions",
    href: `/sessions/${session.id}/talk`,
    count: talk || null,
  });
  return tabs;
}

/** The first tab's name on a session that has not been played (T1(a)). */
export const THE_SESSION = "The session";

/**
 * A confirmed session's headings, for the Contents — "When · Are you in? ·
 * Previously on · Notes", with the GM's Recording before Notes. Previously on
 * only once there is a recap (or a failure to say), because a first session
 * has none.
 */
export function confirmedSections({ isGm, recap, ai = true }) {
  return [
    { id: "when", label: WHEN },
    { id: "who", label: ARE_YOU_IN },
    ...(recap ? [{ id: "prev", label: PREVIOUSLY_ON }] : []),
    ...(isGm && ai ? [{ id: "recording", label: RECORDING }] : []),
    { id: "notes", label: NOTES },
  ];
}

/** Being played: the notes, and the GM's recording before them. */
export const liveSections = ({ isGm, ai = true }) => [
  ...(isGm && ai ? [{ id: "recording", label: RECORDING }] : []),
  { id: "notes", label: NOTES },
];

/** What the GM is told stayed as it was when an action did not go through. */
const STILL = {
  vote: "The vote is still open, and nothing changed. Try again.",
  pencilled: "It’s still penciled in, and nothing changed. Try again.",
  confirmed: "It’s still confirmed, and nothing changed. Try again.",
  live: "It’s still being played, and nothing changed. Try again.",
  cancelled: "It’s still canceled, and nothing changed. Try again.",
};

/* ── The page's own states ────────────────────────────────────────────────── */

function Loading() {
  return (
    <Doc className="qb qb-sess" label="Session">
      <Busy>Loading the session…</Busy>
    </Doc>
  );
}

/**
 * A deleted session, or a link into a campaign the reader is not in
 * (`SE-152`). Which campaign it was is exactly what the server would not say,
 * so "Back to Sessions" goes back to where the reader came from, and to their
 * campaigns when they arrived here from outside.
 */
function NotHere() {
  const navigate = useNavigate();
  const location = useLocation();
  const cameFromHere = location.key !== "default";
  return (
    <Doc className="qb qb-sess" label="Session">
      <h1>This session isn’t here</h1>
      <p className="prose">Someone may have deleted it, or the link is from another campaign.</p>
      <div className="row-wrap sess__acts">
        <Button
          variant="primary"
          href={cameFromHere ? undefined : "/dashboard"}
          onClick={(e) => {
            e.preventDefault();
            if (cameFromHere) navigate(-1);
            else navigate("/dashboard");
          }}
        >
          Back to Sessions
        </Button>
        <Button
          variant="ghost"
          href="/dashboard"
          onClick={(e) => {
            e.preventDefault();
            navigate("/dashboard");
          }}
        >
          {YOUR_CAMPAIGNS}
        </Button>
      </div>
    </Doc>
  );
}

function CouldNotLoad({ onRetry }) {
  return (
    <Doc className="qb qb-sess" label="Session">
      <h1>Wayside Table couldn’t load this session</h1>
      <Banner
        kind="warn"
        title="Something went wrong on our side"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        Nothing in it has changed.
      </Banner>
    </Doc>
  );
}

/* ── Loading it ───────────────────────────────────────────────────────────── */

/**
 * The session and who is in its campaign, kept as the last good answer: a
 * refresh after a GM's action replaces the page's data when it lands, and
 * never blanks the page while it is on the wire.
 */
async function readSession(id) {
  const session = await fetchSession(id);
  const members = await fetchMembers(session.campaign_id);
  return { id, session, members: members ?? [] };
}

export function useSessionData(id) {
  const [data, setData] = useState({ id: null, session: null, members: null });
  const reader = useAsync(readSession);
  const { run } = reader;
  // Only the newest read may draw the page: `useAsync` answers an overtaken
  // one with undefined. Without that a poll that left before a GM's action and
  // landed after it would put the old session back: Withdraw, then "Approved"
  // again until the next poll.
  const read = useCallback(() => {
    return run(id).then((r) => {
      if (r) setData(r);
      return r?.session ?? null;
    });
  }, [id, run]);

  useEffect(() => {
    read();
  }, [read]);

  const load = read;

  const current = data.id === id ? data : { id, session: null, members: null };
  return { ...current, error: reader.failed ? reader.error : null, load };
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function SessionPage({ tab = "read" }) {
  const { id } = useParams();
  const { hash } = useLocation();
  const { user } = useAuth();
  const me = user?.id ?? null;
  const { session, members, error, load } = useSessionData(id);
  const view = session ? viewOf(session) : null;
  const isGm = session?.my_role === "gm";
  const ai = useCampaignAi(session?.campaign_id);
  const routed = useRouted();
  // `/sessions/:id/review` is a played session's, and the GM's.
  const reviewing = tab === "review" && view === "read" && isGm;
  // `/sessions/:id/talk` is every session's but a cancelled one (T1(a)).
  const talking = tab === "talk" && Boolean(view) && view !== "cancelled";
  const talkCount = useTalkCount(
    view && view !== "cancelled" ? session.campaign_id : null,
    session ? { kind: "session", id: session.id } : null,
  );

  // Two reads whose answers decide which headings there are, so they are made
  // here, where the headings are declared, and handed to the view: the recap
  // (a first session has none) and a cancelled session's table note (the
  // section for it is there only when there is one).
  const cold = useColdOpen(view === "confirmed" ? session.id : null);
  const cancelledNotes = useAsync(fetchSessionNotes);
  const { run: readNotes } = cancelledNotes;
  const cancelledId = view === "cancelled" ? session.id : null;
  useEffect(() => {
    if (cancelledId) readNotes(cancelledId);
  }, [cancelledId, readNotes]);
  const hasTableNote =
    cancelledNotes.status === "done" &&
    Boolean((cancelledNotes.result?.table?.content || "").trim());
  // A played session's other reads on Read: who was there (the lead counts
  // them), what was shown, the highlights and the loot — whose answers decide
  // which of Read's headings there are. Review makes its own.
  // On Talk the head's lead still counts who was there, so attendance is read
  // there too; the rest is Read's alone.
  const readData = useReadData(view === "read" && !reviewing ? session.id : null, {
    full: view === "read" && !reviewing && !talking,
  });

  const sections = talking
    ? null
    : view === "vote"
      ? VOTE_SECTIONS
      : view === "pencilled"
        ? PENCILLED_SECTIONS
        : view === "confirmed"
          ? confirmedSections({ isGm, recap: hasRecap(cold), ai: ai.on })
          : view === "live"
            ? liveSections({ isGm, ai: ai.on })
            : view === "cancelled"
              ? cancelledSections(session, hasTableNote)
              : view === "read"
                ? reviewing
                  ? reviewSections(session, { ai: ai.on })
                  : readSections(readData)
                : null;

  // The frame: which campaign, which session, and — for a rebuilt state — the
  // headings the Contents hangs under Sessions.
  useDeclareCampaign(session?.campaign_id, session ? { ...session, sections } : null);

  // A jump down the page from the Contents is a hash-only change, which the
  // frame leaves to the page (`useRouteFocus`): the section is brought into
  // view here. The first arrival is the frame's, and already done.
  const firstHash = useRef(true);
  useEffect(() => {
    if (firstHash.current) {
      firstHash.current = false;
      return;
    }
    const name = hash.replace(/^#/, "");
    if (!name) return;
    jumpTo(document.getElementById(SECTION_ALIASES[name] ?? name));
  }, [hash]);

  /* ── The GM's actions ───────────────────────────────────────────────── */
  const [failed, setFailed] = useState(null);
  const [busy, setBusy] = useState(null);
  // "edit" | "cancel" | "delete" | "vote" | "played" | "putback" | "detach"
  const [asking, setAsking] = useState(null);
  const [voteError, setVoteError] = useState(null);
  const [deleteError, setDeleteError] = useState(null);
  const navigate = useNavigate();

  /**
   * Run one GM action. On success the page reloads — the session may now be
   * in another state, and so on another drawing. On failure a banner at the
   * top says what did not happen and what is unchanged, and Try again runs
   * the same action again; nothing on the page is taken away.
   *
   * A 409 means the session isn't what this page last read, so the page reads
   * it again, says so, and Try again sends the token just read: `run` is given
   * it (#1732). With the old one it could never go through.
   */
  const act = useCallback(
    async (what, fail, run) => {
      setBusy(what);
      setFailed(null);
      try {
        await run();
      } catch (e) {
        const fresh = e?.status === 409 ? await load() : null;
        // What to run again is kept with the failure, so Try again is the
        // same action with the same arguments.
        setFailed({
          ...fail,
          ...(fresh && {
            body: "Someone else changed this session just now. This page shows it as it is now. Check it, then try again.",
          }),
          again: { what, fail, run: fresh ? (token = fresh.updated_at) => run(token) : run },
        });
        setBusy(null);
        return false;
      }
      await load();
      setBusy(null);
      return true;
    },
    [load],
  );

  if (!session && !error) return <Loading />;
  if (!session && (error?.status === 404 || error?.status === 403)) return <NotHere />;
  if (!session) return <CouldNotLoad onRetry={load} />;

  // Review is a played session's, and the GM's; anybody else — or any other
  // session — gets the session itself. So does Talk on a cancelled session.
  if (tab === "review" && !reviewing) return <Navigate to={`/sessions/${id}`} replace />;
  if (tab === "talk" && !talking && view) return <Navigate to={`/sessions/${id}`} replace />;

  // A status this page has no drawing for.
  if (!view) return <CouldNotLoad onRetry={load} />;

  const label = sessionLabel(session);
  // The one time a GM's Move it moves, and the day a cancel is asked by.
  const at =
    view === "pencilled" ? pencilledAt(session) : view === "confirmed" ? session.confirmed_time : null;
  const day = at ? weekdayOf(at) : null;
  const gm = members.find((m) => m.role === "gm");
  const gmName = gm ? gm.display_name.split(" ")[0] : null;
  const still = STILL[view];

  /* Putting it to a vote is asked by the view, which knows how many answers it
     would cost and — for a vote — can offer "add one instead". */
  const voteQuestion = {
    open: asking === "vote",
    busy: busy === "vote",
    error: voteError,
    close: () => {
      setAsking(null);
      setVoteError(null);
    },
    start: async (times) => {
      setVoteError(null);
      setBusy("vote");
      try {
        await reopenForVoting(session.id, times);
      } catch (e) {
        setBusy(null);
        // The server's own sentence for a wrong count (422); anything else is
        // ours, and says nothing changed.
        setVoteError(
          e?.status === 422
            ? e.message
            : "Wayside Table couldn’t start the vote. The times and the answers are as they were. Try again.",
        );
        return;
      }
      setAsking(null);
      await load();
      setBusy(null);
    },
  };

  const ask = (what) => () => setAsking(what);
  const EDIT = { label: "Edit the title and description", onSelect: ask("edit") };
  const CANCEL = { label: "Cancel the session", danger: true, onSelect: ask("cancel") };
  const PLAYED = { label: "Mark as played", onSelect: ask("played") };
  /* #126, C12: with a calendar, the dates are set here; without one the GM is
     pointed at the calendar's settings, and a player is shown nothing. */
  const STORY = session.world_calendar
    ? { label: "In the story…", onSelect: ask("story") }
    : { label: "Set up the calendar", onSelect: () => navigate(`/campaigns/${session.campaign_id}/settings/calendar`) };
  /* D298: only while the server says nothing has happened on it and nobody was
     told. Anything else can only be cancelled. */
  const DELETE = { label: "Delete the session…", danger: true, onSelect: ask("delete") };
  const canDelete = session.can_delete ? [DELETE] : [];
  /* D52: the everyday first, the destructive last and apart. */
  const GROUPS = {
    vote: [[EDIT, STORY], [{ label: "Start the vote again", danger: true, onSelect: ask("vote") }, CANCEL, ...canDelete]],
    pencilled: [[EDIT, STORY, { label: "Let the table vote instead", onSelect: ask("vote") }], [CANCEL, ...canDelete]],
    confirmed: [
      [
        EDIT,
        STORY,
        PLAYED,
        ...(session.series_id
          ? [{ label: "Take it out of the series", onSelect: ask("detach") }]
          : []),
      ],
      [{ label: "Put it back to a vote", danger: true, onSelect: ask("vote") }, CANCEL, ...canDelete],
    ],
    live: [[EDIT, STORY, PLAYED], [CANCEL]],
    cancelled: [],
    read: [],
  };

  const manage = {
    busy: busy === "move",
    confirming: busy === "confirm",
    confirm: (slot) =>
      act(
        "confirm",
        {
          title: `Wayside Table couldn’t confirm ${label}`,
          body: `Something went wrong on our side. ${still}`,
        },
        () => confirmSession(session.id, slot?.id ?? null),
      ),
    move: (iso) =>
      act(
        "move",
        {
          title: `Wayside Table couldn’t move ${label}`,
          body: "It’s where it was, and every answer is kept. Try again.",
        },
        (token = session.updated_at) =>
          at
            ? updateSession(session.id, {
                reschedule_time: iso,
                expected_updated_at: token,
              })
            : updateSession(session.id, {
                proposed_times: [iso],
                expected_updated_at: token,
              }),
      ),
    groups: GROUPS[view],
  };

  const played = view === "read";
  // The GM's "Change" beside a session's dates (they can also be set from Manage).
  const storyEdit = isGm && session.world_calendar ? ask("story") : undefined;
  const tabsFor = (active) =>
    view === "cancelled" ? null : (
      <SessionTabs
        tabs={afterTabs(session, active, { isGm, talk: talkCount, played, ai: ai.on })}
        active={active}
        routed={routed}
      />
    );

  // A played session's views place their tabs themselves (under the picked
  // time, D27); every other state's bar sits straight under its head (T1(a)).
  const head = (lead) => (
    <>
      <SessionHead session={session} chip={CHIPS[view]} lead={lead} onStory={storyEdit} />
      {!played && tabsFor("read")}
    </>
  );

  const shared = {
    session,
    members,
    me,
    isGm,
    gmName,
    head,
    onChanged: load,
    manage,
    voteQuestion,
    routed,
  };

  // On every tab of the session: Change and what did not save are in the head,
  // which each of them draws (#1733).
  const failure = failed && (
    <Banner
      kind="warn"
      className="sess__failed"
      title={failed.title}
      actions={
        <Button
          size="sm"
          busy={Boolean(busy)}
          onClick={() => act(failed.again.what, failed.again.fail, failed.again.run)}
        >
          Try again
        </Button>
      }
    >
      {failed.body}
    </Banner>
  );
  const storyDates = asking === "story" && (
    <StoryDates session={session} onClose={() => setAsking(null)} onSaved={load} />
  );

  // Talk (SESS-6): the head, the tabs, and the threads about this session.
  if (talking) {
    return (
      <Doc className="qb qb-sess sess-talk">
        {failure}
        <SessionHead
          session={session}
          chip={CHIPS[view]}
          lead={played ? leadFor(session, members, readData) : null}
          onStory={storyEdit}
        />
        {tabsFor("talk")}
        <TalkTab
          campaignId={session.campaign_id}
          about={{ kind: "session", id: session.id }}
          noun="session"
          routed={routed}
        />
        {storyDates}
      </Doc>
    );
  }

  // The GM's Review tab (SESS-4). Keyed by the session, so an edit half-typed
  // on one session is never carried onto another.
  if (reviewing) {
    return (
      <Doc className="qb qb-sess sess-review">
        {failure}
        <ReviewView key={session.id} {...shared} tabs={tabsFor("review")} />
        {storyDates}
      </Doc>
    );
  }

  return (
    <Doc className="qb qb-sess">
      {failure}

      {view === "vote" && <VoteView {...shared} />}
      {view === "pencilled" && <PencilledView {...shared} />}
      {view === "confirmed" && <ConfirmedView {...shared} cold={cold} />}
      {view === "live" && <LiveView {...shared} />}
      {view === "cancelled" && (
        <CancelledView {...shared} notes={cancelledNotes} onPutBack={ask("putback")} />
      )}
      {view === "read" && <ReadView {...shared} data={readData} tabs={tabsFor("read")} />}

      {/* T2(a), IS-210 (lane 7): a quiet door at the foot of a session being
          played or played, and the flag says which session it is about. A
          player's: the flag goes to the GMs (T4(a)). */}
      {!isGm && (view === "live" || view === "read") && (
        <div className="qb-flag-foot">
          <FlagConcern
            campaignId={session.campaign_id}
            session={{ id: session.id, label }}
            gmNames={gmNamesOf(members)}
            variant="ghost"
            size="sm"
          />
        </div>
      )}

      {storyDates}
      {asking === "edit" && (
        <EditDetails
          open
          session={session}
          onClose={() => setAsking(null)}
          onSaved={load}
          onReload={load}
        />
      )}
      {asking === "cancel" && (
        <CancelSession
          open
          day={day}
          label={label}
          busy={busy === "cancel"}
          onKeep={() => setAsking(null)}
          onCancel={async (reason) => {
            await act(
              "cancel",
              {
                title: `Wayside Table couldn’t cancel ${label}`,
                body: "It’s still on, and Wayside Table hasn’t told anyone. Try again.",
              },
              () => cancelSession(session.id, reason),
            );
            setAsking(null);
          }}
        />
      )}
      {asking === "delete" && (
        <DeleteSession
          open
          label={label}
          inSeries={Boolean(session.series_id)}
          busy={busy === "delete"}
          error={deleteError}
          onKeep={() => {
            setAsking(null);
            setDeleteError(null);
          }}
          onDelete={async () => {
            setBusy("delete");
            setDeleteError(null);
            try {
              await deleteSession(session.id);
            } catch (e) {
              // The server's own sentence for a session that has since had
              // something happen on it (409); anything else is ours.
              setDeleteError(
                e?.status === 409
                  ? e.message
                  : "Wayside Table couldn’t delete the session. It’s still here. Try again.",
              );
              setBusy(null);
              return;
            }
            setBusy(null);
            navigate("/campaigns/" + session.campaign_id + "/sessions");
          }}
        />
      )}
      {asking === "played" && (
        <MarkPlayed
          open
          label={label}
          busy={busy === "played"}
          onKeep={() => setAsking(null)}
          onMark={async () => {
            await act(
              "played",
              { title: `Wayside Table couldn’t mark ${label} as played`, body: still },
              () => completeSession(session.id),
            );
            setAsking(null);
          }}
        />
      )}
      {asking === "putback" && (
        <PutBack
          open
          label={label}
          session={session}
          busy={busy === "putback"}
          onKeep={() => setAsking(null)}
          onPutBack={async () => {
            await act(
              "putback",
              {
                title: `Wayside Table couldn’t put ${label} back on the calendar`,
                body: "It’s still canceled, and Wayside Table hasn’t told anyone. Try again.",
              },
              () => uncancelSession(session.id),
            );
            setAsking(null);
          }}
        />
      )}
      {asking === "detach" && (
        <TakeOut
          session={session}
          name={label}
          onClose={() => setAsking(null)}
          onDone={async () => {
            setAsking(null);
            await load();
          }}
        />
      )}
    </Doc>
  );
}
