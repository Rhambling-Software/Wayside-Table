/**
 * Notifications — D48's grid, in two places (HOME-6, #727).
 *
 * The same section is a section of Profile (`#p-notify`) and a page of its
 * own at `/profile/notifications`. One component, because they are one
 * surface: the bell's panel links to `/profile#notifications`, the account
 * menu reaches Profile, and both have to land on the same controls. Anything
 * that differed between them would be a second place to keep the words.
 *
 *   `useNotificationSettings()`  the data, so Profile can fetch it once and
 *                                hand it to the section *and* to the calendar
 *                                block, which needs the same "can this
 *                                instance send mail" answer (SH-133).
 *   `<NotificationsSection …>`   the grid, the per-campaign mutes and Save.
 *   `<Notifications />`          the same, as a page with its own heading.
 *
 * **A column is drawn only where it can work** (D36). `channels[].available`
 * is the server's answer and the grid takes it as given rather than
 * second-guessing it; `why` is the sentence to show instead: a switch that
 * does nothing is worse than no switch, since it reads as a setting somebody
 * made. Discord DM needs a configured bot that can send DMs and the reader's
 * verified Discord link.
 *
 * The per-campaign mutes are not part of Save. Mute and Unmute are their own
 * endpoints and take effect at once, because a mute is a thing you do to a
 * campaign, not a preference you are drafting; the row says so afterwards
 * ("Muted since Friday: only the bell") rather than a banner elsewhere.
 */

