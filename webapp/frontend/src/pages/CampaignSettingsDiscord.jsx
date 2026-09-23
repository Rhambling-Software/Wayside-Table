/**
 * Settings → Discord (CAMP-12): where this campaign's reminders, recaps and
 * votes are posted, and where the recording bot listens.
 *
 * Lane 2 drew this once, **working**. The substance of the finished section is
 * the four ways it goes wrong, which that drawing never showed: a channel ID
 * that is not one, a test the bot cannot pass, a webhook Discord no longer
 * knows, and the server left blank on purpose.
 *
 * **D67: there is no server-wide fallback.** An instance's own Discord
 * settings never post for a campaign — Quest Board does not manage anyone's
 * Discord server. So a campaign with neither a server nor a webhook of its own
 * gets *nothing* on Discord, and this page says so out loud (`IS-395`) rather
 * than letting a GM assume the instance is covering for them. That is the one
 * state where the campaign has quietly gone silent, so it is a banner and not
 * a hint at the foot of a field.
 *
 * **D36: a Discord action is never a dead button.** Both tests are `Button`s
 * with `why` rather than bare `disabled` ones — they stay in the tab order and
 * say what has to be true before they can work. A greyed rectangle that does
 * nothing when pressed is exactly what D36 forbids, and the drawing's own
 * `disabled` attribute is where it would have crept back in.
 *
 * **The webhook is a credential, not a setting.** #671 made it GM-only for
 * that reason: anyone holding the URL can post to the group's channel as Quest
 * Board, with no authentication and no audit trail. The wire *does* hand a GM
 * the stored URL back, and this page deliberately does not draw it: the field
 * is empty, "a webhook is set" is said beside it, blank on save preserves what
 * is stored, and removing one is its own gesture — the same convention the
 * per-campaign AI keys already follow, for the same reason ("I did not retype
 * it" and "delete it" must not be the same request).
 *
 * **A verdict describes the values that were sent.** Editing either field
 * clears that side's verdict, because a green tick beside a URL that has since
 * been changed is a lie about the thing on screen. A channel test also rewrites
 * `discord_delivery_status` server-side (`EX-038`), so the campaign is re-read
 * afterwards and the failing-notifications banner on This week agrees with the
 * answer next to the button.
 */

