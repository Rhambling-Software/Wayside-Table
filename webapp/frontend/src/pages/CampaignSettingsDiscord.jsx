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
 * settings never post for a campaign — Wayside Table does not manage anyone's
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
 * that reason: anyone holding the URL can post to the group's channel as Wayside
 * Table, with no authentication and no audit trail. The wire *does* hand a GM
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
 *
 * **D226: three pickers, over the typed IDs.** The server, channel and voice
 * channel each get a `<select>` once the signed-in GM's own Discord is
 * linked and the bot has answered — never a picker for anyone else's
 * servers, because the backend resolves the Discord id from *this* GM's own
 * verified link and asks the bot, never from anything this page sends. A GM
 * with no verified link, or whose bot cannot be reached, or who simply
 * prefers to, keeps typing IDs: "Type IDs instead" always gets there, and it
 * is the only way in at all until `/link` has run once (D159, D226).
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  Select,
  SectionBoundary,
  Segmented,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { landSave } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";
import {
  fetchDiscordChannels,
  fetchDiscordGuilds,
  testCampaignDiscord,
  updateCampaign,
} from "../api/campaigns.js";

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
  return "A server ID is digits and nothing else, not the server’s name.";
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
    // D159: Where, and the channel a web-started recording joins. "" means
    // none — a recording joins whichever voice channel has the most people
    // in it, and posts and calendar events leave Where out.
    voice: campaign.voice_channel_id ?? "",
  };
}

/* ── The three pickers (D226) ─────────────────────────────────────────────── */

function guildOptionLabel(g) {
  return g.member_count != null ? `${g.name} (${g.member_count} member${g.member_count === 1 ? "" : "s"})` : g.name;
}

/**
 * One `<select>` from a list the bot answered, over the typed ID it replaces.
 *
 * `value` may name something not in `list` — the campaign's stored id, once
 * deleted in Discord or hidden from the bot since it was chosen (`gone`,
 * IS-458). Rather than silently drop it from the select (which would read as
 * "posts go by webhook only" or "no recording bot", a much bigger change than
 * what actually happened), it stays selected as its own option and a warning
 * says why.
 */
