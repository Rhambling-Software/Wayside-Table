/**
 * Profile — one page in sections (HOME-5, IS-366, D21, #727).
 *
 * The old page was four panels in two columns under a "Back to Dashboard"
 * header of its own — the only page in the app that duplicated the app bar
 * (SH-128). It is six sections of one document now, each with an `id` the
 * Contents hangs its sub-list from, and the bar above says "You › Profile"
 * like every other page's.
 *
 * **Each section saves on its own** (D22, as Settings does). There are three
 * independent saves here — your details, your weekly times, and adding time
 * away — and one failing must leave the other two alone with their typed text
 * where it is. That is why each carries its own `SaveState` beside the button
 * that did it rather than a banner at the top of the page, and why every
 * section sits in a `SectionBoundary`: an error never destroys rendered
 * content.
 *
 * ## The one place the kit's words are not `SaveState`'s
 *
 * `SaveState`'s failure reads "Not saved. Your changes are still here, **and
 * on this device**." That second half is a promise about a local draft, which
 * is true of a self-saving editor (D40, which is what that component is for)
 * and is not true here: this page has Save buttons and no local store. So the
 * two states it *is* right for are its, and the failure is an `InlineError`
 * saying why, and that "Your changes are still here." Same role (`alert`), same icon, an honest
 * claim.
 */

import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  ChipButton,
  CopyButton,
  Doc,
  Field,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  List,
  ListRow,
  Modal,
  SaveState,
  Section,
  SectionBoundary,
  Select,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import AddonNotices from "../components/AddonNotices.jsx";
import { useAddonNotices } from "../hooks/useAddonNotices.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { holdsAudio, useRecorderStatus } from "./session/recorderContext.js";
import { deleteMe, signOutAndLeave, updateMe } from "../api/auth.js";
import { fetchPlatformLinks, removePlatformLink } from "../api/users.js";
import { exportCampaign } from "../api/campaigns.js";
import {
  fetchMyCalendarFeed,
  generateMyCalendarFeed,
  revokeMyCalendarFeed,
} from "../api/calendar.js";
import {
  createMyAbsence,
  deleteMyAbsence,
  fetchMyAbsences,
  fetchMyAvailability,
  replaceMyAvailability,
} from "../api/availability.js";
import { browserZone } from "../utils/datetime.js";
import { focusSoon } from "../utils/focusSoon.js";
import { landSave, landWhole } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";
import { plural } from "../utils/when.js";
import { DELETED, rememberSignInReason } from "../signInReason.js";
import { PROFILE, YOU } from "../vocabulary.js";
import {
  NotificationsSection,
  mailWorks,
  useNotificationSettings,
} from "./Notifications.jsx";
import { SigningIn } from "./SigningIn.jsx";
import "./You.css";

/** Weekday: 0=Monday .. 6=Sunday (the backend's `weekday()` semantics). */
const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const COMMON_TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Anchorage",
  "America/Honolulu",
  "America/Toronto",
  "America/Vancouver",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Dublin",
  "Europe/Paris",
  "Europe/Berlin",
  "Europe/Amsterdam",
  "Europe/Rome",
  "Europe/Madrid",
  "Europe/Stockholm",
  "Europe/Warsaw",
  "Europe/Bucharest",
  "Europe/Helsinki",
  "Europe/Istanbul",
  "Europe/Moscow",
  "Asia/Dubai",
  "Asia/Karachi",
  "Asia/Kolkata",
  "Asia/Dhaka",
  "Asia/Bangkok",
  "Asia/Singapore",
  "Asia/Shanghai",
  "Asia/Tokyo",
  "Asia/Seoul",
  "Asia/Jakarta",
  "Australia/Sydney",
  "Australia/Melbourne",
  "Australia/Perth",
  "Pacific/Auckland",
];

/** #653's three suggestions. Free text, because a fixed list gets people wrong. */
const PRONOUN_CHIPS = ["she/her", "he/him", "they/them"];

