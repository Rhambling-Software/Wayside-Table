/**
 * Settings → Wiki (CAMP-14, lane 8 PR P3, #734, #779).
 *
 * Two things (`lane2b.html:764-800`): **Who may edit** (IS-053) — GM only,
 * their own pages, everyone, or suggest-only, enforced server-side in every
 * write path the editor uses — and **Reputation levels** (IS-088), the
 * party's standing scale the party page draws (lane 8 PR P5). Both were
 * drawn but had no server until lane 8 PR 2a built `GET`/`PATCH
 * /wiki/settings`; this page is what flips `built: false` to `true` in
 * `settingsSections.js`.
 *
 * Reputation levels default to Pathfinder's seven (`reputation_levels_are_
 * default`) until a GM edits them; "Back to the default" clears the
 * campaign's own rows rather than writing the default text out as if it were
 * chosen. Position is the array order — dragging is not built here (a plain
 * up/down pair does the same job for a list this short, D25 — buttons over
 * dragging when either does).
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
  Section,
  SectionBoundary,
  Select,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { fetchWikiSettings, updateWikiSettings } from "../api/campaigns.js";

const SECTION = settingsSection("wiki");
const LEAD = "Who may edit the campaign's pages, and how reputation is counted.";

const EDIT_MODES = [
  { value: "gm_only", label: "Only the GMs", hint: "Nobody else may create or change a page." },
  { value: "own_pages", label: "Their own pages", hint: "Their character, their notes, anything they made." },
  { value: "everyone", label: "Everyone", hint: "Any member may create or change any page." },
  { value: "suggest", label: "Players suggest", hint: "A player's save waits in the queue for a GM." },
];

function makeId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `tmp-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function WikiSettings({ campaignId }) {
  const load = useAsync(() => fetchWikiSettings(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const [editMode, setEditMode] = useState(null);
  const [levels, setLevels] = useState(null);
  const [wasDefault, setWasDefault] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (load.status !== "done") return;
    setEditMode(load.result.edit_mode);
    setLevels(load.result.reputation_levels.map((l) => ({ ...l, key: l.id ?? makeId() })));
    setWasDefault(load.result.reputation_levels_are_default);
  }, [load.status, load.result]);

  const dirty =
    load.status === "done" &&
    (editMode !== load.result.edit_mode ||
      JSON.stringify(levels?.map((l) => l.name)) !==
        JSON.stringify(load.result.reputation_levels.map((l) => l.name)));

  useLeaveGuard(dirty, SECTION.label);

  const move = (index, by) => {
    setLevels((rows) => {
      const next = [...rows];
      const j = index + by;
      if (j < 0 || j >= next.length) return rows;
      [next[index], next[j]] = [next[j], next[index]];
      return next;
    });
  };

  const save = useCallback(
    async (e) => {
      e?.preventDefault?.();
      setSaving(true);
      setError(null);
      setSaved(false);
      try {
        const result = await updateWikiSettings(campaignId, {
          edit_mode: editMode,
          reputation_levels: levels.map((l, i) => ({
            id: l.id && !String(l.id).startsWith("tmp-") ? l.id : null,
            name: l.name,
          })),
        });
        setEditMode(result.edit_mode);
        setLevels(result.reputation_levels.map((l) => ({ ...l, key: l.id ?? makeId() })));
        setWasDefault(result.reputation_levels_are_default);
        setSaved(true);
      } catch (err) {
        setError(err.message ?? "That didn't save.");
      } finally {
        setSaving(false);
      }
    },
    [campaignId, editMode, levels],
  );

  const resetLevels = useCallback(async () => {
    setSaving(true);
    setError(null);
    try {
      const result = await updateWikiSettings(campaignId, { reputation_levels: null });
      setLevels(result.reputation_levels.map((l) => ({ ...l, key: l.id ?? makeId() })));
      setWasDefault(result.reputation_levels_are_default);
      setSaved(true);
    } catch (err) {
      setError(err.message ?? "That didn't save.");
    } finally {
      setSaving(false);
    }
  }, [campaignId]);

  if (load.status === "idle" || load.busy) return <Busy>Loading the wiki's settings…</Busy>;
  if (load.failed) {
    return (
      <Banner kind="warn" title="This didn't load" actions={<Button onClick={load.retry}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  }

  return (
    <Form onSubmit={save}>
      <Section title="Who may edit">
        <Select
          label="Who may create or change a page"
          value={editMode ?? ""}
          onChange={(e) => setEditMode(e.target.value)}
          options={EDIT_MODES.map(({ value, label }) => ({ value, label }))}
          hint={EDIT_MODES.find((m) => m.value === editMode)?.hint}
        />
      </Section>

      <Section title="Reputation levels">
        <p className="faint">The party page's "Where we stand" scale, weakest first.</p>
        {wasDefault && <p className="faint">Pathfinder's seven, until you change them.</p>}
        <ol className="wikiset__levels">
          {(levels ?? []).map((level, i) => (
            <li key={level.key} className="wikiset__level">
              <Field
                label={`Level ${i + 1}`}
                value={level.name}
                onChange={(e) =>
                  setLevels((rows) => rows.map((r) => (r.key === level.key ? { ...r, name: e.target.value } : r)))
                }
              />
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={i === 0}
                onClick={() => move(i, -1)}
                aria-label={`Move ${level.name || `level ${i + 1}`} up`}
              >
                ▲
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={i === (levels?.length ?? 1) - 1}
                onClick={() => move(i, 1)}
                aria-label={`Move ${level.name || `level ${i + 1}`} down`}
              >
                ▼
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setLevels((rows) => rows.filter((r) => r.key !== level.key))}
              >
                Remove
              </Button>
            </li>
          ))}
        </ol>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setLevels((rows) => [...(rows ?? []), { key: makeId(), id: null, name: "" }])}
        >
          <Icon name="add" /> Add a level
        </Button>
        {!wasDefault && (
          <Button type="button" variant="ghost" size="sm" onClick={resetLevels} disabled={saving}>
            Back to the default
          </Button>
        )}
      </Section>

      {error && <InlineError>{error}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={saving}>
          Save
        </Button>
        {saved && !dirty && <span className="faint">Saved.</span>}
      </FormActions>
    </Form>
  );
}

export default function CampaignSettingsWiki() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <SectionBoundary>
        <WikiSettings key={access.campaign?.id} campaignId={campaignId} />
      </SectionBoundary>
    </SettingsSection>
  );
}
