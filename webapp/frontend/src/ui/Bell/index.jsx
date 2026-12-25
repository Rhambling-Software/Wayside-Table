/**
 * Bell — the count in the app bar, and the panel of what you have been told
 * about (SH-5, #655; the drawing is the kit's `bellPanel`).
 *
 *   <Bell
 *     items={notes}
 *     open={open}
 *     onOpen={() => setOpen("bell")}
 *     onClose={() => setOpen(null)}
 *     onMarkAll={markAll}
 *     onRead={markOne}
 *     settingsHref="/profile#notifications"
 *   />
 *
 * **The panel is a dialog, not a menu.** It has controls of its own above and
 * below the list — "Mark all read" in the head, "Notification settings" in the
 * foot — and rows that are links with a button beside them. A menu would put
 * every one of those on the arrow keys and swallow Tab; a `role="dialog"`
 * lets Tab walk the panel in the order it is drawn. Escape closes it and gives
 * focus back to the bell, as it does everywhere (#367).
 *
 * It is not modal. Nothing behind it is inert, a press outside closes it, and
 * focus is not trapped: it is a popover that happens to have a head and a
 * foot, and trapping focus in one is how a reader gets stuck in the app bar.
 *
 * Unread is carried twice over — a dot *and* heavier text — because a colour
 * alone is no use to a reader who cannot see it (IS-295), and the row says
 * "unread" in words for a reader who sees neither. Each unread row can be
 * marked read on its own (IS-160); opening one does that too.
 *
 * Props
 *   items         [{ id, kind, what, meta, href, unread }], newest first
 *   unread        the count on the badge; the unread rows, if not given
 *   open/onOpen/onClose   the popover; the shell owns it, one at a time
 *   onMarkAll     the head's button; absent when there is nothing unread
 *   onRead(id)    one row, on its own
 *   settingsHref  where the foot goes
 *   loading       the list has not arrived
 *   error/onRetry it did not arrive
 *   onMore        "Show older" at the foot of the list; absent when there is
 *                 nothing older. Focus moves to the first row it adds.
 *   moreBusy      the older rows are on their way
 *   moreError     they did not arrive; the button stays so it can be tried again
 */

import { useEffect, useId, useRef } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import { Button } from "../Button/index.jsx";
import { Busy } from "../Busy/index.jsx";
import { Banner } from "../Banner/index.jsx";
import { InlineError } from "../InlineError/index.jsx";
import { useOnClickOutside } from "../useOnClickOutside.js";
/* The panel's shape is Menu's, deliberately: the kit draws one popover and the
   three things in the app bar hang it in three ways. Only the rows and the
   bell itself are Bell's own. */
import "../Menu/Menu.css";
import "./Bell.css";

/* The kit's map, and the whole of what a row may be about. An unknown kind is
   dropped rather than drawn wrong (IS-048), so a server that learns a new one
   before the app does shows nothing instead of showing a lie. */
export const NOTE_ICON = {
  question: "discussions",
  reply: "discussions",
  canon: "lore",
  suggestions: "suggestions",
  vote: "vote",
  rsvp: "attendance",
  transcript: "recap",
  session: "sessions",
  // The two the kit's mock-up had no row for, added in lane 1 (#727): the
  // server sends twelve kinds and three of them are about people — somebody
  // joined, and an ownership offer made or answered. Without these the badge
  // counted them and the list dropped them, which reads as "3 unread ·
  // nothing needs you" and is how the journeys found it.
  members: "members",
  owner: "owner",
  // Lane 7 (#733): a rumour confirmed or denied is news about the story, not
  // a reply; and "something is waiting in Table rules & safety" is the GM's,
  // and wears the safety icon the Contents entry wears.
  rumour: "lore",
  safety: "safety",
  // "Level 4 is waiting for Tam Ridley" (D255, #1007): the icon the sheet's
  // own "Level 4 is waiting" wears.
  level: "xp",
  // A scheduled backup failed (#1602): the icon Administration gives Backup.
  backup: "lock",
};

function Row({ item, onRead }) {
  /* The row is a link to the thing it is about; opening it marks it read
     (IS-160), which is the same promise the tick beside it makes.

     Unless there is nowhere to go: the thing a row is about can be deleted
     after the row is written, and the server says so rather than dropping the
     row (`unavailable`, with "No longer available" as its `what`). An anchor
     with no href is not a link and not focusable, so such a row is drawn as
     plain text — still readable, still markable, and not a dead link in the
     tab order.

     **Why the capture phase (#1020).** A plain `onClick` marked nothing in a
     browser. The frame hears every click on its chrome's links to hand them
     to the router (`useChromeLinks`), on an element *below* React's own root
     listener, and its handler closes the panel — which a browser flushes
     between the two listeners of one real click, unmounting this row before
     React dispatched `onClick` to it. (A script-dispatched click, which is what
     a test sends, runs no microtasks between listeners, so the bubble handler
     passed in jsdom.) Capture is heard first of all. Middle-click is an
     `auxclick`, not a `click`, so it is its own handler; ctrl- and
     cmd-click are clicks. Already read: nothing to say. */
  const markOnOpen = () => {
    if (item.unread) onRead?.(item.id);
  };
  const body = (
    <>
      <span className="notes__what">{item.what}</span>
      <span className="notes__meta">
        {item.meta}
        {item.unread && <span className="sr-only"> — unread</span>}
      </span>
    </>
  );
  return (
    <li className={cx("notes__row", item.unread && "notes__row--unread")}>
      <span className="notes__mark">{item.unread && <span className="notes__dot" aria-hidden="true" />}</span>
      <Icon name={NOTE_ICON[item.kind]} className="notes__icon" />
      {item.href ? (
        <a
          className="notes__body"
          href={item.href}
          onClickCapture={markOnOpen}
          onAuxClick={(e) => e.button === 1 && markOnOpen()}
        >
          {body}
        </a>
      ) : (
        <span className="notes__body">{body}</span>
      )}
      {item.unread && (
        <Button
          size="sm"
          variant="ghost"
          className="notes__read"
          aria-label={`Mark as read: ${item.what}`}
          onClick={() => onRead?.(item.id)}
        >
          <Icon name="yes" />
        </Button>
      )}
    </li>
  );
}

