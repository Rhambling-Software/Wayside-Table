/**
 * AppFrame — the new shell, around every signed-in page (lane 1, #727).
 *
 * This is the build plan's rollout rule made real (§2): the redesign replaces
 * the app page by page *inside* a new frame, with no feature flags, and main
 * deployable after every PR. From here on nobody sees an old page without the
 * new navigation, and no page is ever missing while its lane is being built.
 *
 *   AppBar        where you are, the search box, the bell, you
 *   LiveBar       only when a session is in progress (SH-6)
 *   Book          the Contents rail, and the page in the <main>
 *   Footer        the version, and the doors that are nowhere else
 *   ContentsSheet the same Contents on a phone, with the account menu in it
 *
 * **What is not in the frame, and why.** The base type rules are scoped to
 * `.qb` (`src/ui/base.css`) so that the pages not yet rebuilt keep their own
 * look until their lane replaces them — and every one of those pages renders
 * inside this component now. So `.qb` goes on each chrome piece and never on
 * anything the page is inside; `AppShell` dropped it for the same reason. The
 * Outlet sits in a plain `div` carrying the Tailwind colours the layout div it
 * replaced used to carry, so an old page is the same colour inside the frame
 * as it was outside it.
 *
 * **Everything the frame asks the server for is optional.** The campaign list,
 * the attention count, the notifications, the version, the live session: a
 * failure on any of them means that piece is simply not drawn. A frame is on
 * every screen, so a banner in it is a banner on every screen, and three of
 * these endpoints do not exist until their own PR lands. The one exception is
 * the notifications *panel*, which says it did not load — because by then
 * somebody has asked.
 */

