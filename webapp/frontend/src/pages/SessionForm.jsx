/**
 * The session form (CAMP-3; #729, lane 3) — a page, at two addresses:
 *
 *   /campaigns/:id/sessions/new   a new one, and `?reuse=<id>` starts it from
 *                                 a cancelled session's title and description
 *   /sessions/:id/edit            the same form, editing one (`SE-011`)
 *
 * **A page, not a dialog** (`CA-123`). It was a panel that unfolded in the
 * middle of the campaign page, which is why the Sessions list used to carry a
 * "+ New session / Cancel" toggle; it is a document of its own now, and Cancel
 * is the way back.
 *
 * Three things here are decisions rather than layout.
 *
 * - **The modes are named for what the GM is deciding**: *let them vote*, *I
 *   know the time*, *pencil it in*. "Vote / direct / tentative" are the words
 *   the wire uses, and nobody has to learn them.
 * - **The recurring switch lives inside the mode it applies to** (`CA-131`).
 *   Today's form keeps a hidden flag that switching the mode away from Direct
 *   clears without saying so — a GM sets up a series, changes their mind about
 *   one thing, and loses the series. Here the switch is only drawn under "I
 *   know the time", so leaving that mode takes the whole series block away in
 *   front of them; there is nothing left to clear behind their back.
 * - **Two clocks, and they are not the same clock.** Everything on this page
 *   is a *wall clock in the campaign's zone*, which is why the row says which
 *   zone that is and why the value is never run through the browser's. D17 —
 *   one time, the reader's own, with its abbreviation — governs *displaying an
 *   instant*, and this page displays none: it authors them. `utils/when.js`'s
 *   `whenText` is what prints them afterwards, on This week, the sessions list
 *   and the session's own page.
 *
 * Two things the drawing shows are deliberately **not** built, both for want
 * of a server that holds them:
 *
 * - The edit form's "In the story, from / to". A session has no in-story
 *   dates — no column, no field, nothing on the wire — and no catalogue row
 *   claims them, so the two boxes would save nowhere.
 * - `{n}` in a series' title template. `title_template` is copied to each
 *   session verbatim (`series_service.py`, `reminder_tasks.py`); nothing
 *   substitutes anything into it, and a session has no number to substitute
 *   (D86 is lane 4's). So the field says what it does — every session it makes
 *   is called this — rather than promising a placeholder that would come out
 *   as itself.
 */