const PLATFORM_LABELS = { discord: "Discord", matrix: "Matrix" };

/** The sections, in order — the Contents hangs its sub-list off this list. */
export const PROFILE_SECTIONS = [
  { id: "p-you", label: "You" },
  { id: "p-when", label: "When you can play" },
  { id: "p-notify", label: "Notifications" },
  { id: "p-signin", label: "Signing in" },
  { id: "p-accounts", label: "Connected accounts" },
  { id: "p-cal", label: "Calendar" },
  { id: "p-data", label: "Your data and leaving" },
];

/* ── What the three saves say afterwards ──────────────────────────────────── */

/**
 * Saving, saved, or not saved — beside the button that did it.
 *
 * `note` is what the drawing says after "Not saved:", which differs by
 * section: "Your changes are still here." under the details, "Your times are
 * still here." under the weekly times. `unsaved` is true when something was
 * changed after the save was sent, so "Saved" would not be true of the page.
 */
function Saved({ save, unsaved = false, note, onRetry }) {
  if (save.busy) return <SaveState state="saving" />;
  if (save.failed) {
    return (
      <InlineError onRetry={onRetry}>
        {whyNot(save.error, "save")} {note}
      </InlineError>
    );
  }
  if (save.status === "done" && !unsaved) return <SaveState state="saved" />;
  return null;
}

/* ── You ──────────────────────────────────────────────────────────────────── */

