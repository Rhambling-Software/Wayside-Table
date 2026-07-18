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
 * title field behaves exactly as it did before this feature existed.
 */

import { useEffect, useState } from "react";
import { fetchSessionTitleSuggestions, regenerateSessionTitleSuggestions } from "../api/campaigns.js";

export default function TitleSuggestions({ campaignId, isGm, onSelect }) {
  const [suggestions, setSuggestions] = useState([]);
  const [regenerating, setRegenerating] = useState(false);
  const [regenerateHint, setRegenerateHint] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchSessionTitleSuggestions(campaignId, { signal: controller.signal })
      .then((data) => setSuggestions(data?.suggestions ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setSuggestions([]);
      });
    return () => controller.abort();
  }, [campaignId]);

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
    fetchSessionTitleSuggestions(campaignId)
      .then((data) => setSuggestions(data?.suggestions ?? []))
      .catch(() => {});
    setRegenerateHint(null);
  };

  if (!isGm && suggestions.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {suggestions.map((s, idx) => (
        <button
          key={idx}
          type="button"
          title={s.description || undefined}
          onClick={() => onSelect(s.title)}
          className="rounded-full bg-indigo-600/10 text-indigo-400 border border-indigo-500/30 px-2 py-0.5 text-xs hover:bg-indigo-600/20 transition"
        >
          {s.title}
        </button>
      ))}
      {isGm && (
        <span className="flex flex-wrap items-center gap-1.5 text-xs text-gray-500">
          <button
            type="button"
            onClick={handleRegenerate}
            disabled={regenerating}
            className="text-indigo-400 hover:text-indigo-300 transition disabled:opacity-50"
          >
            {regenerating ? "Requesting…" : "↻ Regenerate"}
          </button>
          {regenerateHint && (
            <>
              <span>{regenerateHint}</span>
              <button
                type="button"
                onClick={handleRefresh}
                className="text-indigo-400 hover:text-indigo-300 underline"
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