import { useCallback, useMemo, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Button,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  SectionBoundary,
  Segmented,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { plainError } from "../utils/plainError.js";
import { testCampaignDiscord, updateCampaign } from "../api/campaigns.js";

const SECTION = settingsSection("discord");
const LEAD =
  "Where this campaign’s reminders, recaps and votes are posted, and where the recording bot listens.";

/** `vote_notification_mode` on the wire: null, "each_vote" or "all_voted". */
const VOTE_MODES = [
  { value: "", label: "Never" },
  { value: "each_vote", label: "Every vote" },
  { value: "all_voted", label: "Once everyone has" },
];

/**
 * Why this channel ID is not one (`CA-057`).
 *
 * A snowflake is 17 to 20 digits and nothing else, and the sentence says which
 * of the three ways it failed: the drawing's own example ends in a letter, and
 * a bare "that is not a channel ID" would leave a GM staring at a string that
 * looks fine. Returns null for a value the server would accept, including the
 * empty one — no channel at all is a state, not a mistake.
 */
export function channelIdError(value) {
  const v = (value ?? "").trim();
  if (v === "" || /^\d{17,20}$/.test(v)) return null;
  const base = "A channel ID is 17 to 20 digits and nothing else.";
  if (/[a-z]$/i.test(v)) return `${base} This one ends in a letter.`;
  if (/\D/.test(v)) return `${base} This one has something else in it.`;
  return `${base} This one is ${v.length} digits long.`;
}

/**
 * And for the server, which is a snowflake too but is checked the way the
 * backend checks it — `CampaignUpdate.guild_id` asks only for digits. Refusing
 * a 21-digit id the backend would have taken is a rule this page has no
 * business inventing, so the length is left to Discord.
 */
export function guildIdError(value) {
  const v = (value ?? "").trim();
  if (v === "" || /^\d+$/.test(v)) return null;
  return "A server ID is digits and nothing else — not the server’s name.";
}

/* ── The values, in and out ───────────────────────────────────────────────── */

function seed(campaign) {
  return {
    guild: campaign.guild_id ?? "",
    channel: campaign.notification_channel_id ?? "",
    // Never the stored URL: see the note at the top. "" means "leave what is
    // stored alone"; `removeHook` is the only way to clear one.
    webhook: "",
    removeHook: false,
    vote: campaign.vote_notification_mode ?? "",
  };
}

/* ── One test, and what it came back with (CA-055, CA-058) ────────────────── */

/**
 * The verdict beside a test button.
 *
 * The failure line is **the server's own sentence**, not one written here.
 * `EX-038` is authored in the bot — "the bot cannot see that channel", "this
 * webhook does not exist", "not a text channel" — and the bot is the only
 * party that knows which of them is true. A generic "the test failed" here
 * would throw away the only useful half of the answer.
 */
function Verdict({ state, busy }) {
  if (busy) return <span className="faint qb-set__verdict">Sending…</span>;
  if (!state) return null;
  if (state.ok) {
    return (
      <span className="faint qb-set__verdict">
        <Icon name="good" /> Sent — check the channel you pointed it at.
      </span>
    );
  }
  return (
    <span className="bad qb-set__verdict" role="alert">
      <Icon name="warning" /> {state.error || "Discord would not take it."}
    </span>
  );
}

/* ── The form ─────────────────────────────────────────────────────────────── */

function DiscordForm({ campaignId, campaign, onChanged }) {
  const [start, setStart] = useState(() => seed(campaign));
  const [form, setForm] = useState(start);
  // A webhook is stored for this campaign — the fact of it, never the value.
  const [hookSet, setHookSet] = useState(Boolean(campaign.discord_webhook_url));
  const [verdict, setVerdict] = useState({ channel: null, webhook: null });
  // Which side is on the wire. `useAsync` knows that something is busy, not
  // which of two buttons started it, and both verdicts are on screen at once.
  const [testing, setTesting] = useState(null);

  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(start), [form, start]);
  useLeaveGuard(dirty, SECTION.label);

  const set = useCallback((patch) => setForm((f) => ({ ...f, ...patch })), []);

  const chanErr = channelIdError(form.channel);
  const guildErr = guildIdError(form.guild);

  // What the GM would have after saving: a blank webhook box over a stored one
  // still means a webhook, and "Remove it" means none even before Save lands.
  const willHaveHook = form.removeHook ? false : hookSet || form.webhook.trim() !== "";
  const willHaveServer = form.guild.trim() !== "";

  const test = useAsync(async (target) => {
    setTesting(target);
    setVerdict((v) => ({ ...v, [target]: null }));
    try {
      const result = await testCampaignDiscord(campaignId, {
        target,
        guild_id: form.guild.trim() || null,
        channel_id: form.channel.trim() || null,
        // Blank means "test what is stored", which is what the route does with
        // a null: it falls back to the campaign's own webhook.
        webhook_url: form.webhook.trim() || null,
      });
      setVerdict((v) => ({ ...v, [target]: result }));
      // EX-038: a channel test rewrites the campaign's delivery status either
      // way, so the SH-8 banner elsewhere is told rather than left stale.
      if (target === "channel") await onChanged();
      return result;
    } finally {
      setTesting(null);
    }
  });

  const save = useAsync(async () => {
    const body = {
      guild_id: form.guild.trim() || null,
      notification_channel_id: form.channel.trim() || null,
      vote_notification_mode: form.vote || null,
    };
    // Three states, one field: a typed URL replaces, "Remove it" clears, and
    // an untouched box is left out of the body entirely, so a PATCH can never
    // blank a credential nobody meant to touch.
    if (form.removeHook) body.discord_webhook_url = null;
    else if (form.webhook.trim()) body.discord_webhook_url = form.webhook.trim();

    const updated = await updateCampaign(campaignId, body);
    const next = seed(updated);
    setStart(next);
    setForm(next);
    setHookSet(Boolean(updated.discord_webhook_url));
    // Both verdicts describe a configuration that is no longer the current
    // one, so neither survives the save.
    setVerdict({ channel: null, webhook: null });
    await onChanged();
  });

  return (
    <SectionBoundary name="Discord">
      {/* IS-395, and the one thing this page exists to stop somebody assuming.
          No server and no webhook is not "the default" — it is silence, and
          D67 means nothing anywhere is going to cover for it. */}
      {!willHaveServer && !willHaveHook && (
        <Banner kind="warn" title="Nothing is posted anywhere" className="qb-set__lead">
          This campaign has no Discord server and no webhook of its own, so its reminders, recaps
          and votes go nowhere. There is no server-wide fallback: an instance’s Discord settings
          never post for a campaign.
        </Banner>
      )}

      <Form onSubmit={() => save.run()}>
        <Field
          label="Server"
          value={form.guild}
          placeholder="None — post by webhook only"
          inputMode="numeric"
          onChange={(e) => set({ guild: e.target.value })}
          error={guildErr}
          hint={
            guildErr ? undefined : willHaveServer ? (
              /* CA-056. Not the drawing's "the bot is in this server":
                 nothing here can know that, and only the bot could say so.
                 What this field decides is where the bot is *asked* to go. */
              <>
                The recording bot joins voice channels in this server. Turn on Developer Mode in
                Discord, right-click the server and Copy Server ID. Leave it blank to post by
                webhook only.
              </>
            ) : (
              <>
                Blank: posts go by webhook only, and the recording bot has no server to join, so
                nothing is recorded.
              </>
            )
          }
        />

        <Field
          label="Channel"
          value={form.channel}
          inputMode="numeric"
          onChange={(e) => {
            set({ channel: e.target.value });
            setVerdict((v) => ({ ...v, channel: null }));
          }}
          error={chanErr}
          hint={
            chanErr ? undefined : (
              <>
                Turn on Developer Mode in Discord, right-click the channel, and Copy Channel ID. It
                is 17 to 20 digits and nothing else.
              </>
            )
          }
        />
        <div className="row-wrap qb-set__test">
          <Button
            size="sm"
            why={
              chanErr
                ? "Fix the channel ID first."
                : form.channel.trim() === ""
                  ? "There is no channel to send to yet."
                  : undefined
            }
            onClick={() => test.run("channel")}
          >
            Send a test message
          </Button>
          <Verdict state={verdict.channel} busy={testing === "channel"} />
        </div>

        <Field
          label={
            <>
              Webhook{" "}
              <span className="faint qb-set__opt">
                · optional, and only if you are not using the bot
              </span>
            </>
          }
          type="password"
          autoComplete="new-password"
          value={form.webhook}
          placeholder={
            form.removeHook
              ? "Removed when you save"
              : hookSet
                ? "A webhook is set — leave blank to keep it"
                : "No webhook"
          }
          onChange={(e) => {
            set({ webhook: e.target.value, removeHook: false });
            setVerdict((v) => ({ ...v, webhook: null }));
          }}
          hint={
            <>
              <Icon name="lock" /> A webhook is a key: anyone holding it can post to your channel as
              Quest Board. It is not shown again once saved, and only you can see that one is set.
            </>
          }
        />
        <div className="row-wrap qb-set__test">
          <Button
            size="sm"
            why={
              form.removeHook
                ? "This webhook is being removed."
                : !willHaveHook
                  ? "There is no webhook to test yet."
                  : undefined
            }
            onClick={() => test.run("webhook")}
          >
            Test it
          </Button>
          {(hookSet || form.webhook.trim() !== "") && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                set({ webhook: "", removeHook: !form.removeHook });
                setVerdict((v) => ({ ...v, webhook: null }));
              }}
            >
              {form.removeHook ? "Keep it" : "Remove it"}
            </Button>
          )}
          <Verdict state={verdict.webhook} busy={testing === "webhook"} />
        </div>

        <div className="form__row">
          <span className="form__lab">Post when someone votes on a time</span>
          <Segmented
            options={VOTE_MODES}
            value={form.vote}
            onChange={(vote) => set({ vote })}
            label="Post when someone votes on a time"
          />
          <p className="form__hint">
            “Every vote” is five posts for a five-person table. Most groups want the last one.
          </p>
        </div>

        {test.failed && (
          <InlineError onRetry={test.retry}>
            That test did not run — the server did not answer. Nothing has been changed.
          </InlineError>
        )}
        {save.failed && (
          <InlineError>
            Not saved — {plainError(save.error, "the server did not answer.")} Your changes are still
            here; try again.
          </InlineError>
        )}
        {save.status === "done" && !dirty && (
          <Banner kind="quiet" title="Saved">
            The next reminder this campaign sends goes here.
          </Banner>
        )}

        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>
            {save.busy ? "Saving…" : "Save"}
          </Button>
          <Button disabled={save.busy} onClick={() => setForm(start)}>
            Cancel
          </Button>
        </FormActions>
      </Form>
    </SectionBoundary>
  );
}

export default function CampaignSettingsDiscord() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <DiscordForm
        key={access.campaign?.id}
        campaignId={campaignId}
        campaign={access.campaign}
        onChanged={access.refresh}
      />
    </SettingsSection>
  );
}
