/**
 * The Story arcs and Quests drawers (IS-345): windows onto what is open, not
 * the editors. Editing the arcs lives with the arcs, and managing quests with
 * the quest log (lane 8's WIKI-13); each drawer links there.
 *
 * Story arcs also holds Suggest the next beat (P5) and the arc suggester
 * (PR-047, PR-055 to PR-059): suggestions to Accept one at a time, or all of
 * them to the shelf. Quests has a quick add.
 */

import { useEffect, useState } from "react";
import { Button } from "../../../ui/index.js";
import { createArc, createThread, fetchArcs, fetchThreads } from "../../../api/planning.js";
import { NextBeat } from "./NextBeat.jsx";
import { RunState, TextField } from "./bits.jsx";
import { Done, KeepIt } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

const list = (d) => (Array.isArray(d) ? d : Array.isArray(d?.items) ? d.items : []);
const ARC_WORDS = { planned: "Planned", active: "Active", concluded: "Concluded" };
const QUEST_WORDS = { rumored: "Rumoured", active: "Active" };

/** The open arcs, for the drawer and its count ("2 open"). */
export function useOpen(campaignId, what) {
  const [rows, setRows] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const read = what === "arcs" ? fetchArcs : fetchThreads;
    read(campaignId)
      .then((d) =>
        setRows(
          list(d).filter((r) => (what === "arcs" ? r.status !== "concluded" : r.status === "rumored" || r.status === "active")),
        ),
      )
      .catch(() => setRows([]));
  }, [campaignId, what, tick]);
  return { rows, reload: () => setTick((n) => n + 1) };
}

function Suggestion({ arc }) {
  const { campaignId } = usePrepTools();
  const [state, setState] = useState("idle");
  const accept = async () => {
    setState("busy");
    try {
      await createArc(campaignId, {
        title: arc.title,
        status: "planned",
        notes: [arc.premise, (arc.hooks || []).map((h) => `- ${h}`).join("\n")].filter(Boolean).join("\n\n"),
      });
      setState("done");
    } catch {
      setState("failed");
    }
  };
  return (
    <li>
      <b>{arc.title}</b>
      {arc.premise && <span className="drawer__sub">{arc.premise}</span>}
      {arc.hooks?.length > 0 && <span className="drawer__sub">Hooks: {arc.hooks.join(" · ")}</span>}
      <span className="drawer__acts">
        {state === "done" ? (
          <Done>An arc, planned</Done>
        ) : (
          <Button size="sm" busy={state === "busy"} onClick={accept}>
            {state === "failed" ? "Not added. Try again" : "Accept"}
          </Button>
        )}
      </span>
    </li>
  );
}

function ArcSuggester({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const [count, setCount] = useState(String(initialRun?.params?.count ?? 3));
  const run = useToolRun({ campaignId, sessionId, toolId: "arc_suggester", initialRun });
  const go = () => run.go({ count: Math.min(6, Math.max(1, Number(count) || 3)) });
  const arcs = run.output?.arcs ?? [];
  return (
    <>
      <span className="row-wrap tsuggest">
        <TextField label="How many" type="number" min={1} max={6} value={count} onChange={setCount} className="field tfield--num" />
        <Button size="sm" variant={arcs.length ? "default" : "primary"} busy={run.status === "busy"} onClick={go}>
          Suggest new arcs
        </Button>
      </span>
      <RunState run={run} onRetry={go} usually="usually under a minute" busyWords="Suggesting…" />
      {run.status === "done" && (
        <>
          <ul className="drawer__rows">
            {arcs.map((a, i) => (
              <Suggestion key={`${a.title}-${i}`} arc={a} />
            ))}
          </ul>
          <div className="drawer__acts">
            <KeepIt runId={run.runId} what={`${arcs.length} suggested arcs`} shelfLabel="Add all to shelf" />
          </div>
        </>
      )}
    </>
  );
}

export function ArcsDrawer({ open, reopen, onBeat }) {
  const { campaignId, routed } = usePrepTools();
  const run = reopen?.tool_id === "arc_suggester" ? reopen : null;
  return (
    <>
      {open.rows == null ? (
        <p className="muted">Loading the arcs…</p>
      ) : open.rows.length ? (
        <ul className="drawer__rows">
          {open.rows.map((a) => (
            <li key={a.id}>
              <b>{a.title}</b>
              <span className="drawer__sub">{ARC_WORDS[a.status] ?? a.status}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No arcs are open.</p>
      )}
      <NextBeat compact onAdd={onBeat} />
      <ArcSuggester key={run?.id ?? "new"} initialRun={run} />
      <a className="linkish drawer__foot" {...routed(`/campaigns/${campaignId}/planning?tool=arcs`)}>
        Edit the arcs
      </a>
    </>
  );
}

export function QuestsDrawer({ open }) {
  const { campaignId, routed } = usePrepTools();
  const [title, setTitle] = useState("");
  const [state, setState] = useState({ busy: false, error: null });
  const add = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setState({ busy: false, error: "Name the quest." });
      return;
    }
    setState({ busy: true, error: null });
    try {
      await createThread(campaignId, { title: title.trim(), status: "active", player_visible: false });
      setTitle("");
      setState({ busy: false, error: null });
      open.reload();
    } catch (err) {
      setState({ busy: false, error: err?.message || "It was not added. Try again." });
    }
  };
  return (
    <>
      {open.rows == null ? (
        <p className="muted">Loading the quests…</p>
      ) : open.rows.length ? (
        <ul className="drawer__rows">
          {open.rows.map((q) => (
            <li key={q.id}>
              <b>{q.title}</b>
              <span className="drawer__sub">{QUEST_WORDS[q.status] ?? q.status}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No quests are open.</p>
      )}
      <form className="row-wrap tquick" onSubmit={add}>
        <input
          className="field"
          aria-label="A new quest"
          placeholder="A new quest"
          value={title}
          aria-invalid={state.error ? true : undefined}
          onChange={(e) => setTitle(e.target.value)}
        />
        <Button type="submit" size="sm" busy={state.busy}>
          Add
        </Button>
      </form>
      {state.error && (
        <p className="tfield__err" role="alert">
          {state.error}
        </p>
      )}
      <a className="linkish drawer__foot" {...routed(`/campaigns/${campaignId}/manage`)}>
        The quest log
      </a>
    </>
  );
}
