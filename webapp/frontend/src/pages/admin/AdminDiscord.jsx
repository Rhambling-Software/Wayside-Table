/**
 * ADMIN-4 · Discord (AD-048 to AD-056, IS-394).
 *
 * The bot's half of Bot Settings, and only the bot: where it runs, its key
 * for Wayside Table, and — since D139 dropped the token field (A2) — whether it
 * is actually signed in, asked of the *running* bot rather than typed and
 * saved here. Nothing on this page posts to Discord (D67): the fallback
 * webhook and the instance-wide test message are gone, not moved, because
 * Wayside Table does not manage anyone's Discord server — each campaign has its
 * own channel and its own test.
 *
 * **D139.** The drawing still draws "Its Discord token" and "Discord refused
 * the token", from before the owner decided to drop the field: the bot signs
 * in with its own `DISCORD_BOT_TOKEN`, never one typed here, so a token field
 * here would check a value nothing runs on (headline 2). What replaces it is
 * `GET /admin/settings/bot/identity` (IS-394) — the bot saying who it is
 * signed in as, not a secret Admin asks for.
 *
 * **#879 item 1.** `GET /admin/settings/bot/identity` now passes through the
 * bot's own `reason` for "disabled" (`no token` / `token refused`), so this
 * says "Discord refused the token" separately from "No Discord token set",
 * as drawn (ADMIN-14) — rather than one generic "Not signed in". An older
 * bot's `/identity` has no `reason` key at all, and the field is `None` in
 * that case, same as while it is still starting up — so the fallback message
 * below still applies to a bot too old to say more.
 */

import { useEffect, useState } from "react";
import { Banner, Busy, Button, Chip, Field, Form, FormActions, Icon, InlineError, Modal, Section, useAsync, useLeaveGuard } from "../../ui/index.js";
import { fetchBotSettings, getBotIdentity, pingBot, regenerateBotApiKey, saveBotSettings } from "../../api/users.js";
import { whyNot } from "../../utils/plainError.js";
import { AdminDoc } from "./AdminDoc.jsx";
import FoundryWorlds from "./FoundryWorlds.jsx";

/** "Connected", "Unreachable", or nothing yet. The form draws both lines inside
 *  a region that is there before they are, so either answer is read out. */
function ConnectionLine({ ping }) {
  if (ping.status !== "done") return null;
  return ping.result.reachable ? (
    <span className="verdict faint">
      <Icon name="good" />
      Connected{ping.result.latency_ms != null && ` · answered in ${ping.result.latency_ms} ms`}
    </span>
  ) : (
    <span className="verdict bad">
      <Icon name="warning" />
      Not answering{ping.result.error ? ` — ${ping.result.error}` : ""}
    </span>
  );
}

/** Who the bot is signed in as, or why it cannot say (IS-394, D139). */
function IdentityLine({ identity }) {
  if (identity.status !== "done") return null;
  const r = identity.result;
  if (!r.reachable) {
    return (
      <span className="verdict bad">
        <Icon name="warning" />
        {r.detail || "The bot didn’t answer."}
      </span>
    );
  }
  if (r.key_ok === false) {
    return (
      <span className="verdict bad">
        <Icon name="warning" />
        {r.detail}
      </span>
    );
  }
  if (r.key_ok === null) {
    return (
      <span className="verdict bad">
        <Icon name="warning" />
        {r.detail}
      </span>
    );
  }
  if (r.discord === "ready") {
    return (
      <span className="verdict faint">
        <Icon name="good" />
        Signed in as <b>{r.user}</b>
        {r.guild_count != null && ` · in ${r.guild_count} server${r.guild_count === 1 ? "" : "s"}`}
      </span>
    );
  }
  if (r.discord === "starting") {
    return (
      <span className="faint">
        <span className="spin" aria-hidden="true" /> Signing in to Discord…
      </span>
    );
  }
  if (r.reason === "token refused") {
    return (
      <span className="verdict bad">
        <Icon name="warning" />
        Discord refused the token. It may have been reset in the developer portal. Put the new one in the bot’s
        own <code>DISCORD_BOT_TOKEN</code> and restart it.
      </span>
    );
  }
  if (r.reason === "no token") {
    return (
      <span className="verdict bad">
        <Icon name="warning" />
        No Discord token set. Set the bot’s own <code>DISCORD_BOT_TOKEN</code> and restart it.
      </span>
    );
  }
  return (
    <span className="verdict bad">
      <Icon name="warning" />
      Not signed in to Discord. Check the bot’s own <code>DISCORD_BOT_TOKEN</code>.
    </span>
  );
}

