/**
 * First-run setup, as far as the rest of the app needs to know about it
 * (PUB-8, `IS-251`–`IS-258`, D70).
 *
 * Two things live here rather than in `pages/Setup.jsx`, and both because
 * something other than the wizard reads them:
 *
 * - **The step table.** Admin names the steps that are still waiting
 *   (`IS-258`), and Admin must not pull the whole wizard into its chunk to do
 *   it. One table, so the words on the two pages cannot drift.
 * - **The offer.** Home sends an administrator on a brand-new server to the
 *   wizard, once. Home is where somebody lands after signing in for the first
 *   time, and a server nobody can find the setup for is a server nobody sets
 *   up.
 */

import { useEffect, useRef } from "react";
import { useNavigate } from "react-router";
import { fetchSetupState } from "./api/setup.js";

/**
 * The six steps the server records, in the order the wizard walks them
 * (`settings_service.SETUP_STEPS`), plus the words each one is described by.
 *
 *   id       what `POST /api/setup/steps/{step}` takes
 *   chip     the step strip's label — the drawing's, which is not always the
 *            page's own heading ("AI" for "The models")
 *   title    the step's `<h1>`
 *   short    the step's name inside a sentence, for Admin's waiting list
 *   waiting  what is true of this server while the step is undone: the thing
 *            that is missing, then what that costs. The drawing writes two of
 *            them (backups, the transcriber); the other four are in its voice.
 *   fix      the link that goes back to it
 *   admin    the Admin tab that does the same job once setup is finished
 *            (D108), or null for the two steps that are only ever asked
 *            during setup: confirming who you are, and the key's checkbox.
 *            Nothing in Admin does either, so a skip of one is not waiting
 *            there — a row nobody can clear is the nag D70 rules out.
 *   next     the way on, in the drawing's own words — written down rather than
 *            built from the next step's chip, which would give "Next: ai"
 */
export const SETUP_STEPS = [
  {
    id: "you",
    chip: "You",
    title: "You",
    short: "your own account",
    waiting: [
      "Your account was not confirmed.",
      "It is still this server's first administrator.",
    ],
    fix: "Look at it",
    admin: null,
    next: "Next: backups",
  },
  {
    id: "backups",
    chip: "Backups",
    title: "Backups",
    short: "backups",
    waiting: ["Backups are not set up.", "Nothing is being copied anywhere."],
    fix: "Set them up",
    // `adminSections.js`'s section id, not the old tab name — `adminStepHref`
    // builds `/admin/<id>` directly (D108, R1-8, lane 9 page 4a).
    admin: "backup",
    next: "Next: the key",
  },
  {
    id: "key",
    chip: "The key",
    title: "Keep this key safe",
    short: "the key",
    waiting: [
      "The key was not checked.",
      "A backup restored without it cannot read the bot's token, the AI keys or the mail password.",
    ],
    fix: "Check it",
    admin: null,
    next: "Next: what is kept",
  },
  {
    id: "retention",
    chip: "What is kept",
    title: "What is kept, and for how long",
    short: "what is kept",
    waiting: [
      "Nothing was said about what is kept.",
      "Every campaign starts from this server's defaults.",
    ],
    fix: "Say now",
    admin: "recording",
    next: "Next: AI",
  },
  {
    id: "ai",
    chip: "AI",
    title: "The models",
    short: "the models",
    waiting: [
      "No transcriber.",
      "Sessions can be recorded, but nothing will turn them into text.",
    ],
    fix: "Set it up",
    admin: "ai",
    next: "Next: Discord",
  },
  {
    id: "discord",
    chip: "Discord",
    title: "Discord",
    short: "Discord",
    waiting: [
      "Discord is not connected.",
      "A campaign can still be scheduled by email, but there is nothing to record a session with.",
    ],
    fix: "Connect it",
    admin: "discord",
    next: "Next: done",
  },
];

/** The seventh thing on the strip. Not a step: nothing is recorded for it. */
export const READY = { id: "ready", chip: "Done", title: "Ready" };

export const setupStep = (id) => SETUP_STEPS.find((s) => s.id === id) ?? null;

/** Where `/setup` opens on a given step. Admin and Ready both link this way. */
export const setupStepHref = (id) => `/setup?step=${encodeURIComponent(id)}`;

/**
 * Where a skipped step is finished once setup is (R1-8, D108): the Admin
 * section that does its job, or null. The wizard is closed by then —
 * `/setup` goes to Admin and the server refuses its writes — so a link back
 * into it would lead nowhere. Saving in that section is what takes the step
 * off the list.
 *
 * `admin` is `adminSections.js`'s section id, not the old `?tab=` value —
 * lane 9 page 4a's addresses are contracts (paths, build plan §2.4), so this
 * builds `/admin/<id>` directly rather than a redirect through `?tab=`.
 */
export const adminStepHref = (id) => {
  const section = setupStep(id)?.admin;
  return section ? `/admin/${section}` : null;
};

/** "backups, the models and Discord" — a list a sentence can carry. */
export function namesOf(ids) {
  const names = ids.map((id) => setupStep(id)?.short).filter(Boolean);
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * Whether a state is *pristine*: the wizard has never been touched. Nothing
 * done, nothing skipped, never finished.
 */
export const isPristine = (state) =>
  Boolean(state) &&
  !state.completed_at &&
  (state.done?.length ?? 0) === 0 &&
  (state.skipped?.length ?? 0) === 0;

/* The offer is made once per tab. Not once per mount — Home is where every
   navigation ends up, and a redirect that fires every time you get back to it
   is a trap rather than an offer (D70: it reminds, it never blocks). Not
   persisted beyond the session either: a browser that is closed and reopened
   on a server that is still untouched should still be told. */
const OFFERED = "qb:setup:offered";

function alreadyOffered() {
  try {
    return window.sessionStorage.getItem(OFFERED) === "1";
  } catch {
    // A browser with storage switched off. The offer then happens once per
    // mount instead, which is the ref below; better than not at all.
    return false;
  }
}

function markOffered() {
  try {
    window.sessionStorage.setItem(OFFERED, "1");
  } catch {
    /* as above */
  }
}

/**
 * Send this administrator to `/setup`, once, if this server has never been
 * set up.
 *
 * **Why two conditions and not one.** The wizard's own state being pristine is
 * the obvious signal, and on its own it is wrong: every Wayside Table that
 * predates the wizard is pristine too, so an instance that has been running
 * for a year would bounce its administrator into "Setting up this server" on
 * the day it upgraded. So the offer also asks whether this administrator has
 * anything at all — no campaign, none archived, nothing in the bin — which is
 * what a first boot actually looks like and what no established server looks
 * like. `enabled` is that half; this hook asks the server for the other.
 *
 * Nothing is written by asking, and nothing here blocks: the page it lands on
 * is a page with a way off it, and the offer is not made a second time.
 */
export function useFirstRunOffer(enabled) {
  const navigate = useNavigate();
  const asked = useRef(false);

  useEffect(() => {
    if (!enabled || asked.current) return undefined;
    asked.current = true;
    if (alreadyOffered()) return undefined;

    let alive = true;
    fetchSetupState()
      .then((state) => {
        if (!alive || !isPristine(state)) return;
        markOffered();
        navigate("/setup", { replace: true });
      })
      // A server whose backend does not have the endpoint, or an account that
      // turns out not to be an admin after all. Neither is something to tell
      // somebody about on the page they just opened.
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [enabled, navigate]);
}
