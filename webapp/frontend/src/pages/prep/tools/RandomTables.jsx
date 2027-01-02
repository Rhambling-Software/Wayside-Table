/**
 * Random tables (PR-123 to PR-129, #1858): pick a table and roll it here. Some
 * come with Wayside Table; a GM can add their own, for the campaign's GMs. AI,
 * where it is on, only fills in a table of the GM's own.
 *
 * A table isn't a run until it is kept, so looking through them leaves nothing
 * in History.
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Button } from "../../../ui/index.js";
import { deleteTable, fetchTables, keepTable, saveTable } from "../../../api/prepLists.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { FieldRow, RunState, SelectField, TextField } from "./bits.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { ResultActions } from "./ResultActions.jsx";
import { useToolRun } from "./useToolRun.js";

const COUNTS = [6, 12, 20].map((n) => ({ value: String(n), label: String(n) }));
const linesOf = (text) =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
const count = (n) => `${n} ${n === 1 ? "result" : "results"}`;

/** Results written by AI, added under what is there. */
function FillWithAi({ name, onNeedsName, onLines }) {
  const { campaignId, sessionId } = usePrepTools();
  const [die, setDie] = useState("6");
  const [pages, setPages] = useState([]);
  const run = useToolRun({ campaignId, sessionId, toolId: "random_table" });
  const go = async () => {
    if (!name.trim()) {
      onNeedsName();
      return;
    }
    const output = await run.go({
      prompt: name.trim(),
      die_size: Number(die),
      ...(pages.length ? { entry_ids: pages.map((e) => e.id) } : {}),
    });
    const lines = (output?.entries ?? []).map((e) => e.text).filter(Boolean);
    if (lines.length) onLines(lines);
  };
  return (
    <div className="drawer__res">
      <SelectField label="How many results" value={die} onChange={setDie} options={COUNTS} />
      <ArticlePicker campaignId={campaignId} label="Based on" value={pages} onChange={setPages} multiple />
      <div className="drawer__acts">
        <Button size="sm" busy={run.status === "busy"} onClick={go}>
          Write results
        </Button>
      </div>
      <RunState run={run} onRetry={go} />
    </div>
  );
}