function BotKey({ apiKeyConfigured, onRegenerated }) {
  const [confirming, setConfirming] = useState(false);
  const [newKey, setNewKey] = useState(null);
  const regen = useAsync(async () => {
    const result = await regenerateBotApiKey();
    setNewKey(result.api_key);
    setConfirming(false);
    onRegenerated();
  });

  return (
    <div className="form__row">
      <span className="form__lab">Its key for Wayside Table</span>
      {newKey ? (
        <>
          <p style={{ margin: 0 }}>
            <code style={{ wordBreak: "break-all" }}>{newKey}</code>
          </p>
          <p className="form__hint">
            <Icon name="warning" /> <b>Shown this once.</b> Put it in the bot’s <code>BOT_API_KEY</code> now; it
            can’t be shown again.
          </p>
        </>
      ) : apiKeyConfigured ? (
        <div className="row-wrap">
          <Chip kind="on">Set</Chip>
          <span className="faint">The bot sends this with everything it asks Wayside Table. It is never shown again.</span>
          <Button type="button" variant="ghost" size="sm" onClick={() => setConfirming(true)}>
            Make a new key…
          </Button>
        </div>
      ) : (
        <div className="row-wrap">
          <Icon name="warning" />
          <span><b>No key yet.</b> The bot can’t talk to Wayside Table until it has one.</span>
          <Button type="button" variant="primary" size="sm" onClick={() => setConfirming(true)}>
            Make a key
          </Button>
        </div>
      )}
      <Modal
        open={confirming}
        onClose={() => !regen.busy && setConfirming(false)}
        title="Make a new key?"
        tier="confirm"
        confirmLabel={regen.busy ? "Making a new key…" : "Make a new key"}
        confirmVariant="danger"
        busy={regen.busy}
        onConfirm={() => regen.run()}
      >
        <p style={{ margin: 0 }}>
          <b className="modal__danger">The bot stops working the moment you do</b>, until its <code>BOT_API_KEY</code>{" "}
          is changed to the new one and it is restarted. A session being recorded now would lose its audio.
        </p>
        {regen.failed && <InlineError>{whyNot(regen.error, "make a new key")}</InlineError>}
      </Modal>
    </div>
  );
}

function DiscordForm({ settings }) {
  const [botUrl, setBotUrl] = useState(settings.bot_url || "");
  const [apiKeyConfigured, setApiKeyConfigured] = useState(settings.api_key_configured);
  const ping = useAsync(pingBot);
  const identity = useAsync(getBotIdentity);
  // The check asks the server to try the address it has stored.
  const [savedUrl, setSavedUrl] = useState(settings.bot_url || "");
  useLeaveGuard(botUrl !== savedUrl, "Discord");
  const save = useAsync(async () => {
    const answer = await saveBotSettings({ bot_url: botUrl });
    setSavedUrl(botUrl);
    return answer;
  });

  const checkIt = () => {
    ping.run();
    identity.run();
  };

  // Checked once on open, if a URL is already set (AD-053) — and again
  // whenever "Check it" is pressed.
  useEffect(() => {
    if (settings.bot_url) checkIt();
    // Only on mount: this effect's job is the page-open check, not a resync
    // on every keystroke in the URL field.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <Form onSubmit={() => save.run()}>
      <Section first title={<><Icon name="discussions" /> The bot</>}>
        <Field
          label="Where it runs"
          type="url"
          placeholder="http://bot:8081"
          value={botUrl}
          onChange={(e) => setBotUrl(e.target.value)}
          hint="Checked each time this page opens."
        />
        <div className="row-wrap">
          <Button type="button" size="sm" busy={ping.busy || identity.busy} onClick={checkIt} disabled={!botUrl} why={botUrl && botUrl !== savedUrl ? "Save first: this checks the saved address." : undefined}>
            Check it
          </Button>
          <span role="status">
            <ConnectionLine ping={ping} />
          </span>
        </div>
        <div role="status">
          <IdentityLine identity={identity} />
        </div>
        <p className="form__hint">
          Asks the bot who it is signed in to Discord as, and how many servers it is in. It posts nothing; a
          campaign tests its own channel from its own Settings. Nothing on this page sends a message anywhere.
        </p>
      </Section>

      <Section>
        <BotKey apiKeyConfigured={apiKeyConfigured} onRegenerated={() => setApiKeyConfigured(true)} />
      </Section>

      {save.status === "done" && botUrl === savedUrl && <Banner kind="quiet" title="Saved" />}
      {save.failed && <Banner kind="warn" title="Not saved">{whyNot(save.error, "save this")}</Banner>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function AdminDiscord() {
  const load = useAsync(fetchBotSettings, { immediate: true });

  return (
    <AdminDoc
      section="Discord"
      lead="The Wayside Table bot: where it runs, its key. It posts only where a campaign has set up a channel of its own; nothing here sends a message anywhere."
    >
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <DiscordForm settings={load.result} />
      )}
      <FoundryWorlds />
    </AdminDoc>
  );
}