export function Bell({
  items = [],
  unread,
  open = false,
  onOpen,
  onClose,
  onMarkAll,
  onRead,
  settingsHref = "/profile#notifications",
  loading = false,
  error,
  onRetry,
  onMore,
  moreBusy = false,
  moreError = false,
  className,
}) {
  const panelId = useId();
  const titleId = useId();
  const anchorRef = useRef(null);
  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const wasOpen = useRef(null);

  const known = items.filter((n) => NOTE_ICON[n.kind]);
  const count = unread ?? known.filter((n) => n.unread).length;

  // "Show older" remembers how many rows there were when it was pressed, and
  // once more have arrived focus goes to the first of them, so a keyboard or
  // screen-reader reader is not thrown back to the top of the panel.
  const listRef = useRef(null);
  const focusFrom = useRef(null);
  const shown = known.length;
  useEffect(() => {
    const from = focusFrom.current;
    if (from == null || shown <= from) return;
    focusFrom.current = null;
    const row = listRef.current?.children[from];
    if (row) (row.querySelector("a, button") ?? row).focus();
  }, [shown]);
  const showOlder = () => {
    focusFrom.current = shown;
    onMore?.();
  };

  useOnClickOutside(anchorRef, onClose, open);

  // Focus moves into the panel on the false → true edge only, exactly as Menu
  // does: a page that renders the bell already open (a still on /design) never
  // asked for focus. The panel itself takes it rather than the first control,
  // so a screen reader reads the dialog and its heading before its contents.
  useEffect(() => {
    const prev = wasOpen.current;
    wasOpen.current = open;
    if (open && prev === false) panelRef.current?.focus();
  }, [open]);

  // Escape, heard on the document rather than on the panel. A `role="dialog"`
  // is not an interactive role, so a key handler on it is a thing jsx-a11y
  // stops (rightly: the keys have to work wherever focus is, and focus inside
  // this panel is on a link or a button, not on the panel). Focus goes back to
  // the bell only when the press came from inside — an Escape pressed
  // somewhere else on the page may close the panel, but must not drag the
  // reader across to the app bar.
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (anchorRef.current?.contains(e.target)) triggerRef.current?.focus();
      onClose?.();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  let body;
  if (loading) {
    body = (
      <div className="notes__state">
        <Busy>Loading your notifications…</Busy>
      </div>
    );
  } else if (error) {
    body = (
      <div className="notes__state">
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load your notifications."
          actions={
            <Button size="sm" onClick={onRetry}>
              Try again
            </Button>
          }
        >
          {typeof error === "string" ? error : null}
        </Banner>
      </div>
    );
  } else if (!known.length) {
    body = (
      <p className="menu__empty">
        Nothing needs you.
      </p>
    );
  } else {
    body = (
      <>
        <ul className="notes" ref={listRef}>
          {known.map((n) => (
            <Row key={n.id} item={n} onRead={onRead} />
          ))}
        </ul>
        {onMore && (
          <div className="notes__more">
            {moreError && <InlineError>Wayside Table couldn’t load the older notifications. Select Show older to try again.</InlineError>}
            <Button size="sm" busy={moreBusy} onClick={showOlder}>
              {moreBusy ? "Loading…" : "Show older"}
            </Button>
          </div>
        )}
      </>
    );
  }

  return (
    <span className={cx("anchor", "bell-anchor", className)} ref={anchorRef}>
      <button
        type="button"
        ref={triggerRef}
        className="btn btn--sm btn--ghost appbar__bell"
        aria-label={count ? `Notifications, ${count} unread` : "Notifications"}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => (open ? onClose?.() : onOpen?.())}
      >
        <Icon name="bell" />
        {/* The count is in the button's name already, so the badge is drawn
            for the eye alone rather than read out twice. */}
        {count > 0 && (
          <span className="appbar__badge" aria-hidden="true">
            {count}
          </span>
        )}
      </button>
      {open && (
        <div
          ref={panelRef}
          id={panelId}
          className="menu menu--wide"
          role="dialog"
          aria-labelledby={titleId}
          // -1, not 0: the panel is not in the tab order, but focus lands on
          // it when it opens, so the dialog and its heading are read before
          // its contents and Tab carries on from the top of the panel.
          tabIndex={-1}
        >
          <div className="menu__head">
            <h2 className="menu__title" id={titleId}>
              Notifications
            </h2>
            {count > 0 ? (
              <button type="button" className="linkish linkish--block" onClick={onMarkAll}>
                Mark all read
              </button>
            ) : (
              !loading && !error && <span className="faint menu__allread">All read</span>
            )}
          </div>
          <div className="menu__scroll">{body}</div>
          <div className="menu__foot">
            <a className="btn btn--sm btn--ghost" href={settingsHref}>
              <Icon name="settings" /> Notification settings
            </a>
          </div>
        </div>
      )}
    </span>
  );
}
