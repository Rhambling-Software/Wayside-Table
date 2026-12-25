/**
 * One card on the board (TB-019 to TB-036; the drawing's `board` and
 * `cardCtl`, lane 4's page).
 *
 * Top to bottom: its number (the key that puts it on stage), a row of
 * controls that is **always there** — a tablet at the table has no hover —
 * the title with pronouns, the face (CardFace), and a foot saying what it is,
 * whether it is on the table, whether it was carried, and where it came
 * from. The controls are the spotlight, show the table (green once shown),
 * Pin as a word (the icon set has no pin), and a menu: the card's scene, a
 * new scene typed in place, Move and Resize (D117), and taking it off the
 * shelf, which is immediate with an undo (D12).
 *
 * It is moved by its top row and resized by its corner, with a pointer
 * (TB-020, TB-021); **Move** and **Resize** in its menu do both from the
 * keyboard (WCAG 2.5.7), which the board drives.
 */

import { forwardRef, useEffect, useId, useRef, useState } from "react";
import { Icon, Menu, MenuGroup, MenuItem, cx } from "../../ui/index.js";
import { CardFace, hasMore } from "./CardFace.jsx";
import { TonightNotes } from "./TonightNotes.jsx";
import { displayTitle, kindOf, positionFor, pronounsOf, rem, sourceOf, titleOf } from "./cardKinds.js";

/**
 * Whether a card's body holds more than its box, and so scrolls. Watched, not
 * measured once: a card is resized, opened with Show more, and given a new
 * face by a refresh, and each can start or stop the scroll. Without
 * ResizeObserver (jsdom) it never scrolls, which is the body's resting state.
 */
export function useScrolls(ref, watch) {
  const [scrolls, setScrolls] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setScrolls(el.scrollHeight > el.clientHeight + 1));
    ro.observe(el);
    for (const child of el.children) ro.observe(child);
    return () => ro.disconnect();
  }, [ref, watch]);
  return scrolls;
}

/** Typing a new scene's name, in the card's menu (TB-017). */
function NewSceneInput({ onDone, onCancel, busy, error }) {
  const [name, setName] = useState("");
  return (
    <li role="none">
      <span className="menu__input">
        <input
          className="field"
          aria-label="New scene name"
          placeholder="A new scene"
          value={name}
          // The menu gave focus to its first item; the reader asked to type.
          // eslint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          disabled={busy}
          aria-invalid={error ? true : undefined}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            // The menu's own keys (arrows between items, Escape to close) are
            // not this field's: Escape cancels the name, not the menu.
            if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              onCancel();
            } else if (e.key === "Enter") {
              e.preventDefault();
              e.stopPropagation();
              if (name.trim()) onDone(name.trim());
            } else if (e.key !== "Tab") {
              e.stopPropagation();
            }
          }}
        />
      </span>
      {error && <span className="menu__why">{error}</span>}
    </li>
  );
}

