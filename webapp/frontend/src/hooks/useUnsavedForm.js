/**
 * Whether a form holds something its last save doesn't (#1820).
 *
 *   const [dirty, settle] = useUnsavedForm(form);
 *   useLeaveGuard(dirty, "Email")
 *   …after a save: settle(theFormAsItWasSaved)
 *
 * It starts from the form as first drawn. `settle` takes the form as the save
 * left it, so a box typed in while the save was on its way still counts.
 * A number and its text are the same value: a box holds text once it is typed in.
 */

import { useCallback, useState } from "react";

const written = (form) => JSON.stringify(form, (_key, value) => (typeof value === "number" ? String(value) : value));

export function useUnsavedForm(form) {
  const now = written(form);
  const [saved, setSaved] = useState(now);
  const settle = useCallback((asSaved) => setSaved(written(asSaved)), []);
  return [now !== saved, settle];
}
