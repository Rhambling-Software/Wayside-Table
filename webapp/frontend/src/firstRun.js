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
 *   chip     the step's name in the list of steps
 *   title    the step's `<h1>`
 *   lead     the sentence under it, where it needs one
 *   short    the step's name inside a sentence: "Set up backups"
 *   waiting  what is true of this server while the step is undone, or null
 *            when skipping it leaves nothing to do
 *   admin    the Admin section that does the same job once setup is finished
 *            (D108), or null for the two steps only setup asks
 */
export const SETUP_STEPS = [
  {
    id: "you",
    chip: "Your account",
    title: "Your account",
    short: "your account",
    waiting: null,
    admin: null,
  },
  {
    id: "backups",
    chip: "Backups",
    title: "Backups",
    lead: "Wayside Table makes a backup every night.",
    short: "backups",
    waiting: "Nobody has checked this server’s backups.",
    // `adminSections.js`'s section id, not the old tab name — `adminStepHref`
    // builds `/admin/<id>` directly (D108, R1-8, lane 9 page 4a).
    admin: "backup",
  },
  {
    id: "key",
    chip: "Encryption key",
    title: "Encryption key",
    short: "the encryption key",
    waiting:
      "Save a copy of SECRET_KEY from the .env file. Without it, a restored backup can’t read the passwords and keys this server stores.",
    admin: null,
  },
  {
    id: "retention",
    chip: "Recordings and transcripts",
    title: "Recordings and transcripts",
    lead: "How long this server keeps them.",
    short: "how long recordings are kept",
    waiting: "This server uses the standard settings for how long it keeps them.",
    admin: "recording",
  },
  {
    id: "ai",
    chip: "AI",
    title: "AI",
    lead: "Both are optional. Wayside Table’s other features work without AI.",
    short: "AI",
    waiting: "Without AI, Wayside Table can’t transcribe or summarize sessions.",
    admin: "ai",
  },
  {
    id: "discord",
    chip: "Discord",
    title: "Discord",
    lead: "The bot records sessions in voice channels and posts reminders.",
    short: "Discord",
    waiting: "Without the bot, Wayside Table can’t record in Discord or post there.",
    admin: "discord",
  },
];

/** The last of the list. Not a step: nothing is recorded for it. */
export const READY = { id: "ready", chip: "Finish", title: "Wayside Table is ready" };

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
 * for a year would bounce its administrator into "Set up this server" on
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
