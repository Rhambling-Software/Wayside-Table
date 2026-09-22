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
 * trigger without anything having to measure the page. The panel caps its own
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

import { Children, createContext, useContext, useEffect, useId, useRef } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import { useOnClickOutside } from "../useOnClickOutside.js";
import "./Menu.css";

const ITEM = '[role="menuitem"]';

/* How an item closes the menu it is in. Null outside a Menu, so a MenuItem is
   still drawable on its own (a still on /design). */
const MenuCtx = createContext(null);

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

  useOnClickOutside(anchorRef, onClose, open);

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
    (panel?.querySelector(ITEM) ?? panel)?.focus();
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
    const items = Array.from(e.currentTarget.querySelectorAll(ITEM));
    if (!items.length) return;
    const i = items.indexOf(document.activeElement);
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
        <div
          ref={panelRef}
          id={panelId}
          className={cx("menu", wide && "menu--wide", align === "left" && "menu--left")}
          role="menu"
          aria-label={label}
          // -1, not 0: the panel is not in the tab order, but it is where the
          // keys are heard, so it has to be able to hold focus when a menu has
          // no items of its own to give it to.
          tabIndex={-1}
          onKeyDown={onPanelKeyDown}
        >
          {head && <div className="menu__head">{head}</div>}
          <div className="menu__scroll">
            <MenuCtx.Provider value={closeAndReturn}>
              {hasItems ? children : empty ? <p className="menu__empty">{empty}</p> : null}
            </MenuCtx.Provider>
          </div>
          {foot && <div className="menu__foot">{foot}</div>}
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