import { useMicRecording } from "../pages/session/useMicRecording.js";
import { holdsAudio, useRecorderStatus } from "../pages/session/recorderContext.js";
import { RecClock } from "../pages/session/RecWord.jsx";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";
import {
  AccountMenu,
  AppBar,
  AppShell,
  Bell,
  Book,
  Contents,
  ContentsSheet,
  Footer,
  LiveBar,
  Search,
  SkipLink,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { useTheme } from "../hooks/useTheme.jsx";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { useActiveCampaignId, useActiveSession, useActiveSheet } from "../components/CampaignContext.jsx";
import {
  changesCampaignList,
  countLoreProposals,
  fetchCampaignLive,
  fetchCampaigns,
  fetchLoreSuggestions,
  fetchRelationshipProposals,
} from "../api/campaigns.js";
import { onApiWrite } from "../api/client.js";
import { StatusBanners } from "./StatusBanners.jsx";
import { changesAttention, fetchAttention } from "../api/users.js";
import { fetchMeta } from "../api/meta.js";
import { fetchMyPlan } from "../api/plan.js";
import { signOutAndLeave } from "../api/auth.js";
import { changesTalk, fetchTalkCounts, onTalkRead } from "../api/discussions.js";
import { changesSafetyWaiting } from "../api/safety.js";
import { searchCampaign } from "../api/search.js";
import { searchPagePath } from "../utils/searchPage.js";
import { useRulePeek } from "../components/rulePeek/useRulePeek.jsx";
import {
  fetchNotifications,
  fetchUnreadCount,
  markAllRead,
  markRead,
} from "../api/notifications.js";
import {
  PROFILE_SUB,
  SECTION_ALIASES,
  SECTION_FOR_PATH,
  titleFor,
  useShellPlace,
} from "./useContents.js";
import { useSectionInView } from "./useSectionInView.js";
import { hms, usePoll, useSeconds } from "./usePoll.js";
import { useChromeLinks } from "./useChromeLinks.js";
import { useRouteFocus } from "./useRouteFocus.js";
import { useScrollRestoration } from "./useScrollRestoration.js";
import { ACCESSIBILITY, HELP, PLAN_AND_BILLING, PROFILE, sessionLabel } from "../vocabulary.js";
// The same doors the public pages' footer carries (lane 2, #728); one copy, so
// the two footers cannot drift apart.
import { PUBLIC_LINKS } from "./publicLinks.js";
import "./AppFrame.css";

/**
 * The server's twenty-five notification kinds (#655, D96; lane 7's five, lane
 * 9's two, lane 10's five) against the
 * kinds the kit's bell draws (`NOTE_ICON`). `AppFrame.test.jsx` holds the
 * server's list and fails when a kind has no entry here.
 *
 * The two vocabularies are different on purpose — one is "what happened", the
 * other is "which icon" — but until this map existed the frame handed the
 * server's words straight to a component that drops a kind it does not know,
 * so every real notification vanished from the list while the badge, which is
 * the server's own count, went on counting them: "2 unread" over "Nothing
 * needs you". The journeys' J2 found it (#726).
 *
 * A kind that is not here still drops, which is the rule worth keeping: a
 * server that learns a fourteenth shows nothing rather than a wrong icon.
 */
export const NOTE_KIND = {
  session_scheduled: "session",
  session_confirmed: "session",
  session_cancelled: "session",
  calendar_invite: "session",
  vote_opened: "vote",
  rsvp_requested: "rsvp",
  transcript_ready: "transcript",
  // A recording that could not be transcribed (D96): the GMs' news, and the
  // same subject as the one above, so the same icon.
  transcript_failed: "transcript",
  // A room recording waiting for its GM to name the voices (#1541).
  voices_to_name: "transcript",
  summary_ready: "transcript",
  wiki_suggestions: "suggestions",
  member_joined: "members",
  ownership_offer: "owner",
  ownership_answered: "owner",
  // The server's own owner (D68, D141), and a campaign an administrator
  // handed on (API-015): both are news about who owns something.
  server_ownership_offer: "owner",
  campaign_handed_on: "owner",
  // Discussions (lane 7, #733). A new thread and a question put to you are
  // both "somebody wants a word"; a reply, and a thread widened to let you in,
  // are the conversation going on; a verdict is news about the story.
  thread_started: "question",
  thread_reply: "reply",
  thread_widened: "reply",
  rumour_decided: "rumour",
  // Table rules & safety (#121): the GM's, and never more than "something is
  // waiting" — the row carries no words from what was sent.
  safety_waiting: "safety",
  // Lane 10 (#736). The last reminder before a session, and the GM's two
  // warnings that used to go to the whole table's channel (D151).
  session_reminder: "session",
  session_at_risk: "rsvp",
  audio_deletion_pending: "transcript",
  // The star-and-wish ask (D161) is never a bell row (Home asks), but it is
  // a server kind, and the bell covers every server kind: should one ever
  // reach the list it reads as session news rather than vanishing.
  feedback_requested: "session",
  // The GM took a reveal back down (O10, lane 10 PR 4b) — news about a
  // session, for its other GMs.
  reveal_taken_back: "session",
  // A handout shown to them (lane 8 PR 5, D61): wiki news, the same icon as
  // a suggestion waiting to be reviewed.
  handout_shown: "suggestions",
  // "Level 4 is waiting for Tam Ridley" (D255, #1007): a milestone campaign's
  // GM said so, and the character's player is told.
  level_waiting: "level",
  // "Dana invited you to The Salt Chapel." (#125): about people, and the row
  // has no campaign of its own, the invitee not being a member yet.
  campaign_invitation: "members",
  // A scheduled backup failed (#1602): the administrators' news.
  backup_failed: "backup",
  // How an erasure of somebody's recordings ended (#1582).
  erasure_finished: "members",
  erasure_incomplete: "members",
  // A time vote came to its closing time with nobody free (D405).
  vote_undecided: "vote",
};
/** Which of a campaign's nine settings sections an address is, if it is one. */
const SETTINGS_PATH = /^\/campaigns\/[^/]+\/settings\/([^/]+)$/;
/** Which of Admin's sections an address is, if it is one (lane 9 page 4a). */
const ADMIN_PATH = /^\/admin\/([^/]+)$/;
/** The page's `<main>`, which the skip link names. One frame, so one id. */
const MAIN_ID = "main";
const UNREAD_EVERY = 60_000;
/** How many rows the bell brings back, and how many "Show older" adds. */
const NOTES_PAGE = 20;
const LIVE_EVERY = 30_000;
const SEARCH_DEBOUNCE = 250;
/** Ten of each of the four kinds: the server's default of twenty would cut
 *  the wiki and the rules off behind two full kinds before them (#1033). */
const PANEL_LIMIT = 40;

/* ── The things the frame knows ───────────────────────────────────────────── */

/**
 * The campaign list, read again on every navigation and after every write
 * that can change it (B11).
 *
 * It used to be read once per app load, because the frame outlives every
 * navigation — and so a campaign made, joined, left or renamed in this tab was
 * missing from the Contents, or wrong in it, until a reload. Reading it per
 * page costs little: the shared client answers an identical GET from its
 * 15-second cache and de-dupes it against the page's own call, and any
 * successful write empties that cache first (`api/client.js`), so the read
 * after a create is a real one. A write that changes the list *without* a
 * navigation — a rename in Settings, stepping down on Members, restoring from
 * Home — is heard through `onApiWrite`, filtered to the writes that can
 * matter (`changesCampaignList`).
 *
 * The old list stays on screen while the new one is asked for, so the rail
 * never blinks empty between pages; a failure keeps it too, and is never a
 * banner.
 */
function useCampaigns(pathname) {
  const [campaigns, setCampaigns] = useState([]);
  const [writes, setWrites] = useState(0);

  useEffect(
    () =>
      onApiWrite(({ path }) => {
        if (changesCampaignList(path)) setWrites((n) => n + 1);
      }),
    [],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => setCampaigns(Array.isArray(list) ? list : []))
      .catch(() => {});
    return () => ctrl.abort();
  }, [pathname, writes]);
  return campaigns;
}

