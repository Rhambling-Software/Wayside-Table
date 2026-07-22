/**
 * SessionShelf — the Session Reference Shelf board (#240, glance faces #242).
 *
 * A per-session, full-screen surface a GM keeps open during play. Cards
 * (generated content or pinned wiki entries — added via #241) are laid out on a
 * freeform board; the GM drags each to a fixed position (never auto-reflowed),
 * resizes it (corner grip), jots tonight-notes on it, and removes it when done.
 *
 * Each card shows a compact *glance face* by default so it reads at arm's length
 * during play — a structured summary for NPC cards, a clamped gist otherwise —
 * with full detail one tap away (Show more/less). GM-only (the API 403s a
 * non-GM). Later slices layer spotlight, scenes, etc.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import NavBar from "../components/NavBar.jsx";
import { generationPreviewText, npcGlance } from "../components/generationPreview.js";
import { deleteShelfCard, fetchShelf, updateShelfCard } from "../api/shelf.js";

const KIND_BADGES = {
  generation: { label: "Generated", color: "text-indigo-400" },
  lore: { label: "Wiki", color: "text-emerald-400" },
  note: { label: "Note", color: "text-amber-400" },
};

const DEFAULT_W = 240;
const DEFAULT_H = 220;
const MIN_W = 180;
const MIN_H = 120;
// A gist shorter than this fits the glance with nothing hidden, so no toggle.
const GIST_EXPAND_THRESHOLD = 140;

function cardTitle(card) {
  return card.snapshot?.title || "Untitled";
}

function cardText(card) {
  const s = card.snapshot || {};
  if (s.kind === "lore") return s.summary || "";
  if (s.kind === "generation") return generationPreviewText(s.output);
  return "";
}

// A placed card uses its stored geometry; a never-placed one cascades by index
// so cards don't stack at the origin. Width/height fall back to the defaults.
function positionFor(card, index) {
  const p = card.position || {};
  const x = typeof p.x === "number" ? p.x : 24 + (index % 4) * 280;
  const y = typeof p.y === "number" ? p.y : 24 + Math.floor(index / 4) * 250;
  const w = typeof p.w === "number" ? p.w : DEFAULT_W;
  const h = typeof p.h === "number" ? p.h : DEFAULT_H;
  return { x, y, w, h };
}

function ShelfCard({ card, index, onStartGesture, onRemove, onSaveNotes }) {
  const [expanded, setExpanded] = useState(false);

  const pos = positionFor(card, index);
  const badge = KIND_BADGES[card.snapshot?.kind] ?? KIND_BADGES.note;
  const title = cardTitle(card);
  const preview = cardText(card);
  const glance =
    card.snapshot?.kind === "generation" ? npcGlance(card.snapshot.output) : null;
  const canExpand = Boolean(glance) || preview.length > GIST_EXPAND_THRESHOLD;

  return (
    <div
      className="absolute flex flex-col overflow-hidden rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/90 shadow-md"
      style={{ left: pos.x, top: pos.y, width: pos.w, height: pos.h }}
    >
      {/* Header — drag to move */}
      <div
        onPointerDown={(e) => onStartGesture(e, card, index, "move")}
        className="flex shrink-0 items-center justify-between gap-2 cursor-grab active:cursor-grabbing rounded-t-lg bg-gray-100 dark:bg-gray-900/60 px-3 py-1.5 select-none"
      >
        <span className="truncate text-sm font-semibold">{title}</span>
        <button
          type="button"
          onClick={() => onRemove(card.id)}
          aria-label={`Remove ${title}`}
          className="shrink-0 text-gray-400 hover:text-red-400 transition"
        >
          ×
        </button>
      </div>

      {/* Body — glance face by default, full detail when expanded; scrolls */}
      <div className="flex-1 overflow-y-auto px-3 pt-3 space-y-2">
        <span
          className={`text-[10px] font-medium uppercase tracking-wide ${badge.color}`}
        >
          {badge.label}
        </span>

        {expanded ? (
          preview && (
            <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap break-words">
              {preview}
            </p>
          )
        ) : glance ? (
          <div className="space-y-1">
            {glance.lead && (
              <p className="text-sm font-medium text-gray-900 dark:text-white">
                {glance.lead}
              </p>
            )}
            {glance.facts.length > 0 && (
              <ul className="text-xs text-gray-600 dark:text-gray-400 space-y-0.5">
                {glance.facts.map((f, idx) => (
                  <li key={idx}>{f}</li>
                ))}
              </ul>
            )}
            {glance.cue && (
              <p className="text-xs italic text-gray-500 dark:text-gray-400">
                🗣 {glance.cue}
              </p>
            )}
          </div>
        ) : (
          preview && (
            <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap break-words line-clamp-3">
              {preview}
            </p>
          )
        )}
      </div>

      {/* Show more / less */}
      {canExpand && (
        <div className="shrink-0 px-3 pt-1">
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="text-[11px] font-medium text-indigo-400 hover:text-indigo-300 transition"
          >
            {expanded ? "Show less" : "Show more"}
          </button>
        </div>
      )}

      {/* Notes — pinned below the scroll area */}
      <div className="shrink-0 px-3 pb-3 pt-2">
        <textarea
          defaultValue={card.tonight_notes || ""}
          onBlur={(e) => onSaveNotes(card, e.target.value)}
          placeholder="Tonight's notes…"
          rows={2}
          aria-label="Tonight's notes"
          className="w-full resize-none rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
        />
      </div>

      {/* Corner grip — drag to resize */}
      <div
        onPointerDown={(e) => onStartGesture(e, card, index, "resize")}
        className="absolute bottom-0 right-0 h-4 w-4 cursor-nwse-resize text-gray-400 dark:text-gray-600"
        style={{ touchAction: "none" }}
        title="Drag to resize"
        aria-hidden="true"
      >
        <svg
          viewBox="0 0 10 10"
          className="h-full w-full"
          fill="none"
          stroke="currentColor"
          strokeWidth="1"
        >
          <path d="M9 1 L1 9 M9 5 L5 9" />
        </svg>
      </div>
    </div>
  );
}

