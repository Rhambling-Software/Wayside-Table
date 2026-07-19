/**
 * InstantNpcGenerator — GM Workbench improv NPC panel (tool_id "instant_npc", #155).
 *
 * Zero-latency improv NPC: the backend keeps a small Redis pool of
 * pre-generated NPCs warmed in the background, so drawing one is an instant
 * pop rather than an LLM round trip. On mount this panel fires a background
 * prefetch to top up the pool (fire-and-forget — it does not gate the UI),
 * then "Conjure an NPC" draws one off the pool. The drawn NPC can be saved
 * straight to the wiki as an npc lore entry.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { createLoreEntry } from "../api/campaigns.js";
import { drawWorkbenchItem, triggerWorkbenchPrefetch } from "../api/workbench.js";

function formatNpcBody(item) {
  const lines = [];
  if (item.pronouns) lines.push(`Pronouns: ${item.pronouns}`);
  if (item.occupation) lines.push(`Occupation: ${item.occupation}`);
  if (item.want) lines.push(`Wants: ${item.want}`);
  if (item.secret) lines.push(`Secret: ${item.secret}`);
  if (item.voice_cue) lines.push(`Voice: ${item.voice_cue}`);
  return lines.join("\n");
}

export default function InstantNpcGenerator({ campaignId }) {
  const [item, setItem] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveStatus, setSaveStatus] = useState(null); // { kind, msg, link? }

  useEffect(() => {
    triggerWorkbenchPrefetch(campaignId, "instant_npc").catch(() => {
      // Best-effort pool warm — a failure here just means the next draw may
      // fall back to inline generation. Nothing for the GM to act on.
    });
  }, [campaignId]);

  const handleDraw = async () => {
    setError(null);
    setSaveStatus(null);
    setBusy(true);
    try {
      const { item: drawn } = await drawWorkbenchItem(campaignId, "instant_npc");
      setItem(drawn ?? null);
      if (!drawn) {
        setError("No NPC available yet — try again in a moment.");
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async () => {
    if (!item) return;
    setSaveBusy(true);
    setSaveStatus(null);
    try {
      const entry = await createLoreEntry(campaignId, {
        entry_type: "npc",
        title: item.name,
        body: formatNpcBody(item),
      });
      setSaveStatus({
        kind: "ok",
        msg: `Saved "${entry.title}" to the wiki.`,
        link: `/campaigns/${campaignId}/wiki/${entry.id}`,
      });
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(false);
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Instant NPC</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Conjure a fully-formed NPC on the spot — zero-latency improv, drawn
          from a pool warmed in the background.
        </p>
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          onClick={handleDraw}
          disabled={busy}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {busy ? "Conjuring…" : item ? "Conjure another" : "Conjure an NPC"}
        </button>
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {item && (
        <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-2">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">{item.name}</h3>
          {item.pronouns && (
            <p className="text-xs text-gray-500 dark:text-gray-500">{item.pronouns}</p>
          )}
          {item.occupation && (
            <p className="text-sm text-gray-700 dark:text-gray-300">{item.occupation}</p>
          )}
          {item.want && (
            <p className="text-sm text-gray-700 dark:text-gray-300">Wants: {item.want}</p>
          )}
          {item.secret && (
            <p className="text-sm text-gray-700 dark:text-gray-300">Secret: {item.secret}</p>
          )}
          {item.voice_cue && (
            <p className="text-sm text-gray-700 dark:text-gray-300">Voice: {item.voice_cue}</p>
          )}

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
            <button
              type="button"
              onClick={handleSave}
              disabled={saveBusy}
              className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
            >
              {saveBusy ? "Saving…" : "Save as lore entry"}
            </button>
          </div>

          {saveStatus && (
            <p
              className={`text-xs ${
                saveStatus.kind === "ok" ? "text-emerald-400" : "text-red-400"
              }`}
            >
              {saveStatus.msg}
              {saveStatus.link && (
                <>
                  {" "}
                  <Link to={saveStatus.link} className="underline hover:text-indigo-300">
                    Open
                  </Link>
                </>
              )}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
