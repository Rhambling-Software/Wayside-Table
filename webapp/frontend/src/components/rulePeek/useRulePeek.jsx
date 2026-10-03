/**
 * useRulePeek — choosing a rules hit opens it in place (#1033).
 *
 *   const peek = useRulePeek(campaignId);
 *   <Search onOpen={(r, from) => peek.open(r, from) || navigate(r.href)}>
 *     {peek.dialog}
 *   </Search>
 *
 * A search hit of every other kind has an address and is gone to. A rule has
 * none (`href: null`): the app has no page for a rules entry, so until this
 * choosing one did nothing at all. `open(result, from)` takes the hit and says
 * whether it was a rule — `true` and the preview is up, `false` and it is the
 * caller's to navigate. `dialog` is the preview, or null; draw it once,
 * anywhere inside the campaign's own `.qb`.
 *
 * **Focus goes back to the row it was opened from** — `from`, the element
 * `ResultRows` hands over, or whatever had focus. The `Modal` does this
 * itself for a dialog that is there when it is asked for; this one arrives a
 * moment later (below), by which time the preview inside it has taken focus
 * for itself, so what to go back to is remembered here, at the press.
 *
 * The dialog is fetched when the first rule is chosen (`RulePeek.jsx`): the
 * frame uses this on every screen and most visits never open one.
 */

import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";

const RulePeek = lazy(() => import("./RulePeek.jsx"));

export function useRulePeek(campaignId) {
  const [rule, setRule] = useState(null);
  const opener = useRef(null);

  const open = useCallback((result, from) => {
    if (result?.kind !== "rule") return false;
    opener.current = from ?? document.activeElement;
    setRule(result);
    return true;
  }, []);
  const close = useCallback(() => setRule(null), []);

  // After the dialog has gone (and after the Modal's own tidy-up, which runs
  // first): back to the row, if it is still there.
  useEffect(() => {
    if (rule) return;
    const el = opener.current;
    opener.current = null;
    if (el?.isConnected && typeof el.focus === "function") el.focus();
  }, [rule]);

  const dialog = rule ? (
    <Suspense fallback={null}>
      <RulePeek key={rule.id} rule={rule} campaignId={campaignId} onClose={close} />
    </Suspense>
  ) : null;
  return { open, close, dialog };
}
