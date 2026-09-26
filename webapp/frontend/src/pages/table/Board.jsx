/**
 * The freeform board (TB-019 to TB-023; D37, D117, D118).
 *
 * **Freeform, and the GM's placement is sacred (#235).** A card sits where it
 * was put, in stored pixels from the board's corner; one never placed
 * cascades by its place in the whole shelf, so it keeps the same spot
 * whichever scene is showing. Filtering to a scene fades the others in place
 * and never moves one (IS-320).
 *
 * **Drawn in rems (D118).** A stored pixel is 1/16 rem, so the board scales
 * as a whole with D110's fluid type: a board prepped at 1440 reads the same
 * at 2560, with its cards readable and nothing moved. A pointer's movement is
 * divided by the same scale before it is stored, so what is saved is always
 * the unscaled geometry.
 *
 * **Without a mouse (D117, WCAG 2.5.7).** A card's menu has Move and Resize.
 * Focus goes to the card; the arrow keys nudge it 8 px (40 with Shift), Enter
 * drops it and saves, Escape puts it back where it was, and each step is
 * announced. With a pointer, Move and then a click on the board puts the card
 * there. Leaving the card (Tab, a click elsewhere) drops it too, as releasing
 * a drag does.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { cx } from "../../ui/index.js";
import { TableCard } from "./TableCard.jsx";
import { MIN_H, MIN_W, boardScale, displayTitle, positionFor, rem } from "./cardKinds.js";

const STEP = 8;
const BIG_STEP = 40;
/** Room kept below and to the right of the furthest card. */
const MARGIN = 24;

const ARROWS = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

const where = (title, p, mode) =>
  mode === "resize"
    ? `${title}: ${Math.round(p.w)} wide, ${Math.round(p.h)} tall.`
    : `${title}: ${Math.round(p.x)} across, ${Math.round(p.y)} down.`;

