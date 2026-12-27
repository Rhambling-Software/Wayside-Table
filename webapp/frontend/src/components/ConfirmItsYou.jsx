/**
 * "Confirm it's you" (#1148, D421), drawn once for the whole app.
 *
 * Some changes need a code from the last 10 minutes: the address, deleting the
 * account, handing over a campaign or the server. The API client asks here when
 * the server refuses one for that, and sends it again after a yes
 * (`setConfirmHandler`), so the page that made the change only waits.
 */

import { useEffect, useRef, useState } from "react";
import { Button, InlineError, Modal, useAsync } from "../ui/index.js";
import { setConfirmHandler } from "../api/client.js";
import { askToConfirm, confirmItsMe } from "../api/signIn.js";
import { withNext } from "../hooks/useSignInLink.js";
import { CodeEntry, NotSent, askTrouble } from "./CodeEntry.jsx";

export function ConfirmItsYou() {
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(null);
  // The provider's name ("" without one), or null when it can't be used.
  const [provider, setProvider] = useState(null);
  // Everyone waiting for the answer: two changes can be refused together.
  const waiting = useRef([]);

  const ask = useAsync(async () => {
    const answer = await askToConfirm();
    setSent((was) => ({ ...answer, count: (was?.count ?? 0) + 1 }));
    return true;
  });

  useEffect(
    () =>
      setConfirmHandler(
        ({ ways, provider_name: name }) =>
          new Promise((resolve) => {
            setProvider(ways?.includes("provider") ? name : null);
            waiting.current.push(resolve);
            setOpen(true);
          }),
      ),
    [],
  );

  const answer = (yes) => {
    setOpen(false);
    setSent(null);
    ask.reset();
    waiting.current.splice(0).forEach((resolve) => resolve(yes));
  };
  const onCode = async (code) => {
    await confirmItsMe(code);
    answer(true);
  };

  const { onField, notSent, other } = askTrouble(ask);
  return (
    // Inside `.qb` for the kit's type: this is drawn outside every page.
    <div className="qb">
      <Modal
        open={open}
        onClose={() => answer(false)}
        title="Confirm it’s you"
        actions={
          <>
            <Button onClick={() => answer(false)}>Cancel</Button>
            {!sent && (
              <Button variant="primary" busy={ask.busy} onClick={() => ask.run()}>
                {ask.busy ? "Sending…" : "Email me a code"}
              </Button>
            )}
          </>
        }
      >
        {open &&
          (sent ? (
            <CodeEntry sent={sent} ask={ask} onCode={onCode} label="Confirm" busyLabel="Confirming…" />
          ) : (
            <>
              {notSent && <NotSent />}
              <p>This change needs a new code. Wayside Table emails it to the address you sign in with.</p>
              {(onField || other) && <InlineError>{onField || other}</InlineError>}
              {provider !== null && (
                <p>
                  You can also{" "}
                  <a
                    href={withNext("/auth/login", { next: location.pathname + location.search, again: true })}
                    rel="external"
                  >
                    sign in again with {provider || "your identity provider"}
                  </a>
                  . You come back to this page, and can then make the change.
                </p>
              )}
            </>
          ))}
      </Modal>
    </div>
  );
}
