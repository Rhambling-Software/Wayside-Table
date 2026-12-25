/**
 * Guards against an unsaved edit being thrown away (#410, #464, D22).
 *
 * Two hooks, because the two exits from a half-written edit are different
 * problems with different tools:
 *
 * - `useUnsavedChangesWarning` covers leaving the *site* — a tab close, a
 *   reload, a typed URL — with a `beforeunload` handler (`SH-035`).
 * - `useUnsavedChangesPrompt` adds the in-app case on top (`SH-036`): a click
 *   on the Contents, a Back button, any `navigate()` inside the SPA. The
 *   browser never sees those, so `beforeunload` never fires and the draft used
 *   to vanish with no prompt at all (#464).
 *
 * Two limits of the `beforeunload` half, worth knowing before relying on it:
 *
 * - Browsers ignore the returned string. The user sees the browser's own
 *   "Leave site?" dialog, so the message cannot explain what is at stake, and
 *   its words are not ours to set. The in-app half has no such limit, which is
 *   why it can name what will be lost.
 * - The dialog only appears if the user has interacted with the page. Someone
 *   who opens a tab and immediately closes it is never prompted — which is
 *   fine, because they have not typed anything either.
 *
 * Both are armed only while `isDirty` is true, so neither ever interrupts
 * someone with nothing to lose.
 *
 * ## The in-app prompt is D22's dialog, not `window.confirm`
 *
 * "Leave without saving? — Your changes to General are not saved." with Stay
 * and Leave without saving (`SH-036`, `IS-371`). A hook cannot draw, so the
 * dialog lives once at the root of the app (`ui/LeavePrompt`, mounted in
 * `App.jsx`'s `RootProviders`) and this hook asks it through
 * `LeavePromptContext`. A page rendered with no host above it — the component
 * tests that mount one page under their own router — falls back to
 * `window.confirm` with the same words, so the guard never silently stops
 * guarding for want of a dialog.
 */

import { fragmentId } from "../utils/fragment.js";
import { createContext, useContext, useEffect, useId, useRef } from "react";
import {
  UNSAFE_DataRouterContext,
  UNSAFE_DataRouterStateContext,
} from "react-router";
import { SECTION_ALIASES } from "../shell/useContents.js";
import { registerUnsavedWork } from "./unsavedWork.js";

/** The dialog's title (`SH-036`). */
export const LEAVE_TITLE = "Leave without saving?";

/**
 * The sentence under it: what is about to be lost, by name where the caller
 * has one ("Your changes to General are not saved.") and in general terms
 * where it has not. The drawing puts the section's name in the sentence; a
 * caller that is not a section passes whatever a person would call the thing
 * they were editing — "the story", "your profile".
 */
export function leaveSentence(what) {
  return what ? `Your changes to ${what} are not saved.` : "Your changes on this page are not saved.";
}

/**
 * Kept for anything that still imports it: the words the in-app prompt uses
 * when the caller names nothing.
 */
export const UNSAVED_CHANGES_MESSAGE = `${LEAVE_TITLE} ${leaveSentence()}`;

/**
 * How a guard reaches the dialog. `null` means no host is mounted, which is
 * what makes the `window.confirm` fallback happen.
 *
 * The value is `{ ask(request), withdraw(key) }`, where a request is
 * `{ key, what, stay, leave }`: the host draws the dialog for the latest
 * request and calls exactly one of `stay` / `leave`.
 */
export const LeavePromptContext = createContext(null);

export function useUnsavedChangesWarning(isDirty) {
  useEffect(() => {
    if (!isDirty) return undefined;

    // Also tell the automatic update there is something to lose (#1341).
    const withdraw = registerUnsavedWork();

    const handler = (event) => {
      // preventDefault is the modern signal; returnValue is kept for older
      // browsers that still gate the prompt on it.
      event.preventDefault();
      event.returnValue = "";
      return "";
    };

    window.addEventListener("beforeunload", handler);
    return () => {
      window.removeEventListener("beforeunload", handler);
      withdraw();
    };
  }, [isDirty]);
}

