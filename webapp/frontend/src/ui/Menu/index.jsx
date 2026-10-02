/**
 * Menu — a popover anchored to the control that opens it, and the items in it.
 *
 *   <Menu
 *     open={open}
 *     onOpen={() => setOpen(true)}
 *     onClose={() => setOpen(false)}
 *     label="Session actions"
 *     trigger={({ ref, props }) => <Button ref={ref} {...props}>More</Button>}
 *   >
 *     <MenuGroup>
 *       <MenuItem icon="edit" onSelect={rename}>Rename…</MenuItem>
 *     </MenuGroup>
 *     <MenuGroup last>
 *       <MenuItem icon="leave" onSelect={leave}>Leave the campaign</MenuItem>
 *     </MenuGroup>
 *   </Menu>
 *
 * The open state belongs to the page, not to the menu: a page often has one
 * popover open at a time and has to be able to say which. `trigger` is a
 * render prop rather than a child so the caller keeps its own control — any
 * Button, any icon — while the menu owns the four attributes and the click
 * that make it a menu button.
 *
 * It renders in place, absolutely positioned under `.anchor`, not in a
 * portal: the kit lays the shell out that way, so the panel moves with its
 * trigger. The one thing measured is whether it has left the screen sideways,
 * in which case it is moved back in (#1029). The panel caps its own
 * height and scrolls its middle (`.menu__scroll`) — the head and the foot
 * stay put, because a foot that is cut off is how you lose the way to
 * notification settings.
 *
 * Keyboard (#367): Escape closes and gives focus back to the trigger; Down
 * and Up move between the items and wrap; Home and End go to the ends; Tab
 * closes and lets focus carry on out of the panel; a press outside closes.
 * Down or Up on a closed trigger opens it. Choosing an item closes the menu
 * and returns focus, because the thing focus was sitting on has just gone.
 *
 * A disabled item keeps its place in the order and says why (as Button does):
 * `aria-disabled` rather than `disabled`, so the reason can be read.
 */

import { Children, createContext, useContext, useEffect, useId, useLayoutEffect, useRef } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import { useOnClickOutside } from "../useOnClickOutside.js";
import "./Menu.css";

const ITEM = '[role="menuitem"]';
const RADIO = '[role="menuitemradio"]';

/* How an item closes the menu it is in. Null outside a Menu, so a MenuItem is
   still drawable on its own (a still on /design). */
const MenuCtx = createContext(null);

/* The space kept between a panel and the edge it would otherwise cross: the
   page's own gutter on a phone (--sp-4). */
const GUTTER = 16;

/* How far sideways a panel has to move to be wholly on screen (#1029). It
   hangs from one edge of its trigger, which is right only while the trigger
   sits near that edge of the page: "See it as…" wraps to the left of a phone
   and its panel, hung from its right edge, ran 30px off the screen. So the
   panel is measured once it is laid out and moved back in by the difference.
   The limit is whatever would cut it: the nearest box around it that does not
   let its contents show outside (the page's scroller, which stops at the rail
   on a desktop; the table's shelf board, which cut a card's menu at its left
   edge), and the window in any case. It keeps a gutter from that limit, but
   never more than its own trigger keeps: the table's "Shelf menu" button sits
   at the board's edge, and its panel belongs under it, not 16px to one side.
   The left edge wins when both cannot be kept, because that is where the text
   starts. */
const CLIPS = ["hidden", "clip", "auto", "scroll"];
function clipBox(menu) {
  for (let el = menu.parentElement; el; el = el.parentElement) {
    if (CLIPS.includes(getComputedStyle(el).overflowX)) return el.getBoundingClientRect();
  }
  return null;
}

