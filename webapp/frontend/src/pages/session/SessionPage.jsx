/**
 * The session page (#730, lane 4): `/sessions/:id`, one route, drawn by
 * status.
 *
 * **The rollout rule.** A session still finding its time (SESS-1) — a
 * **vote**, and one **pencilled in** (D50) — and, since the second page PR, a
 * **confirmed** session, one **being played** (SESS-2) and a **cancelled** one
 * (SESS-5) are drawn here; since the third, a **played** one's **Read** tab
 * (SESS-3). Its **Review** tab, `/sessions/:id/review` (D27), is the GM's
 * (SESS-4): still to do, the recording and the summary are drawn here, with
 * the old `SessionDetail`'s events, attendance and highlights below them until
 * the next page PR draws those too; a player who opens it is sent to Read.
 * Anything this page does not know still renders the old page exactly as it
 * did. So main stays deployable at every step, and nothing a person relies on
 * waits for the whole lane.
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

import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, useAsync } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useDeclareCampaign } from "../../components/CampaignContext.jsx";
import { fetchMembers } from "../../api/campaigns.js";
import {
  cancelSession,
  completeSession,
  confirmSession,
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
  WHEN,
  YOUR_CAMPAIGNS,
  sessionLabel,
} from "../../vocabulary.js";
import SessionTabs from "../../components/session/SessionTabs.jsx";
import { SECTION_ALIASES } from "../../shell/useContents.js";
import { SessionHead } from "./SessionHead.jsx";
import VoteView, { VOTE_SECTIONS } from "./VoteView.jsx";
import PencilledView, { PENCILLED_SECTIONS, pencilledAt } from "./PencilledView.jsx";
import ConfirmedView from "./ConfirmedView.jsx";
import LiveView from "./LiveView.jsx";
import CancelledView, { cancelledSections } from "./CancelledView.jsx";
import ReadView, { leadFor, useReadData } from "./ReadView.jsx";
import ReviewView from "./ReviewView.jsx";
import { readSections, toDoCount } from "./read.js";
import { reviewSections } from "./review.js";
import { CancelSession, EditDetails, MarkPlayed, PutBack } from "./forms.jsx";
import { weekdayOf } from "./sessionText.js";
import { useRouted } from "./useRouted.js";
import "../../components/session/session.css";
import "./SessionPage.css";

/* The old page, for every state not yet rebuilt. Its own chunk: a reader of a
   rebuilt state never downloads it. */
const SessionDetail = lazy(() => import("../SessionDetail.jsx"));

/**
 * Which drawing a session gets: `vote`, `pencilled`, `confirmed`, `live`,
 * `cancelled`, `read` (played), or the old page — for anything this page does
 * not know.
 */
