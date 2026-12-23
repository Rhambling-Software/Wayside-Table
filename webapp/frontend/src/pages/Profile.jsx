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
 * carrying the drawing's own sentence — "Not saved: the server did not answer.
 * Your changes are still here." Same role (`alert`), same icon, an honest
 * claim.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  ChipButton,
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
import { useAuth } from "../hooks/useAuth.jsx";
import { holdsAudio, useRecorderStatus } from "./session/recorderContext.js";
import { deleteMe, signOutAndLeave, updateMe } from "../api/auth.js";
import { addPlatformLink, fetchPlatformLinks, removePlatformLink } from "../api/users.js";
import { exportCampaign, fetchCampaigns } from "../api/campaigns.js";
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
import { DELETED, rememberSignInReason } from "../signInReason.js";
import { PROFILE, YOU } from "../vocabulary.js";
import {
  NotificationsSection,
  mailWorks,
  useNotificationSettings,
} from "./Notifications.jsx";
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

/** `@name:server`, which is the only shape a Matrix ID comes in. */
const MATRIX_ID = /^@[^\s:]+:[^\s:]+$/;

/** The sections, in order — the Contents hangs its sub-list off this list. */
export const PROFILE_SECTIONS = [
  { id: "p-you", label: "You" },
  { id: "p-when", label: "When you can play" },
  { id: "p-notify", label: "Notifications" },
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
 * still here." under the weekly times.
 */
function Saved({ save, note, onRetry }) {
  if (save.busy) return <SaveState state="saving" />;
  if (save.failed) {
    return (
      <InlineError onRetry={onRetry}>
        Quest Board didn’t answer, so it didn’t save. {note}
      </InlineError>
    );
  }
  if (save.status === "done") return <SaveState state="saved" />;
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
            with the two copies Quest Board can't reach. */}
        {form.display_name_override !== initial.display_name_override && (
          <p className="form__hint" role="note">
            Your new name replaces the old one everywhere in Quest Board, past transcripts and summaries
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

function WhenSection({ zone }) {
  const [windows, setWindows] = useState([]);
  const [absences, setAbsences] = useState([]);
  const [loading, setLoading] = useState(true);
  const [away, setAway] = useState({ start_date: "", end_date: "", note: "" });
  const [awayError, setAwayError] = useState(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      fetchMyAvailability({ signal: ctrl.signal }).then((r) => r?.windows ?? []),
      fetchMyAbsences({ signal: ctrl.signal }),
    ])
      .then(([w, a]) => {
        setWindows(w);
        setAbsences(Array.isArray(a) ? a : []);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, []);

  const saveTimes = useAsync(async (next) => {
    const res = await replaceMyAvailability(next);
    setWindows(res?.windows ?? []);
  });
  const addAway = useAsync(async (body) => {
    const created = await createMyAbsence(body);
    setAbsences((prev) => [...prev, created]);
    setAway({ start_date: "", end_date: "", note: "" });
  });

  const update = (idx, field, value) =>
    setWindows((prev) => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: field === "weekday" ? Number(value) : value };
      return next;
    });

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
    addAway.run({
      start_date: away.start_date,
      end_date: away.end_date,
      note: away.note || null,
    });
  };

  const removeAway = async (id) => {
    setAwayError(null);
    try {
      await deleteMyAbsence(id);
      setAbsences((prev) => prev.filter((a) => a.id !== id));
    } catch (error) {
      setAwayError(error.message);
    }
  };

  if (loading) return <Busy>Loading your times…</Busy>;

  return (
    <>
      <p className="form__hint">
        In your time zone ({zone}). Used when a GM picks times for a vote.
      </p>
      {windows.length === 0 ? (
        <p className="muted">No weekly times set.</p>
      ) : (
        <List style={{ maxWidth: "36rem" }}>
          {windows.map((w, idx) => (
            <li key={idx}>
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
              />
              <span>to</span>
              <input
                className="field"
                type="time"
                aria-label={`Until, time ${idx + 1}`}
                style={{ maxWidth: "7.5rem" }}
                value={w.end_time?.slice(0, 5) ?? ""}
                onChange={(e) => update(idx, "end_time", e.target.value)}
              />
              <span className="grow" />
              {/* The visible word is the start of the accessible name, or the
                  two disagree and WCAG 2.5.3 is broken. */}
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Remove time ${idx + 1}`}
                onClick={() => setWindows((prev) => prev.filter((_, i) => i !== idx))}
              >
                Remove
              </Button>
            </li>
          ))}
        </List>
      )}
      <FormActions>
        <Button
          size="sm"
          onClick={() =>
            setWindows((prev) => [
              ...prev,
              { weekday: 0, start_time: "18:00", end_time: "22:00" },
            ])
          }
        >
          <Icon name="add" /> Add a time
        </Button>
        <Button
          size="sm"
          variant="primary"
          busy={saveTimes.busy}
          onClick={() => saveTimes.run(windows)}
        >
          Save times
        </Button>
        <Saved
          save={saveTimes}
          note="Your times are still here."
          onRetry={() => saveTimes.run(windows)}
        />
      </FormActions>

      <h3>Away</h3>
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
            Quest Board didn’t answer, so it didn’t add your dates. They’re still here.
          </InlineError>
        )}
      </FormActions>
    </>
  );
}

/* ── Connected accounts ───────────────────────────────────────────────────── */

const DISCORD_WORDS = {
  verified: "Linked and verified through the Discord bot.",
  unverified: "Linked. Bot features stay off until the bot has confirmed it’s you.",
};

function AccountsSection() {
  const [links, setLinks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [service, setService] = useState("matrix");
  const [handle, setHandle] = useState("");
  const [linkError, setLinkError] = useState(null);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchPlatformLinks({ signal: ctrl.signal })
      .then((list) => setLinks(Array.isArray(list) ? list : []))
      .catch(() => {})
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, []);

  const link = useAsync(async (platform, id) => {
    const added = await addPlatformLink(platform, id);
    setLinks((prev) => [...prev.filter((l) => l.platform !== added.platform), added]);
    setHandle("");
  });

  const unlink = async (platform) => {
    try {
      await removePlatformLink(platform);
      setLinks((prev) => prev.filter((l) => l.platform !== platform));
    } catch (error) {
      setLinkError(error.message);
    }
  };

  const onLink = () => {
    const id = handle.trim();
    setLinkError(null);
    if (service === "matrix" && !MATRIX_ID.test(id)) {
      setLinkError("matrix");
      return;
    }
    link.run(service, id);
  };

  if (loading) return <Busy>Loading…</Busy>;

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
                Run <code>/link</code> in any server with the Quest Board bot; it sends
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

      <h3>Other accounts</h3>
      {others.length === 0 ? (
        <p className="muted">No other accounts linked.</p>
      ) : (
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
      )}

      {/* A picker with one option today, because which platform is a choice
          the code has always supported and the old page hard-coded away
          (SH-159). */}
      <div className="row-wrap" style={{ maxWidth: "40rem" }}>
        <select
          className="field"
          aria-label="Which service"
          style={{ maxWidth: "9rem" }}
          value={service}
          onChange={(e) => setService(e.target.value)}
        >
          <option value="matrix">Matrix</option>
        </select>
        <input
          className="field"
          aria-label="Your user ID there"
          placeholder="Your user ID there"
          style={{ flex: 1, minWidth: "10rem" }}
          value={handle}
          onChange={(e) => setHandle(e.target.value)}
        />
        <Button size="sm" busy={link.busy} onClick={onLink}>
          Link account
        </Button>
      </div>
      {linkError === "matrix" ? (
        <InlineError>
          <b>That isn’t a Matrix ID.</b> It looks like <code>@name:server</code>.
        </InlineError>
      ) : linkError ? (
        <InlineError>{linkError}</InlineError>
      ) : link.failed ? (
        <InlineError onRetry={onLink}>
          {link.error?.message || "Quest Board couldn’t link the account."}
        </InlineError>
      ) : (
        <p className="form__hint">The bot will ask you to confirm it there.</p>
      )}
    </>
  );
}

/* ── Calendar ─────────────────────────────────────────────────────────────── */

function CalendarSection({ mail }) {
  const [url, setUrl] = useState(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const [remakeFailed, setRemakeFailed] = useState(false);
  const [ask, setAsk] = useState(null); // "regen" | "revoke"

  useEffect(() => {
    const ctrl = new AbortController();
    fetchMyCalendarFeed({ signal: ctrl.signal })
      .then((res) => setUrl(res?.feed_url ?? null))
      .catch(() => {})
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, []);

  const make = useAsync(async ({ replacing }) => {
    setRemakeFailed(false);
    try {
      const res = await generateMyCalendarFeed();
      setUrl(res?.feed_url ?? null);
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
    setUrl(null);
    setAsk(null);
  });

  const copy = () => {
    if (!url) return;
    navigator.clipboard?.writeText(url).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  return (
    <>
      <p className="form__hint">
        Every confirmed session, in every campaign, in your calendar app.
      </p>
      {loading ? (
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
          {copied ? (
            <p className="save" role="status">
              <Icon name="good" />
              Copied
            </p>
          ) : (
            <Button size="sm" onClick={copy}>
              Copy link
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setAsk("regen")}>
            Make a new link
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setAsk("revoke")}>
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
          <b>Quest Board couldn’t make a new link.</b> The old one still works.
        </InlineError>
      )}
      {make.failed && !remakeFailed && (
        <InlineError onRetry={() => make.run({})}>
          Quest Board couldn’t make a calendar link. Nothing has changed.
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
      />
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

function DataSection({ displayName, campaigns }) {
  const [open, setOpen] = useState(false);
  const [blocked, setBlocked] = useState(null);
  const [failed, setFailed] = useState(false);
  // Deleting the account signs out, which would end a recording here (#1726).
  const recording = holdsAudio(useRecorderStatus());

  const run = useAsync(async () => {
    setBlocked(null);
    setFailed(false);
    try {
      await deleteMe();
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
        setBlocked(error.body.campaigns);
      } else {
        setFailed(true);
      }
      throw error;
    }
  });

  const gm = campaigns.filter((c) => c.my_role === "gm");
  const phrase = countPhrase(campaigns.length);

  const close = () => {
    setOpen(false);
    setBlocked(null);
    setFailed(false);
  };

  return (
    <>
      <h3>Download your data first</h3>
      {gm.length === 0 ? (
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
        Deleting your account removes you from every campaign. What you said in recorded sessions stays in their transcripts. Quest Board doesn’t delete your sign-in account itself: signing in again starts a new, empty Quest Board account.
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
          open={open}
          onClose={close}
          title="You still own a campaign"
          actions={<Button onClick={close}>Close</Button>}
        >
          <p>
            Quest Board can’t delete an account that owns a campaign, or the campaign would have no owner. Hand it on first:
          </p>
          <List>
            {blocked.map((c) => (
              <ListRow
                key={c.id}
                title={c.name}
                sub="Settings › Ownership"
                end={
                  // A real link, and routed: the frame only hands the chrome's
                  // anchors to the router, so a page's own link is a `Link`.
                  <Link
                    className="btn btn--sm"
                    to={`/campaigns/${c.id}`}
                    aria-label={`Go to ${c.name}`}
                  >
                    Open ownership settings
                  </Link>
                }
              />
            ))}
          </List>
          <p className="form__hint">
            Restore a campaign from the trash before you hand it on.
          </p>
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
          {failed && (
            <Banner kind="warn" title="Quest Board couldn’t delete your account">
              Something went wrong on our side. Nothing has changed.
            </Banner>
          )}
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
  const [campaigns, setCampaigns] = useState([]);
  const notifications = useNotificationSettings();

  useEffect(() => {
    const ctrl = new AbortController();
    fetchCampaigns({ signal: ctrl.signal })
      .then((list) => setCampaigns(Array.isArray(list) ? list : []))
      .catch(() => {});
    return () => ctrl.abort();
  }, []);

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

      <ProfileSection id="p-accounts" title="Connected accounts">
        <AccountsSection />
      </ProfileSection>

      <ProfileSection id="p-cal" title="Calendar">
        <CalendarSection mail={mailWorks(notifications.settings)} />
      </ProfileSection>

      <ProfileSection id="p-data" title="Your data and leaving">
        <DataSection displayName={displayName} campaigns={campaigns} />
      </ProfileSection>
    </Doc>
  );
}
