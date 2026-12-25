/**
 * Settings → Calendar (#126, design "Settings → Calendar").
 *
 * With no calendar: the four generic presets as choices, "Copy from another
 * campaign" (one the reader runs) and "Load a file". Choosing a preset or
 * loading a file opens the editor on a draft; nothing is saved until
 * "Use this calendar". With one: the editor, the preview, "Save as a file" and
 * "Remove the calendar".
 *
 * GMs only: `built: true` in `settingsSections.js`, and `who: "GM"` keeps the
 * section absent for a member.
 */

import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router";
import { Banner, Busy, Button, Choices, Form, FormActions, InlineError, Section, SectionBoundary, Select, useAsync, useLeaveGuard } from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { fetchCampaigns } from "../api/campaigns.js";
import { copyCalendarFrom, fetchCalendar, fetchCalendarPresets } from "../api/worldCalendar.js";
import { CalendarEditor } from "../calendar/CalendarEditor.jsx";

const SECTION = settingsSection("calendar");
const LEAD = "The months, the week, the moons and the era your story’s dates are counted in.";

/** The text of a chosen file as a calendar document, or a sentence saying why not. */
export function readCalendarFile(text) {
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    return { error: "That file isn’t a Wayside Table calendar." };
  }
  if (!doc || doc.format !== "questboard-calendar" || typeof doc.definition !== "object" || !doc.definition) {
    return { error: "That file isn’t a Wayside Table calendar." };
  }
  return { document: doc };
}

function Start({ campaignId, onDraft, onCopied }) {
  const presets = useAsync(() => fetchCalendarPresets());
  const mine = useAsync(async () => {
    const list = await fetchCampaigns();
    return (Array.isArray(list) ? list : []).filter((c) => c.my_role === "gm" && c.id !== campaignId);
  });
  const { run: loadPresets } = presets;
  const { run: loadMine } = mine;
  useEffect(() => {
    loadPresets();
    loadMine();
  }, [loadPresets, loadMine]);

  const [key, setKey] = useState("");
  const [other, setOther] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [fileError, setFileError] = useState(null);

  if (presets.status === "idle" || presets.busy) return <Busy>Loading the calendars…</Busy>;
  if (presets.failed) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t load the calendars" actions={<Button onClick={presets.retry}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  }
  const list = presets.result ?? [];
  const chosen = list.find((p) => p.key === key);
  const others = mine.result ?? [];

  const copy = async () => {
    setBusy(true);
    setError(null);
    try {
      onCopied(await copyCalendarFrom(campaignId, other));
    } catch (err) {
      setError(err?.message ?? "Wayside Table couldn’t copy that calendar.");
    } finally {
      setBusy(false);
    }
  };

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setFileError(null);
    const out = readCalendarFile(await file.text());
    if (out.error) setFileError(out.error);
    else onDraft({ definition: out.document.definition, source: "file", document: out.document });
  };

  return (
    <div className="calstart">
      <Section first title="Start from a ready-made calendar">
        <Form onSubmit={() => chosen && onDraft({ definition: chosen.definition, source: chosen.key })}>
          <Choices
            legend="Choose one to begin with"
            name="calendar-preset"
            value={key}
            onChange={setKey}
            options={list.map((p) => ({ value: p.key, title: p.name, description: p.description }))}
          />
          <FormActions>
            <Button type="submit" variant="primary" why={chosen ? undefined : "Choose one first."}>
              Preview the calendar
            </Button>
          </FormActions>
        </Form>
      </Section>
      <Section title="Copy from another campaign">
        {mine.failed ? (
          <InlineError onRetry={mine.retry}>Wayside Table couldn’t load your campaigns.</InlineError>
        ) : mine.status !== "done" ? (
          <Busy>Loading your campaigns…</Busy>
        ) : others.length === 0 ? (
          <p className="muted">You run no other campaign.</p>
        ) : (
          <Form onSubmit={copy}>
            <Select
              label="Campaign"
              value={other}
              onChange={(e) => setOther(e.target.value)}
              options={[{ value: "", label: "Choose a campaign" }, ...others.map((c) => ({ value: c.id, label: c.name }))]}
            />
            {error && <InlineError>{error}</InlineError>}
            <FormActions>
              <Button type="submit" busy={busy} why={other ? undefined : "Choose a campaign first."}>
                Copy its calendar
              </Button>
            </FormActions>
          </Form>
        )}
      </Section>
      <Section title="Load a file">
        <div className="calstart__file">
          <div className="form__row">
            <label className="form__lab" htmlFor="calendar-file">
              A calendar file
            </label>
            <input id="calendar-file" className="field" type="file" accept="application/json,.json" onChange={onFile} />
          </div>
        </div>
        {fileError && <InlineError>{fileError}</InlineError>}
      </Section>
    </div>
  );
}

function CalendarSettings({ campaignId }) {
  const load = useAsync(() => fetchCalendar(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const [override, setOverride] = useState(undefined);
  const [draft, setDraft] = useState(null);
  const [dirty, setDirty] = useState(false);
  useLeaveGuard(dirty, SECTION.label);
  const onDirty = useCallback((v) => setDirty(v), []);

  if (load.status === "idle" || load.busy) return <Busy>Loading the calendar…</Busy>;
  if (load.failed) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t load the calendar" actions={<Button onClick={load.retry}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  }
  const calendar = override !== undefined ? override : load.result;

  if (calendar) {
    return (
      <CalendarEditor
        key="editor"
        campaignId={campaignId}
        calendar={calendar}
        onDirty={onDirty}
        onSaved={(out) => {
          setDirty(false);
          setOverride(out);
        }}
        onRemoved={() => {
          setDirty(false);
          setDraft(null);
          setOverride(null);
        }}
      />
    );
  }
  if (draft) {
    return (
      <CalendarEditor
        key="draft"
        campaignId={campaignId}
        start={draft}
        onDirty={onDirty}
        onSaved={(out) => {
          setDirty(false);
          setDraft(null);
          setOverride(out);
        }}
        onCancel={() => {
          setDirty(false);
          setDraft(null);
        }}
      />
    );
  }
  return <Start campaignId={campaignId} onDraft={setDraft} onCopied={(out) => setOverride(out)} />;
}

export default function CampaignSettingsCalendar() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <SectionBoundary>
        <CalendarSettings key={access.campaign?.id} campaignId={campaignId} />
      </SectionBoundary>
    </SettingsSection>
  );
}
