/**
 * ShelfPalette — the Ctrl-K fuzzy quick-switcher for the Session Reference
 * Shelf (#246). Searches tonight's shelf cards first (local, instant), then the
 * campaign wiki (debounced server search). Enter / click a shelf hit to put it
 * on the spotlight stage; a wiki hit opens the article. Arrow keys move the
 * selection, Esc closes.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";
import { cardText, cardTitle } from "./shelfText.js";

const WIKI_LIMIT = 6;
// One empty list, so "no wiki search running" is the same value every render.
const NO_WIKI = [];

export default function ShelfPalette({ cards, campaignId, onPickCard, onClose }) {
  const [query, setQuery] = useState("");
  const [wikiHits, setWikiHits] = useState([]);
  const inputRef = useRef(null);
  const needle = query.trim();

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const shelfMatches = useMemo(() => {
    const lowered = needle.toLowerCase();
    if (!lowered) return cards;
    return cards.filter(
      (c) =>
        cardTitle(c).toLowerCase().includes(lowered) ||
        cardText(c).toLowerCase().includes(lowered),
    );
  }, [needle, cards]);

  // Wiki hits belong to a search, so an empty box has none to show. That is a
  // fact about the box, answered here, rather than something the search effect
  // has to remember to go and undo.
  const wiki = campaignId && needle ? wikiHits : NO_WIKI;

  // Debounced wiki search — only once the GM has typed something.
  useEffect(() => {
    if (!campaignId || !needle) return undefined;
    const t = setTimeout(() => {
      fetchLoreEntries(campaignId, { search: needle })
        .then((r) => setWikiHits(Array.isArray(r) ? r.slice(0, WIKI_LIMIT) : []))
        .catch(() => setWikiHits([]));
    }, 200);
    return () => clearTimeout(t);
  }, [needle, campaignId]);

  // Flattened result list drives keyboard navigation across both sections.
  const items = useMemo(
    () => [
      ...shelfMatches.map((c) => ({ type: "shelf", id: c.id, label: cardTitle(c) })),
      ...wiki.map((e) => ({
        type: "wiki",
        id: e.id,
        label: e.title,
        sub: e.entry_type,
      })),
    ],
    [shelfMatches, wiki],
  );

  // The highlight belongs to the query it was chosen under, so typing another
  // character puts it back on the first row by arithmetic rather than by an
  // effect that notices afterwards and pushes it there.
  const [cursor, setCursor] = useState({ query: "", index: 0 });
  const selected = cursor.query === query ? cursor.index : 0;
  const moveSelection = (index) => setCursor({ query, index });

  const activate = (item) => {
    if (!item) return;
    if (item.type === "shelf") {
      onPickCard(item.id);
    } else {
      // Wiki hits open in a new tab so the live shelf stays put during play.
      window.open(
        `/campaigns/${campaignId}/wiki/${item.id}`,
        "_blank",
        "noopener,noreferrer",
      );
    }
    onClose();
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      moveSelection(Math.min(selected + 1, items.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      moveSelection(Math.max(selected - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      activate(items[selected]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  const shelfCount = shelfMatches.length;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 pt-24 px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg overflow-hidden rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Jump to a card or wiki entry…"
          aria-label="Search shelf and wiki"
          className="w-full border-b border-gray-200 dark:border-gray-800 bg-transparent px-4 py-3 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none"
        />
        <ul className="max-h-80 overflow-y-auto py-1">
          {items.length === 0 && (
            <li className="px-4 py-3 text-xs text-gray-500">No matches.</li>
          )}
          {items.map((item, idx) => {
            const isSel = idx === selected;
            const sectionLabel =
              idx === 0
                ? "On the shelf"
                : idx === shelfCount
                  ? "In the wiki"
                  : null;
            return (
              <li key={`${item.type}:${item.id}`}>
                {sectionLabel && (
                  <p className="px-4 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-gray-400 dark:text-gray-600">
                    {sectionLabel}
                  </p>
                )}
                <button
                  type="button"
                  onMouseEnter={() => moveSelection(idx)}
                  onClick={() => activate(item)}
                  className={`flex w-full items-center justify-between gap-3 px-4 py-2 text-left text-sm ${
                    isSel
                      ? "bg-indigo-50 dark:bg-indigo-950/60 text-gray-900 dark:text-white"
                      : "text-gray-700 dark:text-gray-300"
                  }`}
                >
                  <span className="truncate">{item.label}</span>
                  <span className="shrink-0 text-[10px] uppercase tracking-wide text-gray-400 dark:text-gray-600">
                    {item.type === "shelf" ? "Card" : item.sub || "Wiki"}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <div className="border-t border-gray-200 dark:border-gray-800 px-4 py-2 text-[10px] text-gray-400 dark:text-gray-600">
          ↑↓ to move · Enter to open · Esc to close
        </div>
      </div>
    </div>
  );
}