function TableForm({ table, ai, onSaved, onCancel }) {
  const { campaignId } = usePrepTools();
  const [name, setName] = useState(table?.name ?? "");
  const [text, setText] = useState((table?.results ?? []).join("\n"));
  const [withAi, setWithAi] = useState(false);
  const [error, setError] = useState({});
  const [busy, setBusy] = useState(false);
  const results = linesOf(text);

  const save = async (e) => {
    e.preventDefault();
    if (!name.trim()) return setError({ name: "Name the table." });
    if (!results.length) return setError({ results: "Add at least 1 result." });
    setError({});
    setBusy(true);
    try {
      onSaved(await saveTable(campaignId, { id: table?.id ?? null, name: name.trim(), results }));
    } catch (err) {
      setError({ save: err?.message || "Wayside Table couldn’t save the table. Try again." });
      setBusy(false);
    }
  };
  return (
    <form className="tform" onSubmit={save} noValidate>
      <h3 className="tform__h">{table?.id ? "Edit table" : "New table"}</h3>
      <TextField label="Name" value={name} onChange={setName} error={error.name} maxLength={120} />
      <FieldRow label="Results, 1 on each line" error={error.results}>
        {(a) => <textarea className="field" rows={6} value={text} onChange={(e) => setText(e.target.value)} {...a} />}
      </FieldRow>
      <p className="drawer__sub">{count(results.length)}</p>
      {withAi && (
        <FillWithAi
          name={name}
          onNeedsName={() => setError({ name: "Name the table first. The AI writes results to fit its name." })}
          onLines={(lines) => setText((t) => [...linesOf(t), ...lines].join("\n"))}
        />
      )}
      {error.save && (
        <p className="tfield__err" role="alert">
          {error.save}
        </p>
      )}
      <div className="drawer__acts">
        <Button type="submit" size="sm" variant="primary" busy={busy}>
          Save table
        </Button>
        {ai.on && !withAi && (
          <Button size="sm" variant="ghost" disabled={Boolean(ai.writing)} onClick={() => setWithAi(true)}>
            Write one with AI
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** Delete, asked once more: there is no undo. */
function DeleteTable({ table, onDeleted }) {
  const { campaignId } = usePrepTools();
  const [step, setStep] = useState("idle");
  const [error, setError] = useState(null);
  if (step === "idle") {
    return (
      <Button size="sm" variant="ghost" onClick={() => setStep("ask")}>
        Delete table
      </Button>
    );
  }
  const go = async () => {
    setStep("busy");
    setError(null);
    try {
      await deleteTable(campaignId, table.id);
      onDeleted();
    } catch (e) {
      setError(e?.message || "Wayside Table couldn’t delete the table. Try again.");
      setStep("ask");
    }
  };
  return (
    <div className="drawer__res" role="group" aria-label={`Delete ${table.name}`}>
      <p>Delete “{table.name}”? It can’t be restored.</p>
      {error && (
        <p className="tfield__err" role="alert">
          {error}
        </p>
      )}
      <div className="drawer__acts">
        <Button size="sm" variant="danger" busy={step === "busy"} onClick={go}>
          Delete table
        </Button>
        <Button size="sm" variant="ghost" autoFocus onClick={() => setStep("idle")}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** A table from History, as one of these. */
function fromRun(run) {
  const entries = run?.output?.entries;
  if (!Array.isArray(entries)) return null;
  return { id: `run:${run.id}`, runId: run.id, name: run.params?.prompt || "Random table", results: entries.map((e) => e.text) };
}

export function RandomTable({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const [opened] = useState(() => fromRun(initialRun));
  const [list, setList] = useState({ status: "loading", own: [], written: [] });
  const [tries, setTries] = useState(0);
  const [picked, setPicked] = useState(opened?.id ?? null);
  const [rolled, setRolled] = useState(null);
  const [form, setForm] = useState(null); // null, or { table }
  const kept = useRef({});

  useEffect(() => {
    let gone = false;
    fetchTables(campaignId)
      .then((r) => !gone && setList({ status: "ready", own: r.own, written: r.written }))
      .catch(() => !gone && setList({ status: "failed", own: [], written: [] }));
    return () => {
      gone = true;
    };
  }, [campaignId, tries]);

  if (form) {
    return (
      <TableForm
        table={form.table}
        ai={ai}
        onCancel={() => setForm(null)}
        onSaved={(saved) => {
          delete kept.current[saved.id];
          setList((l) => ({
            ...l,
            own: [...l.own.filter((t) => t.id !== saved.id), saved].sort((a, b) => a.name.localeCompare(b.name)),
          }));
          setPicked(saved.id);
          setRolled(null);
          setForm(null);
        }}
      />
    );
  }
  if (list.status === "failed" && !opened) {
    return (
      <Banner
        kind="warn"
        title="Wayside Table couldn’t load the tables"
        actions={
          <Button size="sm" onClick={() => setTries((n) => n + 1)}>
            Try again
          </Button>
        }
      />
    );
  }
  const all = [...(opened ? [opened] : []), ...list.own, ...list.written];
  const table = all.find((t) => t.id === picked) ?? all[0];
  if (!table) return null;
  const own = list.own.some((t) => t.id === table.id);

  const makeRun = async () => {
    kept.current[table.id] ??= (await keepTable(campaignId, table.id, sessionId)).id;
    return kept.current[table.id];
  };
  const roll = () => setRolled((r) => ({ at: Math.floor(Math.random() * table.results.length), n: (r?.n ?? 0) + 1 }));
  const options = (rows) =>
    rows.map((t) => (
      <option key={t.id} value={t.id}>
        {t.name}
      </option>
    ));
  return (
    <>
      <FieldRow label="Table">
        {(a) => (
          <select
            className="field"
            value={table.id}
            onChange={(e) => {
              setPicked(e.target.value);
              setRolled(null);
            }}
            {...a}
          >
            {opened && <optgroup label="From History">{options([opened])}</optgroup>}
            {list.own.length > 0 && <optgroup label="This campaign’s tables">{options(list.own)}</optgroup>}
            <optgroup label="Wayside Table’s tables">{options(list.written)}</optgroup>
          </select>
        )}
      </FieldRow>
      <ol className="roll">
        {table.results.map((r, i) => (
          <li key={i} className={rolled?.at === i ? "is-on" : undefined}>
            <b>{i + 1}</b>
            <span>{r}</span>
          </li>
        ))}
      </ol>
      <p className="roll__said" role="status" key={rolled?.n ?? 0}>
        {rolled && (
          <>
            <b>Rolled {rolled.at + 1}:</b> {table.results[rolled.at]}
          </>
        )}
      </p>
      <div className="drawer__acts">
        <Button size="sm" variant="primary" onClick={roll}>
          Roll
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setForm({ table: null })}>
          New table
        </Button>
        {own && (
          <Button size="sm" variant="ghost" onClick={() => setForm({ table })}>
            Edit table
          </Button>
        )}
        {own && (
          <DeleteTable
            key={table.id}
            table={table}
            onDeleted={() => {
              setList((l) => ({ ...l, own: l.own.filter((t) => t.id !== table.id) }));
              setPicked(null);
              setRolled(null);
            }}
          />
        )}
        {table.runId && (
          <Button size="sm" variant="ghost" onClick={() => setForm({ table: { name: table.name, results: table.results } })}>
            Save as a table
          </Button>
        )}
      </div>
      <ResultActions
        key={`${table.id}:${table.results.length}`}
        runId={table.runId ?? null}
        makeRun={table.runId ? null : makeRun}
        what={table.name}
        text={table.results.map((r, i) => `${i + 1}. ${r}`).join("\n")}
        title={table.name}
        kind="document"
      />
    </>
  );
}
