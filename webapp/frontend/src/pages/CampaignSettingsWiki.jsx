/**
 * Settings → Wiki (CAMP-14, lane 8 PR P3, #734; the drawing is
 * `lane2b.html:762-801`, and the templates `lane6c.html`'s `templateDoc`).
 *
 * Five things, each saved on its own:
 * - **Who may edit** (IS-053, #593): four answers rather than a toggle,
 *   because "players suggest, I decide" is a different shape from more or
 *   less permission. Each says what it means for a player. The server
 *   enforces it on every write the editor makes (lane 8 PR 2a).
 * - **Who can add pictures and files** (#1181): everyone who can edit the
 *   page (the default), or only the GMs. The server asks it on every upload
 *   and on bringing a picture in; the editor hides what it would refuse.
 * - **What a new page starts with** (IS-046): each kind's starting text,
 *   per campaign, with Wayside Table's own to go back to. GM blocks in it are
 *   checked like any page's, and a player starting a page gets it without
 *   them.
 * - **Made-up people** (#1376): the pronoun mix Fill it in rolls from
 *   (`PeopleMix.jsx`).
 * - **Reputation** (IS-088): the levels a group's standing with the party is
 *   counted in, best first, starting from Pathfinder's seven. "Back to
 *   Pathfinder's" clears the campaign's own rows rather than writing the
 *   default out as if it were chosen. Order is the list's, moved with ▲ ▼
 *   (buttons rather than dragging, for a list this short).
 *
 * `built: true` in `settingsSections.js` is flipped in the same change.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  ChipButton,
  Choices,
  Form,
  FormActions,
  Icon,
  InlineError,
  Saved,
  Section,
  SectionBoundary,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import {
  fetchWikiSettings,
  fetchWikiTemplates,
  resetWikiTemplate,
  setWikiTemplate,
  updateWikiSettings,
} from "../api/campaigns.js";
import { ENTRY_TYPES, ENTRY_TYPE_LABELS } from "../entryTypes.js";
import { focusSoon } from "../utils/focusSoon.js";
import { landWhole } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";
import PeopleMix from "./PeopleMix.jsx";
import "./CampaignSettingsWiki.css";

const SECTION = settingsSection("wiki");
const LEAD =
  "Who may edit the wiki, what a new page starts with, the levels a group’s standing with the party is counted in, and the pronouns made-up people are given.";

const EDIT_MODES = [
  { value: "gm_only", title: "Only the GMs", description: "Players read the wiki. Nobody but the GMs writes in it." },
  {
    value: "own_pages",
    title: "Players write their own pages",
    description: "Their character, their notes, anything they made. Everything else is the GMs’.",
  },
  {
    value: "everyone",
    title: "Players write anything",
    description: "Any member can edit any page. Wayside Table keeps every change, so a bad edit loses nothing.",
  },
  {
    value: "suggest",
    title: "Players suggest, the GMs decide",
    description: "They write, you see it in Suggested wiki updates, and nothing changes until you accept it.",
  },
];

const MEDIA_MODES = [
  {
    value: "editors",
    title: "Everyone who can edit",
    description: "Anyone who may change a page may add a picture or a file to it.",
  },
  {
    value: "gm_only",
    title: "GMs only",
    description: "Only the GMs add pictures and files. Players can still read them.",
  },
];

let seq = 0;
const localKey = () => `new-${++seq}`;

/* ── Who may edit ────────────────────────────────────────────────────────── */

