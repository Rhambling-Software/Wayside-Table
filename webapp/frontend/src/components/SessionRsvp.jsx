/**
 * SessionRsvp — "Are you in?", for the person reading the page (#370).
 *
 * RSVP is a named step of the session lifecycle, and until this the only way to
 * take it was to react ✅/❌ to a Discord embed. A group that does not live in
 * Discord, or a player who never linked their account, could not answer at all,
 * and nobody — not even the GM — could see the roster in the web app.
 *
 * Three deliberate choices:
 *
 *  - **Yes / Maybe / No, not a checkbox.** "Maybe" is the answer most often
 *    true a week out, and a two-state control forces it into a lie either way.
 *  - **The roster is visible to everyone**, not just the GM. Knowing that three
 *    people have said yes is how the fourth decides.
 *  - **Confirmation is inline and quiet.** A saved RSVP says so next to the
 *    control and fades from the reading order; it never interrupts with an
 *    `alert()`, which is what the older attendance controls did.
 *
 * Renders nothing at all unless the session is confirmed or tentative — those
 * are the two states where "are you coming?" has an answer. Vote-mode proposed
 * sessions are excluded on purpose: their time-slot vote already asks it.
 */

import { useEffect, useState } from "react";
import { fetchRsvps, setMyRsvp } from "../api/sessions.js";

const CHOICES = [
  { value: "yes", label: "Yes" },
  { value: "maybe", label: "Maybe" },
  { value: "no", label: "No" },
];

const STATUS_LABELS = {
  yes: "Yes",
  maybe: "Maybe",
  no: "No",
};

const STATUS_CLASSES = {
  yes: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300",
  maybe: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300",
  no: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-400",
};

/** True when this session is at a point where an RSVP means something.
 *
 * Mirrors `_rsvp_is_open` in routers/sessions.py. The backend is the authority
 * — it 400s a write it considers closed — so drift costs a rejected click with
 * a clear message, never a silently-lost answer.
 */
export function rsvpIsOpen(session) {
  if (!session) return false;
  if (session.status === "confirmed") return true;
  return session.scheduling_mode === "tentative" && session.status === "proposed";
}

export default function SessionRsvp({ session, currentUserId }) {
  const [roster, setRoster] = useState(null);
  const [saving, setSaving] = useState(null); // the status being written
  const [confirmation, setConfirmation] = useState(null);
  const [error, setError] = useState(null);

  const open = rsvpIsOpen(session);
  const sessionId = session?.id;

  useEffect(() => {
    if (!open || !sessionId) return undefined;
    const controller = new AbortController();
    fetchRsvps(sessionId, { signal: controller.signal })
      .then((rows) => setRoster(rows ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [open, sessionId]);

  if (!open) return null;

  const mine = (roster ?? []).find((r) => r.user_id === currentUserId);
  const myStatus = mine?.status ?? null;

  const handleChoose = async (status) => {
    setSaving(status);
    setError(null);
    setConfirmation(null);
    try {
      const saved = await setMyRsvp(sessionId, status);
      setRoster((prev) => {
        const rows = prev ?? [];
        return rows.some((r) => r.user_id === saved.user_id)
          ? rows.map((r) => (r.user_id === saved.user_id ? { ...r, ...saved } : r))
          : [...rows, saved];
      });
      setConfirmation(
        status === "yes"
          ? "Saved — you're in."
          : status === "maybe"
            ? "Saved — you're a maybe."
            : "Saved — you're out.",
      );
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(null);
    }
  };

  const answered = (roster ?? []).filter((r) => r.status);

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Are you in?</h3>
        {roster !== null && (
          <span className="text-xs text-gray-500 dark:text-gray-500">
            {`${answered.length} of ${roster.length} answered`}
          </span>
        )}
      </div>

      <div role="group" aria-label="Your RSVP" className="flex gap-2">
        {CHOICES.map((choice) => {
          const selected = myStatus === choice.value;
          return (
            <button
              key={choice.value}
              type="button"
              aria-pressed={selected}
              disabled={saving !== null}
              onClick={() => handleChoose(choice.value)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:opacity-50 ${
                selected
                  ? "bg-indigo-600 text-white"
                  : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"
              }`}
            >
              {saving === choice.value ? "Saving…" : choice.label}
            </button>
          );
        })}
      </div>

      {confirmation && (
        <p role="status" className="text-xs text-green-700 dark:text-green-400">
          {confirmation}
        </p>
      )}
      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {roster !== null && roster.length > 0 && (
        <ul className="space-y-1.5 border-t border-gray-200 dark:border-gray-800 pt-3">
          {roster.map((r) => (
            <li key={r.user_id} className="flex items-center justify-between gap-2">
              <span className="text-sm truncate">{r.display_name}</span>
              <span
                className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  r.status
                    ? STATUS_CLASSES[r.status]
                    : "bg-gray-200 dark:bg-gray-800 text-gray-500 dark:text-gray-500"
                }`}
              >
                {r.status ? STATUS_LABELS[r.status] : "No answer"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