function PickerSelect({ label, value, onChange, list, noneLabel, hint, gone }) {
  const known = list.some((o) => o.id === value);
  const options = [
    ...(noneLabel ? [{ value: "", label: noneLabel }] : []),
    ...list.map((o) => ({ value: o.id, label: o.label })),
    ...(value && !known ? [{ value, label: `Can’t see it anymore (${value})` }] : []),
  ];
  return (
    <Select
      label={label}
      value={value}
      onChange={onChange}
      options={options}
      hint={value && !known ? undefined : hint}
      error={
        value && !known
          ? `The bot can’t see that ${gone} anymore, so it isn’t being used. Choose another, or give the Wayside Table role access to it again.`
          : undefined
      }
    />
  );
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
        <Icon name="good" /> Wayside Table sent the test. Check the channel you chose.
      </span>
    );
  }
  return (
    <span className="bad qb-set__verdict" role="alert">
      <Icon name="warning" /> {state.error || "Discord didn’t accept the test."}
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

  // D226: the servers this signed-in GM's own linked Discord account is in,
  // and the bot is in too. Asked once per page open — never re-asked for a
  // Discord id this page picked, since the only id it ever sends is the GM's
  // own, resolved server-side.
  const guilds = useAsync(() => fetchDiscordGuilds(campaignId), { immediate: true });
  const linked = guilds.status === "done" && guilds.result?.linked === true;
  const guildList = useMemo(
    () => (guilds.result?.guilds ?? []).map((g) => ({ id: g.id, label: guildOptionLabel(g) })),
    [guilds.result],
  );
  // A GM may always fall back to typing, even once linked — and must, once
  // linked but the bot is in none of their servers (IS-458).
  const [manualIds, setManualIds] = useState(false);
  const showPicker = linked && !manualIds && guildList.length > 0;

  // A guild the picker doesn't list is a guild this GM's own Discord id isn't
  // a member of any more (the server's own "gone" warning already says so) —
  // asking the bot for its channels would only 404 a second time and read as
  // an unrelated, retryable failure. So a known guild is the gate, not just
  // "a guild is chosen".
  const guildKnown = guildList.some((g) => g.id === form.guild.trim());
  const channels = useAsync((guildId) => fetchDiscordChannels(campaignId, guildId));
  // Refetched whenever the chosen server changes, but only while a picker is
  // actually in use — a typed server ID never triggers a bot round trip.
  useEffect(() => {
    if (!showPicker || !guildKnown) return;
    channels.run(form.guild.trim());
    // channels.run is a stable useAsync identity; only the server should
    // restart the fetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showPicker, guildKnown, form.guild]);
  const channelsReady = showPicker && guildKnown && channels.status === "done";
  const textChannelList = useMemo(
    () => (channelsReady ? channels.result.text_channels.map((c) => ({ id: c.id, label: c.name })) : []),
    [channelsReady, channels.result],
  );
  const voiceChannelList = useMemo(
    () => (channelsReady ? channels.result.voice_channels.map((c) => ({ id: c.id, label: c.name })) : []),
    [channelsReady, channels.result],
  );

  const save = useAsync(async () => {
    const body = {
      guild_id: form.guild.trim() || null,
      notification_channel_id: form.channel.trim() || null,
      vote_notification_mode: form.vote || null,
      voice_channel_id: form.voice.trim() || null,
    };
    // Three states, one field: a typed URL replaces, "Remove it" clears, and
    // an untouched box is left out of the body entirely, so a PATCH can never
    // blank a credential nobody meant to touch.
    if (form.removeHook) body.discord_webhook_url = null;
    else if (form.webhook.trim()) body.discord_webhook_url = form.webhook.trim();

    const updated = await updateCampaign(campaignId, body);
    const next = seed(updated);
    setStart(next);
    setForm((now) => landSave(now, form, next));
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
          This campaign has no Discord server and no webhook of its own, so its reminders, recaps and votes go nowhere. There’s no server-wide fallback: an instance’s Discord settings never post for a campaign.
        </Banner>
      )}

      <Form onSubmit={() => save.run()}>
        {/* D226: linked and the bot answered, and still in the running for
            a server list — swap to the picker. Everyone else keeps typing,
            which is also the fallback the moment either call fails. */}
        {!guilds.busy && !linked && !guilds.failed && (
          <p className="form__hint qb-set__discord-link">
            <Icon name="discussions" /> Link your Discord to pick from a list: run{" "}
            <code>/link</code> in any server with the Wayside Table bot. Until then, type the IDs
            below.
          </p>
        )}
        {guilds.failed && (
          <InlineError onRetry={guilds.retry}>
            Wayside Table couldn’t get your server list from the bot. Type the IDs below, or try again.
          </InlineError>
        )}
        {linked && guildList.length === 0 && !guilds.busy && (
          <Banner kind="warn" title="The bot isn’t in any of your Discord servers">
            Add it to the server you play in, then choose it here. Until then, type the IDs below.
          </Banner>
        )}

        {guilds.busy ? (
          <div className="form__row">
            <span className="form__lab" id="qb-set__server-loading">
              Server
            </span>
            <Busy aria-labelledby="qb-set__server-loading">Asking the bot which servers you’re in…</Busy>
          </div>
        ) : showPicker ? (
          <>
            <PickerSelect
              label="Server"
              value={form.guild}
              onChange={(e) => set({ guild: e.target.value })}
              list={guildList}
              noneLabel="None (post by webhook only)"
              hint="Your own Discord servers that the bot is in. The recording bot joins voice channels here."
              gone="server"
            />
            <div className="row-wrap">
              <Button type="button" variant="ghost" size="sm" onClick={() => setManualIds(true)}>
                Type IDs instead
              </Button>
            </div>
          </>
        ) : (
          <Field
            label="Server"
            value={form.guild}
            placeholder="None (post by webhook only)"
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
        )}
        {linked && manualIds && guildList.length > 0 && (
          <div className="row-wrap">
            <Button type="button" variant="ghost" size="sm" onClick={() => setManualIds(false)}>
              Choose from a list instead
            </Button>
          </div>
        )}

        {showPicker && guildKnown && channels.failed && (
          <InlineError onRetry={channels.retry}>
            Wayside Table couldn’t get that server’s channels from the bot. Type the IDs below, or try again.
          </InlineError>
        )}
        {showPicker && guildKnown && channels.busy ? (
          <div className="form__row">
            <span className="form__lab" id="qb-set__channel-loading">
              Channel
            </span>
            <Busy aria-labelledby="qb-set__channel-loading">Asking the bot which channels it can see…</Busy>
          </div>
        ) : channelsReady ? (
          <PickerSelect
            label="Channel"
            value={form.channel}
            onChange={(e) => {
              set({ channel: e.target.value });
              setVerdict((v) => ({ ...v, channel: null }));
            }}
            list={textChannelList}
            noneLabel="None"
            hint="Where reminders, votes and recaps are posted. Only channels the bot can see."
            gone="channel"
          />
        ) : (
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
                  Turn on Developer Mode in Discord, right-click the channel, and Copy Channel ID. It’s 17 to 20 digits and nothing else.
                </>
              )
            }
          />
        )}
        <div className="row-wrap qb-set__test">
          <Button
            size="sm"
            why={
              chanErr
                ? "Fix the channel ID first."
                : form.channel.trim() === ""
                  ? "There’s no channel to send to yet."
                  : undefined
            }
            onClick={() => test.run("channel")}
          >
            Send a test message
          </Button>
          <Verdict state={verdict.channel} busy={testing === "channel"} />
        </div>

        {/* D159: "Where" — the voice channel posts, DMs and calendar events
            name, and the channel a recording started from Wayside Table joins.
            Left at None, Where is left out rather than guessed, and the bot
            joins whichever voice channel has the most people in it, as it
            does today. */}
        {channelsReady ? (
          <PickerSelect
            label="Voice channel"
            value={form.voice}
            onChange={(e) => set({ voice: e.target.value })}
            list={voiceChannelList}
            noneLabel="None"
            hint="Where you play. Posts, DMs and calendar events name it, and a recording started from Wayside Table joins it."
            gone="voice channel"
          />
        ) : (
          <Field
            label="Voice channel"
            value={form.voice}
            placeholder="None"
            inputMode="numeric"
            onChange={(e) => set({ voice: e.target.value })}
            hint={
              form.voice.trim() === "" ? (
                <>
                  Blank: a recording started from Wayside Table joins whichever voice channel has the
                  most people in it, and posts and calendar events leave out Where.
                </>
              ) : (
                <>Where you play. Copy Channel ID, the same as above.</>
              )
            }
          />
        )}

        <Field
          label={
            <>
              Webhook{" "}
              <span className="faint qb-set__opt">
                · optional, and only if you aren’t using the bot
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
                ? "A webhook is set: leave blank to keep it"
                : "No webhook"
          }
          onChange={(e) => {
            set({ webhook: e.target.value, removeHook: false });
            setVerdict((v) => ({ ...v, webhook: null }));
          }}
          hint={
            <>
              <Icon name="lock" /> Anyone with the webhook can post to your channel as Wayside Table. Wayside Table doesn’t show it again once saved, and only you can see that one is set.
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
                  ? "There’s no webhook to test yet."
                  : undefined
            }
            onClick={() => test.run("webhook")}
          >
            Test the webhook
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
              {form.removeHook ? "Keep the webhook" : "Remove the webhook"}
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
            “Every vote” is 5 posts for a 5-person table. Most groups want the last one.
          </p>
        </div>

        {test.failed && (
          <InlineError onRetry={test.retry}>
            {whyNot(test.error, "run that test")}
          </InlineError>
        )}
        {save.failed && (
          <InlineError>
            {whyNot(save.error, "save the Discord settings")} Your changes are still here.
          </InlineError>
        )}
        {save.status === "done" && !dirty && (
          <Banner kind="quiet" title="Wayside Table saved the Discord settings">
            The next reminder this campaign sends goes here.
          </Banner>
        )}

        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>
            {save.busy ? "Saving…" : "Save Discord settings"}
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
