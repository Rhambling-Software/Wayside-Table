/**
 * Warn before a tab close or reload discards unsaved text (#410).
 *
 * Named for what it does rather than what one might wish it did. It registers
 * a `beforeunload` handler and nothing else — it does **not** block in-app
 * navigation. React Router's `useBlocker` is the tool for that, and it throws
 * without a data router (`useDataRouterContext` invariant); this app mounts
 * `<BrowserRouter>`, so using it would mean migrating the whole routing setup.
 * That is its own piece of work, tracked on #410, not something to smuggle in
 * behind a hook name that implies more than it delivers.
 *
 * Two further limits worth knowing before relying on this:
 *
 * - Browsers ignore the returned string. The user sees a generic "Leave site?"
 *   dialog, so the message cannot explain what is at stake.
 * - The dialog only appears if the user has interacted with the page. Someone
 *   who opens a tab and immediately closes it is never prompted — which is
 *   fine, because they have not typed anything either.
 *
 * The guard is only armed while `isDirty` is true, so it never interrupts
 * someone who has nothing to lose.
 */

import { useEffect } from "react";

export function useUnsavedChangesWarning(isDirty) {
  useEffect(() => {
    if (!isDirty) return undefined;

    const handler = (event) => {
      // preventDefault is the modern signal; returnValue is kept for older
      // browsers that still gate the prompt on it.
      event.preventDefault();
      event.returnValue = "";
      return "";
    };

    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [isDirty]);
}

export default useUnsavedChangesWarning;
