/**
 * Focus follows a navigation (`IS-296`'s navigation half, #780).
 *
 * A client-side route change swaps the page under the frame and tells nobody:
 * a screen-reader user who followed a link hears nothing, and is left wherever
 * focus was — on the Contents entry they pressed, or on nothing at all when
 * the link they pressed went away with its page. So after a change of page the
 * frame moves focus to the new page's `h1`, and the heading is what gets read
 * out: "A new session, heading level 1" is where you are.
 *
 * **What it moves to, in order.** The element the address's fragment names, if
 * there is one (`/profile#p-notify` is a place on the page, and focusing it is
 * also what brings it into view); otherwise the page's first `h1`; otherwise
 * `<main>` itself, the one focus target every page has — so the next Tab starts
 * at the top of the page rather than back in the chrome. A page whose heading
 * arrives with its data rather than on first paint gets the heading when it
 * lands, and one whose loading heading is replaced by the loaded page's gets
 * the new one — provided, both times, that focus is still where this put it.
 *
 * **When it does nothing.** Each of these is a case where moving focus would
 * be taking it from somebody:
 *
 *   - **The first load.** The browser has just put the reader at the top of a
 *     fresh document, which is already right. "First" means until the person
 *     has pressed a key or a pointer, so a redirect the app makes on arrival
 *     (`/` to Home, a first-run offer) is part of the load, not a navigation.
 *   - **A hash-only change**, or a `?tab=` one. The page is the same page, and
 *     a jump down it or a switch of tab is the page's to manage. This hook
 *     keys on the pathname alone.
 *   - **While a dialog is open.** A modal owns focus until it closes, and gives
 *     it back to what opened it.
 *   - **When the page has already put focus in a field of its own** — an
 *     `autoFocus`, or a field kept across the change because the page is the
 *     same component at a new address. The page's choice, and an input with a
 *     caret in it is not somewhere to be pulled out of.
 *   - **Once the person has moved focus themselves** while the page was still
 *     loading. A heading that lands a second later is not a reason to take
 *     them back to the top.
 *
 * The heading gets `tabindex="-1"` for as long as it holds focus, which is
 * what lets a non-interactive element take it without joining the tab order;
 * the attribute is taken off again on blur, so the page's markup is the page's.
 */

import { fragmentId } from "../utils/fragment.js";
import { useEffect, useRef } from "react";
import { SECTION_ALIASES } from "./useContents.js";

/** How long a page may take to draw its heading before we stop waiting. */
export const HEADING_WAIT = 10_000;

const DIALOG = "dialog[open], [role='dialog'][aria-modal='true']";
const FIELD = "input, textarea, select, [contenteditable]:not([contenteditable='false'])";

/**
 * The element the fragment names, honouring the one alias the shell knows.
 *
 * Exported for `useScrollRestoration`, which wants the same element for the
 * same reason this hook does — so a fragment navigation scrolls to and
 * focuses the one place, not two the reader has to reconcile.
 */
export function fragmentTarget(main, hash) {
  const id = fragmentId(hash);
  if (!id) return null;
  const alias = Object.hasOwn(SECTION_ALIASES, id) ? SECTION_ALIASES[id] : null;
  const el = document.getElementById(id) ?? (alias ? document.getElementById(alias) : null);
  return el && main.contains(el) ? el : null;
}

/** Where a newly arrived page wants focus, or null if it has not drawn it yet. */
export function routeFocusTarget(main, hash) {
  return fragmentTarget(main, hash) ?? main.querySelector("h1");
}

/** Focus an element that may not be focusable, without adding it to the tab order. */
function land(el) {
  if (!el.hasAttribute("tabindex")) {
    el.setAttribute("tabindex", "-1");
    el.addEventListener("blur", () => el.removeAttribute("tabindex"), { once: true });
  }
  el.setAttribute("data-route-focus", "");
  el.addEventListener("blur", () => el.removeAttribute("data-route-focus"), { once: true });
  el.focus();
}

/**
 * @param mainRef  the Book's `<main>`, which must be focusable (`tabIndex=-1`)
 * @param pathname the address's path; a change of it is a change of page
 * @param hash     the address's fragment, for a navigation into a section
 * @param arrived  this frame was mounted by a navigation inside the app, not
 *                 by the document loading. Table mode is a frame of its own
 *                 (lane 5, #731), so going into it or back out of it mounts a
 *                 new one, and that first page is an arrival like any other
 *                 (#780). Read once, when the frame mounts.
 */
export function useRouteFocus(mainRef, pathname, hash, { arrived = false } = {}) {
  const interacted = useRef(false);
  const last = useRef(null);
  const arrivedRef = useRef(arrived);
  // Read when the page arrives, not when the effect was declared: the hash is
  // not a dependency, because a change of it alone is not a change of page.
  const hashRef = useRef(hash);
  useEffect(() => {
    hashRef.current = hash;
  });

  useEffect(() => {
    const on = () => {
      interacted.current = true;
    };
    document.addEventListener("keydown", on, true);
    document.addEventListener("pointerdown", on, true);
    return () => {
      document.removeEventListener("keydown", on, true);
      document.removeEventListener("pointerdown", on, true);
    };
  }, []);

  useEffect(() => {
    const previous = last.current;
    last.current = pathname;
    // The frame's first page, reached by following a link from another frame.
    const arriving = previous === null && arrivedRef.current;
    if (!arriving && (previous === null || previous === pathname)) return undefined;
    if (!arriving && !interacted.current) return undefined;
    const main = mainRef.current;
    if (!main) return undefined;
    if (document.querySelector(DIALOG)) return undefined;
    const active = document.activeElement;
    if (active && active !== main && main.contains(active) && active.matches(FIELD)) {
      return undefined;
    }

    // Where focus is now, by this hook's doing: the heading (or section) it
    // landed on, or null while it is holding `<main>`.
    let landed = null;
    const place = () => {
      const found = routeFocusTarget(main, hashRef.current);
      if (found) {
        if (found !== landed) {
          landed = found;
          land(found);
        }
        return;
      }
      // Nothing to name yet: hold the top of the page until there is.
      landed = null;
      if (document.activeElement !== main) main.focus();
    };
    place();

    // Then watch the page settle, for as long as focus is still ours: a
    // heading that arrives with the data is an upgrade from `<main>`, and a
    // heading swapped for another (a loading state's for the loaded page's)
    // takes focus with it to the body — which is ours to put right, not the
    // reader's loss. Anything else that has focus is somebody's choice, and
    // ends the watch.
    let timer = null;
    const observer = new MutationObserver(() => {
      const now = document.activeElement;
      const holding = now === main || (landed !== null && now === landed);
      const dropped =
        (now === null || now === document.body) && landed !== null && !landed.isConnected;
      if (!holding && !dropped) {
        stop();
        return;
      }
      if (now === landed && landed.isConnected) return;
      if (document.querySelector(DIALOG)) return;
      place();
    });
    function stop() {
      observer.disconnect();
      clearTimeout(timer);
    }
    observer.observe(main, { childList: true, subtree: true });
    timer = setTimeout(stop, HEADING_WAIT);
    return stop;
  }, [pathname, mainRef]);
}
