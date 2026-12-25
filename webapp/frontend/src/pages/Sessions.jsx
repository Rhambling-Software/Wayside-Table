/**
 * Sessions — every evening the campaign has had or will have (CAMP-2; #729,
 * lane 3), at `/campaigns/:id/sessions`.
 *
 * The list used to be a panel in the middle of `CampaignDetail`, which is also
 * where the campaign's landing page, its members and its settings were. This
 * is the list on its own, and This week (CAMP-1) is the landing page.
 *
 * Four things about it are decisions rather than layout:
 *
 * - **A filter, not a search (D16).** The old panel was a second search box
 *   inside a campaign that already has one in the app bar, which #593's
 *   one-box rule forbids. Narrowing the list you are already looking at is a
 *   different act from searching a campaign, so the filter stays here and
 *   searching — including the GM's transcript switch, which exists nowhere
 *   else in the product — is the app bar's (`ui/Search`, SH-9). A filter that
 *   matches nothing says so in its own words: the sessions are there, the
 *   words are not in them, which is not the same as an empty tab.
 * - **The Cancelled tab is the GM's alone.** It is a list of evenings that did
 *   not happen — a maintenance view, not a history — and every action on it is
 *   GM-gated on the server too.
 * - **The counts agree with the list under them.** A tab's number is the
 *   number of rows it would draw, and "Load more" says when that is not yet
 *   all of them.
 * - **No session numbering** (#760). A row is its title; a session with none
 *   says so rather than being given an ordinal the product does not have.
 * - **A recurring series is managed here** (`IS-368`, CAMP-4), above the
 *   sessions it made, and a row it made says which rule made it. The card is
 *   the GM's; the row hint is everyone's, and with no series at all it goes
 *   (D20). See `components/SeriesManager.jsx`.
 *
 * Two of the drawing's row lines are not built, because building them would
 * cost a request per row: a confirmed row's RSVP tally and a voting row's
 * progress. The row carries what the list read gives it.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Icon,
  Modal,
  Select,
  Tabs,
  TabPanel,
  Textarea,
  SectionBoundary,
  useAsync,
} from "../ui/index.js";
import { fetchCampaign, fetchCampaigns } from "../api/campaigns.js";
import {
  completeSession,
  fetchSessionNotes,
  fetchSessionsPage,
  uncancelSession,
  uncompleteSession,
} from "../api/sessions.js";
import SeriesManager, { useCampaignSeries } from "../components/SeriesManager.jsx";
import { moveTableNote } from "../components/session/moveNotes.js";
import { alsoThatDay } from "../components/session/sameDay.js";
import { lowerFirst, ruleLine } from "../components/seriesText.js";
import { dayText, plural, useMinute, whenText } from "../utils/when.js";
import { PREP, SESSIONS, sessionLabel } from "../vocabulary.js";
import "./Sessions.css";

/** How many rows a read brings back. "Load more" asks for the next lot. */
const PAGE = 50;
/** The most the server answers with at once. */
const MOST = 200;

const UPCOMING = new Set(["proposed", "confirmed", "in_progress"]);

/** Which tab a session belongs in. */
const tabOf = (s) =>
  UPCOMING.has(s.status) ? "upcoming" : s.status === "completed" ? "completed" : "cancelled";

/** What a row is called: its title. Its number sits beside it (#760, D86). */
const titleOf = (s) => s.title || null;

const STATUS_WORD = { confirmed: "Confirmed", completed: "Played", cancelled: "Canceled" };

const statusLabel = (s) =>
  s.status === "in_progress"
    ? "Being played now"
    : s.status === "proposed" && s.scheduling_mode === "tentative"
      ? "Penciled in"
      : s.status === "proposed"
        ? "Voting"
        : null;

/* ── One row ──────────────────────────────────────────────────────────────── */

/**
 * A session, as a line. The GM's actions live on the row rather than behind a
 * hover, because a phone has no hover and this is a page players read on one.
 */