function YouSection({ user, refreshUser }) {
  const signInName = user?.display_name ?? "";
  const initial = useMemo(
    () => ({
      display_name_override: user?.display_name_override ?? "",
      pronouns: user?.pronouns ?? "",
      timezone: user?.timezone ?? "",
    }),
    [user?.display_name_override, user?.pronouns, user?.timezone],
  );
  const [form, setForm] = useState(initial);

  const dirty = JSON.stringify(form) !== JSON.stringify(initial);
  useLeaveGuard(dirty, "your profile");

  const save = useAsync(async () => {
    await updateMe({
      display_name_override: form.display_name_override || null,
      pronouns: form.pronouns || null,
      timezone: form.timezone || null,
    });
    await refreshUser?.();
  });

  const set = (field) => (e) => setForm((f) => ({ ...f, [field]: e.target.value }));

  return (
    <>
      <p className="form__hint">
        Signed in as <b>{signInName}</b>.
      </p>
      <FormTwo>
        <Field
          label="Display name"
          placeholder={signInName}
          hint="Blank uses your sign-in name."
          value={form.display_name_override}
          onChange={set("display_name_override")}
        />
        {/* #1377: a person's old name is never kept. Said before they save,
            with the two copies Wayside Table can't reach. */}
        {form.display_name_override !== initial.display_name_override && (
          <p className="form__hint" role="note">
            Your new name replaces the old one everywhere in Wayside Table, past transcripts and summaries
            included. Posts the bot already made in Discord and emails already sent keep the old name.
          </p>
        )}
        <div className="stack-2">
          <Field
            label="Pronouns"
            value={form.pronouns}
            onChange={set("pronouns")}
            autoComplete="off"
          />
          {/* Suggestions, not a list to choose from: the field is the answer
              and these fill it in (IS-229). */}
          <span className="row-wrap">
            {PRONOUN_CHIPS.map((p) => (
              <ChipButton
                key={p}
                pressed={form.pronouns === p}
                onClick={() => setForm((f) => ({ ...f, pronouns: p }))}
              >
                {p}
              </ChipButton>
            ))}
          </span>
        </div>
      </FormTwo>
      <div style={{ maxWidth: "22rem" }}>
        <Select label="Time zone" value={form.timezone} onChange={set("timezone")}>
          <option value="">{`My browser’s: ${browserZone()}`}</option>
          {COMMON_TIMEZONES.map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </Select>
      </div>
      <FormActions>
        <Button variant="primary" busy={save.busy} onClick={() => save.run()}>
          Save profile
        </Button>
        <Saved
          save={save}
          note="Your changes are still here."
          onRetry={() => save.run()}
        />
      </FormActions>
    </>
  );
}

/* ── When you can play ────────────────────────────────────────────────────── */

/** What is wrong with a weekly time, or null (#1681): the server refuses the whole list for one of these. */
function timeProblem({ start_time: from, end_time: until }) {
  if (!from || !until) return "Enter both times.";
  return until.slice(0, 5) === from.slice(0, 5) ? "The start and end times are the same." : null;
}

/** Whether a weekly time runs past midnight: 20:00 to 01:00 (#1643). */
const pastMidnight = ({ start_time: from, end_time: until }) => !!from && !!until && until.slice(0, 5) < from.slice(0, 5);

/**
 * The weekly times, saved as one list that replaces the stored one. So nothing
 * is drawn, and nothing can be saved, until the stored list has been read
 * (#1680): a failed read used to look like an empty list, and saving wiped it.
 *
 * The list is derived: `edits` is null until something changes.
 */
function WeeklyTimes() {
  const load = useAsync(async () => (await fetchMyAvailability())?.windows ?? [], { immediate: true });
  const [saved, setSaved] = useState(null);
  const [edits, setEdits] = useState(null);
  const [checked, setChecked] = useState(false);

  const stored = saved ?? load.result;
  const windows = edits ?? stored;

  const saveTimes = useAsync(async (sent) => {
    const res = await replaceMyAvailability(sent);
    setSaved(res?.windows ?? []);
    // A time added while this was on its way stays, and stays unsaved.
    setEdits((now) => landWhole(now ?? sent, sent, null));
  });

  if (load.failed) {
    return <InlineError onRetry={load.retry}>Wayside Table couldn’t load your weekly times.</InlineError>;
  }
  if (!windows) return <Busy>Loading your times…</Busy>;

  const change = (fn) => setEdits((now) => fn(now ?? stored));
  const update = (idx, field, value) =>
    change((list) => list.map((w, i) => (i === idx ? { ...w, [field]: field === "weekday" ? Number(value) : value } : w)));

  // The row goes with its button: the next row's Remove takes the focus, or
  // "Add a time" once there are none (#1686).
  const removeTime = (idx) => {
    change((list) => list.filter((_, i) => i !== idx));
    const next = Math.min(idx, windows.length - 2);
    focusSoon(next < 0 ? "p-when-add" : `p-when-${next}-remove`);
  };

  const onSave = () => {
    setChecked(true);
    if (!windows.some(timeProblem)) saveTimes.run(windows);
  };

  return (
    <>
      {windows.length === 0 ? (
        <p className="muted">No weekly times set.</p>
      ) : (
        <List style={{ maxWidth: "36rem" }}>
          {windows.map((w, idx) => {
            const problem = checked ? timeProblem(w) : null;
            const wrong = problem ? { "aria-invalid": true, "aria-describedby": `p-when-${idx}` } : {};
            return (
              <li key={idx} style={problem ? { flexWrap: "wrap" } : undefined}>
                {/* Each control names its row as well as itself: five fields all
                    called "From" is five controls a screen-reader user cannot
                    tell apart. */}
                <select
                  className="field"
                  aria-label={`Day, time ${idx + 1}`}
                  style={{ maxWidth: "9rem" }}
                  value={w.weekday}
                  onChange={(e) => update(idx, "weekday", e.target.value)}
                >
                  {WEEKDAYS.map((label, wd) => (
                    <option key={wd} value={wd}>
                      {label}
                    </option>
                  ))}
                </select>
                <input
                  className="field"
                  type="time"
                  aria-label={`From, time ${idx + 1}`}
                  style={{ maxWidth: "7.5rem" }}
                  value={w.start_time?.slice(0, 5) ?? ""}
                  onChange={(e) => update(idx, "start_time", e.target.value)}
                  {...wrong}
                />
                <span>to</span>
                <input
                  className="field"
                  type="time"
                  aria-label={`Until, time ${idx + 1}`}
                  style={{ maxWidth: "7.5rem" }}
                  value={w.end_time?.slice(0, 5) ?? ""}
                  onChange={(e) => update(idx, "end_time", e.target.value)}
                  {...wrong}
                />
                {pastMidnight(w) && <span className="muted">the next day</span>}
                <span className="grow" />
                {/* The visible word is the start of the accessible name, or the
                    two disagree and WCAG 2.5.3 is broken. */}
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Remove time ${idx + 1}`}
                  id={`p-when-${idx}-remove`}
                  onClick={() => removeTime(idx)}
                >
                  Remove
                </Button>
                {problem && (
                  <InlineError id={`p-when-${idx}`} style={{ flexBasis: "100%" }}>
                    {problem}
                  </InlineError>
                )}
              </li>
            );
          })}
        </List>
      )}
      <FormActions>
        <Button
          size="sm"
          id="p-when-add"
          onClick={() => change((list) => [...list, { weekday: 0, start_time: "18:00", end_time: "22:00" }])}
        >
          <Icon name="add" /> Add a time
        </Button>
        <Button size="sm" variant="primary" busy={saveTimes.busy} onClick={onSave}>
          Save times
        </Button>
        <Saved save={saveTimes} unsaved={edits != null} note="Your times are still here." onRetry={onSave} />
      </FormActions>
    </>
  );
}

const NO_DATES = { start_date: "", end_date: "", note: "" };

function Away() {
  const load = useAsync(async () => {
    const list = await fetchMyAbsences();
    return Array.isArray(list) ? list : [];
  }, { immediate: true });
  // Null until something is added or deleted; until then the server's list is the list.
  const [changed, setChanged] = useState(null);
  const [away, setAway] = useState(NO_DATES);
  const [awayError, setAwayError] = useState(null);

  const change = (fn) => setChanged((now) => fn(now ?? load.result));

  const addAway = useAsync(async (sent) => {
    const created = await createMyAbsence({ ...sent, note: sent.note || null });
    change((list) => [...list, created]);
    setAway((now) => landSave(now, sent, NO_DATES));
  });

  if (load.failed) {
    return <InlineError onRetry={load.retry}>Wayside Table couldn’t load your time away.</InlineError>;
  }
  const absences = changed ?? load.result;
  if (!absences) return <Busy>Loading your time away…</Busy>;

  const onAdd = () => {
    setAwayError(null);
    if (!away.start_date || !away.end_date) {
      setAwayError("Enter both dates.");
      return;
    }
    // Checked here rather than sent and refused: the answer is already known,
    // and a round trip to be told so is a round trip wasted (SH-142).
    if (away.end_date < away.start_date) {
      setAwayError("The Until date is before the From date. Choose a later Until date.");
      return;
    }
    addAway.run(away);
  };

  const removeAway = async (id) => {
    setAwayError(null);
    try {
      await deleteMyAbsence(id);
      change((list) => list.filter((a) => a.id !== id));
    } catch (error) {
      setAwayError(whyNot(error, "delete those dates"));
    }
  };

  return (
    <>
      {absences.length === 0 ? (
        <p className="muted">No time away recorded.</p>
      ) : (
        <List style={{ maxWidth: "36rem" }}>
          {absences.map((a) => (
            <ListRow
              key={a.id}
              title={`${a.start_date} – ${a.end_date}`}
              sub={a.note || undefined}
              end={
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Delete ${a.start_date} to ${a.end_date}`}
                  onClick={() => removeAway(a.id)}
                >
                  Delete
                </Button>
              }
            />
          ))}
        </List>
      )}
      <FormTwo style={{ maxWidth: "36rem" }}>
        <Field
          label="From"
          type="date"
          value={away.start_date}
          onChange={(e) => setAway((f) => ({ ...f, start_date: e.target.value }))}
        />
        <Field
          label="Until"
          type="date"
          value={away.end_date}
          onChange={(e) => setAway((f) => ({ ...f, end_date: e.target.value }))}
        />
      </FormTwo>
      <div style={{ maxWidth: "36rem" }}>
        <Field
          label="A note"
          hint="Optional: where you are, or why."
          value={away.note}
          onChange={(e) => setAway((f) => ({ ...f, note: e.target.value }))}
        />
      </div>
      <FormActions>
        <Button size="sm" variant="primary" busy={addAway.busy} onClick={onAdd}>
          {addAway.busy ? "Adding…" : "Add dates"}
        </Button>
        {awayError && <InlineError>{awayError}</InlineError>}
        {addAway.failed && !awayError && (
          <InlineError onRetry={onAdd}>
            {whyNot(addAway.error, "add your dates")} They’re still here.
          </InlineError>
        )}
      </FormActions>
    </>
  );
}

