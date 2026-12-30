/**
 * Settings → General (CAMP-9): the name, the game, what it is about, the
 * table's timezone, when reminders go out, and the two numbers that decide
 * when a session is at risk and when a time vote closes.
 *
 * **What is not here, on purpose (D45).** The name, system and description are
 * *read* by every member on This week, in the About card drawn there — this
 * page is where the GM changes them, and it has no read-only copy of them.
 * That is why `CA-016` is classified as replaced: a heading here would be a
 * second place to read the same fact, in a cupboard most of the campaign
 * cannot open.
 *
 * **The timezone here is the table's, and it is a value being edited.** It is
 * not the zone anything is displayed in: D17 settled that every instant is
 * shown in the *reader's* own zone with its abbreviation, and this field is
 * what "Monday, 8 pm" is measured against when a session is set. The two are
 * different things and neither formats the other.
 *
 * **The conversion queue is here because D5 put it here.** Linking a game
 * system is what the registry is for, and this is the one page where that
 * happens; what it buys — articles written for another game, converted — is
 * the list underneath (`CA-099`, `CA-100`, `CA-101`).
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Choices,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  Section,
  SectionBoundary,
  Select,
  Textarea,
  Toggle,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import AiNeeds from "../components/AiNeeds.jsx";
import { useCampaignAi } from "../hooks/useCampaignAi.js";
import { fetchConvertStatsQueue, startLoreDraft, updateCampaign } from "../api/campaigns.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import { changedFields, landSave } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";
import { ENTRY_TYPE_LABELS } from "../entryTypes.js";
import { LEVELS_BY_MILESTONE, LEVELS_BY_XP } from "../vocabulary.js";

const SECTION = settingsSection("general");
const LEAD =
  "The name, system and description are what every member reads on This week. Only you can change them here.";

const MAX_REMINDERS = 4;
/** What a campaign that never chose is sent: the server's
 * ``DEFAULT_REMINDER_OFFSETS_MINUTES``. An empty list is no reminders (#1638). */
const DEFAULT_REMINDERS = [10080, 1440, 60];
const UNITS = ["minutes", "hours", "days"];
const UNIT_MINUTES = { minutes: 1, hours: 60, days: 1440 };
/** How many rows of the conversion queue are shown before "and N more". */
const CONV_SHOWN = 5;

/* ── The values, in and out ───────────────────────────────────────────────── */

const minutesToReminder = (minutes) => {
  if (minutes % 1440 === 0) return { value: String(minutes / 1440), unit: "days" };
  if (minutes % 60 === 0) return { value: String(minutes / 60), unit: "hours" };
  return { value: String(minutes), unit: "minutes" };
};

const remindersToMinutes = (rows) =>
  rows
    .map((r) => Math.round(Number(r.value) * UNIT_MINUTES[r.unit]))
    .filter((n) => Number.isFinite(n) && n > 0)
    .sort((a, b) => b - a);

/** The automatic nudge (D303): null is off, 2880 (two days) is what a campaign starts with. */
const NUDGE_OFF_SEED = { value: "2", unit: "days" };
const seedNudge = (minutes) =>
  minutes == null ? { on: false, ...NUDGE_OFF_SEED } : { on: true, ...minutesToReminder(minutes) };
const nudgeToMinutes = (n) => {
  if (!n.on) return null;
  const minutes = Math.round(Number(n.value) * UNIT_MINUTES[n.unit]);
  return Number.isFinite(minutes) && minutes > 0 ? minutes : null;
};

/** The form's own shape, from the campaign the page was handed. */
function seed(campaign) {
  return {
    name: campaign.name ?? "",
    systemId: campaign.game_system_ref?.id ?? "",
    // The resolved `game_system` is the linked system's name once one is
    // linked, so the box behind "Free text / other" only ever shows what was
    // actually typed.
    freeText: campaign.game_system_ref ? "" : (campaign.game_system ?? ""),
    description: campaign.description ?? "",
    timezone: campaign.timezone ?? "",
    reminders: (campaign.reminder_offsets_minutes ?? DEFAULT_REMINDERS).map(minutesToReminder),
    nudge: seedNudge(campaign.rsvp_nudge_minutes),
    quorum: campaign.quorum_min_players == null ? "" : String(campaign.quorum_min_players),
    voteHours: campaign.vote_auto_close_hours == null ? "" : String(campaign.vote_auto_close_hours),
    advancement: campaign.advancement === "milestone" ? "milestone" : "xp",
    dnd5eRules: campaign.dnd5e_rules === "2014" ? "2014" : "2024",
    sheetOptions: { ...(campaign.sheet_options ?? {}) },
    lineOfTheNight: campaign.line_of_the_night_mode === "vote" ? "vote" : "gm",
  };
}

