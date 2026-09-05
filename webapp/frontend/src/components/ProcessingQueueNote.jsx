/**
 * ProcessingQueueNote — "queued, about twenty minutes" instead of silence (#356).
 *
 * Groups play on the same two evenings, so recordings arrive in a burst against
 * a transcriber that serves one at a time. That is fine — a backlog costs
 * latency, and nobody needs their recap within thirty seconds — but before this
 * the wait was indistinguishable from a hang. Same "Processing…" pill, same
 * silence, for twenty minutes, whether the pipeline was working through a queue
 * or had died. GMs reasonably concluded the second and hit Retry, which put
 * another session into the same queue.
 *
 * So this says which of the two it is. It renders only while the backend is
 * actually reporting a wait (`processing_wait` on the session, present only
 * while something is queued), and the session page already re-polls every five
 * seconds while processing, so the estimate updates itself with no timer here.
 *
 * The estimate is deliberately vague. It comes from a median of recent hold
 * times against a queue position — honest about the order of magnitude and
 * nothing more — so it is rounded to minutes and hedged with "about". A precise
 * number that turns out wrong is worse than an approximate one that does not
 * claim to be precise.
 */

const KIND_LABELS = {
  asr: "transcription",
  llm: "the AI",
};

export function describeWait(wait) {
  if (!wait) return null;
  const position = Number(wait.position) || 0;
  const seconds = Number(wait.estimated_seconds) || 0;

  const ahead =
    position > 1
      ? `Queued behind ${position - 1} other session${position - 1 === 1 ? "" : "s"}`
      : "Waiting for a free slot";

  // Under a minute reads as "any moment now" rather than "about 0 minutes".
  let when = "";
  if (seconds >= 60) {
    const minutes = Math.max(1, Math.round(seconds / 60));
    when = ` — about ${minutes} minute${minutes === 1 ? "" : "s"}`;
  } else if (seconds > 0) {
    when = " — about a minute";
  }

  const what = KIND_LABELS[wait.kind] || "a provider";
  return `${ahead} for ${what}${when}.`;
}

export default function ProcessingQueueNote({ wait }) {
  const text = describeWait(wait);
  if (!text) return null;

  return (
    <p
      data-testid="processing-queue-note"
      className="rounded-lg bg-yellow-900/20 border border-yellow-900/50 px-3 py-2 text-xs text-yellow-300"
    >
      {text} Nothing is stuck — there is no need to retry.
    </p>
  );
}