function SessionRow({ session, now, isGm, campaignId, routed, busyId, onAct, series, also }) {
  const name = titleOf(session);
  const tag = statusLabel(session);
  const cancelled = session.status === "cancelled";
  const live = session.status === "in_progress";
  const played = session.status === "completed";
  const busy = busyId === session.id;

  const when = session.confirmed_time
    ? played
      ? dayText(session.confirmed_time, now)
      : whenText(session.confirmed_time)
    : session.scheduling_mode === "vote"
      ? plural(session.time_slot_count ?? 0, "time")
      : "No time yet";

  const line = cancelled ? (
    <span className="slist__line faint">
      <Icon name="no" /> Canceled
    </span>
  ) : played ? (
    <span className="slist__line">
      {session.recap_line ?? <span className="faint">No recap yet</span>}
    </span>
  ) : null;

  const acts = [];
  if (isGm && live) {
    acts.push(
      <Button key="table" variant="ghost" size="sm" {...routed(`/sessions/${session.id}/table`)}>
        Back to the table
      </Button>,
      <Button
        key="played"
        variant="ghost"
        size="sm"
        busy={busy}
        onClick={() => onAct("complete", session)}
      >
        Mark as played
      </Button>,
    );
  } else if (isGm && session.status === "confirmed") {
    acts.push(
      <Button
        key="prep"
        variant="ghost"
        size="sm"
        aria-label={`${PREP} ${name ?? "this session"}`}
        {...routed(`/sessions/${session.id}/prep`)}
      >
        {PREP}
      </Button>,
    );
  } else if (isGm && played) {
    acts.push(
      <Button key="unplay" variant="ghost" size="sm" onClick={() => onAct("uncomplete", session)}>
        Mark as not played
      </Button>,
    );
  } else if (isGm && cancelled) {
    acts.push(
      <Button key="reuse" variant="ghost" size="sm" {...routed(
        `/campaigns/${campaignId}/sessions/new?reuse=${session.id}`,
      )}>
        Reuse the session
      </Button>,
      <Button key="merge" variant="ghost" size="sm" onClick={() => onAct("merge", session)}>
        Move the notes
      </Button>,
      <Button
        key="reinstate"
        variant="ghost"
        size="sm"
        busy={busy}
        onClick={() => onAct("uncancel", session)}
      >
        Put back on the calendar
      </Button>,
    );
  }

  return (
    <li className={cancelled ? "slist--x" : live || session.status === "confirmed" ? "slist--up" : ""}>
      {/* The number beside the title, never instead of it (D86): "S14" in the
          drawing's leading column, read out in full. */}
      <span className="slist__n">
        {session.number != null && (
          <>
            <span aria-hidden="true">S{session.number}</span>
            <span className="sr-only">{sessionLabel(session)}</span>
          </>
        )}
      </span>
      <div>
        <div className="slist__title">
          <a {...routed(`/sessions/${session.id}`)}>
            {name ?? sessionLabel(session)}
          </a>
          {/* Which rule put it there (`IS-368`). Not a link: the rule is one
              thing and is managed in one place, above this list. */}
          {series && (
            <span className="faint slist__rule">
              {" · "}
              {lowerFirst(ruleLine(series))}
            </span>
          )}
          {tag && (
            <Chip kind={live ? "live" : "default"} icon={live ? "live" : session.scheduling_mode === "tentative" ? "maybe" : "vote"}>
              {tag}
            </Chip>
          )}
        </div>
        {line}
        {/* #126: where it fell in the story, on a session that has dates. */}
        {session.world_range && (
          <span className="slist__line faint slist__story">
            <Icon name="storyline" /> In the story: {session.world_range}
          </span>
        )}
        {/* D299: quiet. Two sessions of one campaign on one day; no banner. */}
        {also?.length > 0 && (
          <span className="slist__line faint">Also that day: {also.join(", ")}</span>
        )}
        {acts.length > 0 && <div className="row-wrap slist__acts">{acts}</div>}
      </div>
      <span className="slist__when">{when}</span>
    </li>
  );
}

/* ── Moving a cancelled session's notes (CA-149, CA-194, CA-195, CA-197) ──── */

/**
 * The one modal this page opens. The caution about replacing is a hint in
 * bold, not an error: it is true before anything has gone wrong, and the
 * failure has to look different from it.
 */
