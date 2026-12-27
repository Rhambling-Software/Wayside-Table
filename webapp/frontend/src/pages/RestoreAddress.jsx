/**
 * RestoreAddress: `/restore-address#<token>` (#1148, D421).
 *
 * The email to an address that an account stopped using carries this link. Mail
 * scanners open links by themselves, so opening it only says what it would do;
 * the button does it. The token is after the `#`, where no server logs it.
 *
 * It needs no sign-in: the person may have been locked out.
 */

import { useState } from "react";
import { Banner, Busy, Button, InlineError, Stop, useAsync } from "../ui/index.js";
import { lookAtRestoreLink, restoreAddress } from "../api/signIn.js";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { whyNot } from "../utils/plainError.js";
import { SIGN_IN, pageTitle } from "../vocabulary.js";

const TITLE = "Restore this address";

export default function RestoreAddress() {
  const [token] = useState(() => window.location.hash.slice(1));
  const load = useAsync(() => lookAtRestoreLink(token), { immediate: true });
  const restore = useAsync(() => restoreAddress(token));
  useDocumentTitle(pageTitle(TITLE));

  const old = [load, restore].find((r) => r.failed && r.error.status === 410);
  if (old) {
    return (
      <PublicPage head={SIGN_IN}>
        <Stop voice="This link has run out" plain="If you can’t sign in, ask your server’s administrator to set your address." />
      </PublicPage>
    );
  }
  if (load.failed) {
    return (
      <PublicPage head={SIGN_IN}>
        <h1>{TITLE}</h1>
        <InlineError onRetry={load.retry}>{whyNot(load.error, "look up this link")}</InlineError>
      </PublicPage>
    );
  }
  if (!load.result) {
    return (
      <PublicPage footer={false}>
        <Busy>Looking up this link…</Busy>
      </PublicPage>
    );
  }
  if (restore.status === "done") {
    return (
      <PublicPage head={SIGN_IN}>
        <Banner title="Your address is restored">
          Sign in with {restore.result.email}. Every device is signed out, and your passkeys are removed.
        </Banner>
        <div className="row-wrap">
          <Button variant="primary" href="/login">
            {SIGN_IN}
          </Button>
        </div>
      </PublicPage>
    );
  }
  return (
    <PublicPage head={SIGN_IN}>
      <h1>{TITLE}</h1>
      <p className="pub__lead">
        You’ll sign in with <b>{load.result.email}</b> again. Every device will be signed out, and your passkeys will be removed.
      </p>
      <div className="row-wrap">
        <Button variant="primary" busy={restore.busy} onClick={() => restore.run()}>
          {restore.busy ? "Restoring…" : TITLE}
        </Button>
      </div>
      {restore.failed && <InlineError>{whyNot(restore.error, "restore it")}</InlineError>}
    </PublicPage>
  );
}
