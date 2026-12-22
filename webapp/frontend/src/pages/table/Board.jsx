/**
 * The freeform board, and the canvas it sits on (TB-019 to TB-023; D37,
 * IS-325 to IS-327, D117, D118).
 *
 * **Freeform, and the GM's placement is sacred (#235).** A card sits where it
 * was put, in stored pixels from the board's corner; the ones never placed
 * are packed into the free spots around them (`placement.js`, #980), laid out
 * over the whole shelf so each keeps its spot whichever scene is showing.
 * Filtering to a scene fades the others in place and never moves one
 * (IS-320). A card added at the table (a note, or from Find) is put beside
 * the last card on screen, never on another (`spotForNew`).
 *
 * **A canvas that may be wider than the screen (D37).** The board scrolls
 * within itself, so the bar, the stage and the aside stay put. Cards past
 * either side are **counted at that edge** (IS-326) — "2 cards", named "2
 * cards further right", and a press on it scrolls that way — so a card is
 * never silently out of sight. **Dragging a card past the edge grows the
 * board** to hold it (IS-325): near an edge the board scrolls on under the
 * card, and there is always room beyond what is on screen to drop it into.
 * **Whole board** (IS-327) is an overview scaled to fit, with what the screen
 * shows outlined; a click anywhere goes there at 1:1, and Back to 1:1 returns
 * to where you were. Never the default: at 1:1 every card stays readable.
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
 * announced — and the board scrolls to keep it in view, growing as it goes.
 * With a pointer, Move and then a click on the board puts the card there.
 * Leaving the card (Tab, a click elsewhere) drops it too, as releasing a drag
 * does.
 */

import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Button, Icon, cx } from "../../ui/index.js";
import { openPrintHandouts } from "../../api/handouts.js";
import { TableCard } from "./TableCard.jsx";
import { MIN_H, MIN_W, boardScale, displayTitle, rem } from "./cardKinds.js";
import { layoutBoard, placeNew } from "./placement.js";

const STEP = 8;
const BIG_STEP = 40;
/** Room kept below and to the right of the furthest card. */
const MARGIN = 24;
/** While a card is dragged, how far past what is on screen the board reaches (stored px). */
const ROOM = 320;
/** How near an edge (CSS px) a dragged card's pointer scrolls the board on. */
const HOT = 48;
/** How far one frame of that scrolls (CSS px). */
const SPEED = 14;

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

const cardsWord = (n) => (n === 1 ? "1 card" : `${n} cards`);

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;

/**
 * How many of the cards on show sit past each side of the view: a card counts
 * once more than half of it is out of sight. Nothing is counted while the
 * view has no width (not laid out yet).
 */
