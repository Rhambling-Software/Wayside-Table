/**
 * Remind who hasn't answered (D302, #1158) — the GM's button under "Are you
 * in?". One post naming only the people with no answer (or an email, where the
 * group has no Discord), once per session per 12 hours, shared with the
 * automatic nudge. The server enforces the limit; the button shows it first,
 * as its disabled reason, and says what happened afterwards in one quiet line.
 *
 * Shown to a GM, and only while somebody is unanswered: the GM is not asked,
 * so they are not counted.
 */

import { useState } from "react";
import { Button, Icon } from "../../ui/index.js";
import { remindUnanswered } from "../../api/sessions.js";
import { rsvpOpen } from "./roster.js";
import "./session.css";

/** The 12-hour limit, mirrored from the server only to explain the button. */
export const NUDGE_INTERVAL_MS = 12 * 60 * 60 * 1000;

const clock = (d) =>
  d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });
const dayAndClock = (d) =>
  d.toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });

/** "Reminded 5 people at 8:02 pm." — in the reader's own zone. */
export const remindedLine = (count, at) =>
  `Reminded ${count} ${count === 1 ? "person" : "people"} at ${clock(new Date(at))}.`;

/** Nothing was posted: none of them has linked Discord, so Wayside Table is the reminder. */
export const NOBODY_LINKED = "None of them has linked Discord, so Wayside Table reminded them in the app.";

/** When the limit lets the next one go, or null if it already does. */
export function nextAllowed(nudgedAt, now = Date.now()) {
  if (!nudgedAt) return null;
  const again = Date.parse(nudgedAt) + NUDGE_INTERVAL_MS;
  return again > now ? new Date(again) : null;
}

/**
 * `unanswered`, when the page has it from the server (This week's
 * `gm.unanswered_players`), is the count of people the reminder would reach,
 * and replaces the count read off the roster.
 */
export default function RemindUnanswered({
  session,
  roster,
  isGm,
  className,
  onSent,
  unanswered: unansweredFromServer,
}) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);
  const [failure, setFailure] = useState(null);
  // What the server last said it did, until the session is read again.
  const [sentAt, setSentAt] = useState(null);

  const unanswered =
    unansweredFromServer ?? roster.filter((r) => r.role !== "gm" && r.status == null).length;
  if (!isGm || !rsvpOpen(session) || session.status !== "confirmed") return null;
  if (unanswered === 0) return null;

  const again = nextAllowed(sentAt ?? session.rsvp_nudged_at);

  const send = async () => {
    setBusy(true);
    setFailure(null);
    try {
      const result = await remindUnanswered(session.id);
      setSaid(result.via === "app" ? NOBODY_LINKED : remindedLine(result.reminded, result.at));
      setSentAt(result.at);
      await onSent?.();
    } catch (err) {
      setFailure(err?.message || "Wayside Table couldn’t send the reminder. Try again in 1 minute.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={className}>
      <Button
        busy={busy}
        onClick={send}
        why={again ? `You can remind them again after ${dayAndClock(again)}.` : undefined}
      >
        <Icon name="vote" /> {busy ? "Reminding…" : "Remind who hasn’t answered"}
      </Button>
      <div role="status">{said && <p className="faint">{said}</p>}</div>
      {failure && (
        <p className="faint" role="alert">
          {failure}
        </p>
      )}
    </div>
  );
}
