/**
 * FirstRunChecklist — the four things a new campaign needs before it works (#387).
 *
 * Creating a campaign put a GM on a page with an Edit form, a member list of
 * one and an empty session list, and nothing anywhere said that a timezone
 * wants setting, that there is an invite link, that Discord has to be wired up
 * from both ends, or that sessions are the thing everything else hangs off.
 * Each of those is discoverable on its own; the combination is not.
 *
 * Every item derives its "done" from data the campaign page has already
 * loaded — there is no checklist state on the server, so nothing can drift out
 * of sync with reality, and a GM who did all four before this shipped never
 * sees the card at all.
 *
 * Dismissal is per campaign in localStorage. It is deliberately not a user
 * setting on the server: it is a UI preference on one device about one
 * campaign, and it does not deserve a migration. Reads and writes are wrapped
 * because localStorage throws outright in a private window on some browsers,
 * and a storage failure must not take the campaign page down with it.
 */

import { useState } from "react";

const dismissKey = (campaignId) => `qb:firstRunDismissed:${campaignId}`;

function readDismissed(campaignId) {
  try {
    return localStorage.getItem(dismissKey(campaignId)) === "1";
  } catch {
    return false;
  }
}

/**
 * The four items, in the order a campaign needs them.
 *
 * Exported for the tests, and because the derivation is the interesting part:
 * "invite players" is `memberCount > 1` because a campaign starts with exactly
 * its GM, and "connect Discord" accepts either half of the wiring, since a
 * guild ID with no channel or a channel with no guild is a half-finished setup
 * the GM has visibly started.
 */
export function checklistItems({ campaign, memberCount, sessionCount }) {
  return [
    {
      id: "timezone",
      label: "Set the campaign's timezone",
      hint: "So everyone at the table is scheduling against the same clock.",
      done: Boolean(campaign?.timezone),
      action: "Set timezone",
    },
    {
      id: "invite",
      label: "Invite your players",
      hint: "Share the invite link — it works for people without an account yet.",
      done: memberCount > 1,
      action: "Get the invite link",
    },
    {
      id: "discord",
      label: "Connect Discord",
      hint: "Optional, but it is what gets reminders, polls and recaps to the table.",
      done: Boolean(campaign?.guild_id || campaign?.notification_channel_id),
      action: "Connect Discord",
    },
    {
      id: "session",
      label: "Schedule your first session",
      hint: "Propose some times and let the party vote, or pin one down directly.",
      done: sessionCount > 0,
      action: "New session",
    },
  ];
}

export default function FirstRunChecklist({
  campaign,
  memberCount,
  sessionCount,
  onAction,
}) {
  const campaignId = campaign?.id;
  const [dismissed, setDismissed] = useState(() => readDismissed(campaignId));

  const items = checklistItems({ campaign, memberCount, sessionCount });
  const remaining = items.filter((i) => !i.done).length;

  if (dismissed || remaining === 0) return null;

  const dismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(dismissKey(campaignId), "1");
    } catch {
      // Dismissed for this page view either way; it will simply come back.
    }
  };

  return (
    <section
      aria-labelledby="first-run-heading"
      className="mb-4 rounded-xl border border-indigo-200 dark:border-indigo-900/50 bg-indigo-50 dark:bg-indigo-950/30 px-5 py-4"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2
            id="first-run-heading"
            className="text-sm font-semibold text-indigo-800 dark:text-indigo-300"
          >
            Getting this campaign going
          </h2>
          <p className="mt-0.5 text-xs text-indigo-700/80 dark:text-indigo-200/70">
            {remaining} of {items.length} still to do.
          </p>
        </div>
        <button
          type="button"
          onClick={dismiss}
          // Named rather than just "Dismiss": the campaign page can show a
          // second dismissible nudge (the game-system match), and two buttons
          // called "Dismiss" are ambiguous to a screen reader as well as to a test.
          aria-label="Dismiss the setup checklist"
          className="shrink-0 text-xs text-indigo-600/80 dark:text-indigo-300/70 hover:text-indigo-800 dark:hover:text-indigo-200 transition"
        >
          Dismiss
        </button>
      </div>

      <ul className="mt-3 space-y-2">
        {items.map((item) => (
          <li key={item.id} className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p
                className={`text-sm ${
                  item.done
                    ? "text-indigo-700/60 dark:text-indigo-200/50 line-through"
                    : "text-gray-900 dark:text-white"
                }`}
              >
                <span aria-hidden="true" className="mr-1.5">
                  {item.done ? "✓" : "○"}
                </span>
                {item.label}
                <span className="sr-only">{item.done ? " (done)" : " (to do)"}</span>
              </p>
              {!item.done && (
                <p className="mt-0.5 text-xs text-gray-600 dark:text-gray-400">
                  {item.hint}
                </p>
              )}
            </div>
            {!item.done && (
              <button
                type="button"
                onClick={() => onAction?.(item.id)}
                className="shrink-0 rounded-lg border border-indigo-300 dark:border-indigo-800 px-2.5 py-1 text-xs text-indigo-700 dark:text-indigo-300 hover:border-indigo-500 transition"
              >
                {item.action}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
