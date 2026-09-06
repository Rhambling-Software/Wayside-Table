/**
 * workbenchTools — Prep tool configs for the config-driven
 * `GeneratorPanel` (#234).
 *
 * Collapses the eight bespoke `*Generator.jsx` / `*Suggester.jsx` panels
 * (DescriptionGenerator, RumorGenerator, RandomTableGenerator,
 * LootParcelGenerator, SessionPrepGenerator, InstantNpcGenerator,
 * NpcVoiceGenerator, SeriesTitleSuggester) into one `config` per tool,
 * following the schema documented at the top of `GeneratorPanel.jsx`. Each
 * config reproduces its bespoke panel's request shape, action wiring, and
 * result rendering as closely as the shared shell allows — see the report
 * in the PR/issue this lands with for the handful of behaviors that could
 * not be expressed (NPC→wiki auto-linking in the prep sheet, the
 * "Conjure another" label swap, and the sessionSelect-doesn't-clear-result
 * gap shared by session_prep/series_titles).
 *
 * Any renderer that needs its own busy/status state (per-item actions,
 * multi-step forms) gets a small local component defined in this file —
 * GeneratorPanel itself only tracks generate-level busy/error/result.
 *
 * ── `restore` (#304) ─────────────────────────────────────────────────────────
 *
 * `restore.toValues(params, ctx)` turns a persisted run's params back into
 * input values so "Re-open" brings the whole sheet back, not just the tool.
 * One rule applies throughout: **wiki-article pickers are not restored.** A
 * run records `entry_id`/`entry_ids`, but a LorePicker's value is the entry
 * *object* (it renders the title), and there is nothing to hydrate it from at
 * mount. So a run that was grounded in wiki articles reopens with its output
 * intact and the grounding cleared — re-generating from there would not repeat
 * it. Where the picker is the tool's only input (`npc_voice`) there is nothing
 * left worth restoring, so those tools declare no `restore` and "Re-open"
 * just switches to the tool.
 *
 * `restore.matches(params, values)` is only declared for the session-keyed
 * tools. It gates the on-mount restore, and "the current selection" has to
 * mean something for that to be safe: a free-text tool has no selection to
 * compare against, and silently resurrecting its last output would be a
 * stale sheet, not a restored one.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { createLoreEntry } from "../api/campaigns.js";
import { createLoot } from "../api/loot.js";
import {
  createArc,
  createThread,
  fetchBeatNotes,
  updateBeatNotes,
} from "../api/planning.js";
import { updateSession } from "../api/sessions.js";
import { addShelfCard } from "../api/shelf.js";
import WorkbenchResultActions from "./WorkbenchResultActions.jsx";
import { sessionPickerLabel } from "../utils/datetime.js";
import { TOOL_LABELS } from "../vocabulary.js";

// ── description ──────────────────────────────────────────────────────────────

const TONE_OPTIONS = [
  { value: "", label: "Default tone" },
  { value: "ominous", label: "Ominous" },
  { value: "mysterious", label: "Mysterious" },
  { value: "heroic", label: "Heroic" },
  { value: "grim horror", label: "Grim / horror" },
  { value: "melancholy", label: "Melancholy" },
  { value: "whimsical", label: "Whimsical" },
  { value: "tense", label: "Tense" },
  { value: "comedic", label: "Comedic" },
];

export const descriptionConfig = {
  toolId: "description",
  title: "Read-Aloud Description",
  description:
    "Generate table-ready boxed text for a place, person, object, or scene — sensory, second-person, ready to read to the players.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [
    {
      name: "subject",
      label: "Subject",
      control: "text",
      default: "",
      placeholder: "e.g. a haunted fishing pier at dusk",
    },
    {
      name: "entry",
      label: "Describe an existing wiki entry (optional)",
      control: "lorePicker",
      multiple: false,
    },
    {
      name: "tone",
      label: "Tone",
      control: "select",
      default: "",
      options: TONE_OPTIONS,
    },
  ],
  validate: (values) => {
    if (!values.subject?.trim() && !values.entry) {
      return "Enter a subject or pick a wiki article to describe.";
    }
    return null;
  },
  buildParams: (values) => {
    const params = {};
    if (values.subject?.trim()) params.subject = values.subject.trim();
    if (values.entry) params.entry_id = values.entry.id;
    if (values.tone) params.tone = values.tone;
    return params;
  },
  restore: {
    toValues: (p) => ({
      subject: p.subject ?? "",
      entry: null,
      tone: p.tone ?? "",
    }),
  },
  renderResult: (output, { campaignId, values }) => {
    const saveTitle = values.subject?.trim() || values.entry?.title || "";
    const appendTarget = values.entry
      ? { entryId: values.entry.id, title: values.entry.title }
      : null;
    return (
      <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
        {output.one_liner && (
          <p className="text-sm font-medium italic text-gray-900 dark:text-white">
            {output.one_liner}
          </p>
        )}
        {output.paragraph && (
          <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
            {output.paragraph}
          </p>
        )}
        <WorkbenchResultActions
          campaignId={campaignId}
          text={output.paragraph}
          defaultTitle={saveTitle}
          appendTarget={appendTarget}
        />
      </div>
    );
  },
};

// ── rumor ─────────────────────────────────────────────────────────────────────

const RUMOR_MIN_COUNT = 1;
const RUMOR_MAX_COUNT = 12;
const RUMOR_DEFAULT_COUNT = 5;
const RUMOR_TITLE_MAX_LEN = 120;

const TRUTH_BADGES = {
  true: { label: "True", color: "text-emerald-400" },
  distorted: { label: "Distorted", color: "text-amber-400" },
  false: { label: "False", color: "text-red-400" },
};

function truncate(text, maxLen) {
  if (text.length <= maxLen) return text;
  return `${text.slice(0, maxLen - 3).trimEnd()}...`;
}

function RumorResult({ output, campaignId }) {
  const [rowBusy, setRowBusy] = useState(null); // `${action}:${idx}` | null
  const [rowStatus, setRowStatus] = useState({}); // idx -> { kind, msg }

  const handleAddThread = async (rumor, idx) => {
    setRowBusy(`thread:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await createThread(campaignId, {
        title: truncate(rumor.text, RUMOR_TITLE_MAX_LEN),
        notes: `Rumor (${rumor.truth}): ${rumor.text}`,
        status: "rumored",
        player_visible: false,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: "Added as a plot thread." },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  const handleCopy = async (rumor, idx) => {
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await navigator.clipboard.writeText(rumor.text);
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "ok", msg: "Copied to clipboard." } }));
    } catch {
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "err", msg: "Couldn't copy to the clipboard." },
      }));
    }
  };

  return (
    <div className="space-y-2">
      {output.rumors.map((rumor, idx) => {
        const badge = TRUTH_BADGES[rumor.truth] ?? TRUTH_BADGES.distorted;
        const status = rowStatus[idx];
        return (
          <div
            key={idx}
            className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
          >
            <div className="flex items-start gap-2">
              <span className={`shrink-0 text-xs font-medium ${badge.color}`}>
                {badge.label}
              </span>
              <p className="text-sm text-gray-700 dark:text-gray-300">{rumor.text}</p>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <button
                type="button"
                onClick={() => handleAddThread(rumor, idx)}
                disabled={rowBusy !== null}
                className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
              >
                {rowBusy === `thread:${idx}` ? "Adding…" : "Add as plot thread"}
              </button>
              <button
                type="button"
                onClick={() => handleCopy(rumor, idx)}
                className="text-xs font-medium text-gray-500 hover:text-gray-300 transition"
              >
                Copy
              </button>
            </div>
            {status && (
              <p
                className={`text-xs ${
                  status.kind === "ok" ? "text-emerald-400" : "text-red-400"
                }`}
              >
                {status.msg}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

export const rumorConfig = {
  toolId: "rumor",
  title: "Rumor Mill",
  description:
    "Generate a batch of tavern-ready rumors — some true, some false, some distorted — optionally grounded in your campaign lore.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [
    {
      name: "count",
      label: "Count",
      control: "number",
      default: RUMOR_DEFAULT_COUNT,
      min: RUMOR_MIN_COUNT,
      max: RUMOR_MAX_COUNT,
    },
    {
      name: "entries",
      label: "Ground in existing wiki articles (optional)",
      control: "lorePicker",
      multiple: true,
    },
  ],
  buildParams: (values) => {
    const params = { count: values.count };
    const ids = (values.entries || []).map((e) => e.id);
    if (ids.length > 0) params.entry_ids = ids;
    return params;
  },
  restore: {
    toValues: (p) => ({ count: p.count ?? RUMOR_DEFAULT_COUNT, entries: [] }),
  },
  renderResult: (output, { campaignId }) => (
    <RumorResult output={output} campaignId={campaignId} />
  ),
};

// ── random_table ──────────────────────────────────────────────────────────────

const DIE_SIZE_OPTIONS = [
  { value: 6, label: "d6" },
  { value: 12, label: "d12" },
  { value: 20, label: "d20" },
];
const DEFAULT_DIE_SIZE = 6;

function buildMarkdownTable(entries) {
  const rows = entries.map((e) => `| ${e.roll} | ${e.text} |`);
  return ["| Roll | Result |", "| --- | --- |", ...rows].join("\n");
}

export const randomTableConfig = {
  toolId: "random_table",
  title: "Random Table",
  description:
    "Generate a d6/d12/d20 roll table for encounters, complications, rumors on the road, or anything else you want to roll for at the table.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [
    {
      name: "prompt",
      label: "Prompt",
      control: "text",
      default: "",
      placeholder: "e.g. urban encounters in the harbor district",
    },
    {
      name: "die_size",
      label: "Die size",
      control: "select",
      default: DEFAULT_DIE_SIZE,
      options: DIE_SIZE_OPTIONS,
    },
    {
      name: "entries",
      label: "Ground in existing wiki articles (optional)",
      control: "lorePicker",
      multiple: true,
    },
  ],
  validate: (values) => {
    if (!values.prompt?.trim()) return "Enter a prompt to generate a table.";
    return null;
  },
  buildParams: (values) => {
    const params = { prompt: values.prompt.trim(), die_size: Number(values.die_size) };
    const ids = (values.entries || []).map((e) => e.id);
    if (ids.length > 0) params.entry_ids = ids;
    return params;
  },
  restore: {
    toValues: (p) => ({
      prompt: p.prompt ?? "",
      die_size: p.die_size ?? DEFAULT_DIE_SIZE,
      entries: [],
    }),
  },
  renderResult: (output, { campaignId, values }) => (
    <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead>
            <tr className="text-xs text-gray-500 dark:text-gray-500">
              <th className="py-1 pr-3">Roll</th>
              <th className="py-1">Result</th>
            </tr>
          </thead>
          <tbody>
            {output.entries.map((e, idx) => (
              <tr key={idx} className="border-t border-gray-200 dark:border-gray-800 align-top">
                <td className="py-1.5 pr-3 font-medium text-gray-900 dark:text-white">
                  {e.roll}
                </td>
                <td className="py-1.5 text-gray-700 dark:text-gray-300">{e.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <WorkbenchResultActions
        campaignId={campaignId}
        text={buildMarkdownTable(output.entries)}
        defaultTitle={values.prompt}
        defaultEntryType="document"
      />
    </div>
  ),
};

// ── loot_parcel ───────────────────────────────────────────────────────────────

function LootResult({ output, campaignId }) {
  const [rowBusy, setRowBusy] = useState(null); // `${action}:${idx}` | null
  const [rowStatus, setRowStatus] = useState({}); // idx -> { kind, msg }

  const handleSaveArtifact = async (item, idx) => {
    setRowBusy(`artifact:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      const body = `${item.notes || ""}\n\nEstimated value: ${item.est_value || "?"} ${
        item.currency || ""
      }`.trim();
      const entry = await createLoreEntry(campaignId, {
        entry_type: "artifact",
        title: item.name,
        body,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: `Saved "${entry.title}" as an artifact.` },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  const handleAddToLedger = async (item, idx) => {
    setRowBusy(`ledger:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await createLoot(campaignId, {
        name: item.name,
        qty: item.qty,
        est_value: item.est_value,
        currency: item.currency,
        notes: item.notes,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: "Added to loot ledger." },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      {output.flavor && (
        <p className="text-sm italic text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
          {output.flavor}
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead>
            <tr className="text-xs text-gray-500 dark:text-gray-500">
              <th className="py-1 pr-3">Name</th>
              <th className="py-1 pr-3">Qty</th>
              <th className="py-1 pr-3">Value</th>
              <th className="py-1 pr-3">Currency</th>
              <th className="py-1 pr-3">Notes</th>
              <th className="py-1" />
            </tr>
          </thead>
          <tbody>
            {output.items.map((item, idx) => {
              const status = rowStatus[idx];
              return (
                <tr key={idx} className="border-t border-gray-200 dark:border-gray-800 align-top">
                  <td className="py-1.5 pr-3 font-medium text-gray-900 dark:text-white">
                    {item.name}
                  </td>
                  <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">{item.qty}</td>
                  <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">
                    {item.est_value}
                  </td>
                  <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">
                    {item.currency}
                  </td>
                  <td className="py-1.5 pr-3 text-gray-500 dark:text-gray-400">{item.notes}</td>
                  <td className="py-1.5">
                    <div className="flex flex-col items-start gap-1">
                      <button
                        type="button"
                        onClick={() => handleSaveArtifact(item, idx)}
                        disabled={rowBusy !== null}
                        className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                      >
                        {rowBusy === `artifact:${idx}` ? "Saving…" : "Save as artifact"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleAddToLedger(item, idx)}
                        disabled={rowBusy !== null}
                        className="text-xs font-medium text-gray-500 hover:text-gray-300 disabled:opacity-50 transition"
                      >
                        {rowBusy === `ledger:${idx}` ? "Adding…" : "Add to ledger"}
                      </button>
                      {status && (
                        <p
                          className={`text-xs ${
                            status.kind === "ok" ? "text-emerald-400" : "text-red-400"
                          }`}
                        >
                          {status.msg}
                        </p>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export const lootParcelConfig = {
  toolId: "loot_parcel",
  title: "Loot Parcel",
  description:
    "Generate a parcel of loot from a source — a defeated foe, a vault, a merchant's stall — sized to the party if you tell it about them.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [
    {
      name: "source",
      label: "Source",
      control: "text",
      default: "",
      placeholder: "e.g. the hoard of a young red dragon",
    },
    {
      name: "party_level",
      label: "Party level / size (optional)",
      control: "text",
      default: "",
      placeholder: "e.g. 4 players, level 6",
    },
  ],
  validate: (values) => {
    if (!values.source?.trim()) return "Enter a source for the loot parcel.";
    return null;
  },
  buildParams: (values) => {
    const params = { source: values.source.trim() };
    if (values.party_level?.trim()) params.party_level = values.party_level.trim();
    return params;
  },
  restore: {
    toValues: (p) => ({ source: p.source ?? "", party_level: p.party_level ?? "" }),
  },
  renderResult: (output, { campaignId }) => (
    <LootResult output={output} campaignId={campaignId} />
  ),
};

// ── session_prep ──────────────────────────────────────────────────────────────

const UPCOMING_SESSION_STATUSES = ["proposed", "confirmed", "in_progress"];

/**
 * Format a ready prep sheet into a plain-text/markdown block for prep notes.
 * Reimplemented from SessionPrepGenerator.jsx (not imported — that panel is
 * expected to be retired once the config-driven shell lands) — keep the two
 * in sync manually if the session_prep tool's output shape changes.
 */