function MergeNotes({ source, targets, onClose, onDone }) {
  const [text, setText] = useState("");
  const [target, setTarget] = useState("");

  // The table note (D97): the one note of a session everyone at the table
  // reads and may edit, so it is the one that moves.
  const note = useAsync(async (sessionId) => {
    const notes = await fetchSessionNotes(sessionId);
    const content = notes?.table?.content ?? "";
    setText(content);
    return content;
  });
  const move = useAsync(async () => {
    // It replaces the target's table note, on purpose (the hint says so) —
    // the one way a note moves, shared with the cancelled session's page.
    await moveTableNote(target, text);
    await onDone();
  });

  const { run: loadNote } = note;
  useEffect(() => {
    loadNote(source.id);
  }, [source, loadNote]);

  const loading = note.status === "idle" || note.busy;
  const into = targets.find((t) => t.id === target);
  const why = loading
    ? "Wayside Table is still loading the note."
    : !target
      ? "Choose a session to move it into."
      : !text.trim()
        ? "There’s nothing to move."
        : undefined;

  return (
    <Modal
      open
      onClose={onClose}
      title={`Move ${titleOf(source) ?? "this session"}’s notes`}
      actions={
        <>
          <Button onClick={onClose} disabled={move.busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={move.busy} why={why} onClick={() => move.run()}>
            {move.busy ? "Moving…" : "Move the notes"}
          </Button>
        </>
      }
    >
      <p className="faint qb-sessions__source">
        Canceled. Its table note is below.
      </p>
      {loading ? (
        <Busy>Loading note…</Busy>
      ) : (
        <Textarea
          label="The note"
          rows={5}
          value={text}
          disabled={move.busy}
          onChange={(e) => setText(e.target.value)}
        />
      )}
      <Select
        label="Move it into"
        value={target}
        disabled={loading || move.busy}
        onChange={(e) => setTarget(e.target.value)}
      >
        <option value="">Choose a session</option>
        {targets.map((t) => (
          <option key={t.id} value={t.id}>
            {`${titleOf(t) ?? sessionLabel(t)} (${statusLabel(t) ?? STATUS_WORD[t.status] ?? t.status})`}
          </option>
        ))}
      </Select>
      {move.failed ? (
        <p className="form__err" role="alert">
          <Icon name="warning" /> Wayside Table couldn’t move the notes. Nothing changed. Try again.
        </p>
      ) : (
        !loading &&
        target && (
          <p className="form__hint">
            <Icon name="warning" />{" "}
            <b>This replaces {titleOf(into) ?? "that session"}’s table note.</b> It doesn’t add
            to it.
          </p>
        )
      )}
    </Modal>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

const EMPTY = {
  upcoming: {
    gm: "Nothing scheduled. Make one, or let the table vote on a few times.",
    player: "Nothing scheduled yet. The GM will schedule the next one.",
  },
  completed: {
    gm: "No sessions played yet. Once you mark one as played, its recap shows here.",
    player: "No sessions played yet.",
  },
  cancelled: { gm: "No session has been canceled.", player: "No session has been canceled." },
};

export default function Sessions() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const now = useMinute();
  /* A session's page links here with its series already open (`IS-368`), and
     the form that just made one says so once (`CA-124`). */
  const seriesParam = params.get("series");
  const seriesMade = Boolean(location.state?.seriesMade);

  const [tab, setTab] = useState("upcoming");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [busyId, setBusyId] = useState(null);
  const [merging, setMerging] = useState(null);
  const [unplaying, setUnplaying] = useState(null);

  /* `Array.isArray`, not `?? []`: the rows are read outside every section
     boundary — the tab counts and the lead are computed from them — so a body
     that is not the list this asked for has to become an empty list here
     rather than a page that will not draw at all. */
  const list = useAsync(async (campaignId) => {
    const page = await fetchSessionsPage(campaignId, { limit: PAGE });
    setRows(Array.isArray(page?.items) ? page.items : []);
    setTotal(Number(page?.total) || 0);
    return page;
  });
  /* The caller's role is on the campaign *list* and not on one campaign's
     payload, so it is asked for the way the shell asks for it — one cached
     read, shared with the frame's own. Every GM action here is gated on the
     server as well; this only decides what is drawn.

     A session's time is the reader's own (D17), so the campaign's zone is not
     read for *that*. It is read for the one thing on this page that is not an
     instant: the abbreviation a recurrence rule keeps (`CA-137`, CAMP-4). */
  const mine = useAsync(async (campaignId) => {
    const all = await fetchCampaigns();
    return all?.find?.((c) => c.id === campaignId) ?? null;
  });
  const campaign = useAsync(async (campaignId) => fetchCampaign(campaignId));

  const { run: runList } = list;
  const { run: runMine } = mine;
  const { run: runCampaign } = campaign;
  useEffect(() => {
    runList(id);
    runMine(id);
    runCampaign(id);
  }, [id, runList, runMine, runCampaign]);

  /* The series that made these sessions (`IS-368`, CAMP-4). Read for everyone,
     because a row says which rule put it there; the card that changes one is
     the GM's. */
  const series = useCampaignSeries(id);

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

  /* The rows on screen, read again from the start: a series that was moved or
     stopped has changed them, and a list that grew or shrank between two pages
     can't be continued from where it was (#1733). */
  const reread = async (many) => {
    const page = await fetchSessionsPage(id, { limit: Math.min(Math.max(many, PAGE), MOST) });
    setRows(Array.isArray(page?.items) ? page.items : []);
    setTotal(Number(page?.total) || 0);
  };
  const seriesState = {
    ...series,
    reload: async () => {
      const rules = await series.reload();
      // Unreadable: the whole list is asked for again, and says so if it can't.
      await reread(rows.length).catch(() => runList(id));
      return rules;
    },
  };

  const isGm = mine.status === "done" && mine.result?.my_role === "gm";

  const more = useAsync(async () => {
    const page = await fetchSessionsPage(id, { limit: PAGE, offset: rows.length });
    if (Number(page?.total) !== total && rows.length + PAGE <= MOST) return reread(rows.length + PAGE);
    setRows((prev) => {
      const have = new Set(prev.map((s) => s.id));
      return [...prev, ...(Array.isArray(page?.items) ? page.items : []).filter((s) => !have.has(s.id))];
    });
    setTotal(Number(page?.total) || 0);
  });

  const replace = useCallback((updated) => {
    setRows((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
  }, []);

  const act = useAsync(async (kind, session) => {
    setBusyId(session.id);
    try {
      if (kind === "complete") replace(await completeSession(session.id));
      if (kind === "uncomplete") replace(await uncompleteSession(session.id));
      if (kind === "uncancel") replace(await uncancelSession(session.id));
    } finally {
      setBusyId(null);
    }
  });

  const onAct = useCallback(
    (kind, session) => {
      if (kind === "merge") return setMerging(session);
      if (kind === "uncomplete") return setUnplaying(session);
      return act.run(kind, session);
    },
    [act],
  );

  const buckets = useMemo(() => {
    const out = { upcoming: [], completed: [], cancelled: [] };
    for (const s of rows) out[tabOf(s)].push(s);
    // Soonest first where there is a time to sort by; the read is newest-created
    // first, which for a materialised series is the furthest-out occurrence.
    out.upcoming.sort((a, b) => {
      const at = a.confirmed_time ? Date.parse(a.confirmed_time) : Infinity;
      const bt = b.confirmed_time ? Date.parse(b.confirmed_time) : Infinity;
      return at - bt;
    });
    return out;
  }, [rows]);

  const sameDay = useMemo(() => alsoThatDay(buckets.upcoming), [buckets.upcoming]);

  const tabs = [
    { id: "upcoming", label: "Upcoming", count: buckets.upcoming.length },
    { id: "completed", label: "Played", count: buckets.completed.length },
    ...(isGm ? [{ id: "cancelled", label: "Canceled", count: buckets.cancelled.length }] : []),
  ];
  // A player never has the Cancelled tab; landing on it would be a blank page.
  const active = tabs.some((t) => t.id === tab) ? tab : "upcoming";

  const shown = buckets[active];
  const term = q.trim().toLowerCase();
  const filtered = term
    ? shown.filter((s) =>
        [titleOf(s), s.recap_line]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(term),
      )
    : shown;

  const lead = buckets.completed.length
    ? `${buckets.completed.length} played, ${buckets.cancelled.length} canceled, ${buckets.upcoming.length} coming up.`
    : buckets.upcoming.length
      ? `Nothing played yet. ${buckets.upcoming.length} coming up.`
      : "Nothing yet.";

  const loading = list.status === "idle" || list.busy;
  const mergeTargets = [...buckets.upcoming, ...buckets.completed];

  const head = (
    <div className="spread qb-sessions__head">
      <h1>{SESSIONS}</h1>
      {isGm && (
        <Button variant="primary" size="sm" {...routed(`/campaigns/${id}/sessions/new`)}>
          <Icon name="add" />
          New session
        </Button>
      )}
    </div>
  );

  return (
    <Doc className="qb qb-sessions" label={SESSIONS}>
      {head}
      {!loading && !list.failed && <p className="doc__lead">{lead}</p>}

      {loading && <Busy>Loading the sessions…</Busy>}

      {list.failed && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the sessions"
          actions={
            <Button size="sm" onClick={() => runList(id)}>
              Try again
            </Button>
          }
        >
          Nothing has changed.
        </Banner>
      )}

      {!loading && !list.failed && (
        <SectionBoundary name="The sessions">
          <Tabs
            idPrefix="qbs-"
            label={SESSIONS}
            tabs={tabs}
            active={active}
            onChange={(next) => {
              setTab(next);
              setQ("");
            }}
          />
          <TabPanel idPrefix="qbs-" id={active} active className="qb-sessions__panel">
            {/* What is coming, and the rule that is putting it there. Above
                the list because it is above the list in kind: one line that
                explains several rows (`IS-368`). A stopped series stays here,
                marked, until the last session it made is past. */}
            {active === "upcoming" && isGm && (
              <SeriesManager
                state={seriesState}
                timezone={campaign.result?.timezone ?? null}
                openId={seriesParam}
              />
            )}

            {/* `CA-124`, said once, where the sessions it makes will appear.
                Carried in the navigation rather than the address, because it
                is a thing said once and not a state of this list. */}
            {seriesMade && (
              <Banner kind="quiet" title="Series made">
                Wayside Table adds its sessions here, 2 ahead at a time.
              </Banner>
            )}

            {shown.length > 0 && (
              <div className="row-wrap qb-sessions__filter">
                <input
                  className="field"
                  type="search"
                  value={q}
                  aria-label={`Filter these ${SESSIONS.toLowerCase()}`}
                  placeholder={`Filter ${shown.length} ${shown.length === 1 ? "session" : "sessions"}`}
                  onChange={(e) => setQ(e.target.value)}
                />
              </div>
            )}

            {act.failed && (
              <Banner
                kind="warn"
                title="Wayside Table couldn’t update the session"
                actions={
                  <Button size="sm" onClick={act.retry}>
                    Try again
                  </Button>
                }
              >
                The session is as it was.
              </Banner>
            )}

            {shown.length === 0 ? (
              <p className="muted qb-sessions__say">{EMPTY[active][isGm ? "gm" : "player"]}</p>
            ) : filtered.length === 0 ? (
              <p className="muted qb-sessions__say">
                No sessions match “{q.trim()}”.{" "}
                <button type="button" className="linkish" onClick={() => setQ("")}>
                  Clear the filter
                </button>
              </p>
            ) : (
              <ul className="slist">
                {filtered.map((s) => (
                  <SessionRow
                    key={s.id}
                    session={s}
                    series={series.bySession.get(s.id)?.series ?? null}
                    now={now}
                    isGm={isGm}
                    campaignId={id}
                    routed={routed}
                    busyId={busyId}
                    onAct={onAct}
                    also={active === "upcoming" ? sameDay.get(s.id) : undefined}
                  />
                ))}
              </ul>
            )}

            {rows.length < total && (
              <Button
                size="sm"
                className="qb-sessions__more"
                busy={more.busy}
                onClick={() => more.run()}
              >
                {more.busy ? "Loading…" : `Load more (${rows.length} of ${total})`}
              </Button>
            )}

            {more.failed && (
              <Banner
                kind="warn"
                title="Wayside Table couldn’t load the rest of the list"
                actions={
                  <Button size="sm" onClick={more.retry}>
                    Try again
                  </Button>
                }
              >
                What’s already here is unchanged.
              </Banner>
            )}
          </TabPanel>
        </SectionBoundary>
      )}

      {merging && (
        <MergeNotes
          source={merging}
          targets={mergeTargets}
          onClose={() => setMerging(null)}
          onDone={async () => setMerging(null)}
        />
      )}

      {/* D12's middle tier: it says what moves and what stays. The other
          direction — marking a session as played — needs no question, because
          undoing it is the button on the row it lands on. */}
      <Modal
        open={Boolean(unplaying)}
        onClose={() => setUnplaying(null)}
        title={`Mark ${titleOf(unplaying ?? {}) ?? "this session"} as not played?`}
        actions={
          <>
            <Button onClick={() => setUnplaying(null)}>Keep it played</Button>
            <Button
              variant="primary"
              busy={act.busy}
              onClick={async () => {
                const s = unplaying;
                setUnplaying(null);
                await act.run("uncomplete", s);
              }}
            >
              Mark as not played
            </Button>
          </>
        }
      >
        <p>
          It moves back to Upcoming. Its recap, transcript and notes stay as they are.
        </p>
      </Modal>
    </Doc>
  );
}