function WhoMayEdit({ campaignId, initial, onDirty }) {
  const [saved, setSaved] = useState(initial);
  const [mode, setMode] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const dirty = mode !== saved;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const save = async () => {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      const out = await updateWikiSettings(campaignId, { edit_mode: mode });
      setSaved(out.edit_mode);
      setMode((now) => landWhole(now, mode, out.edit_mode));
      setDone(true);
    } catch (err) {
      setError(whyNot(err, "save that"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section first>
      <Form onSubmit={save}>
        <Choices legend="Who may edit" name="wiki-edit-mode" options={EDIT_MODES} value={mode} onChange={setMode} />
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
            Save setting
          </Button>
          <Button type="button" disabled={!dirty} onClick={() => setMode(saved)}>
            Cancel
          </Button>
          <Saved show={done && !dirty} />
        </FormActions>
      </Form>
    </Section>
  );
}

/* ── Who can add pictures and files (#1181) ──────────────────────────────── */

function WhoCanAdd({ campaignId, initial, onDirty }) {
  const [saved, setSaved] = useState(initial);
  const [mode, setMode] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const dirty = mode !== saved;
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const save = async () => {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      const out = await updateWikiSettings(campaignId, { media_add_mode: mode });
      setSaved(out.media_add_mode);
      setMode((now) => landWhole(now, mode, out.media_add_mode));
      setDone(true);
    } catch (err) {
      setError(whyNot(err, "save that"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="Pictures and files">
      <Form onSubmit={save}>
        <Choices
          legend="Who can add pictures and files"
          name="wiki-media-mode"
          options={MEDIA_MODES}
          value={mode}
          onChange={setMode}
        />
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
            Save setting
          </Button>
          <Button type="button" disabled={!dirty} onClick={() => setMode(saved)}>
            Cancel
          </Button>
          <Saved show={done && !dirty} />
        </FormActions>
      </Form>
    </Section>
  );
}

/* ── What a new page starts with (IS-046) ────────────────────────────────── */

function Templates({ campaignId, initial, onDirty }) {
  const [saved, setSaved] = useState(() => Object.fromEntries(initial.map((t) => [t.entry_type, t])));
  // The kind and its text move together, so an answer about one kind can never
  // be written into another's box (#1682).
  const [box, setBox] = useState(() => ({
    kind: "npc",
    text: initial.find((t) => t.entry_type === "npc")?.text ?? "",
  }));
  const { kind, text } = box;
  const setText = (next) => setBox((b) => ({ ...b, text: next }));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const wait = useId();
  const current = saved[kind];
  const dirty = text !== (current?.text ?? "");
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const pick = (k) => {
    if (dirty) return;
    setBox({ kind: k, text: saved[k]?.text ?? "" });
    setDone(false);
    setError(null);
  };

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      const out = await fn();
      setSaved((s) => ({ ...s, [out.entry_type]: out }));
      setBox((now) => landWhole(now, box, { kind: out.entry_type, text: out.text }));
      setDone(true);
    } catch (err) {
      setError(whyNot(err, "save that"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="What a new page starts with" className="wikiset__tpl">
      <p className="muted wikiset__lead">Each kind of page starts from its own text. Change them for this campaign.</p>
      <div className="row-wrap wikiset__kinds" role="group" aria-label="Which kind">
        {ENTRY_TYPES.map((t) => (
          <ChipButton
            key={t}
            pressed={t === kind}
            aria-disabled={(dirty && t !== kind) || undefined}
            aria-describedby={dirty && t !== kind ? wait : undefined}
            onClick={() => pick(t)}
          >
            {ENTRY_TYPE_LABELS[t] ?? t}
          </ChipButton>
        ))}
      </div>
      {dirty && (
        <p className="form__hint" id={wait}>
          Save or cancel this one before you pick another kind.
        </p>
      )}
      <Form
        onSubmit={() => run(() => setWikiTemplate(campaignId, kind, text))}
        className="wikiset__tplform"
      >
        <div className="form__row">
          <label className="form__lab" htmlFor="wikiset-tpl">
            A new {ENTRY_TYPE_LABELS[kind] ?? kind} starts with
          </label>
          <textarea
            id="wikiset-tpl"
            className="field wikiset__src"
            rows={10}
            spellCheck
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setDone(false);
            }}
          />
          <p className="form__hint">
            {current?.is_default ? "Wayside Table’s own." : "This campaign’s own."} Wayside Table leaves a <code>:::gm</code> block in it
            out of a player’s copy.
          </p>
        </div>
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
            Save template
          </Button>
          <Button type="button" disabled={!dirty} onClick={() => setText(current?.text ?? "")}>
            Cancel
          </Button>
          {!current?.is_default && (
            <Button type="button" variant="ghost" disabled={busy} onClick={() => run(() => resetWikiTemplate(campaignId, kind))}>
              Reset to Wayside Table’s template
            </Button>
          )}
          <Saved show={done && !dirty} />
        </FormActions>
      </Form>
    </Section>
  );
}

/* ── Reputation (IS-088) ─────────────────────────────────────────────────── */

const withKeys = (levels) => levels.map((l) => ({ ...l, key: l.id ?? localKey() }));
const names = (levels) => JSON.stringify((levels ?? []).map((l) => l.name));

/**
 * What the list shows when a save lands. Untouched since it was sent, it is
 * the server's. Changed since, it stays as typed, and each row takes the id it
 * was just stored under, so the next save renames those levels rather than
 * adding them again (#1682).
 */
function landLevels(now, sent, stored, reset) {
  if (names(now) === names(sent)) return withKeys(stored);
  const ids = new Map(reset ? [] : sent.map((row, i) => [row.key, stored[i]?.id ?? null]));
  return now.map((row) => ({ ...row, id: ids.get(row.key) ?? null }));
}

function Reputation({ campaignId, initial, onDirty }) {
  const [saved, setSaved] = useState(initial);
  const [levels, setLevels] = useState(() => withKeys(initial.reputation_levels));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const dirty = names(levels) !== names(saved.reputation_levels);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const take = (out, reset) => {
    setSaved(out);
    setLevels((now) => landLevels(now, levels, out.reputation_levels, reset));
    setDone(true);
  };

  const run = async (body) => {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      take(await updateWikiSettings(campaignId, body), body.reputation_levels === null);
    } catch (err) {
      setError(whyNot(err, "save that"));
    } finally {
      setBusy(false);
    }
  };

  const list = useRef(null);
  const button = (i, which) => list.current?.children[i]?.querySelector(`[data-act="${which}"]`);

  const move = (i, by) => {
    setLevels((rows) => {
      const j = i + by;
      if (j < 0 || j >= rows.length) return rows;
      const next = [...rows];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
    // The level keeps the keyboard. At either end the arrow just pressed is
    // off, so the other one takes it (#1686).
    const to = i + by;
    const pressed = by < 0 ? "up" : "down";
    const off = by < 0 ? to === 0 : to === levels.length - 1;
    focusSoon(() => button(to, off ? (by < 0 ? "down" : "up") : pressed));
  };

  const remove = (i) => {
    setLevels((rows) => rows.filter((_, j) => j !== i));
    // The level that took its place, else the one before. The last level left
    // can't be removed, so its name takes the keyboard.
    const to = Math.min(i, levels.length - 2);
    focusSoon(() => (levels.length > 2 ? button(to, "remove") : list.current?.querySelector("input")));
  };

  return (
    <Section title="Reputation" className="wikiset__rep">
      <p className="muted wikiset__lead">
        How the party stands with each group, best first. It shows on every group’s page, and Wayside Table records each change against the session it happened in.
      </p>
      <Form
        onSubmit={() =>
          run({ reputation_levels: levels.map((l) => ({ id: l.id ?? null, name: l.name })) })
        }
      >
        <ol className="wikiset__levels" ref={list}>
          {levels.map((level, i) => {
            const label = level.name || `level ${i + 1}`;
            return (
              <li key={level.key} className="wikiset__level">
                <span className="wikiset__n" aria-hidden="true">
                  {i + 1}
                </span>
                <input
                  className="field"
                  aria-label={`Level ${i + 1}`}
                  value={level.name}
                  maxLength={40}
                  onChange={(e) =>
                    setLevels((rows) => rows.map((r) => (r.key === level.key ? { ...r, name: e.target.value } : r)))
                  }
                />
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="wikiset__move"
                  data-act="up"
                  disabled={i === 0}
                  onClick={() => move(i, -1)}
                  aria-label={`Move ${label} up`}
                >
                  ▲
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="wikiset__move"
                  data-act="down"
                  disabled={i === levels.length - 1}
                  onClick={() => move(i, 1)}
                  aria-label={`Move ${label} down`}
                >
                  ▼
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={levels.length === 1}
                  data-act="remove"
                  onClick={() => remove(i)}
                  aria-label={`Remove ${label}`}
                >
                  Remove
                </Button>
              </li>
            );
          })}
        </ol>
        <div className="row-wrap">
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={levels.length >= 20}
            onClick={() => setLevels((rows) => [...rows, { key: localKey(), id: null, name: "" }])}
          >
            <Icon name="add" /> Add a level
          </Button>
          {!saved.reputation_levels_are_default && (
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => run({ reputation_levels: null })}>
              Reset to Pathfinder’s levels
            </Button>
          )}
        </div>
        <p className="form__hint">
          {saved.reputation_levels_are_default
            ? "Pathfinder’s 7, to begin with. Rename them, add your own, or take some away."
            : "This campaign’s own levels."}
        </p>
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
            Save levels
          </Button>
          <Button type="button" disabled={!dirty} onClick={() => setLevels(withKeys(saved.reputation_levels))}>
            Cancel
          </Button>
          <Saved show={done && !dirty} />
        </FormActions>
      </Form>
    </Section>
  );
}

/* ── The section ─────────────────────────────────────────────────────────── */

function WikiSettings({ campaignId, campaign }) {
  const load = useAsync(() => Promise.all([fetchWikiSettings(campaignId), fetchWikiTemplates(campaignId)]));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const [dirty, setDirty] = useState({});
  const mark = useCallback((part) => (value) => setDirty((d) => (d[part] === value ? d : { ...d, [part]: value })), []);
  const [onMode] = useState(() => mark("mode"));
  const [onMedia] = useState(() => mark("media"));
  const [onTpl] = useState(() => mark("tpl"));
  const [onRep] = useState(() => mark("rep"));
  const [onMix] = useState(() => mark("mix"));
  useLeaveGuard(Object.values(dirty).some(Boolean), SECTION.label);

  if (load.status === "idle" || load.busy) return <Busy>Loading the wiki’s settings…</Busy>;
  if (load.failed) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t load the wiki’s settings" actions={<Button onClick={load.retry}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  }
  const [settings, templates] = load.result;
  return (
    <>
      <WhoMayEdit campaignId={campaignId} initial={settings.edit_mode} onDirty={onMode} />
      <WhoCanAdd campaignId={campaignId} initial={settings.media_add_mode ?? "editors"} onDirty={onMedia} />
      <Templates campaignId={campaignId} initial={templates} onDirty={onTpl} />
      <Reputation campaignId={campaignId} initial={settings} onDirty={onRep} />
      {campaign && <PeopleMix campaignId={campaignId} initial={campaign.pronoun_mix} onDirty={onMix} />}
    </>
  );
}

export default function CampaignSettingsWiki() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <SectionBoundary>
        <WikiSettings key={access.campaign?.id} campaignId={campaignId} campaign={access.campaign} />
      </SectionBoundary>
    </SettingsSection>
  );
}
