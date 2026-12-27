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
import { addPasskey, fetchPasskeys, removePasskey, renamePasskey } from "../api/passkeys.js";
import { CodeEntry, NotSent, askTrouble } from "../components/CodeEntry.jsx";
import { canUsePasskeys, deviceName, whyNoPasskey } from "../passkeys.js";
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

const deviceSentence = (mine, ways) =>
  mine.email
    ? "That device will need a code to sign in."
    : `That device will need ${ways.provider_name || "your identity provider"} to sign in.`;

function PasskeyRow({ passkey, onRename, onRemove }) {
  const used = passkey.last_used_at ? `last used ${day(passkey.last_used_at)}` : "never used";
  return (
    <ListRow
      title={passkey.name}
      sub={`Added ${day(passkey.created_at)} · ${used}`}
      end={
        <>
          <Button size="sm" variant="ghost" aria-label={`Rename passkey “${passkey.name}”`} onClick={onRename}>
            Rename
          </Button>
          <Button size="sm" variant="ghost" aria-label={`Remove passkey “${passkey.name}”`} onClick={onRemove}>
            Remove
          </Button>
        </>
      }
    />
  );
}

function RenamePasskey({ passkey, onClose, onDone }) {
  const [name, setName] = useState(passkey.name);
  const save = useAsync(async () => onDone(await renamePasskey(passkey.id, name)));
  const onField = save.failed && save.error.status === 400;
  return (
    <Modal
      open
      onClose={() => !save.busy && onClose()}
      title="Rename passkey"
      actions={
        <>
          <Button onClick={onClose} disabled={save.busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={save.busy} onClick={() => save.run()}>
            {save.busy ? "Saving…" : "Save"}
          </Button>
        </>
      }
    >
      <Form noValidate onSubmit={() => save.run()}>
        <Field
          label="Name"
          maxLength={60}
          value={name}
          error={onField ? save.error.message : undefined}
          onChange={(e) => setName(e.target.value)}
        />
        {save.failed && !onField && <InlineError>{whyNot(save.error, "save the name")}</InlineError>}
      </Form>
    </Modal>
  );
}

function RemovePasskey({ passkey, mine, ways, onClose, onDone }) {
  const remove = useAsync(async () => {
    try {
      await removePasskey(passkey.id);
    } catch (error) {
      if (error.status !== 404) throw error; // already gone
    }
    onDone();
  });
  return (
    <Modal
      open
      onClose={() => !remove.busy && onClose()}
      tier="confirm"
      title={`Remove passkey “${passkey.name}”`}
      confirmLabel={remove.busy ? "Removing…" : "Remove passkey"}
      busy={remove.busy}
      onConfirm={() => remove.run()}
    >
      <p>{deviceSentence(mine, ways)} You can add a passkey to it again.</p>
      {remove.failed && <InlineError>{whyNot(remove.error, "remove the passkey")}</InlineError>}
    </Modal>
  );
}

/** `children` is the button beside "Add a passkey". */
function Passkeys({ mine, ways, passkeys, setPasskeys, children }) {
  const [asking, setAsking] = useState(null); // { what: "rename" | "remove", passkey }
  const add = useAsync(async () => {
    const made = await addPasskey(deviceName(passkeys.map((one) => one.name)));
    setPasskeys([...passkeys, made]);
    return true;
  });
  const close = () => setAsking(null);
  return (
    <section aria-labelledby="passkeys-title">
      <h3 id="passkeys-title">Passkeys</h3>
      {passkeys.length === 0 ? (
        <p className="muted">You have no passkeys.</p>
      ) : (
        <List className="qb-ways" style={{ maxWidth: "40rem" }}>
          {passkeys.map((passkey) => (
            <PasskeyRow
              key={passkey.id}
              passkey={passkey}
              onRename={() => setAsking({ what: "rename", passkey })}
              onRemove={() => setAsking({ what: "remove", passkey })}
            />
          ))}
        </List>
      )}
      {add.failed && (
        <InlineError>{whyNoPasskey(add.error) ?? whyNot(add.error, "add the passkey")}</InlineError>
      )}
      <FormActions>
        <Button
          size="sm"
          busy={add.busy}
          why={canUsePasskeys() ? undefined : "This browser can’t add passkeys here."}
          onClick={() => add.run()}
        >
          {add.busy ? "Adding…" : "Add a passkey"}
        </Button>
        {children}
      </FormActions>
      {asking?.what === "rename" && (
        <RenamePasskey
          passkey={asking.passkey}
          onClose={close}
          onDone={(renamed) => {
            setPasskeys(passkeys.map((one) => (one.id === renamed.id ? renamed : one)));
            close();
          }}
        />
      )}
      {asking?.what === "remove" && (
        <RemovePasskey
          passkey={asking.passkey}
          mine={mine}
          ways={ways}
          onClose={close}
          onDone={() => {
            setPasskeys(passkeys.filter((one) => one.id !== asking.passkey.id));
            close();
          }}
        />
      )}
    </section>
  );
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
              : `Wayside Table emails a code to the new address. ${
                  mine.by_provider
                    ? "It also tells the old address, removes your passkeys and signs out your other devices."
                    : mine.restorable
                      ? "It also emails the old address a link that can restore it for 7 days."
                      : "It also tells the old address."
                }`}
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
      return { mine, ways, passkeys: ways.passkeys ? await fetchPasskeys() : null };
    },
    { immediate: true },
  );
  const [saved, setSaved] = useState(null); // the answer to a change made here
  const [changed, setChanged] = useState(null); // the passkeys after a change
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
  const passkeys = changed ?? load.result.passkeys;
  const open = (what) => {
    setAsking(what);
    setOpened((n) => n + 1);
  };
  const change = (
    <Button size="sm" onClick={() => open("address")}>
      {mine.email ? "Change address" : "Add an email address"}
    </Button>
  );

  const everywhere = (
    <Button
      size="sm"
      why={recording ? "Stop the recording on this device first." : undefined}
      onClick={() => open("everywhere")}
    >
      Sign out everywhere
    </Button>
  );

  return (
    <>
      {saved && (
        <Banner title="Your address is saved">Sign in with {saved.email} from now on.</Banner>
      )}
      <List className="qb-ways" style={{ maxWidth: "40rem" }}>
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
      {!mine.email && ways.email && <FormActions>{change}</FormActions>}
      {ways.passkeys && (
        <Passkeys
          mine={mine}
          ways={ways}
          passkeys={passkeys}
          setPasskeys={setChanged}
        >
          {everywhere}
        </Passkeys>
      )}
      {!ways.passkeys && <FormActions>{everywhere}</FormActions>}

      <AddressModal
        key={`address-${opened}`}
        mine={mine}
        open={asking === "address"}
        onClose={() => setAsking(null)}
        onDone={(answer) => {
          // Confirmed with the provider, that took the account back.
          if (mine.by_provider && mine.email) setChanged([]);
          setSaved({ ...answer, by_provider: mine.by_provider });
          setAsking(null);
        }}
      />
      <EverywhereModal open={asking === "everywhere"} onClose={() => setAsking(null)} />
    </>
  );
}