/* ── How characters level (D204, IS-461) ──────────────────────────────────── */

const ADVANCEMENT_OPTIONS = [
  {
    value: "xp",
    title: LEVELS_BY_XP,
    description:
      "A character’s XP is what the campaign’s XP awards give them. Their sheet offers Level up when it reaches the next level.",
  },
  {
    value: "milestone",
    title: LEVELS_BY_MILESTONE,
    description: "No XP. You say when a character reaches a level, with Level up on their sheet.",
  },
];

/* ── Which D&D 5e rules the game uses (D371) ──────────────────────────────── */

export const DND5E_RULES_OPTIONS = [
  {
    value: "2024",
    title: "2024 rules",
    description: "SRD 5.2.1. Rules, the builder and Foundry look in the 2024 rules first.",
  },
  {
    value: "2014",
    title: "2014 rules",
    description: "SRD 5.1. Rules, the builder and Foundry look in the 2014 rules first.",
  },
];

export const DND5E_RULES_HINT =
  "A change applies to what’s looked up and sent from now on. Nothing already on a sheet or in Foundry changes.";

/* ── The line of the night (#1191) ────────────────────────────────────────── */

const LINE_OPTIONS = [
  { value: "gm", title: "Chosen by the GM", description: "You mark 1 highlight from each session." },
  {
    value: "vote",
    title: "Voted by the table",
    description: "Everyone votes for 3 days after you approve the summary.",
  },
];

/* ── The timezone list ────────────────────────────────────────────────────── */

const COMMON_TIMEZONES = [
  "UTC", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles",
  "America/Toronto", "America/Sao_Paulo", "Europe/London", "Europe/Dublin", "Europe/Paris",
  "Europe/Berlin", "Europe/Amsterdam", "Europe/Moscow", "Asia/Dubai", "Asia/Kolkata",
  "Asia/Singapore", "Asia/Shanghai", "Asia/Tokyo", "Australia/Sydney", "Pacific/Auckland",
];

/**
 * Every IANA zone the runtime knows, so offering the list is its own
 * validation (#95); the curated set on an engine too old to enumerate them.
 */
const ZONES =
  typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : COMMON_TIMEZONES;

/**
 * "America/Chicago — Central Time".
 *
 * The *generic* name, not the current one: "Central Time" is true in summer
 * and winter alike, where "Central Daylight Time" would make the list read
 * differently in March than in November. A zone whose only name is its offset
 * ("GMT+05:30") has nothing to add, so it keeps the bare id.
 */
function zoneLabel(tz) {
  try {
    const name = new Intl.DateTimeFormat("en", { timeZone: tz, timeZoneName: "longGeneric" })
      .formatToParts(new Date())
      .find((p) => p.type === "timeZoneName")?.value;
    return name && name !== tz && !/^(GMT|UTC)/.test(name) ? `${tz} (${name})` : tz;
  } catch {
    return tz;
  }
}

/* Four hundred zones, each wanting its own formatter: built once for the
   module rather than once per mount, and lazily, so opening some other
   settings section never pays for it. */
let ZONE_OPTIONS = null;
const zoneOptions = () => {
  ZONE_OPTIONS ??= ZONES.map((tz) => ({ value: tz, label: zoneLabel(tz) }));
  return ZONE_OPTIONS;
};

/* ── The game (CA-052, CA-216, CA-217, CA-018) ────────────────────────────── */

/**
 * A registry system whose name or alias is what was typed, or null.
 */
function findGameSystemMatch(systems, text) {
  const needle = (text ?? "").trim().toLocaleLowerCase();
  if (!needle) return null;
  return (
    (systems ?? []).find((s) => {
      if ((s.short_name ?? "").trim().toLocaleLowerCase() === needle) return true;
      if ((s.name ?? "").trim().toLocaleLowerCase() === needle) return true;
      return (s.aliases ?? []).some((a) => a.trim().toLocaleLowerCase() === needle);
    }) ?? null
  );
}

