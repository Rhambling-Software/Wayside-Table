/**
 * One leave guard for a page with several boxes that can each hold unsaved
 * words (#1820): the posts and the reply of a discussion, the contact and an
 * open notice in Admin. The router consults one guard at a time, so the page
 * has the guard and each box reports to it.
 *
 *   <UnsavedParts>…</UnsavedParts>          once, around the page
 *   useUnsavedPart(dirty, "your reply");    in each box
 *
 * With one box unsaved the dialog names it; with more it says "this page".
 */

import { createContext, useCallback, useContext, useEffect, useId, useState } from "react";
import { useLeaveGuard } from "../ui/useLeaveGuard.js";

const ReportContext = createContext(null);

export function UnsavedParts({ children }) {
  const [parts, setParts] = useState({});
  const report = useCallback((id, what) => {
    setParts((was) => {
      if ((was[id] ?? null) === what) return was;
      const next = { ...was };
      if (what === null) delete next[id];
      else next[id] = what;
      return next;
    });
  }, []);
  const unsaved = Object.values(parts);
  useLeaveGuard(unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined);
  return <ReportContext.Provider value={report}>{children}</ReportContext.Provider>;
}

export function useUnsavedPart(dirty, what) {
  const report = useContext(ReportContext);
  const id = useId();
  useEffect(() => {
    if (!report || !dirty) return undefined;
    report(id, what);
    return () => report(id, null);
  }, [report, id, dirty, what]);
}
