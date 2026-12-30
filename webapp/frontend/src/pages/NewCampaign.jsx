/**
 * New campaign — a page that opens on a choice (HOME-2, IS-356, D46; #727).
 *
 * Starting a campaign had outgrown three buttons on Home that each opened a
 * panel, with templates and one-shots on the way; and it is a one-off flow, so
 * unlike Home it may explain itself. Four ways in — from nothing, from a
 * template, a one-shot, or a file — then the form for the one you picked.
 *
 * Joining somebody else's game is *not* starting your own, so Join stayed
 * small and on Home (HOME-3). That is the whole of D46.
 */

import { useCallback, useState } from "react";
import { useNavigate } from "react-router";
import {
  Banner,
  Button,
  Choices,
  DateTime,
  Doc,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  Select,
  Textarea,
  Toggle,
  useAsync,
} from "../ui/index.js";
import { createCampaign, fetchCampaigns } from "../api/campaigns.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import { HOME, NEW_CAMPAIGN } from "../vocabulary.js";
import { browserZone, formatSessionTime, zonedNaiveToUtcIso } from "../utils/datetime.js";
import { whyNot } from "../utils/plainError.js";
import {
  ImportedBanner,
  ImportFailedBanner,
  ImportFields,
  ImportUnderWay,
} from "../components/ImportCampaignForm.jsx";
import { AI_SWITCH } from "../components/AiSwitch.jsx";
import AddonNotices from "../components/AddonNotices.jsx";
import { useAddonNotices } from "../hooks/useAddonNotices.js";
import { useCampaignImport } from "../components/useCampaignImport.js";
import { StartFromThisDialog } from "../components/StartFromThisDialog.jsx";
import "./NewCampaign.css";

/** The four ways in, each with the one line that says what it means. */
const START = [
  { value: "blank", title: "Start from nothing", description: "A name, a game, and you’re in." },
  {
    value: "template",
    title: "From a template",
    description: "A campaign already set up for how your group plays.",
  },
  {
    value: "oneshot",
    title: "A one-shot",
    description: "1 session, penciled in, with lighter reminders and no arcs.",
  },
  {
    value: "file",
    title: "Start from a file",
    description: "A setup saved from another campaign: its settings and the pages you chose.",
  },
  {
    value: "import",
    title: "Import a campaign",
    description: "A campaign exported from this or another Wayside Table, with its history.",
  },
];

/**
 * The templates. A template is a *setup*, not a story: what it copies is
 * scheduling and reminders, and the backend enumerates the columns (#727).
 * The first two are placeholders the owner can rename; the third is the one
 * that does real work.
 */
const TEMPLATES = [
  {
    value: "weekly",
    title: "A weekly campaign",
    description:
      "The same night every week as a series, with reminders a day before and 2 hours before.",
  },
  {
    value: "biweekly_vote",
    title: "Every other week, voted",
    description: "Each session starts as a vote on 2 to 5 times; reminders the day before.",
  },
  {
    value: "from",
    title: "The setup of one of yours",
    description:
      "Its scheduling and reminders, and whatever else you choose to take: pages, maps, people.",
  },
];

/** The registry's "not on the list" row, and the value that means it. */
const FREE_TEXT = "";

/**
 * The game, from the registry or typed.
 *
 * Three states worth the code: the registry still loading (a disabled select
 * that says so), an instance with no registry at all (a name only, and the
 * form says why), and a registry pick, which earns the "Rules linked" line —
 * the one thing linking actually buys.
 */
function GameSystemPicker({ systems, loading, systemId, onSystemId, freeText, onFreeText }) {
  if (loading) {
    return (
      <Select label="Game" disabled value="" onChange={() => {}}>
        <option value="">Loading game systems…</option>
      </Select>
    );
  }
  if (systems.length === 0) {
    return (
      <Field
        label="Game"
        placeholder="Which game? Type it"
        value={freeText}
        onChange={(e) => onFreeText(e.target.value)}
        hint="This server has no game systems. What you type here is for reference only."
      />
    );
  }
  const linked = systems.find((s) => s.id === systemId);
  return (
    <>
      <Select
        label="Game"
        value={systemId}
        onChange={(e) => onSystemId(e.target.value)}
        hint={
          linked ? (
            <>
              <Icon name="rules" /> Rules linked.
            </>
          ) : undefined
        }
      >
        <option value={FREE_TEXT}>Something else: I’ll type it</option>
        {systems.map((s) => (
          <option key={s.id} value={s.id}>
            {s.short_name}
          </option>
        ))}
      </Select>
      {/* A visible label rather than the drawing's bare input: an unlabelled
          field under a labelled select reads as part of it by position only,
          which is exactly what a screen reader cannot use. */}
      {!linked && (
        <Field
          label="Which game?"
          placeholder="Type it"
          value={freeText}
          onChange={(e) => onFreeText(e.target.value)}
          className="qb-new__freetext"
        />
      )}
    </>
  );
}