const nudgeKey = (campaignId) => `qb:gameSystemNudgeDismissed:${campaignId}`;

function GameSystem({ campaignId, systems, loading, value, onChange }) {
  const [dismissed, setDismissed] = useState(() => {
    try {
      return localStorage.getItem(nudgeKey(campaignId)) === "1";
    } catch {
      return false;
    }
  });

  const match =
    !value.systemId && !dismissed ? findGameSystemMatch(systems, value.freeText) : null;

  if (loading) {
    return (
      <Select label="Game system" value="" disabled onChange={() => {}}>
        <option value="">Loading the systems…</option>
      </Select>
    );
  }

  // An instance whose rules registry is empty has nothing to link to, so the
  // name is plain text and the form says it can be linked later rather than
  // offering a dropdown with one dead row in it.
  if (systems.length === 0) {
    return (
      <Field
        label="Game system"
        value={value.freeText}
        onChange={(e) => onChange({ freeText: e.target.value })}
        hint="The rules registry has no systems yet, so this is plain text. You can link it later."
      />
    );
  }

  const linked = systems.find((s) => s.id === value.systemId);
  return (
    <>
      <Select
        label="Game system"
        value={value.systemId}
        onChange={(e) => onChange({ systemId: e.target.value })}
        hint={
          linked ? (
            <>
              <Icon name="good" /> Linked to the rules registry, so you can look up stat blocks and conditions at the table.
            </>
          ) : undefined
        }
      >
        <option value="">Free text / other</option>
        {systems.map((s) => (
          <option key={s.id} value={s.id}>
            {s.short_name}
          </option>
        ))}
      </Select>
      {!value.systemId && (
        /* A visible label rather than the drawing's bare box: an unlabelled
           field under a labelled select reads as part of it by position only,
           which is exactly what a screen reader cannot use. */
        <Field
          label="What the game is called"
          placeholder="Pathfinder 2e"
          value={value.freeText}
          onChange={(e) => onChange({ freeText: e.target.value })}
        />
      )}
      {match && (
        <div className="nudge">
          <Icon name="rules" />
          <div className="nudge__body">
            <b>This looks like {match.short_name}.</b>
            <span className="form__hint">
              Linking it lets you look up stat blocks and conditions at the table, and convert anything written for another system.
            </span>
          </div>
          <div className="row-wrap">
            <Button
              variant="primary"
              size="sm"
              /* Into the form, not straight to the server: the rest of this
                 page may be half-edited, and one write path is what keeps a
                 linked system and an unsaved name from parting company. It
                 lands with Save, like everything else here. */
              onClick={() => onChange({ systemId: match.id })}
            >
              Link system
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                try {
                  localStorage.setItem(nudgeKey(campaignId), "1");
                } catch {
                  // Private browsing, or the quota. The nudge comes back on
                  // reload, which is not worth saying anything about.
                }
                setDismissed(true);
              }}
            >
              Don’t link
            </Button>
          </div>
        </div>
      )}
    </>
  );
}

/* ── Reminders (CA-060) ───────────────────────────────────────────────────── */

const ADD_LABEL = [
  "+ Add a reminder",
  "+ Add a second reminder",
  "+ Add a third reminder",
  "+ Add a fourth, the last one",
];

function Reminders({ rows, onChange }) {
  const set = (i, patch) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="form__row">
      <span className="form__lab">Reminders before a session</span>
      <div className="slots">
        {rows.map((r, i) => (
          // The rows have no identity of their own — two "2 hours" are the
          // same reminder — so the position is the key. Every control in one
          // is fully controlled, so a removal re-keying the rows after it
          // costs nothing: each redraws from the value it is handed.
          <div className="slot" key={`slot-${i}`}>
            <span className="slot__n" aria-hidden="true">
              {i + 1}
            </span>
            <input
              className="field slot__amount"
              type="number"
              min="1"
              inputMode="numeric"
              aria-label={`Reminder ${i + 1} · how long before`}
              value={r.value}
              onChange={(e) => set(i, { value: e.target.value })}
            />
            <select
              className="field slot__unit"
              aria-label={`Reminder ${i + 1} · unit`}
              value={r.unit}
              onChange={(e) => set(i, { unit: e.target.value })}
            >
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
            <Button
              variant="ghost"
              size="sm"
              aria-label={`Remove reminder ${i + 1}`}
              onClick={() => onChange(rows.filter((_, j) => j !== i))}
            >
              Remove
            </Button>
          </div>
        ))}
      </div>
      {rows.length < MAX_REMINDERS && (
        <Button
          variant="ghost"
          size="sm"
          className="qb-set__add"
          onClick={() => onChange([...rows, { value: "1", unit: "hours" }])}
        >
          {ADD_LABEL[rows.length]}
        </Button>
      )}
      <p className="form__hint">
        Up to 4. They go to Discord, and by email to anyone who asked for it.
      </p>
    </div>
  );
}

