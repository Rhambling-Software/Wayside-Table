/**
 * useDocumentTitle — the browser tab, for the pages outside the signed-in
 * frame (#796, WCAG 2.4.2 Page Titled).
 *
 * `AppFrame` titles every signed-in page itself, once, from the shell's
 * breadcrumb (`shell/useContents.js`'s `titleFor`) — it is the one component
 * on screen for all of them, so a page inside it never calls this. The dozen
 * pages the front door, sign in and the rest of the public frame cover each
 * call it once with their own title, built by `vocabulary.js`'s `pageTitle`.
 *
 * Takes the title already built rather than building it here, so a page whose
 * title depends on data it is still loading controls exactly what is shown
 * meanwhile — `pageTitle` alone, or `pageTitle` with the loaded name folded
 * in once it arrives — and never an empty or partly-built segment.
 */

import { useEffect } from "react";

export function useDocumentTitle(title) {
  useEffect(() => {
    document.title = title;
  }, [title]);
}