/**
 * How many things are waiting on you, for the count beside "Needs you".
 *
 * Read on every navigation and after every write that can answer one of them
 * (R1-1) — the same two triggers as the campaign list above, for the same
 * reason. It used to be read once per app load, so somebody who voted saw the
 * count stay put however many pages they walked through, and only a reload
 * brought it down. A write that answers an item is heard through `onApiWrite`
 * (`changesAttention`, and `changesCampaignList` for leaving or archiving a
 * campaign); the navigation read is what makes arriving on Home current.
 */
function useNeedsCount(pathname) {
  const [needs, setNeeds] = useState(null);
  const [writes, setWrites] = useState(0);

  useEffect(
    () =>
      onApiWrite(({ path }) => {
        if (changesAttention(path) || changesCampaignList(path)) setWrites((n) => n + 1);
      }),
    [],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    fetchAttention({ signal: ctrl.signal })
      .then((d) => setNeeds(Array.isArray(d?.items) ? d.items.length || null : null))
      .catch(() => {});
    return () => ctrl.abort();
  }, [pathname, writes]);
  return needs;
}

/**
 * The campaign's Talk counts (lane 7, #733): how many threads have something
 * new for this reader — Discussions' count in the Contents (IS-157) — and, for
 * a GM, how many things wait in Table rules & safety (IS-212).
 *
 * Read on entering a campaign and on every navigation inside it; after any
 * write to a discussion; when a thread is read (a GET, which `onApiWrite` does
 * not announce — `onTalkRead` does); and when the tab comes back into view.
 * The counts are nudges, not state: a failure draws no number.
 */
function useTalkCounts(campaignId, pathname) {
  const [counts, setCounts] = useState({ id: null, value: null });
  const [bumps, setBumps] = useState(0);

  useEffect(() => {
    const bump = () => setBumps((n) => n + 1);
    const offWrite = onApiWrite(({ path }) => {
      if (changesTalk(path) || changesSafetyWaiting(path)) bump();
    });
    const offRead = onTalkRead(bump);
    const onShow = () => {
      if (document.visibilityState === "visible") bump();
    };
    document.addEventListener("visibilitychange", onShow);
    return () => {
      offWrite();
      offRead();
      document.removeEventListener("visibilitychange", onShow);
    };
  }, []);

  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    fetchTalkCounts(campaignId, {}, { signal: ctrl.signal })
      .then((d) => setCounts({ id: campaignId, value: d ?? null }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId, pathname, bumps]);

  return counts.id === campaignId ? counts.value : null;
}

/**
 * How many Suggested wiki updates wait (WK-005, CA-181), for a GM's Contents:
 * the same three queues the page itself counts (new pages and updates,
 * players' changes, relationships), so the rail and the page's heading agree.
 *
 * Read once per campaign and again after any write to the wiki (`/lore…`,
 * which is where every suggestion is added, merged or discarded) — not on
 * every navigation, since it is three reads. The server has no single count
 * of all three; `talk-counts` carries only Discussions' and the safety
 * queue's. `"failed"` when it could not be read, which the Contents shows as
 * "?" (WK-017) rather than as nothing waiting.
 */
function useWikiWaiting(campaignId) {
  const [state, setState] = useState({ id: null, value: null });
  const [bumps, setBumps] = useState(0);

  useEffect(
    () =>
      onApiWrite(({ path }) => {
        if (/\/lore(\/|$|\?)/.test(path ?? "")) setBumps((n) => n + 1);
      }),
    [],
  );

  useEffect(() => {
    if (!campaignId) return undefined;
    const ctrl = new AbortController();
    const opts = { signal: ctrl.signal };
    Promise.all([
      countLoreProposals(campaignId, opts),
      fetchLoreSuggestions(campaignId, opts),
      fetchRelationshipProposals(campaignId, opts),
    ])
      .then(([p, s, r]) =>
        setState({
          id: campaignId,
          value: (p?.total ?? p?.items?.length ?? 0) + (s?.length ?? 0) + (r?.length ?? 0),
        }),
      )
      .catch((e) => {
        if (e?.name !== "AbortError") setState({ id: campaignId, value: "failed" });
      });
    return () => ctrl.abort();
  }, [campaignId, bumps]);

  return campaignId && state.id === campaignId ? state.value : null;
}

/**
 * Whether this instance bills anybody (#642 phase 1, D49).
 *
 * Asked once per app load, and the only thing the frame does with it is decide
 * whether Plan & billing exists at all — in the account menu, in the Contents
 * sheet's You group, and as a route worth offering. Every instance today
 * answers `{ hosted: false }`, so on every instance today the surface is
 * simply not there; a failure is the same answer, which is the safe one.
 */
