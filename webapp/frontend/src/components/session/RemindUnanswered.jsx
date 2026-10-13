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

const clock = (d) => d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const dayAndClock = (d) =>
  d.toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });

/** "Reminded 5 people at 8:02 pm." — in the reader's own zone. */
export const remindedLine = (count, at) =>
  `Reminded ${count} ${count === 1 ? "person" : "people"} at ${clock(new Date(at))}.`;

/** When the limit lets the next one go, or null if it already does. */
export function nextAllowed(nudgedAt, now = Date.now()) {
  if (!nudgedAt) return null;
  const again = Date.parse(nudgedAt) + NUDGE_INTERVAL_MS;
  return again > now ? new Date(again) : null;
}

export default function RemindUnanswered({ session, roster, isGm, className, onSent }) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);
  const [failure, setFailure] = useState(null);
  // What the server last said it did, until the session is read again.
  const [sentAt, setSentAt] = useState(null);

  const unanswered = roster.filter((r) => r.role !== "gm" && r.status == null).length;
  if (!isGm || !rsvpOpen(session) || session.status !== "confirmed") return null;
  if (unanswered === 0) return null;

  const again = nextAllowed(sentAt ?? session.rsvp_nudged_at);
  const reasonId = `remind-why-${session.id}`;

  const send = async () => {
    setBusy(true);
    setFailure(null);
    try {
      const result = await remindUnanswered(session.id);
      setSaid(remindedLine(result.reminded, result.at));
      setSentAt(result.at);
      await onSent?.();
    } catch (err) {
      setFailure(err?.message || "That did not send. Try again in a minute.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={className}>
      <Button
        onClick={send}
        disabled={busy || again != null}
        aria-describedby={again ? reasonId : undefined}
      >
        <Icon name="vote" /> {busy ? "Reminding…" : "Remind who hasn’t answered"}
      </Button>
      {again && (
        <p className="faint" id={reasonId}>
          {said ? `${said} ` : "People were reminded recently. "}
          You can remind them again after {dayAndClock(again)}.
        </p>
      )}
      {!again && said && <p className="faint">{said}</p>}
      {failure && (
        <p className="faint" role="alert">
          {failure}
        </p>
      )}
    </div>
  );
}