function WhenSection({ zone }) {
  return (
    <>
      <p className="form__hint">
        In your time zone ({zone}). Used when a GM picks times for a vote.
      </p>
      <WeeklyTimes />
      <h3>Away</h3>
      <Away />
    </>
  );
}

/* ── Connected accounts ───────────────────────────────────────────────────── */

const DISCORD_WORDS = {
  verified: "Linked and verified through the Discord bot.",
  unverified: "Linked. Bot features stay off until the bot has confirmed it’s you.",
};

function AccountsSection() {
  const load = useAsync(async () => {
    const list = await fetchPlatformLinks();
    return Array.isArray(list) ? list : [];
  }, { immediate: true });
  const [unlinked, setUnlinked] = useState([]);
  const [error, setError] = useState(null);

  const unlink = async (platform) => {
    setError(null);
    try {
      await removePlatformLink(platform);
      setUnlinked((prev) => [...prev, platform]);
    } catch (err) {
      setError(whyNot(err, `unlink ${PLATFORM_LABELS[platform] ?? platform}`));
    }
  };

  if (load.failed) {
    return <InlineError onRetry={load.retry}>Wayside Table couldn’t load your accounts.</InlineError>;
  }
  if (!load.result) return <Busy>Loading…</Busy>;

  const links = load.result.filter((l) => !unlinked.includes(l.platform));
  const discord = links.find((l) => l.platform === "discord") ?? null;
  const others = links.filter((l) => l.platform !== "discord");
  const state = discord ? (discord.verified_at ? "verified" : "unverified") : "none";

  return (
    <>
      <p className="form__hint">Linking Discord lets the bot know it’s you.</p>
      <List style={{ maxWidth: "40rem" }}>
        <ListRow
          title={
            <>
              Discord{" "}
              {state === "verified" && <Chip icon="good">verified</Chip>}
              {state === "unverified" && <Chip kind="warn">not verified yet</Chip>}
              {state === "none" && <Chip>not linked</Chip>}
            </>
          }
          sub={
            state === "none" ? (
              <>
                Run <code>/link</code> in any server with the Wayside Table bot; it sends
                you a link to finish here.
              </>
            ) : (
              <>
                <code>{discord.platform_user_id}</code> · {DISCORD_WORDS[state]}
              </>
            )
          }
          end={
            discord ? (
              <Button
                size="sm"
                variant="ghost"
                aria-label="Unlink Discord"
                onClick={() => unlink("discord")}
              >
                Unlink
              </Button>
            ) : undefined
          }
        />
      </List>

      {/* Only Discord can be linked here. A Matrix ID could be too, and nothing
          used it (the owner, 2026-12-23); one linked before can be unlinked. */}
      {others.length > 0 && (
        <>
        <h3>Other accounts</h3>
        <List style={{ maxWidth: "40rem" }}>
          {others.map((l) => (
            <ListRow
              key={l.platform}
              title={
                <>
                  {PLATFORM_LABELS[l.platform] ?? l.platform}{" "}
                  {l.verified_at && <Chip icon="good">verified</Chip>}
                </>
              }
              sub={<code>{l.platform_user_id}</code>}
              end={
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Unlink ${PLATFORM_LABELS[l.platform] ?? l.platform}`}
                  onClick={() => unlink(l.platform)}
                >
                  Unlink
                </Button>
              }
            />
          ))}
        </List>
        </>
      )}
      {error && <InlineError>{error}</InlineError>}
    </>
  );
}

/* ── Calendar ─────────────────────────────────────────────────────────────── */

function CalendarSection({ mail }) {
  const load = useAsync(async () => (await fetchMyCalendarFeed())?.feed_url ?? null, { immediate: true });
  // Undefined until a link is made or turned off here; until then it is the server's.
  const [changed, setChanged] = useState(undefined);
  const [remakeFailed, setRemakeFailed] = useState(false);
  const [ask, setAsk] = useState(null); // "regen" | "revoke"
  const url = changed === undefined ? load.result : changed;

  const make = useAsync(async ({ replacing }) => {
    setRemakeFailed(false);
    try {
      const res = await generateMyCalendarFeed();
      setChanged(res?.feed_url ?? null);
      setAsk(null);
    } catch (error) {
      // A rotation that failed changed nothing, which is exactly what the
      // sentence has to say (SH-167). A *first* link failing says its own
      // thing, because there is no old one to still be working.
      if (replacing) {
        setRemakeFailed(true);
        setAsk(null);
      }
      throw error;
    }
  });

  const revoke = useAsync(async () => {
    await revokeMyCalendarFeed();
    setChanged(null);
    setAsk(null);
  });

  return (
    <>
      <p className="form__hint">
        Every confirmed session, in every campaign, in your calendar app.
      </p>
      {load.failed ? (
        // Not the button that makes one: a new link stops the old one, and
        // there may be an old one (#1680).
        <InlineError onRetry={load.retry}>Wayside Table couldn’t load your calendar link.</InlineError>
      ) : url === undefined ? (
        <Busy>Loading…</Busy>
      ) : url ? (
        <div className="row-wrap" style={{ maxWidth: "40rem" }}>
          <input
            className="field field--mono"
            readOnly
            value={url}
            aria-label="Your calendar link"
            style={{ flex: 1, minWidth: "14rem" }}
          />
          <CopyButton text={url} size="sm" refused="Select the link and copy it yourself.">
            Copy link
          </CopyButton>
          <Button size="sm" variant="ghost" onClick={() => setAsk("regen")}>
            Make a new link
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              revoke.reset();
              setAsk("revoke");
            }}
          >
            Turn it off
          </Button>
        </div>
      ) : (
        <div className="row-wrap">
          <Button size="sm" busy={make.busy} onClick={() => make.run({})}>
            Make a calendar link
          </Button>
        </div>
      )}
      {remakeFailed && (
        <InlineError>
          <b>Wayside Table couldn’t make a new link.</b> The old one still works.
        </InlineError>
      )}
      {make.failed && !remakeFailed && (
        <InlineError onRetry={() => make.run({})}>
          Wayside Table couldn’t make a calendar link. Nothing has changed.
        </InlineError>
      )}
      <p className="form__hint">
        {mail
          ? "Emailed invites, which update when a session moves, are under Notifications."
          : "This server sends no email; use the link above."}
      </p>

      <Modal
        open={ask === "regen"}
        onClose={() => setAsk(null)}
        tier="confirm"
        title="Make a new calendar link?"
        consequence="The old link stops working at once. Any calendar using it stops updating until you give it the new one."
        confirmLabel="Make a new link"
        busy={make.busy}
        onConfirm={() => make.run({ replacing: true })}
      />
      <Modal
        open={ask === "revoke"}
        onClose={() => setAsk(null)}
        tier="confirm"
        title="Turn off your calendar link?"
        consequence="Calendars using it stop updating at once, and nothing replaces it until you make another."
        confirmLabel="Turn it off"
        busy={revoke.busy}
        onConfirm={() => revoke.run()}
      >
        {revoke.failed && (
          <InlineError>
            {whyNot(revoke.error, "turn the link off")} The link still works.
          </InlineError>
        )}
      </Modal>
    </>
  );
}

/* ── Your data and leaving ────────────────────────────────────────────────── */

/** "your campaign" · "both your campaigns" · "all 3 of your campaigns". */
export function countPhrase(n) {
  if (n <= 0) return null;
  if (n === 1) return "your campaign";
  if (n === 2) return "both your campaigns";
  return `all ${n} of your campaigns`;
}

/** Who else loses a campaign that goes with its owner's account (#1872). */
function whoLosesIt({ in_trash: inTrash, other_members: others }) {
  if (inTrash) return "Already in the trash";
  if (!others) return "No other members";
  return others === 1 ? "1 other member loses it too" : `${others} other members lose it too`;
}

function DataSection({ displayName, load }) {
  const campaigns = load.result ?? [];
  const [open, setOpen] = useState(false);
  const [blocked, setBlocked] = useState(null);
  const [failed, setFailed] = useState(false);
  // Deleting the account signs out, which would end a recording here (#1726).
  const recording = holdsAudio(useRecorderStatus());

  const run = useAsync(async (withCampaigns = []) => {
    setFailed(false);
    try {
      await deleteMe(withCampaigns);
      // The session cookie is invalid from here — the account no longer
      // exists — so this goes through the server's own sign-out, which clears
      // it and lands on the login page (SH-152). That redirect is the
      // server's and carries nothing, so the reason is left where the page
      // will find it, and the page says the account is gone rather than
      // offering a sign-in button with no explanation.
      rememberSignInReason(DELETED);
      // The account is gone, so its session is dead whatever happens next;
      // if the sign-out request itself fails the login page is still right.
      try {
        await signOutAndLeave();
      } catch {
        window.location.assign("/login");
      }
    } catch (error) {
      if (error?.status === 409 && error.body?.campaigns?.length) {
        setBlocked({ campaigns: error.body.campaigns, days: error.body.trash_days });
      } else {
        // They closed "Confirm it's you": nothing went wrong.
        setFailed(error?.body?.confirm ? error.message : true);
      }
      throw error;
    }
  });

  const notices = useAddonNotices(open ? "delete-account" : null);
  const gm = campaigns.filter((c) => c.my_role === "gm");
  const phrase = countPhrase(campaigns.length);

  const one = blocked?.campaigns.length === 1;
  const trouble = failed && (
    <Banner
      kind="warn"
      title={
        failed === true
          ? "Wayside Table couldn’t delete your account"
          : "Your account isn’t deleted"
      }
    >
      {failed === true ? "Something went wrong on our side. Nothing has changed." : failed}
    </Banner>
  );

  const close = () => {
    setOpen(false);
    setBlocked(null);
    setFailed(false);
  };

  return (
    <>
      <h3>Download your data first</h3>
      {load.failed ? (
        <InlineError onRetry={load.retry}>Wayside Table couldn’t load your campaigns.</InlineError>
      ) : !load.result ? (
        <Busy>Loading your campaigns…</Busy>
      ) : gm.length === 0 ? (
        <p className="muted">You don’t run a campaign, so there’s nothing to export.</p>
      ) : (
        <List style={{ maxWidth: "40rem" }}>
          {gm.map((c) => (
            <ListRow
              key={c.id}
              title={c.name}
              sub="You run it"
              end={
                <Button
                  size="sm"
                  aria-label={`Export ${c.name}`}
                  onClick={() => exportCampaign(c.id, c.name)}
                >
                  Export
                </Button>
              }
            />
          ))}
        </List>
      )}
      <p className="muted" style={{ maxWidth: "60ch" }}>
        Deleting your account removes you from every campaign. What you said in recorded sessions stays in their transcripts. If you sign in through an identity provider, your account there stays. Signing in again starts a new, empty Wayside Table account.
      </p>
      <Button
        size="lg"
        why={recording ? "Stop the recording on this device first." : undefined}
        onClick={() => setOpen(true)}
      >
        Delete my account…
      </Button>

      {blocked ? (
        <Modal
          // Its own typed name: the first one agreed to less.
          key={blocked.campaigns.map((c) => c.id).join()}
          open={open}
          onClose={close}
          tier="typed"
          title={one ? "Delete your campaign too?" : "Delete your campaigns too?"}
          consequence={`You own ${one ? "a campaign" : `${blocked.campaigns.length} campaigns`}. Deleting your account moves ${one ? "it" : "them"} to the trash, and ${one ? "it is" : "they are"} deleted for good after ${plural(blocked.days, "day")}. You can’t undo this.`}
          typedName={displayName}
          confirmLabel={one ? "Delete my account and campaign" : "Delete my account and campaigns"}
          confirmVariant="danger"
          busy={run.busy}
          onConfirm={() => run.run(blocked.campaigns.map((c) => c.id))}
        >
          <List>
            {blocked.campaigns.map((c) => (
              <ListRow
                key={c.id}
                title={c.name}
                sub={whoLosesIt(c)}
                end={
                  // A real link, and routed: the frame only hands the chrome's
                  // anchors to the router, so a page's own link is a `Link`.
                  !c.in_trash && c.other_members > 0 && (
                    <Link
                      className="btn btn--sm"
                      to={`/campaigns/${c.id}`}
                      aria-label={`Open ownership settings for ${c.name}`}
                    >
                      Open ownership settings
                    </Link>
                  )
                }
              />
            ))}
          </List>
          {blocked.campaigns.some((c) => !c.in_trash && c.other_members > 0) && (
            <p className="form__hint">To keep a campaign going, transfer it to another member first, in Settings › Ownership.</p>
          )}
          {trouble}
        </Modal>
      ) : (
        <Modal
          open={open}
          onClose={close}
          tier="typed"
          title="Delete your account?"
          consequence={
            phrase
              ? `This takes you out of ${phrase} and can’t be undone.`
              : "This can’t be undone."
          }
          typedName={displayName}
          confirmLabel="Delete my account"
          confirmVariant="danger"
          busy={run.busy}
          onConfirm={() => run.run()}
        >
          <AddonNotices notices={notices} />
          {trouble}
        </Modal>
      )}
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function ProfileSection({ id, title, first = false, children }) {
  return (
    <Section id={id} title={title} first={first}>
      <SectionBoundary name={title}>{children}</SectionBoundary>
    </Section>
  );
}

export default function Profile() {
  const { user, refreshUser } = useAuth();
  const [params] = useSearchParams();
  const notifications = useNotificationSettings();

  const linked = params.get("linked");
  const zone = user?.timezone || browserZone();
  const displayName = user?.effective_display_name ?? user?.display_name ?? "";

  return (
    <Doc className="qb qb-you" label={YOU} title={PROFILE}>
      {linked === "discord" && (
        <Banner kind="quiet" title="Discord linked">
          The bot knows it’s you now.
        </Banner>
      )}

      <ProfileSection id="p-you" title="You" first>
        <YouSection user={user} refreshUser={refreshUser} />
      </ProfileSection>

      <ProfileSection id="p-when" title="When you can play">
        <WhenSection zone={zone} />
      </ProfileSection>

      <ProfileSection id="p-notify" title="Notifications">
        {/* The bell's panel links to `/profile#notifications` and must land
            here; the section's own id is the drawing's `p-notify`, which the
            Contents' sub-list uses. Two names for one place, rather than a
            link that scrolls nowhere. */}
        <span id="notifications" />
        <NotificationsSection state={notifications} />
      </ProfileSection>

      <ProfileSection id="p-signin" title="Signing in">
        <SigningIn />
      </ProfileSection>

      <ProfileSection id="p-accounts" title="Connected accounts">
        <AccountsSection />
      </ProfileSection>

      <ProfileSection id="p-cal" title="Calendar">
        <CalendarSection mail={mailWorks(notifications.settings)} />
      </ProfileSection>

      <ProfileSection id="p-data" title="Your data and leaving">
        <DataSection displayName={displayName} load={notifications.campaigns} />
      </ProfileSection>
    </Doc>
  );
}