function formatPrepSheet(output) {
  const sections = [`Strong start\n${output.strong_start || ""}`];

  if (output.scenes?.length) {
    sections.push(`Scenes\n${output.scenes.map((s, i) => `${i + 1}. ${s}`).join("\n")}`);
  }
  if (output.secrets_and_clues?.length) {
    sections.push(
      `Secrets & clues\n${output.secrets_and_clues.map((s) => `- ${s}`).join("\n")}`,
    );
  }
  if (output.npcs?.length) {
    sections.push(`NPCs\n${output.npcs.map((n) => `- ${n.name}: ${n.note}`).join("\n")}`);
  }
  if (output.loose_ends?.length) {
    sections.push(`Loose ends\n${output.loose_ends.map((s) => `- ${s}`).join("\n")}`);
  }
  return sections.join("\n\n");
}

function PrepResult({
  output,
  campaignId,
  sessionId,
  sessionLabel,
  resultId,
  loreEntries = [],
  onNotesWritten,
}) {
  const [saveBusy, setSaveBusy] = useState(null); // "notes" | "shelf" | null
  // { kind, msg, link?, linkLabel? } | null
  const [saveStatus, setSaveStatus] = useState(null);
  // Whether this session's stored notes are readable at all (#303). Append is
  // held until the answer is known: a button that appends to a value it cannot
  // read is the bug, and offering it while the answer is outstanding invites
  // exactly the click that used to lose the GM's prep.
  // The probe answers for one session, so it carries the session it answered
  // for. "Unknown" is then "the answer in hand is not this session's", which
  // needs no effect to go back and re-establish (#182).
  const notesProbeFor = `${campaignId}|${sessionId}`;
  const [notesProbe, setNotesProbe] = useState(null); // { for, readable }
  const notesReadable =
    notesProbe?.for === notesProbeFor ? notesProbe.readable : null; // null = unknown

  useEffect(() => {
    let aborted = false;
    fetchBeatNotes(campaignId, sessionId)
      .then(() => { if (!aborted) setNotesProbe({ for: notesProbeFor, readable: true }); })
      .catch(() => { if (!aborted) setNotesProbe({ for: notesProbeFor, readable: false }); });
    return () => { aborted = true; };
  }, [campaignId, sessionId, notesProbeFor]);

  // #374 — this used to be three buttons that named no destination: "Append
  // to prep notes", "Replace prep notes", and a generic session-picker "Add to
  // shelf" beneath them. Two of the three wrote to the same field, one of them
  // destructively, and none of them said what would happen or where to go
  // afterwards. It is now one primary destination and one secondary, each
  // naming the session and each ending in a link to it.
  const handleSaveToSession = async () => {
    setSaveBusy("notes");
    setSaveStatus(null);
    try {
      const formatted = formatPrepSheet(output);
      // #454/#303 — this used to read `beat_notes` off the campaign session
      // list, which has never carried that field. `current` was therefore
      // always "", so Append composed the sheet alone and replaced the GM's
      // prep, then reported "Appended". The read happens here, immediately
      // before the write, and against the GM-only beat-notes endpoint that
      // mirrors the PATCH — no cache, no stale copy held since the panel
      // opened. If it fails, nothing is written.
      const current = await fetchBeatNotes(campaignId, sessionId);
      const existing = current.beat_notes || "";
      const next = existing ? `${existing}\n\n${formatted}` : formatted;
      await updateBeatNotes(campaignId, sessionId, next, current.updated_at);
      setSaveStatus({
        kind: "ok",
        msg: `Added to ${sessionLabel}'s prep notes — the notes box above now shows it.`,
        link: `/sessions/${sessionId}`,
        linkLabel: "Open the session",
      });
      onNotesWritten?.();
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(null);
    }
  };

  const handleAddToShelf = async () => {
    setSaveBusy("shelf");
    setSaveStatus(null);
    try {
      // This sheet is *about* one session, so it goes on that session's shelf.
      // The generic picker asked which shelf, which is a question the tool
      // already knows the answer to.
      await addShelfCard(sessionId, {
        card_kind: "generation",
        ...(resultId
          ? { generation_result_id: resultId }
          : { generation_tool_id: "session_prep", generation_output: output }),
      });
      setSaveStatus({
        kind: "ok",
        msg: `Added to ${sessionLabel}'s shelf.`,
        link: `/sessions/${sessionId}/shelf`,
        linkLabel: "Open the shelf",
      });
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
        {output.strong_start && (
          <p className="text-sm font-medium italic text-gray-900 dark:text-white">
            {output.strong_start}
          </p>
        )}

        {output.scenes?.length > 0 && (
          <div>
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              Scenes
            </p>
            <ol className="list-decimal list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
              {output.scenes.map((scene, idx) => (
                <li key={idx}>{scene}</li>
              ))}
            </ol>
          </div>
        )}

        {output.secrets_and_clues?.length > 0 && (
          <div>
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              Secrets &amp; clues
            </p>
            <ul className="list-disc list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
              {output.secrets_and_clues.map((s, idx) => (
                <li key={idx}>{s}</li>
              ))}
            </ul>
          </div>
        )}

        {output.npcs?.length > 0 && (
          <div>
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              NPCs
            </p>
            <ul className="text-sm text-gray-700 dark:text-gray-300 space-y-1">
              {output.npcs.map((npc, idx) => {
                const match = loreEntries.find(
                  (e) => e.title?.toLowerCase() === npc.name?.toLowerCase(),
                );
                return (
                  <li key={idx}>
                    {match ? (
                      <Link
                        to={`/campaigns/${campaignId}/wiki/${match.id}`}
                        className="font-medium text-indigo-400 hover:text-indigo-300"
                      >
                        {npc.name}
                      </Link>
                    ) : (
                      <span className="font-medium text-gray-900 dark:text-white">
                        {npc.name}
                      </span>
                    )}
                    {npc.note && `: ${npc.note}`}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {output.loose_ends?.length > 0 && (
          <div>
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              Loose ends
            </p>
            <ul className="list-disc list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
              {output.loose_ends.map((s, idx) => (
                <li key={idx}>{s}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleSaveToSession}
            disabled={saveBusy !== null || notesReadable !== true}
            title={
              notesReadable === false
                ? "This session's existing prep notes could not be read, so there is nothing safe to add to."
                : undefined
            }
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {saveBusy === "notes"
              ? "Saving…"
              : notesReadable === null
                ? "Checking prep notes…"
                : "Save to this session"}
          </button>
          <button
            type="button"
            onClick={handleAddToShelf}
            disabled={saveBusy !== null}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm font-medium text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white disabled:opacity-50 transition"
          >
            {saveBusy === "shelf" ? "Adding…" : "Add to shelf"}
          </button>
        </div>
        {saveStatus && (
          <p
            className={`text-xs ${
              saveStatus.kind === "ok" ? "text-emerald-400" : "text-red-400"
            }`}
          >
            {saveStatus.msg}
            {saveStatus.link && (
              <>
                {" "}
                <Link to={saveStatus.link} className="underline hover:text-emerald-200">
                  {saveStatus.linkLabel} →
                </Link>
              </>
            )}
          </p>
        )}
      </div>
    </div>
  );
}

export const sessionPrepConfig = {
  toolId: "session_prep",
  title: TOOL_LABELS.session_prep,
  description:
    "Generate a structured prep sheet for an upcoming session — a strong start, scenes, secrets & clues, NPCs, and open quests — grounded in the session's prep notes and the campaign wiki.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  // Async and prose-heavy: it reads the notes, the last two summaries, the
  // open quests and the wiki before it writes anything (#381).
  busyHint: "usually under a minute on a warm model",
  mode: "async",
  needsLoreEntries: true,
  inputs: [
    {
      name: "session_id",
      label: "Session",
      control: "sessionSelect",
      autoSelectFirst: true,
      clearsResultOnChange: true,
      filter: (sessions) => sessions.filter((s) => UPCOMING_SESSION_STATUSES.includes(s.status)),
      // An untitled session still has a date, and four identical "Untitled
      // session" rows is not a picker (#374).
      optionLabel: (s, ctx) => sessionPickerLabel(s, ctx.timeZone),
    },
    // The prep sheet's only forward-looking input used to be `beat_notes`,
    // which was almost always empty because nothing readable ever loaded it
    // (#302, #303) — so the sheet reasoned from recent summaries alone and
    // handed back a recap. Putting the notes editor here, in the tool that
    // consumes them, is what makes them get written (#305).
    {
      name: "beat_notes",
      control: "beatNotes",
      sessionField: "session_id",
      label: "Notes for this session",
      hint: "Saved to the session, and the main thing this sheet is built from.",
      rows: 4,
      placeholder:
        "Where you want the evening to go, who they should meet, what is waiting…",
    },
    {
      name: "direction",
      control: "textarea",
      rows: 2,
      default: "",
      label: "What I want from this session (this sheet only)",
      placeholder:
        "e.g. they finally meet the Duchess; keep it in the sewers; no combat. Steers this one sheet — not saved.",
    },
  ],
  emptyState: (ctx) => {
    const upcoming = (ctx.sessions || []).filter((s) =>
      UPCOMING_SESSION_STATUSES.includes(s.status),
    );
    return upcoming.length === 0 ? "No upcoming sessions." : null;
  },
  buildParams: (values) => {
    const params = { session_id: values.session_id };
    if (values.direction?.trim()) params.direction = values.direction.trim();
    return params;
  },
  restore: {
    // Only if that session is still one this panel would offer. A prep sheet
    // shown against a session that has since been played or cancelled is worse
    // than no sheet: every action on it writes somewhere.
    toValues: (p, ctx) =>
      (ctx.sessions || []).some(
        (s) => s.id === p.session_id && UPCOMING_SESSION_STATUSES.includes(s.status),
      )
        ? { session_id: p.session_id, direction: p.direction ?? "" }
        : null,
    // The steer counts: a sheet written to a specific instruction is not the
    // sheet an empty panel would produce, so it is not what an untouched panel
    // should silently show (#305).
    matches: (p, values) =>
      Boolean(p.session_id) &&
      p.session_id === values.session_id &&
      (p.direction ?? "") === (values.direction ?? "").trim(),
  },
  // The sheet is about one named session, so it renders its own two
  // destinations rather than the generic which-shelf picker (#374).
  ownsSaveActions: true,
  renderResult: (output, { campaignId, values, ctx, loreEntries, resultId, onWrote }) => (
    <PrepResult
      output={output}
      campaignId={campaignId}
      sessionId={values.session_id}
      sessionLabel={
        sessionPickerLabel(
          (ctx.sessions || []).find((s) => s.id === values.session_id),
          ctx.timeZone,
        ) || "this session"
      }
      resultId={resultId}
      loreEntries={loreEntries || []}
      onNotesWritten={onWrote}
    />
  ),
};

// ── instant_npc ───────────────────────────────────────────────────────────────

function formatNpcBody(item) {
  const lines = [];
  if (item.pronouns) lines.push(`Pronouns: ${item.pronouns}`);
  if (item.occupation) lines.push(`Occupation: ${item.occupation}`);
  if (item.want) lines.push(`Wants: ${item.want}`);
  if (item.secret) lines.push(`Secret: ${item.secret}`);
  if (item.voice_cue) lines.push(`Voice: ${item.voice_cue}`);
  return lines.join("\n");
}

function InstantNpcResult({ item, campaignId }) {
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveStatus, setSaveStatus] = useState(null); // { kind, msg, link? } | null

  const handleSave = async () => {
    setSaveBusy(true);
    setSaveStatus(null);
    try {
      const entry = await createLoreEntry(campaignId, {
        entry_type: "npc",
        title: item.name,
        body: formatNpcBody(item),
      });
      setSaveStatus({
        kind: "ok",
        msg: `Saved "${entry.title}" to the wiki.`,
        link: `/campaigns/${campaignId}/wiki/${entry.id}`,
      });
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-2">
      <h3 className="text-sm font-semibold text-gray-900 dark:text-white">{item.name}</h3>
      {item.pronouns && (
        <p className="text-xs text-gray-500 dark:text-gray-500">{item.pronouns}</p>
      )}
      {item.occupation && (
        <p className="text-sm text-gray-700 dark:text-gray-300">{item.occupation}</p>
      )}
      {item.want && (
        <p className="text-sm text-gray-700 dark:text-gray-300">Wants: {item.want}</p>
      )}
      {item.secret && (
        <p className="text-sm text-gray-700 dark:text-gray-300">Secret: {item.secret}</p>
      )}
      {item.voice_cue && (
        <p className="text-sm text-gray-700 dark:text-gray-300">Voice: {item.voice_cue}</p>
      )}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1">
        <button
          type="button"
          onClick={handleSave}
          disabled={saveBusy}
          className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
        >
          {saveBusy ? "Saving…" : "Save as wiki article"}
        </button>
      </div>

      {saveStatus && (
        <p
          className={`text-xs ${
            saveStatus.kind === "ok" ? "text-emerald-400" : "text-red-400"
          }`}
        >
          {saveStatus.msg}
          {saveStatus.link && (
            <>
              {" "}
              <Link to={saveStatus.link} className="underline hover:text-indigo-300">
                Open
              </Link>
            </>
          )}
        </p>
      )}
    </div>
  );
}

export const instantNpcConfig = {
  toolId: "instant_npc",
  title: "Instant NPC",
  description:
    "Conjure a fully-formed NPC on the spot — zero-latency improv, drawn from a pool warmed in the background.",
  // GeneratorPanel passes the current result to a function generateLabel, so
  // we reproduce the bespoke panel's "Conjure another" label after a draw.
  generateLabel: (result) => (result ? "Conjure another" : "Conjure an NPC"),
  busyLabel: "Conjuring…",
  // Drawn from a pool warmed in the background, so this is a fetch, not a
  // generation — unless the pool is cold, which is the case worth naming.
  busyHint: "instant from the warm pool; a few seconds if it has run dry",
  mode: "draw",
  inputs: [],
  emptyDrawMessage: "No NPC available yet — try again in a moment.",
  renderResult: (output, { campaignId }) => (
    <InstantNpcResult item={output} campaignId={campaignId} />
  ),
};

// ── npc_voice ─────────────────────────────────────────────────────────────────

export const npcVoiceConfig = {
  toolId: "npc_voice",
  title: "NPC Voice Cues",
  description:
    "Generate quick voice & mannerism cues for an existing NPC so you can drop into character at the table.",
  generateLabel: "Generate cues",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [
    {
      name: "entry",
      label: "NPC",
      control: "lorePicker",
      multiple: false,
      entryType: "npc",
    },
  ],
  canGenerate: (values) => Boolean(values.entry),
  buildParams: (values) => ({ entry_id: values.entry.id }),
  renderResult: (output, { campaignId, values }) => {
    const entryTitle = values.entry?.title || "";
    const appendTarget = values.entry
      ? { entryId: values.entry.id, title: values.entry.title }
      : null;
    const formattedCues = (output.cues || []).map((c) => `- ${c}`).join("\n");
    return (
      <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
        <ul className="list-disc list-inside space-y-1">
          {output.cues.map((cue, idx) => (
            <li key={idx} className="text-sm text-gray-700 dark:text-gray-300">
              {cue}
            </li>
          ))}
        </ul>
        <WorkbenchResultActions
          campaignId={campaignId}
          text={formattedCues}
          defaultTitle={`${entryTitle} — voice & mannerisms`}
          defaultEntryType="npc"
          appendTarget={appendTarget}
        />
      </div>
    );
  },
};

// ── series_titles ─────────────────────────────────────────────────────────────

const SERIES_UPCOMING_STATUSES = ["proposed", "confirmed", "in_progress"];

function seriesOccurrenceLabel(s, ctx) {
  const title = sessionPickerLabel(s, ctx?.timeZone);
  return s.series_occurrence_date ? `${title} — ${s.series_occurrence_date}` : title;
}

function SeriesSuggestionsResult({ suggestions, sessionId }) {
  const [rowBusy, setRowBusy] = useState(null); // `use:${idx}` | null
  const [confirmation, setConfirmation] = useState(null);
  const [error, setError] = useState(null);

  const handleUse = async (suggestion, idx) => {
    setRowBusy(`use:${idx}`);
    setConfirmation(null);
    setError(null);
    try {
      await updateSession(sessionId, {
        title: suggestion.title,
        description: suggestion.description,
      });
      setConfirmation(`Titled this session ${suggestion.title}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setRowBusy(null);
    }
  };

  if (suggestions.length === 0) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-600">
        No suggestions yet — needs a previous summarised session. Enter a
        title manually below.
      </p>
    );
  }

  return (
    <div className="space-y-2">
      {suggestions.map((s, idx) => (
        <div
          key={idx}
          className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
        >
          <div>
            <p className="text-sm font-semibold text-gray-900 dark:text-white">{s.title}</p>
            {s.description && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{s.description}</p>
            )}
          </div>
          <div className="flex justify-end">
            <button
              type="button"
              onClick={() => handleUse(s, idx)}
              disabled={rowBusy !== null}
              className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
            >
              {rowBusy === `use:${idx}` ? "Saving…" : "Use this title"}
            </button>
          </div>
        </div>
      ))}
      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}
      {confirmation && (
        <p className="rounded-lg bg-emerald-900/30 border border-emerald-800 px-3 py-2 text-xs text-emerald-300">
          {confirmation}
        </p>
      )}
    </div>
  );
}

function SeriesManualForm({ sessionId }) {
  const [manualTitle, setManualTitle] = useState("");
  const [manualDescription, setManualDescription] = useState("");
  const [manualError, setManualError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirmation, setConfirmation] = useState(null);

  const handleSave = async () => {
    setManualError(null);
    setConfirmation(null);
    if (!manualTitle.trim()) {
      setManualError("Give the session a title.");
      return;
    }
    setBusy(true);
    try {
      await updateSession(sessionId, {
        title: manualTitle,
        description: manualDescription,
      });
      setConfirmation(`Titled this session ${manualTitle}.`);
    } catch (err) {
      setManualError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2 pt-2 border-t border-gray-200 dark:border-gray-800">
      <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
        Manual title
        <input
          aria-label="Manual title"
          value={manualTitle}
          onChange={(e) => setManualTitle(e.target.value)}
          placeholder="Session title"
          className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
        Manual description
        <textarea
          aria-label="Manual description"
          rows={2}
          value={manualDescription}
          onChange={(e) => setManualDescription(e.target.value)}
          placeholder="Optional description"
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
        />
      </label>
      {manualError && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {manualError}
        </p>
      )}
      <div className="flex justify-end">
        <button
          type="button"
          onClick={handleSave}
          disabled={busy}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {busy ? "Saving…" : "Save title"}
        </button>
      </div>
      {confirmation && (
        <p className="rounded-lg bg-emerald-900/30 border border-emerald-800 px-3 py-2 text-xs text-emerald-300">
          {confirmation}
        </p>
      )}
    </div>
  );
}

export const seriesTitlesConfig = {
  toolId: "series_titles",
  title: "Series Title Suggestions",
  description:
    "Title the next occurrence of a recurring session from what just happened last time.",
  generateLabel: "Suggest titles",
  busyLabel: "Suggesting…",
  mode: "sync",
  inputs: [
    {
      name: "session_id",
      label: "Occurrence",
      control: "sessionSelect",
      autoSelectFirst: true,
      clearsResultOnChange: true,
      filter: (sessions) =>
        sessions.filter((s) => s.series_id && SERIES_UPCOMING_STATUSES.includes(s.status)),
      optionLabel: seriesOccurrenceLabel,
    },
  ],
  emptyState: (ctx) => {
    const upcoming = (ctx.sessions || []).filter(
      (s) => s.series_id && SERIES_UPCOMING_STATUSES.includes(s.status),
    );
    return upcoming.length === 0 ? "No upcoming recurring-series sessions to title." : null;
  },
  buildParams: (values) => ({ session_id: values.session_id }),
  restore: {
    toValues: (p, ctx) =>
      (ctx.sessions || []).some(
        (s) =>
          s.id === p.session_id &&
          s.series_id &&
          SERIES_UPCOMING_STATUSES.includes(s.status),
      )
        ? { session_id: p.session_id }
        : null,
    matches: (p, values) => Boolean(p.session_id) && p.session_id === values.session_id,
  },
  // NOTE: unlike the bespoke SeriesTitleSuggester, which shared one
  // confirmation banner between "Use this title" and the manual form (they
  // were one component), renderResult and renderFooter are two independent
  // JSX subtrees here — so each gets its own local confirmation/error
  // display. See the report for details.
  renderResult: (output, { values }) => (
    <SeriesSuggestionsResult
      suggestions={output?.suggestions ?? []}
      sessionId={values.session_id}
    />
  ),
  renderFooter: ({ values }) => <SeriesManualForm sessionId={values.session_id} />,
};

// ── arc_suggester ─────────────────────────────────────────────────────────────

const ARC_SUGGESTER_MIN_COUNT = 1;
const ARC_SUGGESTER_MAX_COUNT = 6;
const ARC_SUGGESTER_DEFAULT_COUNT = 3;

function ArcSuggestionsResult({ output, campaignId }) {
  const [rowBusy, setRowBusy] = useState(null); // idx | null
  const [rowStatus, setRowStatus] = useState({}); // idx -> { kind, msg }

  const handleAccept = async (arc, idx) => {
    setRowBusy(idx);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await createArc(campaignId, {
        title: arc.title,
        status: "planned",
        notes: [arc.premise, (arc.hooks || []).map((h) => `- ${h}`).join("\n")]
          .filter(Boolean)
          .join("\n\n"),
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: "Added to the Arc Board." },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  return (
    <div className="space-y-2">
      {(output.arcs || []).map((arc, idx) => {
        const status = rowStatus[idx];
        return (
          <div
            key={idx}
            className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
          >
            <p className="text-sm font-semibold text-gray-900 dark:text-white">
              {arc.title}
            </p>
            {arc.premise && (
              <p className="text-sm text-gray-700 dark:text-gray-300">{arc.premise}</p>
            )}
            {arc.hooks?.length > 0 && (
              <ul className="list-disc list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
                {arc.hooks.map((hook, hookIdx) => (
                  <li key={hookIdx}>{hook}</li>
                ))}
              </ul>
            )}
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => handleAccept(arc, idx)}
                disabled={rowBusy !== null}
                className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
              >
                {rowBusy === idx ? "Adding…" : "Accept"}
              </button>
            </div>
            {status && (
              <p
                className={`text-xs ${
                  status.kind === "ok" ? "text-emerald-400" : "text-red-400"
                }`}
              >
                {status.msg}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

export const arcSuggesterConfig = {
  toolId: "arc_suggester",
  title: "Story-Arc Suggester",
  description:
    "Propose candidate story arcs grounded in recent sessions, existing arcs, open plot threads, and the campaign wiki.",
  generateLabel: "Suggest arcs",
  busyLabel: "Suggesting…",
  busyHint: "usually under a minute on a warm model",
  mode: "async",
  inputs: [
    {
      name: "count",
      label: "Count",
      control: "number",
      default: ARC_SUGGESTER_DEFAULT_COUNT,
      min: ARC_SUGGESTER_MIN_COUNT,
      max: ARC_SUGGESTER_MAX_COUNT,
    },
  ],
  buildParams: (values) => ({ count: Number(values.count) }),
  restore: {
    toValues: (p) => ({ count: p.count ?? ARC_SUGGESTER_DEFAULT_COUNT }),
  },
  renderResult: (output, { campaignId }) => (
    <ArcSuggestionsResult output={output} campaignId={campaignId} />
  ),
};

// ── registry ──────────────────────────────────────────────────────────────────

export const WORKBENCH_TOOL_CONFIGS = {
  description: descriptionConfig,
  rumor: rumorConfig,
  random_table: randomTableConfig,
  loot_parcel: lootParcelConfig,
  session_prep: sessionPrepConfig,
  instant_npc: instantNpcConfig,
  npc_voice: npcVoiceConfig,
  series_titles: seriesTitlesConfig,
  arc_suggester: arcSuggesterConfig,
};
