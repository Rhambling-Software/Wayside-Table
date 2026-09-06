/**
 * InlineError — one way to say "this bit failed" (#377).
 *
 * The app had a dozen places where a failed request was indistinguishable from
 * a successful one: a `console.error`, a `.catch(() => {})`, a panel that
 * simply never appeared. The fix in each case is the same shape — a short line
 * of red text beside the control that failed, and, where the action is worth
 * repeating, a button that repeats it — so it lives in one component rather
 * than twelve bespoke divs.
 *
 * Two looks, both already in the codebase before this component existed: plain
 * red text for a failure inside a panel (the wiki lane's #395 errors), and
 * `boxed` for one that owns the top of a page or a form.
 *
 * `message` may be null, in which case nothing renders — callers can hand it
 * their error state directly without guarding.
 */

export default function InlineError({
  message,
  onRetry,
  retryLabel = "Try again",
  boxed = false,
  className = "",
}) {
  if (!message) return null;
  const look = boxed
    ? "rounded-lg border border-red-800 bg-red-900/40 px-3 py-2 text-xs text-red-300"
    : "text-xs text-red-400";
  return (
    <div role="alert" className={`${look}${className ? ` ${className}` : ""}`}>
      <span>{message}</span>
      {onRetry && (
        <>
          {" "}
          <button
            type="button"
            onClick={onRetry}
            className="underline underline-offset-2 transition hover:no-underline"
          >
            {retryLabel}
          </button>
        </>
      )}
    </div>
  );
}
