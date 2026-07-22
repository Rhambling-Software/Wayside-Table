/**
 * SessionShelf — the Session Reference Shelf board (#240).
 *
 * A per-session, full-screen surface a GM keeps open during play. Cards
 * (generated content or pinned wiki entries — added via #241) are laid out on a
 * freeform board; the GM drags each to a fixed position (never auto-reflowed),
 * jots tonight-notes on it, and removes it when done. GM-only (the API 403s a
 * non-GM). Later slices layer glance-compression, spotlight, scenes, etc.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import NavBar from "../components/NavBar.jsx";
import { deleteShelfCard, fetchShelf, updateShelfCard } from "../api/shelf.js";

const KIND_BADGES = {
  generation: { label: "Generated", color: "text-indigo-400" },
  lore: { label: "Wiki", color: "text-emerald-400" },
  note: { label: "Note", color: "text-amber-400" },
};

function cardTitle(card) {
  return card.snapshot?.title || "Untitled";
}

function cardText(card) {
  const s = card.snapshot || {};
  if (s.kind === "lore") return s.summary || "";
  if (s.kind === "generation") {
    const o = s.output || {};
    return o.paragraph || o.one_liner || o.flavor || o.strong_start || "";
  }
  return "";
}

// A placed card uses its stored {x, y}; a never-placed one cascades by index so
// cards don't stack at the origin.
function positionFor(card, index) {
  const p = card.position || {};
  if (typeof p.x === "number" && typeof p.y === "number") return p;
  return { x: 24 + (index % 4) * 260, y: 24 + Math.floor(index / 4) * 210 };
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

  const dragRef = useRef(null); // { cardId, startX, startY, origX, origY }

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
    const x = Math.max(0, d.origX + (e.clientX - d.startX));
    const y = Math.max(0, d.origY + (e.clientY - d.startY));
    setCards((prev) =>
      prev.map((c) => (c.id === d.cardId ? { ...c, position: { x, y } } : c)),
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
      // Best-effort persistence; the local placement stands even if it fails.
      updateShelfCard(sessionId, card.id, { position: card.position }).catch(() => {});
    }
  }, [onPointerMove, sessionId]);

  const startDrag = (e, card, index) => {
    e.preventDefault();
    const pos = positionFor(card, index);
    dragRef.current = {
      cardId: card.id,
      startX: e.clientX,
      startY: e.clientY,
      origX: pos.x,
      origY: pos.y,
    };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
  };

  const removeCard = async (cardId) => {
    try {
      await deleteShelfCard(sessionId, cardId);
      setCards((prev) => prev.filter((c) => c.id !== cardId));
    } catch (e) {
      setError(e.message);
    }
  };

  const saveNotes = async (card, notes) => {
    if (notes === (card.tonight_notes || "")) return;
    try {
      const updated = await updateShelfCard(sessionId, card.id, {
        tonight_notes: notes,
      });
      setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
    } catch (e) {
      setError(e.message);
    }
  };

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
            {cards.map((card, i) => {
              const pos = positionFor(card, i);
              const badge = KIND_BADGES[card.snapshot?.kind] ?? KIND_BADGES.note;
              const text = cardText(card);
              return (
                <div
                  key={card.id}
                  className="absolute w-60 rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/90 shadow-md"
                  style={{ left: pos.x, top: pos.y }}
                >
                  <div
                    onPointerDown={(e) => startDrag(e, card, i)}
                    className="flex items-center justify-between gap-2 cursor-grab active:cursor-grabbing rounded-t-lg bg-gray-100 dark:bg-gray-900/60 px-3 py-1.5 select-none"
                  >
                    <span className="truncate text-sm font-semibold">
                      {cardTitle(card)}
                    </span>
                    <button
                      type="button"
                      onClick={() => removeCard(card.id)}
                      aria-label={`Remove ${cardTitle(card)}`}
                      className="shrink-0 text-gray-400 hover:text-red-400 transition"
                    >
                      ×
                    </button>
                  </div>
                  <div className="p-3 space-y-2">
                    <span
                      className={`text-[10px] font-medium uppercase tracking-wide ${badge.color}`}
                    >
                      {badge.label}
                    </span>
                    {text && (
                      <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap line-clamp-6">
                        {text}
                      </p>
                    )}
                    <textarea
                      defaultValue={card.tonight_notes || ""}
                      onBlur={(e) => saveNotes(card, e.target.value)}
                      placeholder="Tonight's notes…"
                      rows={2}
                      aria-label="Tonight's notes"
                      className="w-full resize-none rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}