export default function SessionShelf() {
  const { id: sessionId } = useParams();
  const [cards, setCards] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const cardsRef = useRef(cards);
  useEffect(() => {
    cardsRef.current = cards;
  }, [cards]);

  // { mode: "move" | "resize", cardId, startX, startY, orig: {x,y,w,h} }
  const dragRef = useRef(null);

  useEffect(() => {
    let aborted = false;
    fetchShelf(sessionId)
      .then((data) => {
        if (!aborted) setCards(Array.isArray(data) ? data : []);
      })
      .catch((e) => {
        if (!aborted) setError(e.message);
      })
      .finally(() => {
        if (!aborted) setLoading(false);
      });
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  const onPointerMove = useCallback((e) => {
    const d = dragRef.current;
    if (!d) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    setCards((prev) =>
      prev.map((c) => {
        if (c.id !== d.cardId) return c;
        if (d.mode === "resize") {
          const w = Math.max(MIN_W, d.orig.w + dx);
          const h = Math.max(MIN_H, d.orig.h + dy);
          return { ...c, position: { ...d.orig, w, h } };
        }
        const x = Math.max(0, d.orig.x + dx);
        const y = Math.max(0, d.orig.y + dy);
        return { ...c, position: { ...d.orig, x, y } };
      }),
    );
  }, []);

  const onPointerUp = useCallback(async () => {
    const d = dragRef.current;
    dragRef.current = null;
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", onPointerUp);
    if (!d) return;
    const card = cardsRef.current.find((c) => c.id === d.cardId);
    if (card) {
      // Best-effort persistence; the local geometry stands even if it fails.
      updateShelfCard(sessionId, card.id, { position: card.position }).catch(() => {});
    }
  }, [onPointerMove, sessionId]);

  // Shared pointer gesture for both moving (header) and resizing (corner grip).
  const startGesture = useCallback(
    (e, card, index, mode) => {
      e.preventDefault();
      e.stopPropagation();
      dragRef.current = {
        mode,
        cardId: card.id,
        startX: e.clientX,
        startY: e.clientY,
        orig: positionFor(card, index),
      };
      window.addEventListener("pointermove", onPointerMove);
      window.addEventListener("pointerup", onPointerUp);
    },
    [onPointerMove, onPointerUp],
  );

  const removeCard = useCallback(
    async (cardId) => {
      try {
        await deleteShelfCard(sessionId, cardId);
        setCards((prev) => prev.filter((c) => c.id !== cardId));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  const saveNotes = useCallback(
    async (card, notes) => {
      if (notes === (card.tonight_notes || "")) return;
      try {
        const updated = await updateShelfCard(sessionId, card.id, {
          tonight_notes: notes,
        });
        setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            to={`/sessions/${sessionId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm truncate"
          >
            ← Session
          </Link>
          <span className="text-gray-400 dark:text-gray-700 shrink-0">/</span>
          <h1 className="text-sm font-semibold text-gray-900 dark:text-white shrink-0">
            Session Shelf
          </h1>
        </div>
        <NavBar />
      </header>

      <main className="px-4 py-4">
        {loading && <p className="text-sm text-gray-500">Loading…</p>}
        {error && (
          <p className="mb-4 rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}
        {!loading && !error && cards.length === 0 && (
          <p className="max-w-md text-sm text-gray-500 dark:text-gray-600">
            Nothing on the shelf yet. Generate content in the GM Workbench, or open a
            wiki entry, and use <span className="font-medium">Add to shelf</span> to pin
            it here for this session.
          </p>
        )}

        {cards.length > 0 && (
          <div
            className="relative min-h-[calc(100vh-9rem)] rounded-lg border border-dashed border-gray-200 dark:border-gray-800"
            style={{ touchAction: "none" }}
          >
            {cards.map((card, i) => (
              <ShelfCard
                key={card.id}
                card={card}
                index={i}
                onStartGesture={startGesture}
                onRemove={removeCard}
                onSaveNotes={saveNotes}
              />
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