import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { plainClause } from "../utils/plainError.js";
import {
  Busy,
  Button,
  Choices,
  DateTime,
  Doc,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  Segmented,
  Select,
  Stop,
  Textarea,
  Toggle,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { fetchCampaign, fetchCampaigns } from "../api/campaigns.js";
import { fetchCampaignAvailability } from "../api/availability.js";
import { createSession, fetchSession, updateSession } from "../api/sessions.js";
import { createSeries } from "../api/series.js";
import { browserZone, zonedNaiveToUtcIso, zoneShortLabel } from "../utils/datetime.js";
import { useDeclareCampaign } from "../components/CampaignContext.jsx";
import TitleIdeas from "../components/TitleIdeas.jsx";
/* The same words the series says everywhere else it is read (CAMP-4). A rule
   a GM writes here and a rule they read on the sessions list are one rule, so
   "Every other Monday" has one spelling and one source. */
import {
  DURATIONS,
  WEEKDAYS,
  durationLabel,
  endProblem,
  lowerFirst,
  ruleLine,
  ruleZoneLabel,
} from "../components/seriesText.js";
import { SESSIONS } from "../vocabulary.js";
import "./SessionForm.css";

/* ── The words ────────────────────────────────────────────────────────────── */

const MODES = [
  { value: "vote", label: "Let them vote" },
  { value: "direct", label: "I know the time" },
  { value: "tentative", label: "Pencil it in" },
];

const MODE_HINT = {
  vote: "2 to 5 options. Everyone picks what works, and the vote stays open until you confirm one.",
  direct: "Confirmed right away. Wayside Table asks everyone whether they’re in.",
  tentative:
    "A time that isn’t final. People’s availability may change, and Wayside Table won’t put the session on the calendar yet.",
};

const CADENCES = [
  { value: "weekly", label: "Every week" },
  { value: "biweekly", label: "Every other week" },
  { value: "monthly_by_weekday", label: "Every month, same weekday" },
];

/** The most sessions a vote may offer, and the fewest. The server says so too. */
const MAX_TIMES = 5;
const MIN_VOTE_TIMES = 2;

/**
 * `SE-019`. The same sentence a session says when it goes back to voting from
 * its own page — the drawing puts the two side by side deliberately, because
 * they are one rule said in two places. The session page's "Back to voting"
 * says it in its own words (`pages/session/forms.jsx`), in its own chunk.
 */
export const TOO_FEW_TIMES = "Offer at least 2 times, or choose “I know the time”.";

/**
 * Why a minute looks odd (`CA-215`).
 *
 * `ui/DateTime` keeps a time that was set before the picker offered quarter
 * hours instead of snapping it the moment the form opens — which is what
 * today's picker does, silently. Keeping it is only half the answer; the other
 * half is saying so, and that sentence is this page's because the component
 * cannot know a quarter-hour was never chosen.
 */
export function offGridNote(value, zone = "") {
  const m = /T(\d{2}):(\d{2})/.exec(typeof value === "string" ? value : "");
  if (!m) return null;
  const minute = Number(m[2]);
  if (minute % 15 === 0) return null;
  const h24 = Number(m[1]);
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
  return `Kept at ${h12}:${m[2]} ${h24 >= 12 ? "PM" : "AM"}${zone ? ` ${zone}` : ""}, a time set before the picker offered quarter hours. Choose another minute to change it.`;
}

/** What a session is called when it has no title. There is no numbering (#760). */
const titleOf = (session) => session?.title || null;

/** No answer about who can make these times, and no times it was about. */
const NO_CLASHES = { about: "", byIndex: {} };

/* ── The times ────────────────────────────────────────────────────────────── */

/**
 * One candidate time: the structured picker, who it clashes with, and why its
 * minute is odd if it is.
 *
 * Remove is on every row once there are more than two, not only on the rows
 * after the second: with three options a GM may want rid of the first one, and
 * a control that only ever removes from the end is a puzzle.
 */
function TimeSlot({ index, total, value, label, clash, onChange, onRemove, hint, timezone }) {
  const zoneName = value ? zoneShortLabel(zonedNaiveToUtcIso(value, timezone), timezone) : "";
  const note = hint ?? offGridNote(value, zoneName);
  return (
    /* One time has no number: there is nothing to tell it apart from, and an
       empty gutter left the row and its hint indented under nothing. */
    <div className={total > 1 ? "slot" : "slot slot--one"}>
      {total > 1 && (
        <span className="slot__n" aria-hidden="true">
          {index + 1}
        </span>
      )}
      <DateTime
        className="slot__dt"
        label={label}
        value={value}
        onChange={onChange}
      />
      {clash?.length > 0 && (
        <span className="slot__warn">
          <Icon name="warning" /> {clash.length} unavailable: {clash.join(", ")}
        </span>
      )}
      {total > MIN_VOTE_TIMES && (
        <Button variant="ghost" size="sm" onClick={onRemove}>
          Remove the time
        </Button>
      )}
      {note && <span className="form__hint slot__hint">{note}</span>}
    </div>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function SessionForm({ editing = false }) {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const reuseId = params.get("reuse");

  /* What the form holds. `times` are naive `YYYY-MM-DDTHH:MM` wall-clock
     strings in the campaign's zone, never instants — see the file's note.

     `modePicked` is the GM's own answer and starts as "they have not said" —
     not as "vote" — so that the campaign's own preference can be the default
     without an effect writing it into state after the fact. */
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [modePicked, setModePicked] = useState(null);
  const [times, setTimes] = useState(["", ""]);
  const [recurring, setRecurring] = useState(false);
  const [cadence, setCadence] = useState("biweekly");
  const [weekday, setWeekday] = useState(0);
  const [weekdayTouched, setWeekdayTouched] = useState(false);
  const [duration, setDuration] = useState(180);
  const [endMode, setEndMode] = useState("open");
  const [untilDate, setUntilDate] = useState("");
  const [count, setCount] = useState("12");
  const [said, setSaid] = useState(null);
  const [touched, setTouched] = useState(false);
  /* Who cannot make which time, and the times that answer was about. Kept
     together so a stale answer cannot be drawn against a time it was never
     asked about — the moment the times change, the warnings go. */
  const [clashes, setClashes] = useState(NO_CLASHES);

  /* What the form is editing, or the campaign it is making one in. */
  // The session as last read, for the save's conflict check (#1732).
  const [token, setToken] = useState(null);
  const session = useAsync(async (sessionId) => {
    const s = await fetchSession(sessionId);
    setToken(s.updated_at);
    setTitle(s.title ?? "");
    setDescription(s.description ?? "");
    return s;
  });
  const campaign = useAsync(async (campaignId) => fetchCampaign(campaignId));
  /* The caller's role is on the campaign *list*, not on one campaign's
     payload — the same one cached read the shell makes. Every write here is
     GM-gated on the server as well; this only decides what is drawn. */
  const mine = useAsync(async (campaignId) => {
    const all = await fetchCampaigns();
    return all?.find?.((c) => c.id === campaignId) ?? null;
  });
  /* `?reuse=` — a cancelled session's title and description, and a line saying
     where they came from. Not its time: that is the GM's to pick again. */
  const reused = useAsync(async (sessionId) => {
    const s = await fetchSession(sessionId);
    setTitle(s.title ?? "");
    setDescription(s.description ?? "");
    return s;
  });

  const { run: runSession } = session;
  const { run: runCampaign } = campaign;
  const { run: runMine } = mine;
  const { run: runReused } = reused;

  const campaignId = editing ? session.result?.campaign_id : id;

  useEffect(() => {
    if (editing) runSession(id);
  }, [editing, id, runSession]);

  useEffect(() => {
    if (!campaignId) return;
    runCampaign(campaignId);
    runMine(campaignId);
  }, [campaignId, runCampaign, runMine]);

  useEffect(() => {
    if (!editing && reuseId) runReused(reuseId);
  }, [editing, reuseId, runReused]);

  /* The session route carries no campaign id, so the page tells the frame
     which campaign it is inside — otherwise the Contents empties on the way
     in and fills again on the way out. */
  useDeclareCampaign(campaignId ?? null, editing ? session.result : null);

  const timezone = campaign.result?.timezone ?? null;
  /* A single session is sent as an instant, so this device's clock will do. A
     series is a wall clock kept in the campaign's zone, so it can't be made
     until there is one (#1731). */
  const zoneless = Boolean(campaign.result) && !timezone;
  const isGm = mine.status === "done" && mine.result?.my_role === "gm";

  /* The campaign's own preference for a new session, which the templates set
     and nothing else reads yet (#727, `IS-223`). Read rather than written:
     what the control shows is the GM's answer if they have given one, and the
     campaign's otherwise. An effect that copied it into state would have to
     decide when it is too late to apply, and would be wrong about a campaign
     that answered after the form had opened. */
  const preferred = campaign.result?.default_scheduling_mode;
  const mode =
    modePicked ?? (MODES.some((m) => m.value === preferred) ? preferred : "vote");

  /* The rows the form actually has, which the mode decides: a vote is two to
     five times, and the other two are one. Derived rather than reshaped on
     every change of mode, so switching to "I know the time" and back does not
     throw away a second time somebody had already chosen. */
  const slots = useMemo(() => {
    if (mode !== "vote") return [times[0] ?? ""];
    return times.length >= MIN_VOTE_TIMES
      ? times
      : [...times, ...Array(MIN_VOTE_TIMES - times.length).fill("")];
  }, [mode, times]);

  /* ── Conflict hints (`CA-133`) ─────────────────────────────────────────── */
  /* The warnings come from the standing availability people set on their
     profile; they are a nudge, not a block, so a failure to read them costs
     the nudge and never the form. */
  const filled = slots.filter(Boolean).join("|");
  const asking = !editing && !recurring && campaignId && filled;
  useEffect(() => {
    if (!asking) return undefined;
    const at = filled.split("|");
    /* Which row each answer belongs to: the request carries only the times
       that have been filled in, and row 2 may be empty while row 3 is not. */
    const indexes = filled
      ? slots.map((t, i) => (t ? i : null)).filter((i) => i !== null)
      : [];
    const controller = new AbortController();
    fetchCampaignAvailability(
      campaignId,
      at.map((t) => zonedNaiveToUtcIso(t, timezone)),
      { signal: controller.signal },
    )
      .then((res) => {
        const byIndex = {};
        indexes.forEach((slot, i) => {
          const who = (res?.members ?? [])
            .filter((m) => m.verdicts?.[i] === "absent" || m.verdicts?.[i] === "unavailable")
            .map((m) => m.display_name);
          if (who.length > 0) byIndex[slot] = who;
        });
        setClashes({ about: filled, byIndex });
      })
      .catch(() => setClashes(NO_CLASHES));
    return () => controller.abort();
    // `filled` is the times that matter; `slots` itself changes identity on
    // every keystroke in a field this does not read.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asking, campaignId, filled, timezone]);
  const shownClashes = clashes.about === filled ? clashes.byIndex : NO_CLASHES.byIndex;

  /* ── Writing ───────────────────────────────────────────────────────────── */

  const startDate = (slots[0] || "").slice(0, 10);
  const autoWeekday = useMemo(() => {
    if (!startDate) return 0;
    const d = new Date(`${startDate}T12:00:00`);
    return Number.isNaN(d.getTime()) ? 0 : (d.getDay() + 6) % 7;
  }, [startDate]);
  const seriesWeekday = weekdayTouched ? weekday : autoWeekday;

  const save = useAsync(async () => {
    setSaid(null);
    if (editing) {
      try {
        await updateSession(id, {
          title: title.trim() || null,
          description: description.trim() || null,
          expected_updated_at: token,
        });
      } catch (e) {
        if (e?.status !== 409) throw e;
        const now = await fetchSession(id);
        setToken(now.updated_at);
        setSaid(
          "Someone else changed this session while you were editing. What you typed is still here. Save again to keep it.",
        );
        return;
      }
      setTouched(false);
      navigate(`/sessions/${id}`);
      return;
    }
    if (recurring) {
      const made = await createSeries(campaignId, {
        cadence,
        weekday: seriesWeekday,
        // A wall clock in the campaign's zone, straight from the picker and
        // deliberately not converted: a series that was stored as an instant
        // would drift an hour twice a year.
        time_of_day: slots[0].slice(11, 16),
        start_date: startDate,
        until_date: endMode === "until" ? untilDate || null : null,
        count: endMode === "count" ? Number(count) || null : null,
        default_duration_minutes: Number(duration),
        title_template: title.trim() || null,
      });
      setTouched(false);
      /* The confirmation belongs where its sessions will appear (`CA-124`),
         and it is carried in the navigation rather than the address: it is a
         thing said once, not a state of the list. */
      navigate(`/campaigns/${campaignId}/sessions`, {
        state: { seriesMade: made?.id ?? true },
      });
      return;
    }
    const created = await createSession(campaignId, {
      title: title.trim() || null,
      description: description.trim() || null,
      scheduling_mode: mode,
      proposed_times: slots
        .filter(Boolean)
        .map((t) => zonedNaiveToUtcIso(t, timezone)),
    });
    setTouched(false);
    navigate(`/sessions/${created.id}`);
  });

  /* What the form itself can see is wrong, in the drawing's own words. The
     server checks all of it again. */
  const check = () => {
    if (editing) return null;
    if (recurring) {
      if (zoneless) return "Set the campaign’s time zone, then make the series.";
      if (!startDate || slots[0].length < 16) return "Choose a day and a time for the first one.";
      return endProblem(endMode, untilDate, count);
    }
    const given = slots.filter(Boolean).length;
    if (mode === "vote" && given < MIN_VOTE_TIMES) return TOO_FEW_TIMES;
    if (mode === "direct" && given < 1) return "Choose a time, or let the table vote on a few.";
    return null;
  };

  const submit = () => {
    const wrong = check();
    if (wrong) {
      setSaid(wrong);
      return;
    }
    save.run();
  };

  /* D22's guard, armed only while there is something to lose. Choosing a
     scheduling mode is not something to lose, so it is what has been *written*
     that counts, not that the form has been touched. */
  const dirty =
    !save.busy &&
    (editing
      ? title.trim() !== (session.result?.title ?? "") ||
        description.trim() !== (session.result?.description ?? "")
      : touched && (title.trim() !== "" || description.trim() !== "" || slots.some(Boolean)));
  useLeaveGuard(dirty, editing ? "this session" : "the new session");

  const mark =
    (fn) =>
    (...a) => {
      setTouched(true);
      fn(...a);
    };

  /* The kit draws real links, and the frame only listens for clicks on the
     chrome — so a link inside a page hands itself to the router. */
  const routed = (href) => ({
    href,
    onClick: (e) => {
      if (e.defaultPrevented) return;
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      navigate(href);
    },
  });

  /* A row the mode added is not in `times` until something is written into
     it, so writing into row 2 of a one-row list has to make room first. */
  const setTime = (i, v) =>
    setTimes((prev) => {
      const next = [...prev];
      while (next.length <= i) next.push("");
      next[i] = v;
      return next;
    });

  const pickMode = (next) => {
    setTouched(true);
    setModePicked(next);
    /* The series belongs to "I know the time" and goes with it, in front of
       the GM — the whole block disappears with the mode they just changed.
       That is the difference from today's hidden flag. */
    if (next !== "direct") setRecurring(false);
  };

  /* ── What is drawn ─────────────────────────────────────────────────────── */

  const loading =
    (editing && (session.status === "idle" || session.busy)) ||
    (!!campaignId && (campaign.status === "idle" || campaign.busy)) ||
    (!!campaignId && (mine.status === "idle" || mine.busy));

  if (loading) {
    return (
      <Doc className="qb qb-sform" label={SESSIONS}>
        <Busy>Loading the form…</Busy>
      </Doc>
    );
  }

  if (session.failed || campaign.failed || mine.failed) {
    return (
      <Doc className="qb qb-sform" label={SESSIONS}>
        <Stop
          label={SESSIONS}
          voice="Wayside Table couldn’t load this page."
          plain="Nothing has changed. Try again in a moment."
          said={(session.error ?? campaign.error ?? mine.error)?.message}
          actions={
            <>
              <Button
                variant="primary"
                onClick={() => {
                  if (session.failed) runSession(id);
                  if (campaign.failed) runCampaign(campaignId);
                  if (mine.failed) runMine(campaignId);
                }}
              >
                Try again
              </Button>
              {campaignId && (
                <Button variant="ghost" {...routed(`/campaigns/${campaignId}/sessions`)}>
                  Back to the sessions
                </Button>
              )}
            </>
          }
        />
      </Doc>
    );
  }

  /* Making and editing a session are the GM's, on the server too — so a
     player who followed a link is told whose page it is rather than filling
     in a form that will be refused (D65, `SH-033`). */
  if (!isGm) {
    return (
      <Doc className="qb qb-sform" label={SESSIONS}>
        <Stop
          label={SESSIONS}
          voice="This page is for the GM"
          plain="Creating a session is the GM’s job."
          actions={
            <>
              <Button variant="primary" {...routed(`/campaigns/${campaignId}/sessions`)}>
                Back to the sessions
              </Button>
              <Button variant="ghost" {...routed("/dashboard")}>
                Your campaigns
              </Button>
            </>
          }
        />
      </Doc>
    );
  }

  const series = recurring && mode === "direct";
  const back = editing ? `/sessions/${id}` : `/campaigns/${campaignId}/sessions`;
  /* "Every other Monday" — the rule in the words it will be read in. */
  const ruleWords = ruleLine({ cadence, weekday: seriesWeekday });
  const zone = timezone || browserZone();
  /* `CA-137`: a recurrence rule is a wall clock in a named zone, so the
     abbreviation is the campaign zone's *at the first occurrence* rather than
     at "now" — the same anchor `seriesSummary` prints it against. */
  const ruleZone =
    ruleZoneLabel(
      { start_date: startDate, time_of_day: (slots[0] || "").slice(11, 16) },
      timezone,
    ) || null;

  /* What the row of pickers is called, and it is the same string the picker
     inside it is named by — the visible words and the words read out have to
     be one string (WCAG 2.5.3). A series' one picker is its *first* evening
     rather than its time, which is why it says so (`CA-139`). */
  const whenLabel = series
    ? "Starting"
    : mode === "vote"
      ? "The times they choose between"
      : "When";
  const whenZone = timezone ? (
    <span className="faint qb-sform__zone"> · {timezone}, the campaign’s time zone</span>
  ) : series ? null : (
    <span className="slot__warn qb-sform__zone">
      {" "}
      <Icon name="warning" /> your device’s time zone, {zone}. The campaign has no time zone yet.
    </span>
  );

  const submitLabel = editing
    ? save.busy
      ? "Saving…"
      : "Save the session"
    : save.busy
      ? "Creating…"
      : series
        ? "Make the series"
        : "Create the session";

  return (
    <Doc
      className="qb qb-sform"
      label={
        editing
          ? `${SESSIONS} · ${titleOf(session.result) ?? "this session"}`
          : `${SESSIONS} · New`
      }
      title={
        editing
          ? titleOf(session.result)
            ? `Edit ${titleOf(session.result)}`
            : "Edit this session"
          : "A new session"
      }
      lead={
        editing
          ? "The title and what it’s about. You can change its time on the session page."
          : "Pick a time yourself, or offer 2 to 5 and let the table choose."
      }
    >
      {!editing && reused.status === "done" && reused.result && (
        <p className="faint qb-sform__from">
          <Icon name="recap" /> From {titleOf(reused.result) ?? "a canceled session"}: its
          title and what it was about. The time is yours to pick again.
        </p>
      )}

      <Form className="qb-sform__form" onSubmit={submit}>
        <Field
          label={series ? "Title template" : "Title"}
          placeholder="Leave it blank and name it afterwards"
          value={title}
          onChange={mark((e) => setTitle(e.target.value))}
          hint={
            series
              ? "The series gives every session it makes this title. Without one, Wayside Table names each by its number, like Session 16."
              : undefined
          }
        />
        {campaignId && (
          <TitleIdeas
            campaignId={campaignId}
            isGm={isGm}
            onSelect={(picked, why) => {
              setTouched(true);
              setTitle(picked);
              /* Its description too, but only into an empty box: an idea
                 should never overwrite something somebody wrote. */
              if (why) setDescription((was) => (was.trim() ? was : why));
            }}
          />
        )}

        {/* Gone for a series: a template cannot describe fifty different
            evenings (`CA-129`). */}
        {!series && (
          <Textarea
            label={
              <>
                What it’s about{" "}
                <span className="faint qb-sform__opt">· optional, and the players see it</span>
              </>
            }
            rows={3}
            value={description}
            onChange={mark((e) => setDescription(e.target.value))}
          />
        )}

        {!editing && (
          <>
            <div className="form__row">
              <span className="form__lab" id="qb-sform-mode">
                How the time gets picked
              </span>
              {/* Named by the row's own label rather than by a second copy of
                  it, so the words on screen and the words read out are one
                  string. */}
              <Segmented
                aria-labelledby="qb-sform-mode"
                options={MODES}
                value={mode}
                onChange={pickMode}
              />
              <p className="form__hint">{MODE_HINT[mode]}</p>
            </div>

            {mode === "direct" && (
              <Toggle
                className="qb-sform__series"
                label="Make this a recurring series"
                hint={`${ruleWords}, until you stop it. Wayside Table adds each session by itself.`}
                checked={recurring}
                onChange={mark(setRecurring)}
              />
            )}

            {series && (
              <>
                <div className="form__row">
                  <span className="form__lab" id="qb-sform-often">
                    How often
                  </span>
                  <Segmented
                    aria-labelledby="qb-sform-often"
                    options={CADENCES}
                    value={cadence}
                    onChange={mark(setCadence)}
                  />
                </div>
                <FormTwo>
                  <Select
                    label="Which day"
                    value={String(seriesWeekday)}
                    onChange={mark((e) => {
                      setWeekdayTouched(true);
                      setWeekday(Number(e.target.value));
                    })}
                    options={WEEKDAYS.map((d, i) => ({ value: String(i), label: d }))}
                  />
                  <Select
                    label="How long"
                    value={String(duration)}
                    onChange={mark((e) => setDuration(Number(e.target.value)))}
                    options={(DURATIONS.includes(Number(duration))
                      ? DURATIONS
                      : [...DURATIONS, Number(duration)].sort((a, b) => a - b)
                    ).map((m) => ({ value: String(m), label: durationLabel(m) }))}
                  />
                </FormTwo>
              </>
            )}

            <div className="form__row qb-sform__when">
              <span className="form__lab">
                {whenLabel}
                {whenZone}
              </span>
              {/* Add and Remove work on the rows *on screen*, not on what has
                  been written into them: a vote's second row exists whether or
                  not anybody has filled it in. */}
              <div className="slots">
                {slots.map((t, i) => (
                  <TimeSlot
                    key={i}
                    timezone={timezone}
                    index={i}
                    total={slots.length}
                    value={t}
                    label={
                      slots.length > 1 ? `${whenLabel}, number ${i + 1}` : whenLabel
                    }
                    clash={shownClashes[i]}
                    onChange={mark((v) => setTime(i, v))}
                    onRemove={mark(() => setTimes(slots.filter((_, k) => k !== i)))}
                    hint={
                      series && !offGridNote(t)
                        ? `The first one. The rest follow ${lowerFirst(ruleWords)}.`
                        : undefined
                    }
                  />
                ))}
              </div>
              {mode === "vote" && slots.length < MAX_TIMES && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="qb-sform__add"
                  onClick={mark(() => setTimes([...slots, ""]))}
                >
                  + Add another time (up to {MAX_TIMES})
                </Button>
              )}
              {mode === "vote" && (
                <p className="form__hint">
                  Warnings come from the availability people set on their profiles. They don’t
                  stop you from picking a time.
                </p>
              )}
              {/* `CA-137`. A single session is an instant, and its reader will
                  be shown it on their own clock (D17). A *rule* is not: it is
                  eight o'clock in the campaign's evening whatever the clocks
                  do in March, and saying so here is the difference between a
                  schedule and a timestamp. */}
              {/* Only once there is an abbreviation to say, which is once a
                  first evening has been chosen: the row above already names
                  the zone, and repeating it two lines down is the same
                  sentence twice. What this line adds is the *abbreviation* —
                  CDT — and with it the promise that the rule keeps it. */}
              {series && ruleZone && (
                <p className="form__hint">
                  In the campaign’s time zone, {ruleZone}, even when the clocks change.
                </p>
              )}
              {!timezone && (
                <p className="form__hint">
                  <a
                    className="linkish"
                    {...routed(`/campaigns/${campaignId}/settings/general`)}
                  >
                    Set the campaign’s time zone
                  </a>{" "}
                  {series
                    ? "before you make a series. Its sessions follow the campaign’s clock."
                    : "so that a Monday is the same day to everyone."}
                </p>
              )}
            </div>

            {series && (
              <>
                <Choices
                  legend="Ends"
                  name="qb-sform-end"
                  value={endMode}
                  onChange={mark(setEndMode)}
                  options={[
                    { value: "open", title: "Never" },
                    { value: "until", title: "On a date" },
                    { value: "count", title: "After a number of sessions" },
                  ]}
                />
                {endMode === "until" && (
                  <Field
                    className="qb-sform__under"
                    label="The last day it may fall on"
                    type="date"
                    value={untilDate}
                    onChange={mark((e) => setUntilDate(e.target.value))}
                  />
                )}
                {endMode === "count" && (
                  <Field
                    className="qb-sform__under"
                    label="How many sessions"
                    type="number"
                    min="1"
                    value={count}
                    onChange={mark((e) => setCount(e.target.value))}
                  />
                )}
              </>
            )}
          </>
        )}

        {(said || save.failed) && (
          <p className="form__err" role="alert">
            <Icon name="warning" />{" "}
            {said ??
              `${editing ? "Wayside Table couldn’t save the session" : series ? "Wayside Table couldn’t make the series" : "Wayside Table couldn’t create the session"}: ${
                plainClause(save.error, "the server didn’t answer")
              }.${editing ? "" : " Nothing was saved."} Try again.`}
          </p>
        )}

        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>
            {submitLabel}
          </Button>
          {/* The way back, which is what makes this a page and not a dialog
              (`CA-123`). */}
          <Button {...routed(back)} disabled={save.busy}>
            Cancel
          </Button>
        </FormActions>
      </Form>
    </Doc>
  );
}
