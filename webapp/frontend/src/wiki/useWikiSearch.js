/**
 * useWikiSearch — the wiki's own search box (WIKI-1, "Search the wiki and
 * the rules"), the same debounce-and-abort shape as the app bar's
 * (`shell/AppFrame.jsx`'s `useCampaignSearch`), scoped to `kinds:
 * ["wiki","rule"]` so a session or a person never turns up in a box the
 * drawing draws as the wiki's own.
 *
 * Not shared code with the app bar's hook on purpose: that one also carries
 * D16's transcript switch, which nothing here uses, and the app bar's is
 * private to the shell.
 */

import { useEffect, useState } from "react";
import { searchCampaign } from "../api/search.js";

const DEBOUNCE_MS = 200;
export const WIKI_SEARCH_KINDS = ["wiki", "rule"];
const KINDS = WIKI_SEARCH_KINDS;

export function useWikiSearch(campaignId) {
  const [typed, setTyped] = useState({ id: null, text: "" });
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState({ key: null, items: [], counts: null, total: null, failed: false });

  const value = typed.id === campaignId ? typed.text : "";
  const term = value.trim();
  const asking = Boolean(campaignId) && term.length >= 2;
  const key = asking ? `${attempt}|${term}` : null;
  const answered = key != null && answer.key === key;

  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchCampaign(campaignId, term, { kinds: KINDS, signal: ctrl.signal })
        .then((d) =>
          setAnswer({
            key,
            items: Array.isArray(d?.items) ? d.items : [],
            // How many there are (#1033): more than the list once a kind has
            // passed the ten the box is sent.
            counts: d?.by_kind ?? null,
            total: d?.total ?? null,
            failed: false,
          }),
        )
        .catch((err) => {
          if (err?.name === "AbortError") return;
          // CA-095: the server's "One more letter." is not a failure.
          const short = err?.status === 400 && /one more letter/i.test(err?.message ?? "");
          setAnswer({ key, items: [], counts: null, total: null, failed: !short });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, campaignId, term, key]);

  return {
    value,
    onChange: (text) => setTyped({ id: campaignId, text }),
    results: answered && !answer.failed ? answer.items : [],
    counts: answered && !answer.failed ? answer.counts : null,
    total: answered && !answer.failed ? answer.total : null,
    loading: asking && !answered,
    error: answered && answer.failed,
    onRetry: () => setAttempt((n) => n + 1),
  };
}
