/**
 * Guards against an unsaved edit being thrown away (#410, #464).
 *
 * Two hooks, because the two exits from a half-written edit are different
 * problems with different tools:
 *
 * - `useUnsavedChangesWarning` covers leaving the *site* — a tab close, a
 *   reload, a typed URL — with a `beforeunload` handler.
 * - `useUnsavedChangesPrompt` adds the in-app case on top: a click on the nav
 *   bar, a Back button, any `navigate()` inside the SPA. The browser never
 *   sees those, so `beforeunload` never fires and the draft used to vanish
 *   with no prompt at all (#464).
 *
 * Two limits of the `beforeunload` half, worth knowing before relying on it:
 *
 * - Browsers ignore the returned string. The user sees a generic "Leave site?"
 *   dialog, so the message cannot explain what is at stake. The in-app half
 *   has no such limit, which is why it can name what will be lost.
 * - The dialog only appears if the user has interacted with the page. Someone
 *   who opens a tab and immediately closes it is never prompted — which is
 *   fine, because they have not typed anything either.
 *
 * Both are armed only while `isDirty` is true, so neither ever interrupts
 * someone with nothing to lose.
 */

import { useContext, useEffect, useId } from "react";
import {
  UNSAFE_DataRouterContext,
  UNSAFE_DataRouterStateContext,
} from "react-router";

/** What the confirm says when a navigation would discard an edit. */
export const UNSAVED_CHANGES_MESSAGE =
  "You have unsaved changes on this page. They will be lost if you leave. Leave anyway?";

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

/**
 * Everything `useUnsavedChangesWarning` does, plus a confirm before an in-app
 * navigation discards the edit.
 *
 * Why this is not simply React Router's `useBlocker`: that hook asserts it is
 * inside a data router and throws otherwise, and there is no public way to ask
 * "am I in one?" first — so a page using it could no longer be rendered on its
 * own in a test (or anywhere else) under a plain `<MemoryRouter>`. It would
 * crash rather than degrade. So we read the data router off its context
 * ourselves, treat "no data router" as "no in-app blocking", and register the
 * blocker through the router's own public `getBlocker`/`deleteBlocker`. The
 * app mounts `createBrowserRouter` (see App.jsx), so in the browser the
 * blocking half is always live; it is only the ~30 component tests that mount
 * a page under `<MemoryRouter>` which fall back to unload-only.
 *
 * @param isDirty Whether there is an unsaved edit to protect.
 * @param message The confirm text. Defaults to `UNSAVED_CHANGES_MESSAGE`.
 */
export function useUnsavedChangesPrompt(isDirty, message = UNSAVED_CHANGES_MESSAGE) {
  useUnsavedChangesWarning(isDirty);

  const router = useContext(UNSAFE_DataRouterContext)?.router ?? null;
  const routerState = useContext(UNSAFE_DataRouterStateContext);
  // Blocker keys are per-router and must be unique. `useId` is stable for the
  // life of this component and needs no effect to mint it, which matters now
  // that the React Compiler rules forbid seeding state from an effect (#182).
  const blockerKey = `unsaved-changes-${useId()}`;

  // One blocker per mounted editor, removed on unmount so a page the user has
  // never typed into cannot inherit a stale guard.
  useEffect(() => {
    if (!router) return undefined;
    return () => router.deleteBlocker(blockerKey);
  }, [router, blockerKey]);

  useEffect(() => {
    if (!router) return;
    // Only a change of page counts. A navigation that keeps the same pathname
    // is the page talking to itself — `?tab=`, or the `#recording` anchor —
    // and prompting there would be nonsense.
    router.getBlocker(
      blockerKey,
      ({ currentLocation, nextLocation }) =>
        isDirty && currentLocation.pathname !== nextLocation.pathname,
    );
  }, [router, blockerKey, isDirty]);

  const blocker = blockerKey ? routerState?.blockers?.get(blockerKey) : undefined;

  useEffect(() => {
    if (blocker?.state !== "blocked") return;
    // The edit was saved between the click and this effect — let it through.
    if (!isDirty) {
      blocker.reset();
      return;
    }
    // `window.confirm` is the convention across this codebase for a
    // destructive confirmation; a design-system dialog is a later step.
    if (window.confirm(message)) {
      // Deferred, as React Router does in its own `usePrompt`: `proceed()`
      // starts a navigation, and starting one from inside the effect that is
      // reacting to the blocked state re-enters the router mid-commit.
      setTimeout(blocker.proceed, 0);
    } else {
      blocker.reset();
    }
  }, [blocker, isDirty, message]);
}

export default useUnsavedChangesWarning;
