/**
 * SessionTable — the players' view of what the GM has revealed (#245).
 *
 * The mirror of SessionShelf: where the shelf is the GM's private board, this
 * shows *only* what has been explicitly revealed, and only its player-safe
 * layer. It is readable by any campaign member (the backend enforces that), so
 * players can keep it open on a second screen or a tablet at the table.
 *
 * Newest reveal first, so the thing just shown is at the top. Polls rather than
 * streams: a reveal is a deliberate, low-frequency act, and a short poll keeps
 * this page free of any socket/session plumbing.
 *
 * A poll that fails still keeps the last good list on screen — replacing the
 * table's reference with an error mid-scene would be worse than a stale one —
 * but it says so now (#377). Silently frozen is the failure mode this page is
 * most prone to: the list looks exactly the same whether the GM has revealed
 * nothing for ten minutes or the page stopped being able to ask.
 *
 * The "previously on" strip is the same ColdOpenPanel the GM's shelf mounts
 * (#388) — one component, one endpoint, one narrowing done server-side. It
 * used to exist only on the shelf, so the recap of last session was the one
 * piece of catch-up the players could not reach.
 *
 * The session itself is fetched once, for its campaign id: this route carries
 * only a session id, and the nav bar's campaign links need a declaration from
 * the page to appear at all (#378).
 */

import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { fetchSessionReveals } from "../api/shelf.js";
import { fetchSession } from "../api/sessions.js";
import ColdOpenPanel from "../components/ColdOpenPanel.jsx";
import { useDeclareCampaign } from "../components/CampaignContext.jsx";
import { FlagConcern } from "./safety/FlagConcern.jsx";
import { sessionLabel } from "../vocabulary.js";

const POLL_MS = 8000;

function revealedAtLabel(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString();
}

export default function SessionTable({ framed = false }) {
  const { id: sessionId } = useParams();
  const [reveals, setReveals] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  // True while polls are failing after a good first load. The list stays; only
  // its freshness is in doubt, so this is a header indicator rather than an
  // error in place of the content (#377).
  const [stale, setStale] = useState(false);
  // Only ever read for `campaign_id` and the session's number, both for the
  // frame rather than for this page. A failure here is deliberately quiet:
  // nothing on this page renders from it, and the two things that do fetch —
  // the reveal list and the recap strip — each report their own failure. The
  // visible cost of a miss is the nav bar's campaign links, not this page.
  const [campaignId, setCampaignId] = useState(null);
  // …and for its number, which the frame's crumb names it by (#760).
  const [named, setNamed] = useState(null);

  useEffect(() => {
    let aborted = false;
    fetchSession(sessionId)
      .then((s) => {
        if (aborted) return;
        setCampaignId(s?.campaign_id ?? null);
        setNamed(s ?? null);
      })
      .catch(() => {});
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  useDeclareCampaign(campaignId, named);

  const load = useCallback(
    ({ initial = false } = {}) =>
      fetchSessionReveals(sessionId)
        .then((data) => {
          setReveals(Array.isArray(data) ? data : []);
          setError(null);
          setStale(false);
        })
        // The last good list stays on screen rather than being replaced by an
        // error mid-scene — but the page stops pretending it is current.
        .catch((e) => {
          if (initial) setError(e.message);
          else setStale(true);
        })
        .finally(() => {
          if (initial) setLoading(false);
        }),
    [sessionId],
  );

  useEffect(() => {
    load({ initial: true });
  }, [load]);

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") load();
    };
    const tick = setInterval(load, POLL_MS);
    window.addEventListener("focus", load);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(tick);
      window.removeEventListener("focus", load);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  // Inside Table mode's frame (D111, lane 5) the bar is the frame's — it names
  // the session and has Leave — and so is the one `<main>`. Until PR 6 redraws
  // this face, only the connection line is kept from the page's own header.
  const Body = framed ? "div" : "main";
  if (framed) {
    return (
      <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
        {stale && (
          <p role="status" className="px-6 pt-4 text-xs text-amber-600 dark:text-amber-400">
            Connection lost, retrying…
          </p>
        )}
        <ColdOpenPanel sessionId={sessionId} collapsible />
        {list()}
        {/* IS-205 in Table mode (D115, lane 7): "Flag something quietly", at
            the foot as drawn, about this session. The face is still today's
            page; this is added to it, not a redraw of it. */}
        {campaignId && (
          <div className="qb qb-flag-table">
            <FlagConcern
              campaignId={campaignId}
              session={{ id: sessionId, label: sessionLabel(named) }}
              label="Flag something quietly"
              block
            />
          </div>
        )}
      </div>
    );
  }

  function list() {
    return (
      <Body className="mx-auto max-w-3xl px-4 py-6">
        {loading && <p className="text-sm text-gray-500">Loading…</p>}
        {error && (
          <p className="mb-4 rounded-lg border border-red-800 bg-red-900/40 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}

        {!loading && !error && reveals.length === 0 && (
          <p className="text-sm text-gray-500 dark:text-gray-600">
            Nothing has been shown to the table yet. Anything your GM reveals this
            session will appear here.
          </p>
        )}

        <ul className="space-y-4">
          {reveals.map((reveal) => (
            <li
              key={reveal.id}
              className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/60 px-5 py-4"
            >
              <div className="flex items-baseline justify-between gap-3">
                <h2 className="text-base font-semibold text-gray-900 dark:text-white">
                  {reveal.title}
                </h2>
                <span className="shrink-0 text-[11px] text-gray-500 dark:text-gray-400">
                  {revealedAtLabel(reveal.revealed_at)}
                </span>
              </div>
              <p className="mt-2 whitespace-pre-wrap break-words text-sm text-gray-700 dark:text-gray-300">
                {reveal.player_text}
              </p>
            </li>
          ))}
        </ul>
      </Body>
    );
  }

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="flex items-center justify-between gap-4 border-b border-gray-200 dark:border-gray-800 px-6 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <Link
            to={`/sessions/${sessionId}`}
            className="truncate text-sm text-gray-500 transition hover:text-gray-900 dark:hover:text-white"
          >
            ← Session
          </Link>
          <span className="shrink-0 text-gray-400 dark:text-gray-700">/</span>
          <h1 className="shrink-0 text-sm font-semibold">At the table</h1>
        </div>
        {stale && (
          <p
            role="status"
            className="shrink-0 text-xs text-amber-600 dark:text-amber-400"
          >
            Connection lost, retrying…
          </p>
        )}
      </header>

      {/* Folds away rather than dismissing: a player who puts the recap aside
          before the game should be able to get it back during it. */}
      <ColdOpenPanel sessionId={sessionId} collapsible />

      {list()}
    </div>
  );
}