function useHostedPlan() {
  const [hosted, setHosted] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    fetchMyPlan({ signal: ctrl.signal })
      .then((d) => setHosted(Boolean(d?.hosted)))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);
  return hosted;
}

/** What this instance is running, for the footer. */
function useVersion() {
  const [version, setVersion] = useState(null);
  useEffect(() => {
    const ctrl = new AbortController();
    fetchMeta({ signal: ctrl.signal })
      .then((d) => setVersion(d?.version ?? null))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);
  return version;
}

/**
 * The bell.
 *
 * The count is polled while the tab is visible; the list is fetched when the
 * panel opens, because it is the only moment anyone wants it. Marking read is
 * optimistic — the row is what the reader just acted on, and waiting for a
 * round trip to grey it out is the sort of lag that gets clicked twice.
 */
function useNotifications() {
  const [unread, setUnread] = useState(0);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  // A 404 is "this instance has not got the feature yet", which is silence, not
  // an error. So is anything else out here: no badge is the honest answer to a
  // question that could not be asked.
  const refreshCount = useCallback(() => {
    fetchUnreadCount()
      .then((d) => setUnread(Number(d?.unread) || 0))
      .catch(() => setUnread(0));
  }, []);
  usePoll(refreshCount, UNREAD_EVERY);

  // The cursor for "Show older" (#1000): the page's `next_before`, null when
  // the server says there is nothing older. `epoch` stamps each fresh open so
  // an older page that lands after a re-open is dropped rather than appended
  // to a list it does not belong to.
  const [next, setNext] = useState(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreFailed, setMoreFailed] = useState(false);
  const epoch = useRef(0);

  const load = useCallback(() => {
    const mine = ++epoch.current;
    setLoading(true);
    setNext(null);
    setLoadingMore(false);
    setMoreFailed(false);
    fetchNotifications({ limit: NOTES_PAGE })
      .then((d) => {
        if (mine !== epoch.current) return;
        setItems(
          Array.isArray(d?.items)
            ? d.items.map((n) => ({ ...n, kind: NOTE_KIND[n.kind] ?? n.kind }))
            : [],
        );
        setNext(d?.next_before ?? null);
        if (d?.unread != null) setUnread(Number(d.unread) || 0);
        setFailed(false);
      })
      .catch(() => {
        if (mine !== epoch.current) return;
        setItems([]);
        setFailed(true);
      })
      .finally(() => {
        if (mine === epoch.current) setLoading(false);
      });
  }, []);

  const loadMore = useCallback(() => {
    if (next == null) return;
    const mine = epoch.current;
    setLoadingMore(true);
    setMoreFailed(false);
    fetchNotifications({ limit: NOTES_PAGE, before: next })
      .then((d) => {
        if (mine !== epoch.current) return;
        const more = Array.isArray(d?.items)
          ? d.items.map((n) => ({ ...n, kind: NOTE_KIND[n.kind] ?? n.kind }))
          : [];
        setItems((list) => {
          const have = new Set(list.map((n) => n.id));
          return [...list, ...more.filter((n) => !have.has(n.id))];
        });
        setNext(d?.next_before ?? null);
      })
      .catch(() => {
        if (mine === epoch.current) setMoreFailed(true);
      })
      .finally(() => {
        if (mine === epoch.current) setLoadingMore(false);
      });
  }, [next]);

  const onRead = useCallback(
    (id) => {
      setItems((list) => list.map((n) => (n.id === id ? { ...n, unread: false } : n)));
      setUnread((n) => Math.max(0, n - 1));
      markRead(id).catch(refreshCount);
    },
    [refreshCount],
  );

  const onMarkAll = useCallback(() => {
    setItems((list) => list.map((n) => ({ ...n, unread: false })));
    setUnread(0);
    markAllRead().catch(refreshCount);
  }, [refreshCount]);

  return {
    unread,
    items,
    loading,
    failed,
    load,
    onRead,
    onMarkAll,
    onMore: next != null ? loadMore : undefined,
    loadingMore,
    moreFailed,
  };
}

/**
 * The search box (SH-9), which exists only inside a campaign.
 *
 * The query is held with the campaign it was typed in, so walking out of one
 * empties the box without an effect having to reach in and do it. Two letters
 * before anything is asked (CA-095), a quarter-second of quiet, and the
 * previous request aborted — a search-as-you-type that does not abort is a
 * race to render the wrong answer.
 */
function useCampaignSearch(campaignId, gm) {
  const [typed, setTyped] = useState({ id: null, text: "" });
  const [deep, setDeep] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState({ key: null, items: [], counts: null, total: null, failed: false });

  const value = typed.id === campaignId ? typed.text : "";
  const term = value.trim();
  const asking = Boolean(campaignId) && term.length >= 2;
  const key = asking ? `${attempt}|${deep ? 1 : 0}|${term}` : null;
  const answered = key != null && answer.key === key;

  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchCampaign(campaignId, term, { transcripts: deep, limit: PANEL_LIMIT, signal: ctrl.signal })
        .then((d) =>
          setAnswer({
            key,
            items: Array.isArray(d?.items) ? d.items : [],
            // How many there are, which the list in hand stops short of once
            // a kind has more than the panel is sent (#1033).
            counts: d?.by_kind ?? null,
            total: d?.total ?? null,
            failed: false,
          }),
        )
        .catch((err) => {
          if (err?.name === "AbortError") return;
          // CA-095: the server's "One more letter." is not a failure, and the
          // component says it itself from the query's length. We only get here
          // if the server's idea of too-short is longer than ours.
          const short = err?.status === 400 && /one more letter/i.test(err?.message ?? "");
          setAnswer({ key, items: [], counts: null, total: null, failed: !short });
        });
    }, SEARCH_DEBOUNCE);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, campaignId, term, deep, key]);

  return {
    value,
    onChange: (text) => setTyped({ id: campaignId, text }),
    results: answered && !answer.failed ? answer.items : [],
    counts: answered && !answer.failed ? answer.counts : null,
    total: answered && !answer.failed ? answer.total : null,
    loading: asking && !answered,
    error: answered && answer.failed,
    onRetry: () => setAttempt((n) => n + 1),
    // D16's switch is the GM's alone: a player has nothing behind it.
    transcripts: gm ? { value: deep, onChange: setDeep } : undefined,
  };
}

