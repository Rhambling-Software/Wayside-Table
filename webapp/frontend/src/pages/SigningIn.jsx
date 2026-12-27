/**
 * Profile → Signing in (HOME-5, #1148, D421): the ways into this account, and
 * the way out of every device.
 *
 * What can be changed depends on the server (`/auth/ways`). Where nobody signs
 * in with a code, this says how they do sign in, and offers only the way out.
 */

import { useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Field,
  Form,
  FormActions,
  InlineError,
  List,
  ListRow,
  Modal,
  useAsync,
} from "../ui/index.js";
import { fetchWays } from "../api/auth.js";
import {
  askForNewAddress,
  fetchHowISignIn,
  signOutEverywhere,
  takeNewAddress,
} from "../api/signIn.js";
import { CodeEntry, NotSent, askTrouble } from "../components/CodeEntry.jsx";
import { whyNot } from "../utils/plainError.js";
import { holdsAudio, useRecorderStatus } from "./session/recorderContext.js";

/** "Sun, Dec 27", with the year when it isn't this one. */
function day(iso) {
  const at = new Date(iso);
  const thisYear = at.getFullYear() === new Date().getFullYear();
  return at.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    ...(thisYear ? {} : { year: "numeric" }),
  });
}

/** The new address, then the code sent to it. Mounted afresh each time it opens. */
function AddressModal({ mine, open, onClose, onDone }) {
  const [address, setAddress] = useState("");
  const [sent, setSent] = useState(null);
  const adding = !mine.email;
  const ask = useAsync(async (to) => {
    const answer = await askForNewAddress(to);
    setSent((was) => ({ ...answer, count: (was?.count ?? 0) + 1 }));
    return true;
  });
  const { onField, notSent, other } = askTrouble(ask);
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={adding ? "Add an email address" : "Change address"}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          {!sent && (
            <Button variant="primary" busy={ask.busy} onClick={() => ask.run(address)}>
              {ask.busy ? "Sending…" : "Email me a code"}
            </Button>
          )}
        </>
      }
    >
      {sent ? (
        <CodeEntry
          sent={sent}
          ask={ask}
          onCode={async (code) => onDone(await takeNewAddress(code))}
          label={adding ? "Add this address" : "Use this address"}
          busyLabel="Saving…"
          onOther={() => {
            ask.reset();
            setSent(null);
          }}
        />
      ) : (
        <Form noValidate onSubmit={() => ask.run(address)}>
          {notSent && <NotSent />}
          <p>
            {adding
              ? "Wayside Table emails a code to it. After that, you can sign in with a code too."
              : "Wayside Table emails a code to the new address. It also emails the old address a link that can restore it for 7 days."}
          </p>
          <Field
            label={adding ? "Email address" : "New email address"}
            type="email"
            autoComplete="email"
            value={address}
            error={onField}
            onChange={(e) => setAddress(e.target.value)}
          />
          {other && <InlineError>{other}</InlineError>}
        </Form>
      )}
    </Modal>
  );
}

function EverywhereModal({ open, onClose }) {
  const out = useAsync(async () => {
    const answer = await signOutEverywhere();
    window.location.assign(answer?.redirect || "/login");
  });
  return (
    <Modal
      open={open}
      onClose={() => !out.busy && onClose()}
      tier="confirm"
      title="Sign out everywhere"
      confirmLabel={out.busy ? "Signing out…" : "Sign out everywhere"}
      busy={out.busy}
      onConfirm={() => out.run()}
    >
      <p>You’ll have to sign in again on every device, including this one.</p>
      {out.failed && <InlineError>{whyNot(out.error, "sign you out")}</InlineError>}
    </Modal>
  );
}

export function SigningIn() {
  const load = useAsync(
    async () => {
      const [mine, ways] = await Promise.all([fetchHowISignIn(), fetchWays()]);
      return { mine, ways };
    },
    { immediate: true },
  );
  const [saved, setSaved] = useState(null); // the answer to a change made here
  const [asking, setAsking] = useState(null); // "address" | "everywhere"
  const [opened, setOpened] = useState(0);
  // Signing out would end a recording on this device (#1726).
  const recording = holdsAudio(useRecorderStatus());

  if (load.failed) {
    return (
      <InlineError onRetry={load.retry}>
        Wayside Table couldn’t load how you sign in.
      </InlineError>
    );
  }
  if (!load.result) return <Busy>Loading…</Busy>;

  const { ways } = load.result;
  const mine = saved ?? load.result.mine;
  const open = (what) => {
    setAsking(what);
    setOpened((n) => n + 1);
  };
  const change = (
    <Button size="sm" onClick={() => open("address")}>
      {mine.email ? "Change address" : "Add an email address"}
    </Button>
  );

  return (
    <>
      {saved && (
        <Banner title="Your address is saved">Sign in with {saved.email} from now on.</Banner>
      )}
      <List style={{ maxWidth: "40rem" }}>
        {mine.email && (
          <ListRow
            title="Email address"
            sub={`${mine.email} · confirmed ${day(mine.confirmed_at)}`}
            end={ways.email ? change : undefined}
          />
        )}
        {mine.provider && (
          <ListRow
            title={ways.provider_name || "Your identity provider"}
            sub={mine.provider_used_at ? `Last used ${day(mine.provider_used_at)}` : undefined}
          />
        )}
      </List>
      <FormActions>
        {!mine.email && ways.email && change}
        <Button
          size="sm"
          why={recording ? "Stop the recording on this device first." : undefined}
          onClick={() => open("everywhere")}
        >
          Sign out everywhere
        </Button>
      </FormActions>

      <AddressModal
        key={`address-${opened}`}
        mine={mine}
        open={asking === "address"}
        onClose={() => setAsking(null)}
        onDone={(answer) => {
          setSaved(answer);
          setAsking(null);
        }}
      />
      <EverywhereModal open={asking === "everywhere"} onClose={() => setAsking(null)} />
    </>
  );
}
