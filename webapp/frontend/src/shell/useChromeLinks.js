/**
 * The chrome's links, routed.
 *
 * Everything in `src/ui/` draws a real `<a href>` — the Contents entries, the
 * breadcrumb, the account menu's rows, the bell's rows, the footer, the live
 * bar's button. That is deliberate and worth keeping: they are places you go
 * to, so they can be opened in a new tab and have their address copied, and
 * the library stays free of react-router, which is why `/design` can render
 * the whole of it with no router at all.
 *
 * The cost is that a plain anchor reloads the document. On the Contents that
 * would mean throwing away the app and fetching it again on every chapter —
 * so the frame listens for the click instead and hands it to the router. One
 * listener on the shell, rather than a `<Link>` per component: a component
 * that has to know about routing is a component `/design` cannot draw.
 *
 * What it deliberately leaves alone:
 *
 *   - anything inside the Book's `<main>`, except the footer. That is the page, and the pages have
 *     their own `<Link>`s — and their own genuinely native links (`/auth/logout`
 *     ends the session on the server and must be a real navigation).
 *   - a click someone has already handled (`defaultPrevented`).
 *   - a modified click, a middle click, `target`, `download`, another origin,
 *     and `rel="external"`. All of those mean "not an in-app navigation", and
 *     a shell that swallowed them would be taking away ctrl-click.
 */

import { useEffect } from "react";

const MAIN = ".book__main";

function routable(a, e) {
  if (e.defaultPrevented) return false;
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return false;
  // The footer is chrome even where it sits inside the `<main>` (a phone's
  // puts it at the end of the page, #1020): its doors are plain anchors.
  if (!a || (a.closest(MAIN) && !a.closest(".foot"))) return false;
  if (a.target && a.target !== "_self") return false;
  if (a.hasAttribute("download")) return false;
  if (a.getAttribute("rel")?.split(/\s+/).includes("external")) return false;
  const href = a.getAttribute("href");
  // Same document, another origin, a mailto: — the browser's business.
  if (!href || href.startsWith("#")) return false;
  return a.origin === window.location.origin && (a.protocol === "http:" || a.protocol === "https:");
}

export function useChromeLinks(ref, navigate) {
  useEffect(() => {
    const root = ref.current;
    if (!root) return undefined;
    const onClick = (e) => {
      const a = e.target.closest?.("a[href]");
      if (!routable(a, e)) return;
      e.preventDefault();
      navigate(`${a.pathname}${a.search}${a.hash}`);
    };
    root.addEventListener("click", onClick);
    return () => root.removeEventListener("click", onClick);
  }, [ref, navigate]);
}