export const TableCard = forwardRef(function TableCard(
  {
    card,
    index,
    box = null,
    number,
    hidden = false,
    spotlit = false,
    carried = false,
    scenes = [],
    menuOpen = false,
    onMenu,
    placing = null,
    dragging = false,
    placingHintId,
    statLabel,
    onSpotlight,
    onReveal,
    onTogglePin,
    pinBusy = false,
    onFile,
    onNewScene,
    onMove,
    onResize,
    onRemove,
    onPrint,
    onStartGesture,
    onSaveNotes,
    onPlaceKey,
  },
  ref,
) {
  const titleId = useId();
  const [open, setOpen] = useState(false);
  const bodyRef = useRef(null);
  // What changes the body's children: opening it, or the card changing.
  const scrolls = useScrolls(bodyRef, `${open}|${card.updated_at}`);
  const [creating, setCreating] = useState(false);
  const [sceneBusy, setSceneBusy] = useState(false);
  const [sceneError, setSceneError] = useState(null);

  // The board lays every card out at once (`placement.js`); on its own, a
  // card falls back to its stored place or the old cascade.
  const pos = box ?? positionFor(card, index);
  const title = titleOf(card);
  const pronouns = pronounsOf(card);
  const source = sourceOf(card);
  const more = hasMore(card) || Boolean(card.tonight_notes);
  const shownWord = card.revealed ? "Shown" : "Hidden";
  const spotLabel = number ? `Spotlight (or press ${number})` : "Spotlight";
  const revealLabel = card.revealed ? "Shown to the table. Show it again to update it" : "Show to the table";

  const closeMenu = () => {
    setCreating(false);
    setSceneError(null);
    onMenu(false);
  };

  const makeScene = async (name) => {
    setSceneBusy(true);
    setSceneError(null);
    const failed = await onNewScene(card, name);
    setSceneBusy(false);
    if (failed) setSceneError(failed);
    else closeMenu();
  };

  return (
    // Its keys are Move's and Resize's (D117), heard only while it is being
    // placed and has been given focus for that.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <article
      ref={ref}
      className={cx(
        "fb__card tc",
        card.revealed && "tc--on",
        spotlit && "tc--spot",
        hidden && "fb__card--hidden",
        dragging && "fb__card--drag",
        placing && "fb__card--placing",
      )}
      style={{
        left: rem(pos.x),
        top: rem(pos.y),
        width: rem(pos.w),
        height: rem(pos.h),
        // The card whose menu is open sits over its neighbours.
        zIndex: menuOpen ? 5 : undefined,
      }}
      aria-labelledby={titleId}
      aria-hidden={hidden || undefined}
      inert={hidden || undefined}
      // Focusable only by script: Move and Resize put focus here, where the
      // arrow keys are heard (D117).
      tabIndex={-1}
      aria-describedby={placing ? placingHintId : undefined}
      onKeyDown={placing ? onPlaceKey : undefined}
      data-card-id={card.id}
    >
      <div
        className="tc__top"
        // Picking a card up by its top row (TB-020); a press on one of its
        // controls is the control's.
        onPointerDown={(e) => {
          if (e.target.closest("button, a, input, textarea, [role='menu']")) return;
          onStartGesture(e, card, index, "move");
        }}
      >
        {number != null && (
          <span className="fb__n" aria-hidden="true">
            {number}
          </span>
        )}
        <span className="fb__grip" aria-hidden="true" />
        <span className="tc__ctl">
          <button
            type="button"
            className={cx("tc__btn", spotlit && "is-on")}
            aria-label={spotLabel}
            aria-describedby={titleId}
            title={spotLabel}
            onClick={() => onSpotlight(card.id)}
          >
            <Icon name="spotlight" />
          </button>
          <button
            type="button"
            className={cx("tc__btn", card.revealed && "is-shown")}
            aria-label={revealLabel}
            aria-describedby={titleId}
            title={revealLabel}
            onClick={() => onReveal(card)}
          >
            <Icon name="reveal" />
          </button>
          <button
            type="button"
            className="tc__pin"
            aria-pressed={Boolean(card.pinned)}
            aria-describedby={titleId}
            aria-busy={pinBusy || undefined}
            title={card.pinned ? "Pinned: Wayside Table carries it to later sessions" : "Pin to carry it to later sessions"}
            onClick={() => !pinBusy && onTogglePin(card)}
          >
            {pinBusy && <span className="spin" aria-hidden="true" />} {card.pinned ? "Pinned" : "Pin"}
          </button>
          <Menu
            open={menuOpen}
            onOpen={() => onMenu(true)}
            onClose={closeMenu}
            label={`${displayTitle(card)}: its scene, moving it, taking it off the shelf`}
            trigger={({ ref: triggerRef, props }) => (
              <button
                ref={triggerRef}
                type="button"
                className="tc__btn"
                aria-label="More"
                aria-describedby={titleId}
                {...props}
              >
                <Icon name="more" />
              </button>
            )}
          >
            <MenuGroup>
              <li role="none">
                <span className="menu__lab" aria-hidden="true">
                  Scene
                </span>
              </li>
              {scenes.map((s) => (
                <MenuItem
                  key={s.id}
                  role="menuitemradio"
                  aria-checked={card.scene_id === s.id}
                  onSelect={() => card.scene_id !== s.id && onFile(card, s.id)}
                >
                  {card.scene_id === s.id && <span aria-hidden="true">✓</span>}
                  {s.name}
                </MenuItem>
              ))}
              <MenuItem
                role="menuitemradio"
                aria-checked={!card.scene_id}
                onSelect={() => card.scene_id && onFile(card, null)}
              >
                {!card.scene_id && <span aria-hidden="true">✓</span>}
                No scene
              </MenuItem>
              {creating ? (
                <NewSceneInput
                  busy={sceneBusy}
                  error={sceneError}
                  onDone={makeScene}
                  onCancel={() => {
                    setCreating(false);
                    setSceneError(null);
                  }}
                />
              ) : (
                <li role="none">
                  <button type="button" role="menuitem" onClick={() => setCreating(true)}>
                    <Icon name="add" /> New scene…
                  </button>
                </li>
              )}
            </MenuGroup>
            <MenuGroup last>
              <MenuItem onSelect={() => onMove(card)}>Move card</MenuItem>
              <MenuItem onSelect={() => onResize(card)}>Resize card</MenuItem>
            </MenuGroup>
            {card.player_text && !card.revealed && onPrint && (
              <MenuGroup last>
                <MenuItem onSelect={() => onPrint(card)}>Print</MenuItem>
              </MenuGroup>
            )}
            <MenuGroup last>
              <MenuItem className="menu__danger" onSelect={() => onRemove(card)}>
                Take it off the shelf
              </MenuItem>
            </MenuGroup>
          </Menu>
        </span>
      </div>

      {placing && (
        <p className="fb__placing" aria-hidden="true">
          {placing === "move" ? "Moving" : "Resizing"}: arrows, Shift for further, Enter to drop, Esc to put it back
        </p>
      )}

      <h3 className={cx("tc__title", !title && "tc__title--none")} id={titleId}>
        {displayTitle(card)}
        {pronouns && (
          <>
            {" "}
            <span className="tc__pron">{pronouns}</span>
          </>
        )}
      </h3>

      <div
        ref={bodyRef}
        className="tc__body"
        // A body taller than its card scrolls, and a scroll the keyboard
        // cannot reach hides what is below it (WCAG 2.1.1; axe's
        // scrollable-region-focusable). While it scrolls it is a stop of its
        // own, named by the card; while it fits it adds nothing to Tab.
        {...(scrolls ? { tabIndex: 0, role: "region", "aria-labelledby": titleId } : {})}
      >
        <CardFace card={card} open={open} statLabel={statLabel} />
        {open && (
          <label className="spot__notes" htmlFor={`${titleId}-notes`}>
            <span className="label">
              <Icon name="note" /> Tonight’s notes
            </span>
            <TonightNotes id={`${titleId}-notes`} card={card} onSaveNotes={onSaveNotes} rows={2} />
          </label>
        )}
      </div>

      {/* Outside the body, which scrolls, so it is never the part cut off. */}
      {more && (
        <button type="button" className="linkish linkish--block fc__more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show more"}
        </button>
      )}

      <div className="tc__foot">
        <span className={cx("tag", card.revealed && "tag--on")}>
          {kindOf(card)} · {shownWord}
        </span>
        {carried && <span className="tag">Carried</span>}
        <span className={`tc__src tc__src--${source.cls}`}>{source.label}</span>
      </div>

      <span
        className="fb__resize"
        aria-hidden="true"
        title="Drag to resize"
        onPointerDown={(e) => onStartGesture(e, card, index, "resize")}
      />
    </article>
  );
});