/* ── Nudge people who haven't answered (D303) ─────────────────────────────── */

const NUDGE_LABEL = "Nudge people who haven’t answered";

function Nudge({ value, onChange }) {
  const set = (patch) => onChange({ ...value, ...patch });
  return (
    <div className="form__row">
      <span className="form__lab">{NUDGE_LABEL}</span>
      {value.on ? (
        <div className="slots">
          <div className="slot">
            <input
              className="field slot__amount"
              type="number"
              min="1"
              inputMode="numeric"
              aria-label={`${NUDGE_LABEL} · how long before`}
              value={value.value}
              onChange={(e) => set({ value: e.target.value })}
            />
            <select
              className="field slot__unit"
              aria-label={`${NUDGE_LABEL} · unit`}
              value={value.unit}
              onChange={(e) => set({ unit: e.target.value })}
            >
              {UNITS.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
            <Button
              variant="ghost"
              size="sm"
              aria-label="Turn off the nudge"
              onClick={() => set({ on: false })}
            >
              Turn off
            </Button>
          </div>
        </div>
      ) : (
        <Button variant="ghost" size="sm" className="qb-set__add" onClick={() => set({ on: true })}>
          + Turn on the nudge
        </Button>
      )}
      <p className="form__hint">
        {value.on
          ? "Once before a confirmed session, naming only who hasn’t answered."
          : "Off. Nobody is nudged unless you press Remind on the session."}
      </p>
    </div>
  );
}

/* ── Written for another system (CA-099, CA-100, CA-101) ──────────────────── */

function Conversion({ campaignId, system }) {
  const navigate = useNavigate();
  const [all, setAll] = useState(false);
  const [starting, setStarting] = useState(null);

  const queue = useAsync(() => fetchConvertStatsQueue(campaignId));
  const { run } = queue;
  useEffect(() => {
    run();
  }, [run, campaignId]);

  const convert = useAsync(async (entryId) => {
    setStarting(entryId);
    try {
      await startLoreDraft(campaignId, entryId, { mode: "convert_stats" });
      navigate(`/campaigns/${campaignId}/wiki/${entryId}/draft`);
    } catch (e) {
      setStarting(null);
      throw e;
    }
  });

  const items = queue.status === "done" ? (queue.result ?? []) : [];
  const ai = useCampaignAi(campaignId);
  const shown = all ? items : items.slice(0, CONV_SHOWN);
  const rest = items.length - shown.length;

  // Converting is AI's work (#1857).
  if (!ai.on) return null;

  return (
    <Section title={<><Icon name="rules" /> Written for another system</>}>
      {queue.status === "idle" || queue.busy ? (
        <Busy>Loading…</Busy>
      ) : queue.failed ? (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the list"
          actions={
            <Button size="sm" onClick={queue.retry}>
              Try again
            </Button>
          }
        >
          Nothing has changed, and anything already converting carries on.
        </Banner>
      ) : items.length === 0 ? (
        <p className="muted qb-set__say">
          Nothing here is written for another system. An article with stat blocks from another
          game appears here to be converted.
        </p>
      ) : (
        <>
          <p className="muted qb-set__say">
            {items.length === 1
              ? "1 article carries stat blocks from a system this campaign isn’t using."
              : `${items.length} articles carry stat blocks from a system this campaign isn’t using.`}{" "}
            Converting one writes a draft for you to read before anything changes.
          </p>
          <AiNeeds reason={ai.writing} />
          <ul className="conv">
            {shown.map((item) => (
              <li className="conv__row" key={item.id}>
                <Chip>{ENTRY_TYPE_LABELS[item.entry_type] ?? item.entry_type}</Chip>
                <span className="conv__n">{item.title}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  busy={starting === item.id}
                  disabled={Boolean(ai.writing)}
                  aria-label={`Convert ${item.title} to ${system.short_name}`}
                  onClick={() => convert.run(item.id)}
                >
                  {starting === item.id ? "Starting…" : "Convert"}
                </Button>
              </li>
            ))}
            {rest > 0 && (
              <li className="conv__more">
                <button type="button" className="linkish linkish--block" onClick={() => setAll(true)}>
                  and {rest} more
                </button>
              </li>
            )}
          </ul>
          {convert.failed && (
            <InlineError onRetry={convert.retry}>
              Wayside Table couldn’t start that conversion. Nothing changed.
            </InlineError>
          )}
          <p className="form__hint">
            You can also convert a single article from its own page, or all of them from Prep.
          </p>
        </>
      )}
    </Section>
  );
}

/* ── The form ─────────────────────────────────────────────────────────────── */

function GeneralForm({ campaignId, campaign }) {
  const [start, setStart] = useState(() => seed(campaign));
  const [form, setForm] = useState(start);
  const [system, setSystem] = useState(campaign.game_system_ref ?? null);

  const systems = useAsync(fetchGameSystems, { immediate: true });
  const registry = systems.status === "done" ? (systems.result ?? []) : [];
  // D371: the rules choice is a D&D 5e campaign's only, read from the system
  // the form has selected, so it appears as soon as 5e is picked.
  const is5e = registry.find((s) => s.id === form.systemId)?.key === "dnd5e";
  // #1513: the optional rules the selected system's sheet offers (Honey
  // Heist's disguise rules), each a switch the GM turns on for the campaign.
  const sheetOptions = registry.find((s) => s.id === form.systemId)?.sheet_options ?? [];
  const zones = useMemo(() => zoneOptions(), []);

  // D22: leaving with something unsaved asks first, and only while there is
  // something to lose.
  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(start), [form, start]);
  useLeaveGuard(dirty, SECTION.label);

  const set = useCallback((patch) => setForm((f) => ({ ...f, ...patch })), []);

  const bodyOf = (from) => {
    const quorum = parseInt(from.quorum, 10);
    const hours = parseInt(from.voteHours, 10);
    return {
      name: from.name.trim(),
      // Linking a registry system leaves nothing for the free-text column to
      // say — the resolved name comes from the link — and leaving it behind is
      // how a "Linked" mark ends up beside stale text nobody can see to fix.
      game_system: from.systemId ? null : from.freeText.trim() || null,
      game_system_id: from.systemId || null,
      description: from.description.trim() || null,
      timezone: from.timezone || null,
      reminder_offsets_minutes: remindersToMinutes(from.reminders),
      rsvp_nudge_minutes: nudgeToMinutes(from.nudge),
      quorum_min_players: quorum > 0 ? quorum : null,
      vote_auto_close_hours: hours > 0 ? hours : null,
      advancement: from.advancement,
      // Sent only for a 5e campaign; any other system has no use for it.
      ...(is5e ? { dnd5e_rules: from.dnd5eRules } : {}),
      // Only the selected system's own options are sent.
      ...(sheetOptions.length
        ? { sheet_options: Object.fromEntries(sheetOptions.map((o) => [o.key, from.sheetOptions[o.key] ?? o.default ?? false])) }
        : {}),
      line_of_the_night_mode: from.lineOfTheNight,
    };
  };

  const save = useAsync(async () => {
    const updated = await updateCampaign(campaignId, changedFields(bodyOf(start), bodyOf(form)));
    // What the server made of it is what the form now holds, so the next
    // "unsaved" is measured against what was actually stored. A field changed
    // while this was on its way keeps what was typed (#1682).
    const next = seed(updated);
    setStart(next);
    setForm((now) => landSave(now, form, next));
    setSystem(updated.game_system_ref ?? null);
  });

  return (
    <>
      <SectionBoundary name="General">
        <Form onSubmit={() => save.run()}>
          <Field
            label="Name"
            required
            value={form.name}
            onChange={(e) => set({ name: e.target.value })}
          />

          <GameSystem
            campaignId={campaignId}
            systems={registry}
            loading={systems.status !== "done" && systems.status !== "failed"}
            value={form}
            onChange={(v) => set(v)}
          />

          {is5e && (
            <div>
              <Choices
                legend="Rules"
                name="dnd5e_rules"
                options={DND5E_RULES_OPTIONS}
                value={form.dnd5eRules}
                onChange={(dnd5eRules) => set({ dnd5eRules })}
                side
              />
              <p className="form__hint">{DND5E_RULES_HINT}</p>
            </div>
          )}

          {sheetOptions.length > 0 && (
            <fieldset className="stack-2">
              <legend className="form__lab">Optional rules</legend>
              {sheetOptions.map((o) => (
                <Toggle
                  key={o.key}
                  label={o.label}
                  hint={o.hint ?? undefined}
                  checked={form.sheetOptions[o.key] ?? o.default ?? false}
                  onChange={(on) => set({ sheetOptions: { ...form.sheetOptions, [o.key]: on } })}
                />
              ))}
            </fieldset>
          )}

          <Textarea
            label="What it’s about"
            rows={3}
            value={form.description}
            onChange={(e) => set({ description: e.target.value })}
          />

          <Select
            label="The campaign’s time zone"
            value={form.timezone}
            onChange={(e) => set({ timezone: e.target.value })}
            hint={
              form.timezone ? (
                /* D17: one time, the reader's own. This field is the zone a
                   session is *set* in, which is a different thing and is the
                   commonest thing to get wrong here. */
                <>
                  Session times are set in this time zone. Wayside Table shows each person the time in their own time zone.
                </>
              ) : (
                <>
                  <Icon name="warning" /> <b>No time zone yet.</b> Until there is one, a session is
                  set in the zone of whoever schedules it, and “Monday” can mean 2 different days
                  to 2 people.
                </>
              )
            }
          >
            <option value="">Not set</option>
            {zones.map((z) => (
              <option key={z.value} value={z.value}>
                {z.label}
              </option>
            ))}
          </Select>

          <Reminders rows={form.reminders} onChange={(reminders) => set({ reminders })} />

          <Nudge value={form.nudge} onChange={(nudge) => set({ nudge })} />

          <FormTwo>
            <Field
              label="Fewest players for a session to be worth it"
              type="number"
              min="1"
              inputMode="numeric"
              value={form.quorum}
              onChange={(e) => set({ quorum: e.target.value })}
              hint="Below this, Wayside Table marks the session at risk. Leave it blank and Wayside Table never marks one."
            />
            <Field
              label="Close a time vote after"
              type="number"
              min="1"
              inputMode="numeric"
              placeholder="never"
              value={form.voteHours}
              onChange={(e) => set({ voteHours: e.target.value })}
              hint="Hours. The time most people can make is confirmed, the earliest if there's a tie. If nobody can make any, the vote stays open and Wayside Table tells the GMs. Leave it blank and it stays open until you confirm a time."
            />
          </FormTwo>

          <Choices
            legend="How characters level"
            name="advancement"
            options={ADVANCEMENT_OPTIONS}
            value={form.advancement}
            onChange={(advancement) => set({ advancement })}
            side
          />

          <Choices
            legend="Line of the night"
            name="line_of_the_night_mode"
            options={LINE_OPTIONS}
            value={form.lineOfTheNight}
            onChange={(lineOfTheNight) => set({ lineOfTheNight })}
            side
          />

          {save.failed && (
            <InlineError>
              {whyNot(save.error, "save the settings")} Your changes are still here.
            </InlineError>
          )}
          {save.status === "done" && !dirty && (
            <Banner kind="quiet" title="Wayside Table saved the settings">
              Members read this on This week.
            </Banner>
          )}

          <FormActions>
            <Button type="submit" variant="primary" busy={save.busy}>
              {save.busy ? "Saving…" : "Save settings"}
            </Button>
            <Button disabled={save.busy} onClick={() => setForm(start)}>
              Cancel
            </Button>
          </FormActions>
        </Form>
      </SectionBoundary>

      {/* D5 put the conversion queue here, and only once a system is linked:
          with nothing to convert *to*, the list is empty by definition. */}
      {system && (
        <SectionBoundary name="Written for another system">
          <Conversion campaignId={campaignId} system={system} />
        </SectionBoundary>
      )}
    </>
  );
}

export default function CampaignSettingsGeneral() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      {/* Keyed on the campaign, so walking from one campaign's General to
          another's seeds the form again instead of keeping the first one's
          half-typed name. */}
      <GeneralForm key={access.campaign?.id} campaignId={campaignId} campaign={access.campaign} />
    </SettingsSection>
  );
}
