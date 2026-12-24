/**
 * Improv (D44, IS-340): the four tools a GM reaches for when the table goes
 * somewhere the sheet did not — Read-aloud, Random table, Loot and Rumours.
 * "At the table" was the old name, and Table mode is a mode of the app too.
 *
 * Each has one required field, and saying so is the field's job: the error
 * is beside it, it is `aria-invalid`, and nothing is sent (PR-119, PR-124,
 * PR-131). What they make goes where every tool's result goes (the row in
 * `ResultActions`), plus what is theirs alone: a loot item saved as an item or
 * added to the ledger, and a rumour as a plot thread.
 */

import { useState } from "react";
import { Button, CopyButton } from "../../../ui/index.js";
import { createLoreEntry } from "../../../api/campaigns.js";
import { createLoot } from "../../../api/loot.js";
import { createQuestPage } from "../../../api/planning.js";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { RunState, SelectField, TextField, ToolChips } from "./bits.jsx";
import { Done, KeepIt, ResultActions } from "./ResultActions.jsx";
import { keepWords, usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

export const IMPROV_TOOLS = [
  { id: "description", label: "Read-aloud" },
  { id: "random_table", label: "Random table" },
  { id: "loot_parcel", label: "Loot" },
  { id: "rumor", label: "Rumors" },
];

const TONES = [
  { value: "", label: "Any tone" },
  { value: "ominous", label: "Ominous" },
  { value: "mysterious", label: "Mysterious" },
  { value: "heroic", label: "Heroic" },
  { value: "grim horror", label: "Grim" },
  { value: "melancholy", label: "Melancholy" },
  { value: "whimsical", label: "Whimsical" },
  { value: "tense", label: "Tense" },
  { value: "comedic", label: "Comedic" },
];
const DICE = [6, 12, 20].map((n) => ({ value: String(n), label: `d${n}` }));

function Go({ run, label, onGo }) {
  return (
    <div className="drawer__acts">
      <Button size="sm" variant="primary" busy={run.status === "busy"} onClick={onGo}>
        {label}
      </Button>
    </div>
  );
}

/* ── Read-aloud (PR-115 to PR-122) ─────────────────────────────────────── */

function ReadAloud({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const p = initialRun?.params ?? {};
  const [subject, setSubject] = useState(p.subject ?? "");
  const [entry, setEntry] = useState(null);
  const [tone, setTone] = useState(p.tone ?? "");
  const [error, setError] = useState(null);
  // What the result on screen was made from. The fields above can have moved on
  // since (#1752), and its name and "Append to…" must not follow them.
  const [madeFrom, setMadeFrom] = useState({ subject: p.subject ?? "", entry: null });
  const run = useToolRun({ campaignId, sessionId, toolId: "description", initialRun });

  const go = () => {
    if (!subject.trim() && !entry) {
      setError("Say what to describe, or pick an article.");
      return;
    }
    setError(null);
    setMadeFrom({ subject: subject.trim(), entry });
    run.go({
      ...(subject.trim() ? { subject: subject.trim() } : {}),
      ...(entry ? { entry_id: entry.id } : {}),
      ...(tone ? { tone } : {}),
    });
  };
  const o = run.output ?? {};
  const text = [o.one_liner, o.paragraph].filter(Boolean).join("\n\n");
  const what = madeFrom.subject || madeFrom.entry?.title || "Read-aloud";
  return (
    <>
      <TextField label="What to describe" value={subject} onChange={setSubject} error={error} placeholder="the assay yard at dusk" />
      <ArticlePicker campaignId={campaignId} label="or pick an article" value={entry} onChange={setEntry} />
      <SelectField label="Tone" value={tone} onChange={setTone} options={TONES} />
      <Go run={run} label="Write it" onGo={go} />
      <RunState run={run} onRetry={go} />
      {run.status === "done" && (
        <>
          <div className="drawer__res">
            {o.one_liner && (
              <p>
                <i>{o.one_liner}</i>
              </p>
            )}
            {o.paragraph && <p>{o.paragraph}</p>}
          </div>
          <ResultActions
            runId={run.runId}
            what={what}
            text={text}
            title={what}
            append={madeFrom.entry ? { entryId: madeFrom.entry.id, title: madeFrom.entry.title } : null}
          />
        </>
      )}
    </>
  );
}

/* ── Random table (PR-123 to PR-129) ───────────────────────────────────── */

function RandomTable({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const p = initialRun?.params ?? {};
  const [prompt, setPrompt] = useState(p.prompt ?? "");
  const [die, setDie] = useState(String(p.die_size ?? 6));
  const [entries, setEntries] = useState([]);
  const [error, setError] = useState(null);
  const [madeFrom, setMadeFrom] = useState(p.prompt ?? "");
  const run = useToolRun({ campaignId, sessionId, toolId: "random_table", initialRun });

  const go = () => {
    if (!prompt.trim()) {
      setError("Say what the table is of.");
      return;
    }
    setError(null);
    setMadeFrom(prompt.trim());
    run.go({
      prompt: prompt.trim(),
      die_size: Number(die),
      ...(entries.length ? { entry_ids: entries.map((e) => e.id) } : {}),
    });
  };
  const rows = run.output?.entries ?? [];
  const text = rows.map((e) => `${e.roll}. ${e.text}`).join("\n");
  const what = madeFrom || "Random table";
  return (
    <>
      <TextField label="A table of" value={prompt} onChange={setPrompt} error={error} placeholder="what the surveyors want" />
      <SelectField label="Die" value={die} onChange={setDie} options={DICE} />
      <ArticlePicker campaignId={campaignId} label="Grounded in" value={entries} onChange={setEntries} multiple />
      <Go run={run} label="Roll it up" onGo={go} />
      <RunState run={run} onRetry={go} />
      {run.status === "done" && (
        <>
          <div className="drawer__res">
            <table className="tbl">
              <thead>
                <tr>
                  <th scope="col">d{run.output?.die_size ?? die}</th>
                  <th scope="col">{what}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((e) => (
                  <tr key={e.roll}>
                    <td>{e.roll}</td>
                    <td>{e.text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ResultActions runId={run.runId} what={what} text={text} title={what} kind="document" />
        </>
      )}
    </>
  );
}

/* ── Loot (PR-130 to PR-136) ───────────────────────────────────────────── */

function LootItem({ item }) {
  const { campaignId } = usePrepTools();
  const [state, setState] = useState({});
  const act = async (what, fn) => {
    setState((s) => ({ ...s, [what]: "busy" }));
    try {
      await fn();
      setState((s) => ({ ...s, [what]: "done" }));
    } catch {
      setState((s) => ({ ...s, [what]: "failed" }));
    }
  };
  const value = [item.qty && item.qty > 1 ? `×${item.qty}` : null, item.est_value ? `${item.est_value} ${item.currency ?? ""}`.trim() : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <li>
      <b>{item.name}</b>
      {value && <span className="drawer__sub">{value}</span>}
      {item.notes && <span className="drawer__sub">{item.notes}</span>}
      <span className="drawer__acts">
        {state.item === "done" ? (
          <Done>Saved as an item</Done>
        ) : (
          <button
            type="button"
            className="linkish linkish--block"
            disabled={state.item === "busy"}
            onClick={() =>
              act("item", () =>
                createLoreEntry(campaignId, {
                  entry_type: "artifact",
                  title: item.name,
                  body: [item.notes, item.est_value ? `Worth about ${item.est_value} ${item.currency ?? ""}`.trim() : null]
                    .filter(Boolean)
                    .join("\n\n"),
                }),
              )
            }
          >
            {state.item === "failed" ? "Not saved. Try again" : "Save as an item"}
          </button>
        )}
        {state.ledger === "done" ? (
          <Done>In the ledger</Done>
        ) : (
          <button
            type="button"
            className="linkish linkish--block"
            disabled={state.ledger === "busy"}
            onClick={() =>
              act("ledger", () =>
                createLoot(campaignId, {
                  name: item.name,
                  qty: item.qty,
                  est_value: item.est_value,
                  currency: item.currency,
                  notes: item.notes,
                }),
              )
            }
          >
            {state.ledger === "failed" ? "Not added. Try again" : "Add to the ledger"}
          </button>
        )}
      </span>
    </li>
  );
}

function Loot({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const p = initialRun?.params ?? {};
  const [source, setSource] = useState(p.source ?? "");
  const [party, setParty] = useState(p.party_level ?? "");
  const [error, setError] = useState(null);
  const [madeFrom, setMadeFrom] = useState(p.source ?? "");
  const run = useToolRun({ campaignId, sessionId, toolId: "loot_parcel", initialRun });

  const go = () => {
    if (!source.trim()) {
      setError("Say what it was found on or in.");
      return;
    }
    setError(null);
    setMadeFrom(source.trim());
    run.go({ source: source.trim(), ...(party.trim() ? { party_level: party.trim() } : {}) });
  };
  const items = run.output?.items ?? [];
  const text = [run.output?.flavor, ...items.map((i) => `${i.name}${i.est_value ? ` — ${i.est_value} ${i.currency ?? ""}` : ""}`)]
    .filter(Boolean)
    .join("\n");
  return (
    <>
      <TextField label="Found on or in" value={source} onChange={setSource} error={error} placeholder="the camp in the Halls" />
      <TextField label="Party level and size" value={party} onChange={setParty} placeholder="level 6, 5 of them" />
      <Go run={run} label="Fill it" onGo={go} />
      <RunState run={run} onRetry={go} />
      {run.status === "done" && (
        <>
          <div className="drawer__res">
            {run.output?.flavor && (
              <p>
                <i>{run.output.flavor}</i>
              </p>
            )}
            <ul className="drawer__rows">
              {items.map((item, i) => (
                <LootItem key={`${item.name}-${i}`} item={item} />
              ))}
            </ul>
          </div>
          <ResultActions runId={run.runId} what={madeFrom || "Loot"} text={text} wiki={false} />
        </>
      )}
    </>
  );
}

/* ── Rumours (PR-081 to PR-087) ────────────────────────────────────────── */

const TRUTH = { true: "True", distorted: "Distorted", false: "False" };

function Rumour({ rumour }) {
  const ctx = usePrepTools();
  const { campaignId, insert } = ctx;
  const words = keepWords(ctx);
  const [state, setState] = useState({});
  const act = async (what, fn) => {
    setState((s) => ({ ...s, [what]: "busy" }));
    try {
      await fn();
      setState((s) => ({ ...s, [what]: "done" }));
    } catch {
      setState((s) => ({ ...s, [what]: "failed" }));
    }
  };
  const truth = TRUTH[rumour.truth] ? rumour.truth : "distorted";
  return (
    <li>
      <span>
        <span className={`truth truth--${truth}`}>{TRUTH[truth]}</span> {rumour.text}
      </span>
      <span className="drawer__acts">
        {state.insert === "done" ? (
          <Done>{words.done}</Done>
        ) : (
          <button
            type="button"
            className="linkish linkish--block"
            disabled={state.insert === "busy"}
            onClick={() =>
              act("insert", () => insert({ kind: "note", title: `Rumour (${TRUTH[truth].toLowerCase()})`, text: rumour.text }))
            }
          >
            {state.insert === "failed" ? "Not kept. Try again" : words.short}
          </button>
        )}
        {state.thread === "done" ? (
          <Done>A plot thread</Done>
        ) : (
          <button
            type="button"
            className="linkish linkish--block"
            disabled={state.thread === "busy"}
            onClick={() =>
              act("thread", () =>
                createQuestPage(campaignId, {
                  title: rumour.text.length > 120 ? `${rumour.text.slice(0, 117).trimEnd()}...` : rumour.text,
                  notes: `Rumour (${rumour.truth}): ${rumour.text}`,
                  status: "rumored",
                  audience_kind: "gm",
                }),
              )
            }
          >
            {state.thread === "failed" ? "Not added. Try again" : "As a plot thread"}
          </button>
        )}
        <CopyButton text={rumour.text} linkish refused="Could not copy" />
      </span>
    </li>
  );
}

function Rumours({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const p = initialRun?.params ?? {};
  const [count, setCount] = useState(String(p.count ?? 4));
  const [entries, setEntries] = useState([]);
  const run = useToolRun({ campaignId, sessionId, toolId: "rumor", initialRun });
  const go = () => {
    const n = Math.min(12, Math.max(1, Number(count) || 4));
    run.go({ count: n, ...(entries.length ? { entry_ids: entries.map((e) => e.id) } : {}) });
  };
  const rumours = run.output?.rumors ?? [];
  return (
    <>
      <TextField label="How many" type="number" min={1} max={12} value={count} onChange={setCount} className="field tfield--num" />
      <ArticlePicker campaignId={campaignId} label="About" value={entries} onChange={setEntries} multiple />
      <Go run={run} label="Start them" onGo={go} />
      <RunState run={run} onRetry={go} />
      {run.status === "done" && (
        <>
          <ul className="drawer__rows">
            {rumours.map((r, i) => (
              <Rumour key={i} rumour={r} />
            ))}
          </ul>
          <div className="drawer__acts">
            <KeepIt runId={run.runId} what={`${rumours.length} rumours`} all shelfLabel="Add all to shelf" />
          </div>
        </>
      )}
    </>
  );
}

const TOOLS = { description: ReadAloud, random_table: RandomTable, loot_parcel: Loot, rumor: Rumours };

export function ImprovDrawer({ tool, onTool, reopen }) {
  const Tool = TOOLS[tool] ?? ReadAloud;
  const run = reopen?.tool_id === tool ? reopen : null;
  return (
    <>
      <ToolChips label="Improv tools" tools={IMPROV_TOOLS} value={tool} onChange={onTool} />
      <Tool key={`${tool}:${run?.id ?? "new"}`} initialRun={run} />
    </>
  );
}