/**
 * Whether anything is happening right now (SH-6, IS-306).
 *
 * Polled while the tab is visible, and never inside Table mode — that screen is
 * the live session, and a bar telling you to go to the table you are sitting at
 * is furniture. The answer is held with the campaign it was asked about so that
 * walking into another campaign never shows the last one's session for a beat.
 */
function useLiveSession(campaignId, on) {
  const [state, setState] = useState({ id: null, data: null });

  const refresh = useCallback(() => {
    if (!campaignId) return;
    fetchCampaignLive(campaignId)
      .then((d) => setState({ id: campaignId, data: d }))
      .catch(() => setState({ id: campaignId, data: null }));
  }, [campaignId]);

  usePoll(refresh, LIVE_EVERY, { on: on && Boolean(campaignId) });

  return state.id === campaignId ? state.data : null;
}

/* ── The live bar's words ─────────────────────────────────────────────────── */

/** The clock, its own component so that one second does not re-render a page. */
function LiveClock({ since }) {
  const now = useSeconds();
  return hms(now * 1000 - Date.parse(since));
}

const clock = (at) => new Date(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });

function minutesAgo(at) {
  const n = Math.max(1, Math.round((Date.now() - Date.parse(at)) / 60_000));
  return n === 1 ? "1 minute" : `${n} minutes`;
}

/** This device's recorder, while its panel is not on screen; null when there is nothing to say. */
function deviceBar({ sessionId, label, status, since, watched, stopped, muted, problem }) {
  const active = status === "recording" || status === "stopping";
  if (watched || !(active || stopped)) return null;
  const props = {
    session: label,
    action: { label: "Open the recording", href: `/sessions/${sessionId}#recording`, icon: "record" },
  };
  // Stopped comes first: from another device, it stopped with something to read about it (#1728).
  if (stopped) return { ...props, state: "mic-stopped" };
  if (problem) return { ...props, state: status === "recording" ? "mic-failing" : "mic-unsent" };
  if (status === "stopping") return { ...props, state: "mic-sending" };
  if (muted) return { ...props, state: "mic-muted" };
  return {
    ...props,
    state: "mic",
    since: <RecClock since={since} />,
    action: { ...props.action, label: "Back to the recording" },
  };
}

/**
 * The three states, each saying its own words and none of them leaning on the
 * bar's colour: whether a session is in progress and whether the bot is
 * recording are independent facts (IS-306).
 */
function liveBar(live, mic = false) {
  const session = live?.session;
  if (!session) return null;
  const state = live?.recording?.state ?? "none";
  const props = {
    // "Session 14" (D86): the live bar is one of the tight places.
    session: sessionLabel(session),
    action: { label: "Back to the table", href: `/sessions/${session.id}/table` },
  };
  if (state === "recording") {
    return {
      ...props,
      state: "recording",
      since: live.recording.since ? <LiveClock since={live.recording.since} /> : undefined,
    };
  }
  if (state === "stale") {
    return {
      ...props,
      state: "stale",
      meta: live.recording.last_heard_at
        ? `Last heard from the bot ${minutesAgo(live.recording.last_heard_at)} ago`
        : "Quest Board hasn’t heard from the bot in a while",
    };
  }
  if (mic) {
    // A microphone is recording this session (#1541): the bot isn't, and needn't.
    return { ...props, state: "mic" };
  }
  return {
    ...props,
    state: "playing",
    meta: session.started_at
      ? `In progress since ${clock(session.started_at)}. Start the bot from the table`
      : "In progress. Start the bot from the table",
  };
}

