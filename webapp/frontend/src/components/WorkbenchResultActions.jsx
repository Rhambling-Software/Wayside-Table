/**
 * WorkbenchResultActions — reusable "land this generated text" action row (#141).
 *
 * The shared result-landing pattern every GM Workbench generator reuses
 * (#144/#147/#149/#158). Given a block of generated `text` plus its context, it
 * offers three actions:
 *
 *   • Save as lore entry — creates a NEW wiki entry from the text (a tiny inline
 *     title + type form; reuses the generic lore-create endpoint).
 *   • Append to entry — only when an existing entry was the subject; lands the
 *     text into that entry as a review draft (WikiDraftReview), never
 *     auto-writing it.
 *   • Copy — clipboard only, no backend.
 *
 * Deliberately generic: it knows nothing about *which* tool produced the text.
 */

import { useState } from "react";
import { Link } from "react-router-dom";
import { createLoreEntry, startAppendDraft } from "../api/campaigns.js";

// The 13 LoreType values (see backend LoreType). Kept here so the Save form is
// self-contained and any reusing tool gets the full picker for free.
const LORE_TYPE_OPTIONS = [
  { value: "player_character", label: "Player Character" },
  { value: "npc", label: "NPC" },
  { value: "settlement", label: "Settlement" },
  { value: "country", label: "Country" },
  { value: "geography", label: "Geography" },
  { value: "organization", label: "Organization" },
  { value: "deity", label: "Deity" },
  { value: "business", label: "Business" },
  { value: "historical_event", label: "Historical Event" },
  { value: "artifact", label: "Artifact" },
  { value: "creature", label: "Creature" },
  { value: "concept", label: "Concept" },
  { value: "document", label: "Document" },
];

export default function WorkbenchResultActions({
  campaignId,
  text,
  defaultTitle = "",
  defaultEntryType = "concept",
  appendTarget = null,
}) {
  const [showSaveForm, setShowSaveForm] = useState(false);
  const [title, setTitle] = useState(defaultTitle);
  const [entryType, setEntryType] = useState(defaultEntryType);
  const [busy, setBusy] = useState(null); // "save" | "append" | null
  const [status, setStatus] = useState(null); // { kind: "ok" | "err", msg, link? }

  const canAct = Boolean(text && text.trim());

  const handleCopy = async () => {
    setStatus(null);
    try {
      await navigator.clipboard.writeText(text);
      setStatus({ kind: "ok", msg: "Copied to clipboard." });
    } catch {
      setStatus({ kind: "err", msg: "Couldn't copy to the clipboard." });
    }
  };

  const handleSave = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setStatus({ kind: "err", msg: "Give the entry a title." });
      return;
    }
    setBusy("save");
    setStatus(null);
    try {
      const entry = await createLoreEntry(campaignId, {
        entry_type: entryType,
        title: title.trim(),
        body: text,
      });
      setShowSaveForm(false);
      setStatus({
        kind: "ok",
        msg: `Saved "${entry.title}" to the wiki.`,
        link: `/campaigns/${campaignId}/wiki/${entry.id}`,
      });
    } catch (err) {
      setStatus({ kind: "err", msg: err.message });
    } finally {
      setBusy(null);
    }
  };

  const handleAppend = async () => {
    if (!appendTarget) return;
    setBusy("append");
    setStatus(null);
    try {
      await startAppendDraft(campaignId, appendTarget.entryId, text);
      setStatus({
        kind: "ok",
        msg: `Draft created on "${appendTarget.title}" — review it in the wiki.`,
        link: `/campaigns/${campaignId}/wiki/${appendTarget.entryId}/draft`,
      });
    } catch (err) {
      setStatus({ kind: "err", msg: err.message });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button
          type="button"
          onClick={() => {
            setStatus(null);
            setTitle(defaultTitle);
            setShowSaveForm((v) => !v);
          }}
          disabled={!canAct || busy !== null}
          className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
        >
          Save as lore entry
        </button>
        {appendTarget && (
          <button
            type="button"
            onClick={handleAppend}
            disabled={!canAct || busy !== null}
            className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
          >
            {busy === "append" ? "Creating draft…" : "Append to entry"}
          </button>
        )}
        <button
          type="button"
          onClick={handleCopy}
          disabled={!canAct}
          className="text-xs font-medium text-gray-500 hover:text-gray-300 disabled:opacity-50 transition"
        >
          Copy
        </button>
      </div>

      {showSaveForm && (
        <form
          onSubmit={handleSave}
          className="space-y-2 rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3"
        >
          <input
            aria-label="New entry title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Entry title…"
            className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
          <div className="flex items-center gap-2">
            <select
              aria-label="New entry type"
              value={entryType}
              onChange={(e) => setEntryType(e.target.value)}
              className="rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              {LORE_TYPE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button
              type="submit"
              disabled={busy === "save"}
              className="rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              {busy === "save" ? "Saving…" : "Save"}
            </button>
            <button
              type="button"
              onClick={() => setShowSaveForm(false)}
              className="text-xs text-gray-500 hover:text-gray-300 transition"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {status && (
        <p
          className={`text-xs ${
            status.kind === "ok" ? "text-emerald-400" : "text-red-400"
          }`}
        >
          {status.msg}
          {status.link && (
            <>
              {" "}
              <Link to={status.link} className="underline hover:text-indigo-300">
                Open
              </Link>
            </>
          )}
        </p>
      )}
    </div>
  );
}
