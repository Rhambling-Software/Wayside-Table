/**
 * LeavePrompt — D22's "Leave without saving?", drawn once for the whole app.
 *
 * Every editor guards itself with `useLeaveGuard` (or the older
 * `useUnsavedChangesPrompt` it is built on), and a hook cannot draw. So the
 * dialog lives here, mounted once at the root, and a guard that catches a
 * navigation asks it through `LeavePromptContext`: which edit, and what to do
 * for each answer. One dialog, one set of words, however many editors.
 *
 * `SH-036` / `IS-371`, as drawn: the title, one sentence naming what is not
 * saved, and two choices. **Stay** comes first and takes focus, so Enter and
 * Escape both keep the work; **Leave without saving** says exactly what it
 * does. Focus goes back where it was when the dialog closes (`IS-296`) —
 * `Modal` does both.
 *
 * `SH-035`, the browser's own "Leave site?" on a tab close or reload, is not
 * this: its words are the browser's, and the `beforeunload` half of the hook
 * is what asks for it.
 */

import { useCallback, useMemo, useState } from "react";
import { LEAVE_TITLE, LeavePromptContext, leaveSentence } from "../../hooks/useUnsavedChangesWarning.jsx";
import { Button } from "../Button/index.jsx";
import { Modal } from "../Modal/index.jsx";

export function LeavePrompt({ children }) {
  const [request, setRequest] = useState(null);

  // Stable, or every guard's effect would re-run on each answer and ask again.
  const ask = useCallback((next) => setRequest(next), []);
  const withdraw = useCallback((key) => setRequest((r) => (r?.key === key ? null : r)), []);
  const value = useMemo(() => ({ ask, withdraw }), [ask, withdraw]);

  const answer = (leaving) => {
    const r = request;
    setRequest(null);
    if (!r) return;
    if (leaving) r.leave();
    else r.stay();
  };

  return (
    <LeavePromptContext.Provider value={value}>
      {children}
      {/* Inside `.qb` for the kit's type, the way every page's dialogs are;
          the dialog is in the top layer, so the wrapper itself has no box. */}
      <div className="qb">
        <Modal
          open={Boolean(request)}
          title={LEAVE_TITLE}
          onClose={() => answer(false)}
          actions={
            <>
              <Button onClick={() => answer(false)}>Stay on this page</Button>
              <Button variant="primary" onClick={() => answer(true)}>
                Leave without saving
              </Button>
            </>
          }
        >
          <p>{leaveSentence(request?.what)}</p>
        </Modal>
      </div>
    </LeavePromptContext.Provider>
  );
}