export function Board({
  cards,
  shown,
  numbers,
  spotlightId,
  sessionId,
  scenes,
  statLabel,
  pinBusyId,
  setCards,
  onSavePosition,
  onSpotlight,
  onReveal,
  onTogglePin,
  onFile,
  onNewScene,
  onRemove,
  onSaveNotes,
}) {
  const [menuFor, setMenuFor] = useState(null);
  // { cardId, mode: "move" | "resize", orig: {x,y,w,h} } while a card is being
  // placed from the keyboard.
  const [placing, setPlacing] = useState(null);
  const [said, setSaid] = useState("");
  const [dragId, setDragId] = useState(null);
  const boardRef = useRef(null);
  const cardRefs = useRef(new Map());
  const cardsRef = useRef(cards);
  useEffect(() => {
    cardsRef.current = cards;
  }, [cards]);
  const hintId = `placing-${sessionId}`;

  /* ── Pointer: drag by the top row, resize by the corner ─────────────────── */

  const dragRef = useRef(null);
  const gestureRef = useRef(null);

  const onPointerMove = useCallback(
    (e) => {
      const d = dragRef.current;
      if (!d) return;
      const dx = (e.clientX - d.startX) / d.scale;
      const dy = (e.clientY - d.startY) / d.scale;
      setCards((prev) =>
        prev.map((c) => {
          if (c.id !== d.cardId) return c;
          if (d.mode === "resize") {
            return { ...c, position: { ...d.orig, w: Math.max(MIN_W, d.orig.w + dx), h: Math.max(MIN_H, d.orig.h + dy) } };
          }
          return { ...c, position: { ...d.orig, x: Math.max(0, d.orig.x + dx), y: Math.max(0, d.orig.y + dy) } };
        }),
      );
    },
    [setCards],
  );

  // The two window listeners come off together, through the gesture's abort
  // signal (#182).
  const onPointerUp = useCallback(() => {
    const d = dragRef.current;
    dragRef.current = null;
    gestureRef.current?.abort();
    gestureRef.current = null;
    setDragId(null);
    if (d) onSavePosition(d.cardId);
  }, [onSavePosition]);

  const startGesture = useCallback(
    (e, card, index, mode) => {
      if (placing) return;
      e.preventDefault();
      e.stopPropagation();
      dragRef.current = {
        mode,
        cardId: card.id,
        startX: e.clientX,
        startY: e.clientY,
        scale: boardScale(),
        orig: positionFor(card, index),
      };
      if (mode === "move") setDragId(card.id);
      gestureRef.current?.abort();
      const gesture = new AbortController();
      gestureRef.current = gesture;
      window.addEventListener("pointermove", onPointerMove, { signal: gesture.signal });
      window.addEventListener("pointerup", onPointerUp, { signal: gesture.signal });
    },
    [onPointerMove, onPointerUp, placing],
  );

  useEffect(() => () => gestureRef.current?.abort(), []);

  /* ── Keyboard: Move and Resize from the card's menu (D117) ──────────────── */

  const begin = useCallback((card, mode) => {
    const index = cardsRef.current.findIndex((c) => c.id === card.id);
    const orig = positionFor(card, index);
    // The card gets its whole geometry stored, so a nudge of a never-placed
    // card moves it from where it is drawn rather than from the corner.
    setCards((prev) => prev.map((c) => (c.id === card.id ? { ...c, position: orig } : c)));
    setPlacing({ cardId: card.id, mode, orig });
    setSaid(
      `${mode === "move" ? "Moving" : "Resizing"} ${displayTitle(card)}. Arrow keys ${
        mode === "move" ? "move it" : "change its size"
      }, Shift and an arrow go further, Enter drops it, Escape puts it back.`,
    );
  }, [setCards]);

  const finish = useCallback(
    (keep) => {
      const p = placing;
      if (!p) return;
      setPlacing(null);
      const card = cardsRef.current.find((c) => c.id === p.cardId);
      const title = card ? displayTitle(card) : "The card";
      if (keep) {
        setSaid(`${title} dropped.`);
        onSavePosition(p.cardId);
      } else {
        setCards((prev) => prev.map((c) => (c.id === p.cardId ? { ...c, position: p.orig } : c)));
        setSaid(`${title} put back.`);
      }
    },
    [placing, onSavePosition, setCards],
  );
  const finishRef = useRef(finish);
  useEffect(() => {
    finishRef.current = finish;
  }, [finish]);

  // Focus follows the card being placed, once the menu has handed focus back
  // to its trigger and closed. Leaving the card (Tab, a press elsewhere) drops
  // it where it is, as releasing a drag does: focus that walks away is not a
  // request to undo the move.
  const placingId = placing?.cardId ?? null;
  useEffect(() => {
    if (!placingId) return undefined;
    const el = cardRefs.current.get(placingId);
    if (!el) return undefined;
    el.focus();
    const onOut = (e) => {
      const to = e.relatedTarget;
      if (to && el.contains(to)) return;
      // A press on the board itself is placing it with the pointer; the
      // board's click drops it there.
      if (to && to === boardRef.current) return;
      finishRef.current(true);
    };
    el.addEventListener("focusout", onOut);
    return () => el.removeEventListener("focusout", onOut);
  }, [placingId]);

  const onPlaceKey = useCallback(
    (e) => {
      if (!placing) return;
      if (e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        finish(true);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        finish(false);
        return;
      }
      const dir = ARROWS[e.key];
      if (!dir) {
        // The single keys are the board's (put a card on stage), and while a
        // card is in hand they would move the stage under it.
        if (e.key.length === 1) e.stopPropagation();
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      const step = e.shiftKey ? BIG_STEP : STEP;
      const card = cardsRef.current.find((c) => c.id === placing.cardId);
      if (!card) return;
      const p = { ...card.position };
      if (placing.mode === "resize") {
        p.w = Math.max(MIN_W, p.w + dir[0] * step);
        p.h = Math.max(MIN_H, p.h + dir[1] * step);
      } else {
        p.x = Math.max(0, p.x + dir[0] * step);
        p.y = Math.max(0, p.y + dir[1] * step);
      }
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...c, position: p } : c)));
      setSaid(where(displayTitle(card), p, placing.mode));
    },
    [placing, finish, setCards],
  );

  // With a pointer: Move, then a click on the board puts the card there.
  const onBoardClick = (e) => {
    if (placing?.mode !== "move") return;
    if (e.target.closest(".fb__card")) return;
    const box = boardRef.current?.getBoundingClientRect();
    if (!box) return;
    const scale = boardScale();
    const x = Math.max(0, Math.round((e.clientX - box.left) / scale));
    const y = Math.max(0, Math.round((e.clientY - box.top) / scale));
    setCards((prev) => prev.map((c) => (c.id === placing.cardId ? { ...c, position: { ...c.position, x, y } } : c)));
    finish(true);
  };

  /* ── The board ──────────────────────────────────────────────────────────── */

  const boxes = cards.map((c, i) => positionFor(c, i));
  const right = Math.max(0, ...boxes.map((b) => b.x + b.w)) + MARGIN;
  const bottom = Math.max(0, ...boxes.map((b) => b.y + b.h)) + MARGIN;

  return (
    <>
      <p className="sr-only" role="status" aria-live="polite">
        {said}
      </p>
      <span className="sr-only" id={hintId}>
        Arrow keys move it 8 pixels, Shift and an arrow 40. Enter drops it; Escape puts it back.
      </span>
      {/* The board is where the number keys are heard (D117), so it is a
          place focus can rest: one Tab stop, named. */}
      {/* A click on the board is Move's pointer half; its keyboard half is the
          card's own keys, so there is no key handler to pair with it here. */}
      {/* eslint-disable jsx-a11y/no-noninteractive-tabindex, jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions */}
      <section
        ref={boardRef}
        className={cx("fb", placing?.mode === "move" && "fb--placing")}
        aria-label="The board"
        tabIndex={0}
        style={{ minWidth: rem(right), height: rem(bottom) }}
        onClick={onBoardClick}
      >
        {cards.map((card, index) => {
          const visible = shown.has(card.id);
          return (
            <TableCard
              key={card.id}
              ref={(el) => {
                if (el) cardRefs.current.set(card.id, el);
                else cardRefs.current.delete(card.id);
              }}
              card={card}
              index={index}
              number={visible ? numbers.get(card.id) : null}
              hidden={!visible}
              spotlit={card.id === spotlightId}
              carried={Boolean(card.pin_origin_session_id && card.pin_origin_session_id !== sessionId)}
              scenes={scenes}
              menuOpen={menuFor === card.id}
              onMenu={(open) => setMenuFor(open ? card.id : null)}
              placing={placing?.cardId === card.id ? placing.mode : null}
              dragging={dragId === card.id}
              placingHintId={hintId}
              statLabel={statLabel}
              onSpotlight={onSpotlight}
              onReveal={onReveal}
              onTogglePin={onTogglePin}
              pinBusy={pinBusyId === card.id}
              onFile={onFile}
              onNewScene={onNewScene}
              onMove={(c) => begin(c, "move")}
              onResize={(c) => begin(c, "resize")}
              onRemove={onRemove}
              onStartGesture={startGesture}
              onSaveNotes={onSaveNotes}
              onPlaceKey={onPlaceKey}
            />
          );
        })}
      </section>
      {/* eslint-enable jsx-a11y/no-noninteractive-tabindex, jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions */}
    </>
  );
}
