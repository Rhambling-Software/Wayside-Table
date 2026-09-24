/**
 * TitleSuggestions — thematic session-title chips for the new-session form
 * (#23).
 *
 * Suggestions are read from a stored value (instant, no LLM wait) via
 * `fetchSessionTitleSuggestions`. A GM can additionally trigger background
 * regeneration; since the result isn't immediate, we surface a "check back"
 * hint rather than spinning, and offer a manual refresh instead of a
 * fragile timer.
 *
 * Renders nothing for a non-GM member when there are no suggestions, so the
 * title field behaves exactly as it did before this feature existed. A read
 * that *failed* is not that case and says so with a retry (#377): the helper
 * quietly vanishing was indistinguishable from a campaign that has never had
 * any titles generated.
 */

import { useCallback, useEffect, useState } from "react";
import { fetchSessionTitleSuggestions, regenerateSessionTitleSuggestions } from "../api/campaigns.js";
import InlineError from "./InlineError.jsx";

export default function TitleSuggestions({ campaignId, isGm, onSelect }) {
  const [suggestions, setSuggestions] = useState([]);
  const [regenerating, setRegenerating] = useState(false);
  const [regenerateHint, setRegenerateHint] = useState(null);
  // A failed read used to empty the list, which for a non-GM removed the whole
  // component and for a GM left a bare "Regenerate" — in both cases identical
  // to a campaign that has no suggestions stored yet (#377).
  const [loadError, setLoadError] = useState(null);

  const load = useCallback(
    (signal) =>
      fetchSessionTitleSuggestions(campaignId, signal ? { signal } : {})
        .then((data) => {
          setSuggestions(data?.suggestions ?? []);
          setLoadError(null);
        })
        .catch((e) => {
          if (e.name !== "AbortError") setLoadError(e.message);
        }),
    [campaignId],
  );

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const handleRegenerate = async () => {
    setRegenerating(true);
    setRegenerateHint(null);
    try {
      await regenerateSessionTitleSuggestions(campaignId);
      setRegenerateHint("Generating… check back in a moment.");
    } catch (e) {
      setRegenerateHint(e.message);
    } finally {
      setRegenerating(false);
    }
  };

  const handleRefresh = () => {
    load();
    setRegenerateHint(null);
  };

  if (!isGm && suggestions.length === 0 && !loadError) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {suggestions.map((s, idx) => (
        <button
          key={idx}
          type="button"
          title={s.description || undefined}
          onClick={() => onSelect(s.title)}
          className="rounded-full bg-indigo-600/10 text-indigo-600 dark:text-indigo-400 border border-indigo-500/30 px-2 py-0.5 text-xs hover:bg-indigo-600/20 transition"
        >
          {s.title}
        </button>
      ))}
      {loadError && (
        <InlineError
          message="Couldn't load title suggestions."
          onRetry={() => load()}
        />
      )}
      {isGm && (
        <span className="flex flex-wrap items-center gap-1.5 text-xs text-gray-500">
          <button
            type="button"
            onClick={handleRegenerate}
            disabled={regenerating}
            className="text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition disabled:opacity-50"
          >
            {regenerating ? "Requesting…" : "↻ Regenerate"}
          </button>
          {regenerateHint && (
            <>
              <span>{regenerateHint}</span>
              <button
                type="button"
                onClick={handleRefresh}
                className="text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 underline"
              >
                Refresh
              </button>
            </>
          )}
        </span>
      )}
    </div>
  );
}
