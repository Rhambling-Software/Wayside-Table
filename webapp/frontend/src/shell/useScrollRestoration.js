/**
 * Scroll position across a navigation (#796, part 2).
 *
 * `.book__scroll` (which holds the `<main>` and the footer) is the one scrollable region inside the frame (`ui/AppShell`)
 * — the frame itself is a fixed height and the window never scrolls — and
 * nothing reset it before this: a new page opened wherever the last one had
 * left the scrollbar. On a **forward navigation** (a new pathname) this puts
 * `.book__main` back at its top, or at the element the address's fragment
 * names if it has one — the same target `useRouteFocus` moves focus to
 * (`fragmentTarget`), reached independently here because focusing an element
 * does not reliably scroll the container that holds it, least of all when
 * focus is holding `<main>` itself while the page is still loading.
 *
 * **Back and forward.** React Router's own `ScrollRestoration` restores the
 * *window's* position, which is not this app's problem — the window never
 * moves, `.book__main` does — so it cannot be reused here. This hook keeps
 * its own `pathname → scrollTop` map instead, written as the reader scrolls
 * and read back on a `POP` (`useNavigationType`, which is what a browser's
 * back or forward button produces, as against a `PUSH` for a followed link).
 * It is a module-level `Map`, kept for the tab's lifetime rather than across
 * a reload — this app has no server-rendered first paint to restore onto, so
 * there is nothing to hydrate against, and a `Map` is the whole of what a
 * container needs where the window's own restoration has `sessionStorage`
 * behind it. A `POP` to a pathname this tab never scrolled — reached by
 * `history.go` past what the map holds, or the very first entry — falls back
 * to the top, the same as a forward navigation.
 *
 * **Coordination with `useRouteFocus`.** Both hooks resolve the same element
 * for a fragment, so a fragment navigation scrolls to and focuses the one
 * place rather than two a moment apart. `AppFrame` calls this hook before
 * `useRouteFocus`, so by the time focus moves, `.book__main` is already where
 * it needs to be and a focus-triggered scroll — where a browser does one —
 * finds the target already in view and does nothing further.
 *
 * **A fragment's target can arrive after this runs.** Every page here is
 * behind a `lazy()` chunk, so a fragment navigation that also crosses into a
 * page not yet loaded finds nothing the moment the pathname changes — the
 * page is still its `Suspense` fallback. Top holds the place, the same way
 * `useRouteFocus` holds `<main>`, and the same `MutationObserver` shape
 * (bounded by the same `HEADING_WAIT`) looks again as the page settles.
 */

import { useEffect, useRef } from "react";
import { useNavigationType } from "react-router";
import { HEADING_WAIT, fragmentTarget } from "./useRouteFocus.js";

const remembered = new Map();

/**
 * @param mainRef  the Book's scroller (`.book__scroll`), the container that actually scrolls
 * @param pathname the address's path; a change of it is a change of page
 * @param hash     the address's fragment, for a navigation into a section
 */
export function useScrollRestoration(mainRef, pathname, hash) {
  const navType = useNavigationType();
  const last = useRef(null);
  // Read when the page arrives, not when the effect was declared — the same
  // reason `useRouteFocus` keeps a ref for it: the hash is not a dependency,
  // because a change of it alone is not a change of page.
  const hashRef = useRef(hash);
  useEffect(() => {
    hashRef.current = hash;
  });

  // Remember where the reader leaves each page, continuously rather than on
  // unmount: a navigation that replaces history does not guarantee this
  // component's cleanup runs before the next page's own effects do.
  useEffect(() => {
    const main = mainRef.current;
    if (!main) return undefined;
    const onScroll = () => remembered.set(pathname, main.scrollTop);
    main.addEventListener("scroll", onScroll, { passive: true });
    return () => main.removeEventListener("scroll", onScroll);
  }, [mainRef, pathname]);

  useEffect(() => {
    const previous = last.current;
    last.current = pathname;
    // The first load is already at the top, and a hash-only change is the
    // page's own business (`useRouteFocus` draws the same line).
    if (previous === null || previous === pathname) return undefined;
    const main = mainRef.current;
    if (!main) return undefined;

    if (navType === "POP" && remembered.has(pathname)) {
      main.scrollTop = remembered.get(pathname);
      return undefined;
    }

    main.scrollTop = 0;
    const hash = hashRef.current;
    if (!hash) return undefined;

    // The fragment's target, looked for now and — if the page behind a lazy
    // chunk has not drawn it yet — again as it settles.
    const target = fragmentTarget(main, hash);
    if (target) {
      target.scrollIntoView?.({ block: "start" });
      return undefined;
    }
    let timer = null;
    const observer = new MutationObserver(() => {
      const found = fragmentTarget(main, hash);
      if (!found) return;
      found.scrollIntoView?.({ block: "start" });
      stop();
    });
    function stop() {
      observer.disconnect();
      clearTimeout(timer);
    }
    observer.observe(main, { childList: true, subtree: true });
    timer = setTimeout(stop, HEADING_WAIT);
    return stop;
  }, [pathname, navType, mainRef]);
}