function nudgeFor(menu) {
  const box = menu.getBoundingClientRect();
  if (!box.width) return 0;
  const view = document.documentElement.clientWidth;
  const clip = clipBox(menu);
  const from = menu.parentElement.getBoundingClientRect();
  const left = Math.max(0, clip?.left ?? 0);
  const right = Math.min(view, clip?.right ?? view);
  const lo = left + Math.min(GUTTER, Math.max(0, from.left - left));
  const hi = right - Math.min(GUTTER, Math.max(0, right - from.right));
  let dx = 0;
  if (box.right > hi) dx = hi - box.right;
  if (box.left + dx < lo) dx = lo - box.left;
  // Under half a pixel is rounding, not a panel off the screen.
  return Math.abs(dx) < 0.5 ? 0 : Math.round(dx);
}

export function Menu({
  trigger,
  open = false,
  onOpen,
  onClose,
  label,
  head,
  foot,
  empty,
  wide = false,
  align = "right",
  children,
  className,
}) {
  const panelId = useId();
  const anchorRef = useRef(null);
  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const wasOpen = useRef(null);
  const menuRef = useRef(null);

  useOnClickOutside(anchorRef, onClose, open);

  // Before paint, so the panel is never seen where it would have hung; and
  // before the effect below scrolls it into view, which has to act on where
  // it ends up. Measured again when the window changes width (a phone turned
  // on its side), from where the stylesheet alone would put it.
  useLayoutEffect(() => {
    const menu = menuRef.current;
    if (!open || !menu) return undefined;
    const place = () => {
      menu.style.removeProperty("--menu-nudge");
      const dx = nudgeFor(menu);
      if (dx) menu.style.setProperty("--menu-nudge", `${dx}px`);
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  // Focus moves into the menu when it *opens* — on the false → true edge, not
  // on every commit where it happens to be open. A page that renders a menu
  // already open (a still on /design) never asked for focus, and taking it
  // would move the reader somewhere they did not go. `null` is "not seen
  // yet", which is what makes mounting open different from opening.
  useEffect(() => {
    const prev = wasOpen.current;
    wasOpen.current = open;
    if (!open || prev !== false) return;
    // The first item, or the panel itself when there are none: an empty menu
    // still has to be somewhere focus can land, or Escape has nothing to
    // listen on and the reader is left on a control that has just gone.
    const panel = panelRef.current;
    (panel?.querySelector(`${ITEM}, ${RADIO}`) ?? panel)?.focus();
    // A menu opened near the foot of the page (Add to a sheet, on a phone)
    // would hang below the fold with only its first item scrolled in: bring
    // the whole panel into view, as little as it takes.
    panel?.closest(".menu")?.scrollIntoView?.({ block: "nearest" });
  }, [open]);

  const closeAndReturn = () => {
    onClose?.();
    triggerRef.current?.focus();
  };

  const triggerProps = {
    "aria-haspopup": "menu",
    "aria-expanded": open,
    // Only while it is open: an aria-controls pointing at an id that is not in
    // the document is a dangling reference, and `aria-expanded="false"`
    // already says there is something to open.
    "aria-controls": open ? panelId : undefined,
    onClick: () => (open ? onClose?.() : onOpen?.()),
    onKeyDown: (e) => {
      if (open || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
      e.preventDefault();
      onOpen?.();
    },
  };

  const onPanelKeyDown = (e) => {
    if (e.key === "Escape") {
      // Stopped here so a menu inside a dialog closes the menu, not the dialog.
      e.stopPropagation();
      closeAndReturn();
      return;
    }
    if (e.key === "Tab") {
      // Not prevented: focus goes back on the trigger and the browser's own
      // Tab carries on from there, so the reader leaves from the control that
      // opened the menu rather than from the middle of a panel that has gone.
      closeAndReturn();
      return;
    }
    // The panel is the event's currentTarget, so the items are read from the
    // DOM at the moment of the press rather than from a list kept in step.
    // A `menuitemradio` group (the account menu's theme strip) is one stop
    // here, not three — its own Left/Right/Home/End move the roving focus
    // inside it and stop the press before it reaches here (so this only ever
    // sees Up/Down/Home/End), and whichever of its radios last held focus
    // still counts as "in" the group for the purposes of this list.
    const items = [];
    const seenGroups = new Set();
    for (const el of e.currentTarget.querySelectorAll(`${ITEM}, ${RADIO}`)) {
      const group = el.closest('[role="group"]');
      if (!group) {
        items.push(el);
        continue;
      }
      if (seenGroups.has(group)) continue;
      seenGroups.add(group);
      // Represent the group by its checked option, so arrowing into it from
      // outside lands where the reader would expect — on the current choice
      // — rather than on whichever radio happens to be first in the DOM.
      items.push(group.querySelector(`${RADIO}[aria-checked="true"]`) ?? el);
    }
    if (!items.length) return;
    const activeGroup = document.activeElement?.closest?.('[role="group"]');
    const i = items.findIndex(
      (el) => el === document.activeElement || (activeGroup && el.closest('[role="group"]') === activeGroup),
    );
    let next;
    if (e.key === "ArrowDown") next = items[(i + 1) % items.length];
    else if (e.key === "ArrowUp") next = items[(i <= 0 ? items.length : i) - 1];
    else if (e.key === "Home") next = items[0];
    else if (e.key === "End") next = items[items.length - 1];
    if (!next) return;
    e.preventDefault();
    next.focus();
  };

  const hasItems = Children.count(children) > 0;

  return (
    <span className={cx("anchor", className)} ref={anchorRef}>
      {trigger({ ref: triggerRef, props: triggerProps })}
      {open && (
        <div ref={menuRef} className={cx("menu", wide && "menu--wide", align === "left" && "menu--left")}>
          {/* Outside the role="menu" element below: a menu's only valid
              owned elements are group/menuitem*, and the identity block an
              AccountMenu passes here is neither — it is a heading, not
              something to choose (#745). The panel's box (border, shadow,
              the column layout) stays on this outer element so the look does
              not change; `.menu__panel` below just carries the role and the
              part of that layout head does not belong to. */}
          {head && <div className="menu__head">{head}</div>}
          <div
            ref={panelRef}
            id={panelId}
            className="menu__panel"
            role="menu"
            aria-label={label}
            // -1, not 0: the panel is not in the tab order, but it is where the
            // keys are heard, so it has to be able to hold focus when a menu has
            // no items of its own to give it to.
            tabIndex={-1}
            onKeyDown={onPanelKeyDown}
          >
            <div className="menu__scroll">
              <MenuCtx.Provider value={closeAndReturn}>
                {hasItems ? children : empty ? <p className="menu__empty">{empty}</p> : null}
              </MenuCtx.Provider>
            </div>
            {foot && <div className="menu__foot">{foot}</div>}
          </div>
        </div>
      )}
    </span>
  );
}

/**
 * MenuGroup — a run of items, and the rule above the last run. Presentational
 * (`role="none"`), so the items are the menu's own children in the
 * accessibility tree rather than a list inside it.
 */
export function MenuGroup({ last = false, children, className }) {
  return (
    <ul role="none" className={cx("menu__list", last && "menu__list--last", className)}>
      {children}
    </ul>
  );
}

/**
 * MenuItem — one thing the menu can do.
 *
 *   icon      an Icon name, drawn before the label
 *   onSelect  what it does; the menu closes and focus goes back to the trigger
 *   disabled  it cannot be chosen
 *   why       and this is the reason, read out with it and visible beside it
 */
export function MenuItem({ icon, onSelect, disabled = false, why, children, className, ...rest }) {
  const whyId = useId();
  const close = useContext(MenuCtx);
  const off = disabled || Boolean(why);
  return (
    <li role="none">
      <button
        type="button"
        role="menuitem"
        className={className}
        aria-disabled={off || undefined}
        aria-describedby={why ? whyId : undefined}
        onClick={(e) => {
          if (off) {
            e.preventDefault();
            return;
          }
          onSelect?.(e);
          close?.();
        }}
        {...rest}
      >
        {icon && <Icon name={icon} />}
        {children}
      </button>
      {/* Beside the item, not inside it: inside, the reason would become part
          of the item's name and be read as though it were the label. */}
      {why && (
        <span className="menu__why" id={whyId}>
          {why}
        </span>
      )}
    </li>
  );
}
