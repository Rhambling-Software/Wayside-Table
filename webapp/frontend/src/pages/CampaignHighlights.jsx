/**
 * CampaignHighlights — a campaign's Highlights (#116).
 *
 * Shows approved quotes (moments excluded — those are session-only) across
 * every session in the campaign, newest first. Open to any campaign member;
 * write access lives on the session detail page (GM only).
 */

import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { fetchCampaign } from "../api/campaigns.js";
import { fetchCampaignQuotes } from "../api/highlights.js";
import { HIGHLIGHTS } from "../vocabulary.js";

function fmtDate(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short", day: "numeric", year: "numeric",
  });
}

export default function CampaignHighlights() {
  const { id: campaignId } = useParams();

  const [campaign, setCampaign] = useState(null);
  const [quotes, setQuotes] = useState([]);
  const [allSpeakers, setAllSpeakers] = useState([]);
  const [speakerFilter, setSpeakerFilter] = useState("");
  // Which query the quotes in hand answer. "Loading" is the comparison against
  // the query being asked now, rather than a flag the fetch effect has to
  // raise on its way past (#182).
  const quotesQuery = `${campaignId}|${speakerFilter}`;
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== quotesQuery;
  const [error, setError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    fetchCampaign(campaignId, { signal })
      .then(setCampaign)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [campaignId]);

  // Re-queries whenever the speaker filter changes (including the initial,
  // unfiltered load). The speaker option list is (re)derived from an
  // unfiltered response only, so picking a speaker never shrinks the list of
  // choices offered.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    fetchCampaignQuotes(campaignId, { speaker: speakerFilter || undefined }, { signal })
      .then((q) => {
        setQuotes(q ?? []);
        if (!speakerFilter) {
          const speakers = [...new Set((q ?? []).map((row) => row.speaker).filter(Boolean))].sort();
          setAllSpeakers(speakers);
        }
        setLoadedFor(quotesQuery);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoadedFor(quotesQuery);
      });
    return () => controller.abort();
  }, [campaignId, speakerFilter, quotesQuery]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4">
        <p className="text-red-400">{error}</p>
        <Link to="/dashboard" className="text-sm text-indigo-400 hover:underline">
          Back to dashboard
        </Link>
      </div>
    );
  }

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to={`/campaigns/${campaignId}`} className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">
            ← {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">{HIGHLIGHTS}</span>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-8">
        <div className="flex items-center justify-between flex-wrap gap-3 mb-6">
          <p className="text-sm text-gray-500 dark:text-gray-500">
            Approved quotes from every session, newest first.
          </p>
          <div className="flex items-center gap-2">
            <label htmlFor="speaker-filter" className="text-xs text-gray-500">Speaker</label>
            <select
              id="speaker-filter"
              value={speakerFilter}
              onChange={(e) => setSpeakerFilter(e.target.value)}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="">All speakers</option>
              {allSpeakers.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>
        </div>

        {quotes.length === 0 ? (
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-8 text-center">
            <p className="text-gray-500 text-sm">No approved quotes yet.</p>
            <p className="text-gray-500 dark:text-gray-600 text-xs mt-2">
              GMs can add quotes from the Highlights panel on each session.
            </p>
          </div>
        ) : (
          <ul className="space-y-4">
            {quotes.map((quote) => (
              <li
                key={quote.id}
                className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5"
              >
                <p className="text-base">
                  “{quote.text}”{quote.speaker && <span className="text-gray-500"> — {quote.speaker}</span>}
                </p>
                <div className="mt-3 flex items-center justify-between text-xs text-gray-500">
                  <Link
                    to={`/sessions/${quote.session_id}`}
                    className="text-indigo-400 hover:text-indigo-300 transition"
                  >
                    {quote.session_title ?? "Session"}
                  </Link>
                  {quote.created_at && <span>{fmtDate(quote.created_at)}</span>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