/** Whether a picker value carries a time, not only a day. */
const hasTime = (value) => typeof value === "string" && value.length >= 16;

/**
 * A one-shot's "when": a day, and a time if there is one (R1-7, D107).
 *
 * It was a free-text "When, roughly", which anchored nothing: the point of
 * pencilling a one-shot in is that everybody is thinking of the same evening.
 * It is lane 0's picker now, under the session form's zone rules — the time is
 * a wall clock in the campaign's zone, the row says which zone that is, and a
 * chosen time is read back with its abbreviation (D17). A brand-new campaign
 * has no zone yet, so it is given the GM's own, which Settings → General can
 * change like any other.
 */
function OneShotWhen({ value, onChange, zone }) {
  const instant = hasTime(value) ? zonedNaiveToUtcIso(value, zone) : null;
  return (
    <DateTime
      label="When"
      value={value}
      onChange={onChange}
      hint={
        <>
          {zone}, the campaign’s own clock
          {instant ? ` · ${formatSessionTime(instant, zone)}` : ""}.
          <br />
          Penciled in: the date and time aren’t fixed yet.
        </>
      }
    />
  );
}

export default function NewCampaign() {
  const navigate = useNavigate();
  // What the person chose; until they choose, a blank campaign, or the
  // import they left this page with still under way (#1054).
  const notices = useAddonNotices("new-campaign");
  const [chosenStart, setStart] = useState(null);
  const [name, setName] = useState("");
  const [systemId, setSystemId] = useState(FREE_TEXT);
  const [freeText, setFreeText] = useState("");
  const [about, setAbout] = useState("");
  // `YYYY-MM-DD`, or `YYYY-MM-DDTHH:MM` once a time is chosen: a wall clock
  // in the zone the one-shot will keep, which is the GM's own.
  const [oneShotWhen, setOneShotWhen] = useState(null);
  const [oneShotZone] = useState(browserZone);
  const [useAi, setUseAi] = useState(false);
  const [template, setTemplate] = useState("weekly");
  const [fromCampaign, setFromCampaign] = useState("");
  const [file, setFile] = useState(null);
  // "The setup of one of yours" is the full copy dialog of Settings → Archive
  // (#125, #1223), opened from this page rather than posted from it.
  const [copying, setCopying] = useState(false);

  const systems = useAsync(fetchGameSystems, { immediate: true });
  const mine = useAsync(fetchCampaigns, { immediate: true });

  const registry = systems.status === "done" ? (systems.result ?? []) : [];
  const yours = (mine.status === "done" ? (mine.result ?? []) : []).filter(
    (c) => c.my_role === "gm" && !c.is_archived,
  );

  const create = useAsync(async (body) => {
    await createCampaign(body);
    // Back to Home, where the new card is first and wearing its "New" chip,
    // with the two things a new campaign needs next (SH-054).
    navigate("/dashboard");
  });

  const runImport = useCampaignImport();
  const imported = runImport.imported;
  const start = chosenStart ?? (runImport.found ? "import" : "blank");
  // A setup file is an ordinary export, so it takes the import path (#125).
  const fromFile = start === "import" || start === "file";
  // The file is on the server and being read: there is nothing to submit.
  const reading = fromFile && runImport.underWay;

  const routed = useCallback(
    (href) => ({
      href,
      onClick: (e) => {
        if (e.defaultPrevented) return;
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        navigate(href);
      },
    }),
    [navigate],
  );

  const fromYours = start === "template" && template === "from";
  const sourceCampaign = yours.find((c) => c.id === fromCampaign);

  const submit = () => {
    if (fromYours) {
      if (sourceCampaign) setCopying(true);
      return;
    }
    if (fromFile) {
      if (file) runImport.run(file);
      return;
    }
    const body = {
      name,
      // Linking a registry system leaves the free-text column alone; free text
      // (the default) sends the typed name and no id.
      game_system: systemId ? null : freeText || null,
      game_system_id: systemId || null,
      description: about || null,
      ai_enabled: useAi,
    };
    if (start === "template") {
      body.template = template;
    }
    if (start === "oneshot") {
      // A day, and a time if one was chosen (R1-7, D107). The campaign takes
      // the GM's own zone, and the time is the wall clock in it, converted
      // exactly as the session form converts one. A day with no time is sent
      // as a day: the server pencils the session in with no slot rather than
      // guess an hour, which would put a reminder on the calendar for a
      // moment nobody chose.
      body.timezone = oneShotZone;
      body.one_shot = {
        day: oneShotWhen ? oneShotWhen.slice(0, 10) : null,
        when: hasTime(oneShotWhen) ? zonedNaiveToUtcIso(oneShotWhen, oneShotZone) : null,
      };
    }
    create.run(body);
  };

  const submitLabel =
    fromYours ? "Choose what to take" : start === "import" ? "Import the campaign" : start === "file" ? "Start the campaign" : start === "oneshot" ? "Create the one-shot" : "Create the campaign";
  const busy = create.busy || runImport.sending;
  const busyLabel = fromFile ? (start === "file" ? "Starting…" : "Importing…") : "Creating…";
  /* What the submit is waiting for, in the order the form asks for it — so the
     reason names the field above, not one further down. */
  const why = (() => {
    if (fromFile) return file ? undefined : "Choose a .zip file first.";
    if (fromYours) {
      return sourceCampaign ? undefined : "Choose which of yours to take the setup from.";
    }
    if (!name.trim()) return "Give the campaign a name.";
    return undefined;
  })();
  const blocked = notices.find((notice) => notice.blocks)?.title;

  const gamePicker = (
    <GameSystemPicker
      systems={registry}
      loading={systems.status !== "done" && systems.status !== "failed"}
      systemId={systemId}
      onSystemId={setSystemId}
      freeText={freeText}
      onFreeText={setFreeText}
    />
  );

  return (
    <Doc className="qb qb-new" label={`${HOME} · ${NEW_CAMPAIGN}`} title="A new campaign">
      <Form className="qb-new__form" onSubmit={submit}>
        <Choices
          legend="How do you want to start?"
          name="start"
          options={START}
          value={start}
          onChange={setStart}
          side
        />

        {(start === "blank" || start === "oneshot") && (
          <>
            <Field
              label="Name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
            {gamePicker}
            <Textarea
              label={
                <>
                  What it’s about{" "}
                  <span className="faint qb-new__opt">· optional, and the players see it</span>
                </>
              }
              rows={2}
              value={about}
              onChange={(e) => setAbout(e.target.value)}
            />
            {start === "oneshot" && (
              <OneShotWhen value={oneShotWhen} onChange={setOneShotWhen} zone={oneShotZone} />
            )}
          </>
        )}

        {start === "template" && (
          <>
            <Choices
              legend="Template"
              name="template"
              options={TEMPLATES}
              value={template}
              onChange={setTemplate}
            />
            {template === "from" && (
              <Select
                label="Which of yours"
                value={fromCampaign}
                onChange={(e) => setFromCampaign(e.target.value)}
                hint={
                  mine.failed ? (
                    <InlineError onRetry={mine.retry}>Wayside Table couldn’t load your campaigns.</InlineError>
                  ) : mine.status === "done" && yours.length === 0
                    ? "You don’t run a campaign yet, so there’s no setup to copy."
                    : undefined
                }
              >
                <option value="">Choose a campaign…</option>
                {yours.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            )}
            {/* The copy dialog asks for the new campaign's name itself. */}
            {!fromYours && (
              <>
                <Field
                  label="Name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
                {gamePicker}
              </>
            )}
          </>
        )}

        {!fromFile && !fromYours && (
          <Toggle
            label={AI_SWITCH.label}
            hint={`${AI_SWITCH.does} You can change this later.`}
            checked={useAi}
            onChange={setUseAi}
          />
        )}

        {fromFile && !imported && !reading && <ImportFields onFile={setFile} />}
        {reading && (
          <ImportUnderWay phase={runImport.phase} lost={runImport.lost} onRetry={runImport.retry} />
        )}

        {imported && (
          <ImportedBanner
            imported={imported}
            actions={
              <Button size="sm" {...routed(`/campaigns/${imported.id}`)}>
                Open it
              </Button>
            }
          />
        )}

        {fromFile && runImport.failed && <ImportFailedBanner error={runImport.error} />}
        {!fromFile && create.failed && (
          <Banner kind="warn" title="Wayside Table couldn’t create the campaign">
            {whyNot(create.error, "create it")} Nothing was saved.
          </Banner>
        )}

        {!imported && !reading && <AddonNotices notices={notices} />}
        {!imported && !reading && (
          <FormActions>
            <Button type="submit" size="lg" variant="primary" busy={busy} why={blocked ?? why}>
              {busy ? busyLabel : submitLabel}
            </Button>
            <Button
              size="lg"
              variant="ghost"
              why={busy ? "Wait for this to finish." : undefined}
              {...routed("/dashboard")}
            >
              Cancel
            </Button>
          </FormActions>
        )}
      </Form>
      {copying && sourceCampaign && (
        <StartFromThisDialog
          open
          mode="clone"
          campaign={sourceCampaign}
          onClose={() => setCopying(false)}
        />
      )}
    </Doc>
  );
}