export function offEdges(boxes, view, scale) {
  if (!view || !view.width) return { left: 0, right: 0 };
  let left = 0;
  let right = 0;
  for (const b of boxes) {
    const mid = (b.x + b.w / 2) * scale;
    if (mid < view.left) left += 1;
    else if (mid > view.left + view.width) right += 1;
  }
  return { left, right };
}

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
  api,
  onOverview,
}) {
  const [menuFor, setMenuFor] = useState(null);
  // The whole board (IS-327): null at 1:1, or the scale it is drawn at and
  // where the 1:1 view was when it opened.
  const [fit, setFit] = useState(null);
  const overview = fit != null;
  // { cardId, mode: "move" | "resize", orig: {x,y,w,h} } while a card is being
  // placed from the keyboard.
  const [placing, setPlacing] = useState(null);
  const [said, setSaid] = useState("");
  const [dragId, setDragId] = useState(null);
  // While a card is dragged: how far the board reaches, and where its edge was
  // before, so the room it grew into can be drawn (IS-325). Stored px.
  const [room, setRoom] = useState(null);
  const [view, setView] = useState(null);
  const boardRef = useRef(null);
  const scrollRef = useRef(null);
  const cardRefs = useRef(new Map());
  const cardsRef = useRef(cards);
  // Every card's box: where it was put, or packed around those that were
  // (`placement.js`, #980). Laid out over the whole shelf, not the scene on
  // show, so filtering never moves a card.
  // The card in hand, by pointer or keyboard, and where it was picked up:
  // the others are packed around that spot until it is dropped.
  const [held, setHeld] = useState(null);
  const layout = useMemo(() => layoutBoard(cards, held), [cards, held]);
  const layoutRef = useRef(layout);
  const shownRef = useRef(shown);
  useEffect(() => {
    cardsRef.current = cards;
    layoutRef.current = layout;
    shownRef.current = shown;
  }, [cards, layout, shown]);
  const hintId = `placing-${sessionId}`;

  /* ── What is on screen: the edges' counts (IS-326) ──────────────────────── */

  const measure = useCallback(() => {
    const sc = scrollRef.current;
    if (!sc) return;
    setView((prev) => {
      const next = { left: sc.scrollLeft, top: sc.scrollTop, width: sc.clientWidth, height: sc.clientHeight };
      return prev && prev.left === next.left && prev.width === next.width && prev.top === next.top && prev.height === next.height
        ? prev
        : next;
    });
  }, []);

  // The observer answers once as soon as it is watching, and again whenever
  // the view changes size; scrolling is the scroller's own event.
  useEffect(() => {
    const sc = scrollRef.current;
    if (!sc || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(sc);
    return () => ro.disconnect();
  }, [measure]);

  /* ── Pointer: drag by the top row, resize by the corner ─────────────────── */

  const dragRef = useRef(null);
  const gestureRef = useRef(null);
  const frameRef = useRef(null);

  /** Where the dragged card is, from the pointer and how far the board has scrolled since. */
  const follow = useCallback(() => {
    const d = dragRef.current;
    const sc = scrollRef.current;
    if (!d) return;
    const dx = (d.lastX - d.startX + ((sc?.scrollLeft ?? 0) - d.startLeft)) / d.scale;
    const dy = (d.lastY - d.startY + ((sc?.scrollTop ?? 0) - d.startTop)) / d.scale;
    setCards((prev) =>
      prev.map((c) => {
        if (c.id !== d.cardId) return c;
        if (d.mode === "resize") {
          return { ...c, position: { ...d.orig, w: Math.max(MIN_W, d.orig.w + dx), h: Math.max(MIN_H, d.orig.h + dy) } };
        }
        return { ...c, position: { ...d.orig, x: Math.max(0, d.orig.x + dx), y: Math.max(0, d.orig.y + dy) } };
      }),
    );
  }, [setCards]);

  /** The board reaches past what is on screen while a card is in hand, so there is room to drag into. */
  const reach = useCallback(() => {
    const sc = scrollRef.current;
    const d = dragRef.current;
    if (!sc || !d) return;
    setRoom((prev) => ({
      edge: prev?.edge ?? d.edge,
      right: Math.max(prev?.right ?? 0, (sc.scrollLeft + sc.clientWidth) / d.scale + ROOM),
      bottom: Math.max(prev?.bottom ?? 0, (sc.scrollTop + sc.clientHeight) / d.scale + ROOM),
    }));
  }, []);

  // Near an edge, the board scrolls on under the card, a little every frame,
  // and the card goes with it (IS-325).
  const edgeScroll = useCallback(() => {
    const d = dragRef.current;
    const sc = scrollRef.current;
    if (!d || !sc) return;
    const box = sc.getBoundingClientRect();
    let sx = 0;
    let sy = 0;
    if (d.lastX > box.right - HOT) sx = SPEED;
    else if (d.lastX < box.left + HOT) sx = -SPEED;
    if (d.lastY > box.bottom - HOT) sy = SPEED;
    else if (d.lastY < box.top + HOT) sy = -SPEED;
    if (sx || sy) {
      const beforeLeft = sc.scrollLeft;
      const beforeTop = sc.scrollTop;
      sc.scrollLeft += sx;
      sc.scrollTop += sy;
      if (sc.scrollLeft !== beforeLeft || sc.scrollTop !== beforeTop) {
        reach();
        follow();
      }
    }
  }, [follow, reach]);

  const onPointerMove = useCallback(
    (e) => {
      const d = dragRef.current;
      if (!d) return;
      d.lastX = e.clientX;
      d.lastY = e.clientY;
      follow();
    },
    [follow],
  );

  // The two window listeners come off together, through the gesture's abort
  // signal (#182).
  const onPointerUp = useCallback(() => {
    const d = dragRef.current;
    dragRef.current = null;
    gestureRef.current?.abort();
    gestureRef.current = null;
    if (frameRef.current != null) window.cancelAnimationFrame?.(frameRef.current);
    frameRef.current = null;
    setDragId(null);
    setRoom(null);
    setHeld(null);
    if (d) onSavePosition(d.cardId);
  }, [onSavePosition]);

  const startGesture = useCallback(
    (e, card, index, mode) => {
      if (placing || overview) return;
      e.preventDefault();
      e.stopPropagation();
      const sc = scrollRef.current;
      const scale = boardScale();
      const boxes = layoutRef.current;
      dragRef.current = {
        mode,
        cardId: card.id,
        startX: e.clientX,
        startY: e.clientY,
        lastX: e.clientX,
        lastY: e.clientY,
        startLeft: sc?.scrollLeft ?? 0,
        startTop: sc?.scrollTop ?? 0,
        scale,
        orig: boxes[index] ?? layoutBoard([card])[0],
        // The board's right edge before the drag, for the room it grows into.
        edge: Math.max(0, ...boxes.map((b) => b.x + b.w)) + MARGIN,
      };
      setHeld({ id: card.id, box: dragRef.current.orig });
      if (mode === "move") {
        setDragId(card.id);
        reach();
        if (typeof window.requestAnimationFrame === "function") {
          const loop = () => {
            if (!dragRef.current) return;
            edgeScroll();
            frameRef.current = window.requestAnimationFrame(loop);
          };
          frameRef.current = window.requestAnimationFrame(loop);
        }
      }
      gestureRef.current?.abort();
      const gesture = new AbortController();
      gestureRef.current = gesture;
      window.addEventListener("pointermove", onPointerMove, { signal: gesture.signal });
      window.addEventListener("pointerup", onPointerUp, { signal: gesture.signal });
    },
    [onPointerMove, onPointerUp, placing, overview, reach, edgeScroll],
  );

  useEffect(
    () => () => {
      gestureRef.current?.abort();
      if (frameRef.current != null) window.cancelAnimationFrame?.(frameRef.current);
    },
    [],
  );

  /* ── Keyboard: Move and Resize from the card's menu (D117) ──────────────── */

  const begin = useCallback(
    (card, mode) => {
      const index = cardsRef.current.findIndex((c) => c.id === card.id);
      const orig = layoutRef.current[index] ?? layoutBoard([card])[0];
      // The card gets its whole geometry stored, so a nudge of a never-placed
      // card moves it from where it is drawn rather than from the corner.
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...c, position: orig } : c)));
      setPlacing({ cardId: card.id, mode, orig });
      setHeld({ id: card.id, box: orig });
      setSaid(
        `${mode === "move" ? "Moving" : "Resizing"} ${displayTitle(card)}. Arrow keys ${
          mode === "move" ? "move it" : "change its size"
        }, Shift and an arrow go further, Enter drops it, Escape puts it back.`,
      );
    },
    [setCards],
  );

  const finish = useCallback(
    (keep) => {
      const p = placing;
      if (!p) return;
      setPlacing(null);
      setHeld(null);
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

  // A card moved from the keyboard stays in sight: the board scrolls after it,
  // and grows to hold it past the edge (IS-325).
  const placedAt = placing ? cards.find((c) => c.id === placing.cardId)?.position : null;
  useEffect(() => {
    if (!placingId || !placedAt) return;
    cardRefs.current.get(placingId)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [placingId, placedAt]);

  // A card's menu hangs out of the card; near the board's foot it would open
  // out of sight, so the board scrolls to show it.
  useEffect(() => {
    if (!menuFor) return;
    const el = cardRefs.current.get(menuFor)?.querySelector(".menu");
    el?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [menuFor]);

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

  /* ── The whole board (IS-327) ───────────────────────────────────────────── */

  const backRef = useRef(null);
  // Where to be once back at 1:1: where the overview's click asked for, or
  // where the view was when it opened.
  const wantScroll = useRef(null);

  const leave = useCallback(
    (to) => {
      wantScroll.current = to;
      setFit(null);
      onOverview?.(false);
    },
    [onOverview],
  );

  /** Whole board: scaled to fit what the view has room for, never above 1:1. */
  const toggleOverview = useCallback(() => {
    if (fit) {
      leave({ left: fit.left, top: fit.top });
      return;
    }
    const sc = scrollRef.current;
    const fb = boardRef.current;
    if (!sc || !fb) return;
    const bw = fb.offsetWidth;
    const bh = fb.offsetHeight;
    const k = bw && bh && sc.clientWidth && sc.clientHeight ? Math.min(1, sc.clientWidth / bw, sc.clientHeight / bh) : 1;
    setMenuFor(null);
    setFit({ k, bw, bh, left: sc.scrollLeft, top: sc.scrollTop, width: sc.clientWidth, height: sc.clientHeight });
    onOverview?.(true);
  }, [fit, leave, onOverview]);

  /**
   * Where a card added now should go (#980): beside the last card on screen,
   * never on another. Null before the board has been measured, and the card
   * is then packed with the others nobody placed.
   */
  const spotForNew = useCallback(() => {
    const sc = scrollRef.current;
    const k = boardScale();
    // In the overview, the 1:1 view it was opened from is the one that counts.
    const v = fit
      ? { left: fit.left, top: fit.top, width: fit.width, height: fit.height }
      : sc
        ? { left: sc.scrollLeft, top: sc.scrollTop, width: sc.clientWidth, height: sc.clientHeight }
        : null;
    if (!v) return null;
    return placeNew(
      layoutRef.current,
      { left: v.left / k, top: v.top / k, width: v.width / k, height: v.height / k },
      { shown: cardsRef.current.map((c) => shownRef.current.has(c.id)) },
    );
  }, [fit]);

  useImperativeHandle(api, () => ({ toggleOverview, spotForNew }), [toggleOverview, spotForNew]);

  useLayoutEffect(() => {
    const sc = scrollRef.current;
    if (fit || !sc || !wantScroll.current) return;
    sc.scrollLeft = wantScroll.current.left;
    sc.scrollTop = wantScroll.current.top;
    wantScroll.current = null;
  }, [fit]);

  useEffect(() => {
    if (fit) backRef.current?.focus();
  }, [fit]);

  const backTo1 = () => fit && leave({ left: fit.left, top: fit.top });

  const goThere = (e) => {
    if (!fit) return;
    const box = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - box.left) / fit.k;
    const y = (e.clientY - box.top) / fit.k;
    leave({ left: Math.max(0, x - fit.width / 2), top: Math.max(0, y - fit.height / 2) });
  };

  /* ── The board ──────────────────────────────────────────────────────────── */

  const boxes = layout;
  const furthest = Math.max(0, ...boxes.map((b) => b.x + b.w)) + MARGIN;
  const lowest = Math.max(0, ...boxes.map((b) => b.y + b.h)) + MARGIN;
  const right = room ? Math.max(furthest, room.right) : furthest;
  const bottom = room ? Math.max(lowest, room.bottom) : lowest;
  // The room a dragged card has grown the board into, past its old edge.
  const grown = room && dragId && furthest > room.edge ? room.edge : null;

  const scale = boardScale();
  // The card in hand is not "further right": it is under the pointer.
  const edges = overview
    ? { left: 0, right: 0 }
    : offEdges(
        boxes.filter((_, i) => shown.has(cards[i].id) && cards[i].id !== dragId),
        view,
        scale,
      );

  const scrollSide = (dir) => {
    const sc = scrollRef.current;
    if (!sc) return;
    sc.scrollBy?.({ left: dir * sc.clientWidth * 0.8, behavior: reducedMotion() ? "auto" : "smooth" });
  };

  const board = (
    // The board is where the number keys are heard (D117), so it is a place
    // focus can rest: one Tab stop, named. A click on it is Move's pointer
    // half; its keyboard half is the card's own keys, so there is no key
    // handler to pair with it here.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions, jsx-a11y/click-events-have-key-events
    <section
      ref={boardRef}
      className={cx("fb", placing?.mode === "move" && "fb--placing", dragId && "fb--dragging")}
      aria-label="The board"
      tabIndex={overview ? -1 : 0}
      style={{ minWidth: rem(right), height: rem(bottom) }}
      onClick={onBoardClick}
      inert={overview || undefined}
    >
      {grown != null && <span className="fb__grown" style={{ left: rem(grown) }} aria-hidden="true" />}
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
            box={layout[index]}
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
            onPrint={(c) => openPrintHandouts(sessionId, { card: c.id })}
            onStartGesture={startGesture}
            onSaveNotes={onSaveNotes}
            onPlaceKey={onPlaceKey}
          />
        );
      })}
    </section>
  );

  return (
    // Escape in the overview is Back to 1:1, before the stage hears it.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div
      className={cx("cv", overview && "cv--overview")}
      onKeyDown={(e) => {
        if (overview && e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          backTo1();
        }
      }}
    >
      <p className="sr-only" role="status" aria-live="polite">
        {said}
      </p>
      <span className="sr-only" id={hintId}>
        Arrow keys move it 8 pixels, Shift and an arrow 40. Enter drops it; Escape puts it back.
      </span>
      <div className="cv__scroll" ref={scrollRef} onScroll={measure}>
        {fit ? (
          // A click anywhere goes there at 1:1; the keyboard's way to anywhere
          // is the board itself, scrolled, so this is the pointer's shortcut.
          // eslint-disable-next-line jsx-a11y/no-static-element-interactions, jsx-a11y/click-events-have-key-events
          <div className="cv__fit" style={{ width: fit.bw * fit.k, height: fit.bh * fit.k }} onClick={goThere}>
            <div className="cv__scaled" style={{ width: fit.bw, height: fit.bh, transform: `scale(${fit.k})` }}>
              {board}
            </div>
            <span
              className="cv__view"
              aria-hidden="true"
              style={{
                left: fit.left * fit.k,
                top: fit.top * fit.k,
                width: Math.min(fit.width, fit.bw) * fit.k,
                height: Math.min(fit.height, fit.bh) * fit.k,
              }}
            />
          </div>
        ) : (
          board
        )}
      </div>
      {edges.left > 0 && (
        <button
          type="button"
          className="cv__edge cv__edge--left"
          aria-label={`${cardsWord(edges.left)} further left`}
          onClick={() => scrollSide(-1)}
        >
          <Icon name="back" /> {cardsWord(edges.left)}
        </button>
      )}
      {edges.right > 0 && (
        <button
          type="button"
          className="cv__edge"
          aria-label={`${cardsWord(edges.right)} further right`}
          onClick={() => scrollSide(1)}
        >
          {cardsWord(edges.right)} <Icon name="back" />
        </button>
      )}
      {overview && (
        <div className="cv__foot">
          <Button ref={backRef} variant="primary" size="sm" onClick={backTo1}>
            Back to 1:1
          </Button>
          <span className="faint">Click anywhere on the board to go there.</span>
        </div>
      )}
    </div>
  );
}