/* ── The frame ────────────────────────────────────────────────────────────── */

export default function AppFrame() {
  const { pathname, hash, key } = useLocation();
  const navigate = useNavigate();
  const { user } = useAuth();
  const { mode, setMode } = useTheme();
  const campaignId = useActiveCampaignId();
  // The session a session page declared (#760): what the crumb and the
  // Contents name it by. Null everywhere else.
  const activeSession = useActiveSession();
  // The character sheet a sheet page declared (lane 11 PR 9): its pages hang
  // under the wiki group in the Contents, and it is a step of the crumb.
  const activeSheet = useActiveSheet();
  const campaigns = useCampaigns(pathname);
  const needs = useNeedsCount(pathname);
  const talk = useTalkCounts(campaignId, pathname);
  const version = useVersion();
  const hosted = useHostedPlan();

  const [sheet, setSheet] = useState(false);
  // The bar has three popovers and only one of them may be open at a time, so
  // the frame is what says which. (Search owns its own: its panel is opened by
  // typing, not by a press.)
  const [popover, setPopover] = useState(null);
  const closePopover = useCallback(() => setPopover(null), []);
  const shellRef = useRef(null);
  // The page's region: where the skip link lands, and where focus goes after
  // a change of page (#780, `IS-292`, `IS-296`).
  const mainRef = useRef(null);
  // The element that scrolls: `.book__scroll`, which holds the `<main>` and
  // the footer after it (#1020). Position is its; focus is `mainRef`'s.
  const scrollRef = useRef(null);
  // Before `useRouteFocus`: `.book__scroll` is back where a new page wants it
  // — the top, or a fragment's target — before focus moves onto the same
  // target, so the two land together rather than fighting over it (#796).
  useScrollRestoration(scrollRef, pathname, hash);
  // `arrived`: the frame was mounted by a navigation from another frame —
  // Leave in Table mode, which is a frame of its own (lane 5) — rather than
  // by the document loading, so its first page is an arrival too (#780).
  useRouteFocus(mainRef, pathname, hash, { arrived: key !== "default" });

  /**
   * Following a door in the chrome closes whatever it was opened from.
   *
   * Every row in the Contents sheet is a link, and the sheet is the *only* way
   * to reach one on a phone — so without this, going somewhere leaves the
   * whole screen covered by the thing used to get there. `ContentsSheet`
   * cannot do it itself: `/design` draws it with no router at all, so it has
   * no idea a navigation happened. The frame does, because it is the frame
   * that hands the click to the router. Found by J0b (#727).
   */
  const go = useCallback(
    (to) => {
      setSheet(false);
      setPopover(null);
      navigate(to);
    },
    [navigate],
  );
  useChromeLinks(shellRef, go);

  const campaign = useMemo(
    () => campaigns.find((c) => c.id === campaignId) ?? null,
    [campaigns, campaignId],
  );
  const gm = campaign?.my_role === "gm";
  const wikiWaiting = useWikiWaiting(gm ? campaignId : null);

  // Profile's sections, and a session page's (#730) — the ones that page
  // declared, since they differ by the session's state. Anything else has
  // none, and an empty list means the hook does nothing at all.
  const sessionSections = activeSession?.sections;
  const sectionIds = useMemo(() => {
    if (pathname === "/profile") return PROFILE_SUB.map((s) => s.id);
    if (
      sessionSections?.length &&
      (pathname === `/sessions/${activeSession.id}` || pathname === `/sessions/${activeSession.id}/prep`)
    ) {
      return sessionSections.map((s) => s.id);
    }
    return [];
  }, [pathname, sessionSections, activeSession?.id]);
  const fragment = hash.replace(/^#/, "");
  const inView = useSectionInView(sectionIds, SECTION_ALIASES[fragment] ?? fragment);
  // A settings section is a page, not a place on one (`IS-310`), so which one
  // you are in is a fact about the address and never about a scroll position.
  const settingsSection = SETTINGS_PATH.exec(pathname)?.[1] ?? null;
  const adminSectionId = ADMIN_PATH.exec(pathname)?.[1] ?? null;
  // A page that is one of those sections says which without being scrolled.
  const section = settingsSection ?? adminSectionId ?? SECTION_FOR_PATH[pathname] ?? inView;

  const { contents, bar } = useShellPlace({
    pathname,
    user,
    campaigns,
    campaign,
    campaignId,
    needs,
    billing: hosted,
    section,
    session: activeSession,
    sheet: activeSheet,
    talk,
    wikiWaiting,
  });
  // The tab's title, set once here on every navigation rather than by each
  // page (#796, WCAG 2.4.2) — the same crumb the bar already computed, read
  // the other way round (`titleFor`).
  useDocumentTitle(titleFor(bar.crumb));
  const notes = useNotifications();
  const search = useCampaignSearch(campaignId, gm);
  const rulePeek = useRulePeek(campaignId);
  // Never inside Table mode (IS-309), which is a frame of its own now (D111)
  // and so never renders in this one.
  const live = useLiveSession(campaignId, true);
  // The bot is not recording an in-progress session, but a microphone may be (#1541); only the GM can ask.
  const botQuiet = Boolean(live?.session) && (live?.recording?.state ?? "none") === "none";
  const micOn = useMicRecording(live?.session?.id, gm && botQuiet);
  // This device's own recorder outlives its page (#1726), so when its panel is
  // not on screen the bar is about it, whichever campaign is open.
  const recorder = useRecorderStatus();
  const liveProps = deviceBar(recorder) ?? liveBar(live, micOn);

  const name = user?.effective_display_name ?? user?.display_name ?? "You";
  const me = useMemo(
    () => ({
      name,
      // A person's own pronouns, where #653 asks for them; absent until the
      // profile carries them.
      pronouns: user?.pronouns || undefined,
      initial: name.trim().charAt(0).toUpperCase() || "?",
      // The GM mark is about this person, not about this campaign: they run one
      // somewhere.
      gm: campaigns.some((c) => c.my_role === "gm"),
    }),
    [name, user?.pronouns, campaigns],
  );

  const accountItems = useMemo(() => {
    const rows = [{ label: PROFILE, icon: "members", href: "/profile" }];
    // Only where there is something to pay (D49). `AccountMenu`'s own
    // `billing` prop is not used: its row goes to `/billing`, and the page is
    // at `/profile/plan` — and the same list has to serve the phone's Contents
    // sheet, which has no `billing` prop at all.
    if (hosted) rows.push({ label: PLAN_AND_BILLING, icon: "owner", href: "/profile/plan" });
    rows.push({ label: HELP, icon: "help", href: "/help" });
    rows.push({ label: ACCESSIBILITY, icon: "view-as", href: "/accessibility" });
    if (user?.is_admin) rows.push({ label: "Admin", icon: "settings", href: "/admin" });
    return rows;
  }, [user?.is_admin, hosted]);

  // The phone sheet has no identity disc of its own, so it draws the account
  // rows as its last group (SH-4) *alongside* whatever `contents.groups`
  // already holds — and on Home, Admin's own "This instance" group is one of
  // those (lane 9 page 4a). Both name a link "Admin" to the same address, and
  // on a phone they land in the one `nav` together, which is what made
  // `accountRow(you, "Admin")` resolve twice (#866). The desktop identity
  // disc's dropdown is a landmark of its own — untouched, and still built
  // from the unfiltered `accountItems` above — so this only ever changes what
  // the sheet draws.
  const sheetAccountItems = useMemo(() => {
    if (contents.groups?.some((g) => g.label === "This instance")) {
      return accountItems.filter((item) => item.label !== "Admin");
    }
    return accountItems;
  }, [accountItems, contents.groups]);

  const theme = useMemo(() => ({ value: mode, onChange: setMode }), [mode, setMode]);

  // A POST, then a real navigation, not a route: the server ends the session
  // and says where you land (#1163; a GET could be followed by any link).
  // Only a success leaves the page; a failure keeps you here, signed in, and
  // says so rather than looking signed out over a live session.
  const [signOutFailed, setSignOutFailed] = useState(false);
  // Signing out ends a recording on this device and loses what it hasn't sent
  // (#1726), so it waits: the page it was asked on says what for.
  const [signOutHeldAt, setSignOutHeldAt] = useState(null);
  const recording = holdsAudio(recorder);
  const signOut = useCallback(async () => {
    setSignOutFailed(false);
    if (recording) {
      setSignOutHeldAt(pathname);
      return;
    }
    try {
      await signOutAndLeave();
    } catch {
      setSignOutFailed(true);
    }
  }, [recording, pathname]);

  const meta = contents.metaLines?.length ? (
    contents.metaLines.map((line, i) => (
      <Fragment key={line}>
        {i > 0 && <br />}
        {line}
      </Fragment>
    ))
  ) : null;

  const loadNotes = notes.load;
  const openBell = useCallback(() => {
    setPopover("bell");
    loadNotes();
  }, [loadNotes]);

  // The page behind the panel (#1033): three of a kind here, then "All 14 in
  // Wiki" and "See all" go to it, and so does Enter in the box. The GM's
  // transcript switch goes with them, so the page lists what the panel
  // counted.
  const deep = Boolean(search.transcripts?.value);
  const searchPage = (kind) =>
    searchPagePath(campaignId, search.value, { kinds: kind ? [kind] : undefined, transcripts: deep });
  const searchBox = campaignId ? (
    <Search
      {...search}
      campaign={campaign?.name}
      // A rule has no page of its own, so it opens in place; everything else
      // is somewhere to go.
      onOpen={(r, from) => rulePeek.open(r, from) || (r.href && navigate(r.href))}
      groupHref={searchPage}
      seeAllHref={searchPage()}
      onSubmit={() => go(searchPage())}
    >
      {rulePeek.dialog}
    </Search>
  ) : null;

  return (
    <AppShell className="qb-frame" ref={shellRef}>
      {/* First in the document, so it is the first Tab on every page (SH-7,
          `IS-292`): past the bar and the Contents in one keystroke. */}
      <SkipLink className="qb" target={MAIN_ID} />
      <AppBar
        className="qb"
        brandHref="/dashboard"
        crumb={bar.crumb}
        title={bar.title}
        sub={bar.sub}
        search={searchBox}
        bell={
          <Bell
            items={notes.items}
            unread={notes.unread}
            open={popover === "bell"}
            onOpen={openBell}
            onClose={closePopover}
            onRead={notes.onRead}
            onMarkAll={notes.onMarkAll}
            loading={notes.loading}
            error={notes.failed}
            onRetry={notes.load}
            onMore={notes.onMore}
            moreBusy={notes.loadingMore}
            moreError={notes.moreFailed}
          />
        }
        me={
          <AccountMenu
            me={me}
            items={accountItems}
            theme={theme}
            onSignOut={signOut}
            open={popover === "me"}
            onOpen={() => setPopover("me")}
            onClose={closePopover}
          />
        }
        onContents={() => setSheet(true)}
        contentsOpen={sheet}
      />

      {liveProps && <LiveBar className="qb" {...liveProps} />}
      <StatusBanners
        className="qb qb-statusbanners"
        pathname={pathname}
        liveSessionId={live?.session?.id}
      />

      <Book
        mainId={MAIN_ID}
        mainRef={mainRef}
        scrollRef={scrollRef}
        /* The same six doors the public pages carry, from the same array
           (`publicLinks.js`): the version, the project, Help, Accessibility,
           Privacy and Licences & notices. Signed in or out, the accessibility
           statement and the privacy policy are the same pages, and the footer
           is the only door either of them has.

           At the bottom of the page, at every width (#1020): after the
           `<main>` and inside the scroller, so it is reached by scrolling to
           the end rather than taking the screen's lines for good, and is a
           top-level `contentinfo` with the page's landmark holding only the
           page. It sits under the page's column only — the Contents rail
           beside it keeps the window's whole height. */
        foot={<Footer className="qb" version={version} links={PUBLIC_LINKS} />}
        rail={
          <Contents
            className="qb"
            title={contents.title}
            meta={meta}
            groups={contents.groups}
            back={contents.back}
          />
        }
      >
        {/* Never `.qb`: the pages inside this are the ones still written
            against their own type rules, and they keep the background the
            layout div this replaced used to give them. */}
        <div className="qb-legacy flex flex-col bg-white text-gray-900 dark:bg-gray-950 dark:text-white">
          <Outlet />
        </div>
      </Book>

      {signOutFailed && (
        <p
          role="alert"
          className="qb fixed bottom-4 left-1/2 z-50 -translate-x-1/2 rounded-md bg-red-700 px-4 py-2 text-sm text-white shadow-lg"
        >
          Quest Board couldn’t sign you out. Try again.
        </p>
      )}

      {recording && signOutHeldAt === pathname && (
        <p
          role="alert"
          className="qb fixed bottom-4 left-1/2 z-50 -translate-x-1/2 rounded-md bg-red-700 px-4 py-2 text-sm text-white shadow-lg"
        >
          {recorder.status === "stopping"
            ? `This device is still sending the recording of ${recorder.label ?? "a session"}. Sign out when it’s done.`
            : `This device is recording ${recorder.label ?? "a session"}. Stop the recording before you sign out.`}
        </p>
      )}

      <ContentsSheet
        className="qb"
        open={sheet}
        onClose={() => setSheet(false)}
        title={contents.title}
        groups={contents.groups}
        back={contents.back}
        // The phone bar has no identity disc, so the sheet carries the account
        // menu instead (SH-4). The desktop rail deliberately has no "You" group
        // at all: the disc is two inches away on every page.
        you={{ ...me, items: sheetAccountItems, theme, onSignOut: signOut }}
      />
    </AppShell>
  );
}