/**
 * Whether a navigation from `current` to `next` leaves the edit behind.
 *
 * A change of page, and — `IS-371` — a change of *view* on the same page: a
 * `?tab=` switch, or a hash that is not somewhere on this page (hash-routed
 * tabs). What is **not** a leave is a hash that names a place on the page
 * you are already on: Profile's Contents entries are `/profile#p-when` and
 * friends, jumps down one long page with every form still mounted, and
 * asking "Leave without saving?" there would be asking about a leave that is
 * not happening.
 *
 * A place goes by the shell's other names for it too (`SECTION_ALIASES`): the
 * bell's panel has linked to `/profile#notifications` since #655, the page's
 * section is `p-notify`, and the frame treats the two as one place. So does
 * this, or a dirty Profile asked "Leave without saving?" of somebody following
 * the bell's own link down the page they were already on.
 */
export function leavesTheEdit(current, next) {
  if (current.pathname !== next.pathname) return true;
  if (current.search !== next.search) return true;
  if (current.hash === next.hash) return false;
  const id = fragmentId(next.hash);
  if (!id) return false;
  if (typeof document === "undefined") return true;
  const alias = Object.hasOwn(SECTION_ALIASES, id) ? SECTION_ALIASES[id] : null;
  const here = document.getElementById(id) ?? (alias ? document.getElementById(alias) : null);
  return here === null;
}

/**
 * Everything `useUnsavedChangesWarning` does, plus D22's dialog before an
 * in-app navigation discards the edit.
 *
 * Why this is not simply React Router's `useBlocker`: that hook asserts it is
 * inside a data router and throws otherwise, and there is no public way to ask
 * "am I in one?" first — so a page using it could no longer be rendered on its
 * own in a test (or anywhere else) under a plain `<MemoryRouter>`. It would
 * crash rather than degrade. So we read the data router off its context
 * ourselves, treat "no data router" as "no in-app blocking", and register the
 * blocker through the router's own public `getBlocker`/`deleteBlocker`. The
 * app mounts `createBrowserRouter` (see App.jsx), so in the browser the
 * blocking half is always live; it is only the component tests that mount a
 * page under `<MemoryRouter>` which fall back to unload-only.
 *
 * @param isDirty Whether there is an unsaved edit to protect.
 * @param what    What the edit is of, for the sentence ("General", "the
 *                story"). Optional; without it the sentence says "this page".
 */
export function useUnsavedChangesPrompt(isDirty, what) {
  useUnsavedChangesWarning(isDirty);

  const router = useContext(UNSAFE_DataRouterContext)?.router ?? null;
  const routerState = useContext(UNSAFE_DataRouterStateContext);
  const host = useContext(LeavePromptContext);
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
    router.getBlocker(
      blockerKey,
      ({ currentLocation, nextLocation }) => isDirty && leavesTheEdit(currentLocation, nextLocation),
    );
  }, [router, blockerKey, isDirty]);

  const blocker = blockerKey ? routerState?.blockers?.get(blockerKey) : undefined;

  // The latest words, read when the dialog is answered rather than captured
  // when it opened, so a name that settles a render later is still the one
  // shown.
  const whatRef = useRef(what);
  useEffect(() => {
    whatRef.current = what;
  });

  useEffect(() => {
    if (blocker?.state !== "blocked") return undefined;
    // Deferred, as React Router does in its own `usePrompt`: `proceed()`
    // starts a navigation, and starting one from inside the effect that is
    // reacting to the blocked state re-enters the router mid-commit.
    const leave = () => setTimeout(blocker.proceed, 0);
    // The edit was saved between the click and this effect: nothing is lost
    // any more, so the navigation the person asked for goes ahead.
    if (!isDirty) {
      leave();
      return undefined;
    }
    if (!host) {
      if (window.confirm(`${LEAVE_TITLE} ${leaveSentence(whatRef.current)}`)) leave();
      else blocker.reset();
      return undefined;
    }
    host.ask({ key: blockerKey, what: whatRef.current, stay: () => blocker.reset(), leave });
    // Withdrawn if this editor goes away with the question still open, so the
    // dialog never outlives the thing it is asking about.
    return () => host.withdraw(blockerKey);
  }, [blocker, isDirty, host, blockerKey]);
}

export default useUnsavedChangesWarning;
