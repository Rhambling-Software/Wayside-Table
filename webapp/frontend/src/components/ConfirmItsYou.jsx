/**
 * "Confirm it's you" (#1148, D421), drawn once for the whole app.
 *
 * Some changes need a code or a passkey from the last 10 minutes: the address,
 * the passkeys, deleting the account, handing over a campaign or the server. The API client asks here when
 * the server refuses one for that, and sends it again after a yes
 * (`setConfirmHandler`), so the page that made the change only waits.
 */

import { useEffect, useRef, useState } from "react";
import { Button, InlineError, Modal, useAsync } from "../ui/index.js";
import { ApiError, setConfirmHandler } from "../api/client.js";
import { confirmWithPasskey } from "../api/passkeys.js";
import { askToConfirm, confirmItsMe } from "../api/signIn.js";
import { withNext } from "../hooks/useSignInLink.js";
import { canUsePasskeys } from "../passkeys.js";
import { CodeEntry, NotSent, askTrouble, said } from "./CodeEntry.jsx";

const NEEDS = {
  passkey: "This change needs your passkey.",
  code: "This change needs a new code. Wayside Table emails it to the address you sign in with.",
  passkeycode: "This change needs a passkey or a new code.",
  "": "This change needs a new check of who you are.",
};

const passkeyTrouble = (error) =>
  error instanceof ApiError ? said(error, "check the passkey") : "The passkey wasn’t used. Try again.";

export function ConfirmItsYou() {
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(null);
  const [can, setCan] = useState({});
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
            setCan({
              passkey: ways?.includes("passkey") && canUsePasskeys(),
              code: ways?.includes("code"),
              provider: ways?.includes("provider"),
              name: name || "your identity provider",
            });
            waiting.current.push(resolve);
            setOpen(true);
          }),
      ),
    [],
  );

  const passkey = useAsync(async () => {
    await confirmWithPasskey();
    return true;
  });

  const answer = (yes) => {
    setOpen(false);
    setSent(null);
    ask.reset();
    passkey.reset();
    waiting.current.splice(0).forEach((resolve) => resolve(yes));
  };
  const onPasskey = async () => {
    if (await passkey.run()) answer(true);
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
            {!sent && can.code && (
              <Button
                variant={can.passkey ? undefined : "primary"}
                busy={ask.busy}
                disabled={passkey.busy}
                onClick={() => ask.run()}
              >
                {ask.busy ? "Sending…" : "Email me a code"}
              </Button>
            )}
            {!sent && can.passkey && (
              <Button variant="primary" busy={passkey.busy} disabled={ask.busy} onClick={onPasskey}>
                Use a passkey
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
              <p>{NEEDS[`${can.passkey ? "passkey" : ""}${can.code ? "code" : ""}`]}</p>
              {passkey.failed && <InlineError>{passkeyTrouble(passkey.error)}</InlineError>}
              {(onField || other) && <InlineError>{onField || other}</InlineError>}
              {can.provider && (
                <p>
                  {can.passkey || can.code ? "You can also" : "To go on,"}{" "}
                  <a
                    href={withNext("/auth/login", { next: location.pathname + location.search, again: true })}
                    rel="external"
                  >
                    sign in again with {can.name}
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