export function viewOf(session) {
  switch (session?.status) {
    case "proposed":
      if (session.scheduling_mode === "vote") return "vote";
      if (session.scheduling_mode === "tentative") return "pencilled";
      return "legacy";
    case "confirmed":
      return "confirmed";
    case "in_progress":
      return "live";
    case "cancelled":
      return "cancelled";
    case "completed":
      return "read";
    default:
      return "legacy";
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
 * A played session's tabs, for the GM (D27): Read, and Review with what is
 * still to do on it ("3 to do") — said on Read, where it is news, and not on
 * Review itself, which lists them. A list, so lane 7's Talk is one more entry.
 */
export function afterTabs(session, active) {
  return [
    { id: "read", label: READ, icon: "recap", href: `/sessions/${session.id}` },
    {
      id: "review",
      label: REVIEW,
      icon: "edit",
      href: `/sessions/${session.id}/review`,
      count: active === "review" ? null : toDoCount(session),
    },
  ];
}

/**
 * A confirmed session's headings, for the Contents — "When · Are you in? ·
 * Previously on · Notes", with the GM's Recording before Notes. Previously on
 * only once there is a recap (or a failure to say), because a first session
 * has none.
 */
export function confirmedSections({ isGm, recap }) {
  return [
    { id: "when", label: WHEN },
    { id: "who", label: ARE_YOU_IN },
    ...(recap ? [{ id: "prev", label: PREVIOUSLY_ON }] : []),
    ...(isGm ? [{ id: "recording", label: RECORDING }] : []),
    { id: "notes", label: NOTES },
  ];
}

/** Being played: the notes, and the GM's recording before them. */
export const liveSections = ({ isGm }) => [
  ...(isGm ? [{ id: "recording", label: RECORDING }] : []),
  { id: "notes", label: NOTES },
];

/** What the GM is told stayed as it was when an action did not go through. */
const STILL = {
  vote: "The vote is still open and nothing changed — try again.",
  pencilled: "It is still pencilled in and nothing changed — try again.",
  confirmed: "It is still confirmed and nothing changed — try again.",
  live: "It is still being played and nothing changed — try again.",
  cancelled: "It is still cancelled and nothing changed — try again.",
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
      <h1>This session is not here</h1>
      <p className="prose">It may have been deleted, or the link is from another campaign.</p>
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
      <h1>This session could not be loaded</h1>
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
  // Only the rebuilt states read the member list; the old page asks for its
  // own.
  const members = viewOf(session) === "legacy" ? [] : await fetchMembers(session.campaign_id);
  return { id, session, members: members ?? [] };
}

function useSessionData(id) {
  const [data, setData] = useState({ id: null, session: null, members: null });
  // `useAsync` drops an answer a newer read has overtaken, so moving between
  // two sessions can never draw the first one's data under the second's id.
  const reader = useAsync(readSession);
  const { run } = reader;

  useEffect(() => {
    run(id).then((r) => {
      if (r) setData(r);
    });
  }, [id, run]);

  const load = useCallback(
    () =>
      run(id).then((r) => {
        if (r) setData(r);
        return r?.session ?? null;
      }),
    [id, run],
  );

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
  const routed = useRouted();
  // `/sessions/:id/review` is a played session's, and the GM's.
  const reviewing = tab === "review" && view === "read" && isGm;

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
  // A played session's other reads: who was there on both tabs (the lead
  // counts them), and on Read what was shown, the highlights and the loot —
  // whose answers decide which of Read's headings there are.
  const readData = useReadData(view === "read" ? session.id : null, {
    full: view === "read" && tab !== "review",
  });

  const sections =
    view === "vote"
      ? VOTE_SECTIONS
      : view === "pencilled"
        ? PENCILLED_SECTIONS
        : view === "confirmed"
          ? confirmedSections({ isGm, recap: hasRecap(cold) })
          : view === "live"
            ? liveSections({ isGm })
            : view === "cancelled"
              ? cancelledSections(session, hasTableNote)
              : view === "read"
                ? reviewing
                  ? reviewSections()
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
    const el = document.getElementById(SECTION_ALIASES[name] ?? name);
    el?.scrollIntoView?.({ block: "start" });
  }, [hash]);

  /* ── The GM's actions ───────────────────────────────────────────────── */
  const [failed, setFailed] = useState(null);
  const [busy, setBusy] = useState(null);
  // "edit" | "cancel" | "vote" | "played" | "putback" | "detach"
  const [asking, setAsking] = useState(null);
  const [voteError, setVoteError] = useState(null);

  /**
   * Run one GM action. On success the page reloads — the session may now be
   * in another state, and so on another drawing. On failure a banner at the
   * top says what did not happen and what is unchanged, and Try again runs
   * the same action again; nothing on the page is taken away.
   */
  const act = useCallback(
    async (what, fail, run) => {
      setBusy(what);
      setFailed(null);
      try {
        await run();
      } catch (e) {
        // What to run again is kept with the failure, so Try again is the
        // same action with the same arguments.
        setFailed({ ...fail, again: { what, fail, run }, detail: e?.message });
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
  // session — gets the session itself.
  if (tab === "review" && !reviewing) return <Navigate to={`/sessions/${id}`} replace />;

  if (view === "legacy") {
    return (
      <Suspense fallback={<Loading />}>
        <SessionDetail />
      </Suspense>
    );
  }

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
            : "That did not work. The times and the answers are as they were — try again.",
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
  /* D52: the everyday first, the destructive last and apart. */
  const GROUPS = {
    vote: [[EDIT], [{ label: "Start the vote again", danger: true, onSelect: ask("vote") }, CANCEL]],
    pencilled: [[EDIT, { label: "Let the table vote instead", onSelect: ask("vote") }], [CANCEL]],
    confirmed: [
      [
        EDIT,
        PLAYED,
        ...(session.series_id
          ? [{ label: "Take it out of the series", onSelect: ask("detach") }]
          : []),
      ],
      [{ label: "Back to voting", danger: true, onSelect: ask("vote") }, CANCEL],
    ],
    live: [[EDIT, PLAYED], [CANCEL]],
    cancelled: [],
    read: [],
  };

  const manage = {
    busy: busy === "move",
    confirm: (slot) =>
      act(
        "confirm",
        {
          title: `${label} was not confirmed`,
          body: `Something went wrong on our side. ${still}`,
        },
        () => confirmSession(session.id, slot?.id ?? null),
      ),
    move: (iso) =>
      act(
        "move",
        {
          title: `${label} was not moved`,
          body: "It is where it was, and every answer is kept — try again.",
        },
        () =>
          at
            ? updateSession(session.id, {
                reschedule_time: iso,
                expected_updated_at: session.updated_at,
              })
            : updateSession(session.id, {
                proposed_times: [iso],
                expected_updated_at: session.updated_at,
              }),
      ),
    groups: GROUPS[view],
  };

  const head = (lead) => (
    <SessionHead session={session} chip={CHIPS[view]} lead={lead} />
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

  const tabsFor = (active) =>
    isGm ? <SessionTabs tabs={afterTabs(session, active)} active={active} routed={routed} /> : null;

  // The GM's Review tab (SESS-4): still to do, the recording and the summary,
  // then — until the next page PR draws them — the old page's events, who was
  // there and highlights. Keyed by the session, so an edit half-typed on one
  // session is never carried onto another.
  if (reviewing) {
    return (
      <Doc className="qb qb-sess sess-review">
        <ReviewView
          key={session.id}
          {...shared}
          data={readData}
          lead={leadFor(session, members, readData)}
          tabs={tabsFor("review")}
        />
      </Doc>
    );
  }

  return (
    <Doc className="qb qb-sess">
      {failed && (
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
      )}

      {view === "vote" && <VoteView {...shared} />}
      {view === "pencilled" && <PencilledView {...shared} />}
      {view === "confirmed" && <ConfirmedView {...shared} cold={cold} />}
      {view === "live" && <LiveView {...shared} />}
      {view === "cancelled" && (
        <CancelledView {...shared} notes={cancelledNotes} onPutBack={ask("putback")} />
      )}
      {view === "read" && <ReadView {...shared} data={readData} tabs={tabsFor("read")} />}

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
                title: `${label} was not cancelled`,
                body: "It is still on, and nobody has been told — try again.",
              },
              () => cancelSession(session.id, reason),
            );
            setAsking(null);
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
              { title: `${label} was not marked as played`, body: still },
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
          busy={busy === "putback"}
          onKeep={() => setAsking(null)}
          onPutBack={async () => {
            await act(
              "putback",
              {
                title: `${label} was not put back on the calendar`,
                body: "It is still cancelled, and nobody has been told — try again.",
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