import { useCallback, useMemo, useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Doc,
  FormActions,
  InlineError,
  List,
  ListRow,
  NotifyGrid,
  SaveState,
  Section,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import {
  fetchNotificationSettings,
  muteCampaign,
  saveNotificationSettings,
  unmuteCampaign,
} from "../api/notifications.js";
import { fetchCampaigns } from "../api/campaigns.js";
import { NOTIFICATIONS } from "../vocabulary.js";
import { landSave } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";
import "./You.css";

/** The grid's rows, in the drawing's order, with the kit's words. */
export const CATEGORIES = [
  { id: "sessions", title: "Sessions", sub: "times, votes, reminders, changes" },
  // D232 (O29): the star-and-wish ask, split out of Sessions so wanting one
  // says nothing about wanting the other, and drawn as its own indented line
  // under it. D225: Home asks it, not the bell, so its In Wayside Table cell
  // says where rather than "Always".
  {
    id: "session_feedback",
    title: "One star, one wish",
    sub: "the quick ask after a session",
    inApp: "On Home",
    indent: true,
  },
  { id: "recaps", title: "Session recaps", sub: "after each session is summarized" },
  {
    id: "discussions",
    title: "Discussions",
    sub: "new threads, replies to you, and questions for you",
  },
  { id: "wiki", title: "Wiki", sub: "suggestions, and pages you follow" },
  { id: "gm_tasks", title: "GM tasks", sub: "transcripts to review, joins to approve, and Table rules & safety" },
];

/** Email's alone, and no bell row behind it (SH-133). */
const CALENDAR_ROW = {
  id: "calendar_invites",
  title: "Calendar invites",
  sub: "a calendar file that updates itself when a session moves",
  inApp: false,
  dm: null,
};

/** The weekly digest (#11): email's alone too, one message a week
 *  across every campaign, on the day the reader picks. Stored beside the grid, as calendar invites are. */
const DIGEST_ROW = {
  id: "digest",
  title: "Weekly digest",
  sub: "once a week, at 8am on the day you choose: the week ahead, what was played, and votes waiting for you",
  inApp: false,
  dm: null,
};

const choice = (on) => (on ? "each" : "off");

/** "Friday" this week, otherwise the date. */
function sinceLabel(at) {
  if (!at) return null;
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return null;
  const days = (Date.now() - when.getTime()) / 86_400_000;
  if (days < 7) return when.toLocaleDateString(undefined, { weekday: "long" });
  return when.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** The server's answer in the draft's shape. */
const seedOf = (settings) => ({
  grid: settings.grid ?? {},
  calendar: settings.calendar_invites ?? null,
  digest: settings.digest ?? null,
  digestWeekday: settings.digest_weekday ?? 0,
});

/**
 * The settings, the campaigns they apply to, and one draft of the grid.
 *
 * The draft is **derived, not seeded**: `edits` is null until somebody changes
 * something, and until then the draft simply *is* the server's answer. Seeding
 * a copy in an effect would be a second source of truth that has to be kept in
 * step with every reload and every save — and is the cascading render React's
 * own lint rule is about.
 *
 * `campaigns` is its own `useAsync`, so a list that failed to load is never
 * taken for "you are in no campaign" (#1680).
 *
 * Two calls rather than one, because the campaign list is the frame's fact and
 * this is the only page that needs both.
 */
export function useNotificationSettings() {
  // `immediate` runs on the next tick, after the first paint: the page shows
  // before its data is asked for, and nothing sets state inside an effect.
  const load = useAsync(fetchNotificationSettings, { immediate: true });
  const campaigns = useAsync(async () => {
    const list = await fetchCampaigns();
    return Array.isArray(list) ? list : [];
  }, { immediate: true });
  const [saved, setSaved] = useState(null);
  const [edits, setEdits] = useState(null);

  const settings = saved ?? load.result ?? null;
  const seed = useMemo(() => (settings ? seedOf(settings) : null), [settings]);

  const edit = useCallback(
    (fn) => setEdits((prev) => fn(prev ?? seed)),
    [seed],
  );

  /** The save of `sent` landed; a box changed since stays as it is, unsaved (#1682). */
  const keep = useCallback((next, sent) => {
    setSaved(next);
    setEdits((now) => landSave(now ?? sent, sent, seedOf(next)));
  }, []);

  return {
    settings,
    campaigns,
    // "idle" is the tick before the immediate run starts, which is still
    // loading as far as anyone looking at the page is concerned.
    loading: load.status === "idle" || load.busy,
    failed: load.failed,
    draft: edits ?? seed,
    dirty: edits != null && JSON.stringify(edits) !== JSON.stringify(seed),
    edit,
    keep,
    reload: load.retry,
  };
}

/** Whether this instance can send mail — the one fact two sections share. */
export function mailWorks(settings) {
  return Boolean(settings?.channels?.find((c) => c.id === "email")?.available);
}

function dmChannel(settings) {
  return settings?.channels?.find((c) => c.id === "discord_dm") ?? null;
}

/**
 * The one reason the kit wrote its own, fuller sentence for (SH-157).
 *
 * Every other `why` the server can give is already a finished sentence and is
 * the server's to word — "The bot is not configured", "Discord DMs arrive with
 * a later release." — so the grid says that instead. This one has a better
 * version in the drawing, which names where on Profile it is fixed, so the
 * component's own default wins for it. Compared as a string because a `why`
 * *is* prose; when there are two of these the server should send a code.
 */
const DM_LINK_WHY = "Link your Discord under Connected accounts";

export function NotificationsSection({ state }) {
  const { settings, campaigns, loading, failed, draft, dirty, edit, keep, reload } = state;
  // Null until somebody mutes or unmutes something; until then the server's
  // list is the list, as with the grid above.
  const [changed, setChanged] = useState(null);
  const [muteError, setMuteError] = useState(null);
  const [busyMute, setBusyMute] = useState([]);

  const mutes = changed ?? settings?.mutes ?? [];
  const mail = mailWorks(settings);
  const discord = dmChannel(settings);
  const dm = Boolean(discord?.available);
  const dmWhy = discord?.why && discord.why !== DM_LINK_WHY ? discord.why : undefined;

  const save = useAsync((body) => saveNotificationSettings(body));

  useLeaveGuard(dirty, "your notifications");

  const rows = useMemo(() => {
    if (!draft) return [];
    const list = CATEGORIES.map((category) => ({
      inApp: true,
      ...category,
      email: mail ? choice(draft.grid?.[category.id]?.email) : null,
      dm: dm ? Boolean(draft.grid?.[category.id]?.discord_dm) : null,
    }));
    // The calendar-invites row is email's alone, so on an instance with no
    // mail there is nothing left of it to draw.
    if (mail && draft.calendar) {
      list.push({ ...CALENDAR_ROW, email: choice(draft.calendar.email) });
    }
    if (mail && draft.digest) {
      list.push({
        ...DIGEST_ROW,
        email: choice(draft.digest.email),
        day: draft.digestWeekday ?? 0,
      });
    }
    return list;
  }, [draft, mail, dm]);

  const onEmail = useCallback(
    (id, value) =>
      edit((prev) => {
        if (id === CALENDAR_ROW.id) {
          return { ...prev, calendar: { email: value === "each" } };
        }
        if (id === DIGEST_ROW.id) {
          return { ...prev, digest: { email: value === "each" } };
        }
        return {
          ...prev,
          grid: { ...prev.grid, [id]: { ...prev.grid[id], email: value === "each" } },
        };
      }),
    [edit],
  );

  const onDay = useCallback(
    (_id, weekday) => edit((prev) => ({ ...prev, digestWeekday: weekday })),
    [edit],
  );

  const onDm = useCallback(
    (id, on) =>
      edit((prev) => ({
        ...prev,
        grid: { ...prev.grid, [id]: { ...prev.grid[id], discord_dm: on } },
      })),
    [edit],
  );

  const onSave = () => {
    const body = { grid: draft.grid };
    if (draft.calendar) body.calendar_invites = draft.calendar;
    if (draft.digest) {
      body.digest = draft.digest;
      body.digest_weekday = draft.digestWeekday ?? 0;
    }
    save.run(body).then((next) => {
      if (next) keep(next, draft);
    });
  };

  // Two can be on their way at once, so each works from the list as it is when
  // its own answer comes, and each has its own busy sign (#1682).
  const toggleMute = async (campaign, muted) => {
    const others = (list) => (list ?? settings?.mutes ?? []).filter((m) => m.campaign_id !== campaign.id);
    setBusyMute((ids) => [...ids, campaign.id]);
    setMuteError(null);
    try {
      if (muted) {
        await unmuteCampaign(campaign.id);
        setChanged(others);
      } else {
        await muteCampaign(campaign.id);
        const mute = { campaign_id: campaign.id, campaign_name: campaign.name, muted_at: new Date().toISOString() };
        setChanged((list) => [...others(list), mute]);
      }
    } catch (error) {
      setMuteError(whyNot(error, `${muted ? "unmute" : "mute"} ${campaign.name}`));
    } finally {
      setBusyMute((ids) => ids.filter((id) => id !== campaign.id));
    }
  };

  if (loading) return <Busy>Loading your notification settings…</Busy>;
  if (failed || !draft) {
    return (
      <Banner
        kind="warn"
        title="Your notification settings could not be loaded"
        actions={
          <Button size="sm" onClick={reload}>
            Try again
          </Button>
        }
      >
        Nothing has changed.
      </Banner>
    );
  }

  const muted = (id) => mutes.find((m) => m.campaign_id === id) ?? null;
  const live = (campaigns.result ?? []).filter((c) => !c.is_archived);

  return (
    <>
      {/* HOME-6: "Discord can't reach you." The switch stays as it is — the
          next DM that lands clears this — so it is a warning beside the
          column, not a reason to hide it (D36 governs whether the column
          exists at all; this is about a column that does but isn't working
          right now). */}
      {discord?.warning && (
        <Banner kind="warn" title="Discord can’t reach you">
          {discord.warning}
        </Banner>
      )}
      <NotifyGrid
        email={mail}
        dm={dm}
        dmWarning={Boolean(discord?.warning)}
        dmHint={dmWhy}
        rows={rows}
        onEmail={onEmail}
        onDm={onDm}
        onDay={onDay}
      />

      <h2>Per campaign</h2>
      {campaigns.failed ? (
        <InlineError onRetry={campaigns.retry}>Wayside Table couldn’t load your campaigns.</InlineError>
      ) : !campaigns.result ? (
        <Busy>Loading your campaigns…</Busy>
      ) : live.length === 0 ? (
        <p className="muted">You are not in a campaign yet.</p>
      ) : (
        <List style={{ maxWidth: "46rem" }}>
          {live.map((campaign) => {
            const off = muted(campaign.id);
            const since = sinceLabel(off?.muted_at);
            return (
              <ListRow
                key={campaign.id}
                title={campaign.name}
                sub={
                  off
                    ? since
                      ? `Muted since ${since}: only the bell`
                      : "Muted: only the bell"
                    : "As above"
                }
                end={
                  <Button
                    size="sm"
                    busy={busyMute.includes(campaign.id)}
                    aria-label={`${off ? "Unmute" : "Mute"} ${campaign.name}`}
                    onClick={() => toggleMute(campaign, Boolean(off))}
                  >
                    {off ? "Unmute" : "Mute"}
                  </Button>
                }
              />
            );
          })}
        </List>
      )}
      {muteError && <InlineError>{muteError}</InlineError>}

      <FormActions>
        <Button variant="primary" busy={save.busy} onClick={onSave}>
          Save
        </Button>
        {save.busy && <SaveState state="saving" />}
        {save.status === "done" && !dirty && <SaveState state="saved" />}
        {save.failed && (
          <InlineError onRetry={onSave}>
            {whyNot(save.error, "save")} Your changes are still here.
          </InlineError>
        )}
      </FormActions>
    </>
  );
}

/**
 * The same section as a page (`/profile/notifications`).
 *
 * It exists because #655 puts delivery settings with the person rather than
 * with the campaign, and because the bell's panel wants somewhere to send
 * somebody who has just asked "why am I being told this?".
 */
export default function Notifications() {
  const state = useNotificationSettings();
  return (
    <Doc className="qb qb-you" label="You" title={NOTIFICATIONS}>
      <Section first>
        <NotificationsSection state={state} />
      </Section>
    </Doc>
  );
}
