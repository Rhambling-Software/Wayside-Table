/**
 * The Story arcs and Quests drawers (IS-345): windows onto what is open, not
 * the editors. Editing the arcs lives with the arcs, and managing quests with
 * the quest log (lane 8's WIKI-13); each drawer links there.
 *
 * Story arcs also holds Suggest the next beat (P5) and the arc suggester
 * (PR-047, PR-055 to PR-059): suggestions to Accept one at a time, or all of
 * them to the shelf. Quests has a quick add.
 */

import { useEffect, useId, useState } from "react";
import { Button, InlineError } from "../../../ui/index.js";
import { createArc, createQuestPage, fetchArcs, fetchQuestPages } from "../../../api/planning.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { NextBeat } from "./NextBeat.jsx";
import { RunState, TextField } from "./bits.jsx";
import { Done, KeepIt } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

const list = (d) => (Array.isArray(d) ? d : Array.isArray(d?.items) ? d.items : []);
const ARC_WORDS = { planned: "Planned", active: "Active", concluded: "Concluded" };
const QUEST_WORDS = { rumored: "Rumored", active: "Active" };

/** The open arcs, for the drawer and its count ("2 open"). */
export function useOpen(campaignId, what) {
  const [rows, setRows] = useState(null);
  const [failed, setFailed] = useState(false);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const read = what === "arcs" ? fetchArcs : fetchQuestPages;
    read(campaignId)
      .then((d) => {
        setRows(
          list(d).filter((r) => (what === "arcs" ? r.status !== "concluded" : r.status === "rumored" || r.status === "active")),
        );
        setFailed(false);
      })
      .catch(() => setFailed(true));
  }, [campaignId, what, tick]);
  return { rows, failed, reload: () => setTick((n) => n + 1) };
}

function Suggestion({ arc, onAccepted }) {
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
      onAccepted?.();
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

export function ArcSuggester({ initialRun, onAccepted, heading = null }) {
  const { campaignId, sessionId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const [count, setCount] = useState(String(initialRun?.params?.count ?? 3));
  const run = useToolRun({ campaignId, sessionId, toolId: "arc_suggester", initialRun });
  const go = () => run.go({ count: Math.min(6, Math.max(1, Number(count) || 3)) });
  const arcs = run.output?.arcs ?? [];
  if (!ai.on) return null;
  return (
    <>
      <span className="row-wrap tsuggest">
        <TextField label="How many" type="number" min={1} max={6} value={count} onChange={setCount} className="field tfield--num" />
        <Button size="sm" variant={arcs.length ? "default" : "primary"} busy={run.status === "busy"} disabled={Boolean(ai.writing)} onClick={go}>
          Suggest new arcs
        </Button>
      </span>
      <RunState run={run} onRetry={go} usually="usually under a minute" busyWords="Suggesting…" />
      {run.status === "done" && (
        <>
          {heading && <span className="drawer__sub drawer__lab">{heading}</span>}
          <ul className="drawer__rows">
            {arcs.map((a, i) => (
              <Suggestion key={`${a.title}-${i}`} arc={a} onAccepted={onAccepted} />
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
  const { campaignId, sessionId, routed } = usePrepTools();
  const run = reopen?.tool_id === "arc_suggester" ? reopen : null;
  return (
    <>
      {open.failed && (
        <InlineError onRetry={open.reload}>
          Wayside Table couldn’t load the arcs.{open.rows ? " The list may be out of date." : ""}
        </InlineError>
      )}
      {open.rows == null ? (
        !open.failed && <p className="muted">Loading the arcs…</p>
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
      {/* A next beat is a sheet's: Planning has no beats to add it to. */}
      {sessionId && onBeat && <NextBeat compact onAdd={onBeat} />}
      <ArcSuggester key={run?.id ?? "new"} initialRun={run} />
      {/* The arcs are edited on Planning (PREP-4, IS-351). */}
      <a className="linkish linkish--block drawer__foot" {...routed(`/campaigns/${campaignId}/planning#arcs`)}>
        Edit the arcs
      </a>
    </>
  );
}

export function QuestsDrawer({ open }) {
  const { campaignId, routed } = usePrepTools();
  const [title, setTitle] = useState("");
  const [state, setState] = useState({ busy: false, error: null });
  const errId = useId();
  const add = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setState({ busy: false, error: "Name the quest." });
      return;
    }
    setState({ busy: true, error: null });
    try {
      await createQuestPage(campaignId, { title: title.trim(), status: "active", audience_kind: "gm" });
      setTitle("");
      setState({ busy: false, error: null });
      open.reload();
    } catch (err) {
      setState({ busy: false, error: err?.message || "Wayside Table couldn’t add it. Try again." });
    }
  };
  return (
    <>
      {open.failed && (
        <InlineError onRetry={open.reload}>
          Wayside Table couldn’t load the quests.{open.rows ? " The list may be out of date." : ""}
        </InlineError>
      )}
      {open.rows == null ? (
        !open.failed && <p className="muted">Loading the quests…</p>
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
          aria-describedby={state.error ? errId : undefined}
          onChange={(e) => setTitle(e.target.value)}
        />
        <Button type="submit" size="sm" busy={state.busy}>
          Add
        </Button>
      </form>
      {state.error && (
        <p className="tfield__err" role="alert" id={errId}>
          {state.error}
        </p>
      )}
      {/* The wiki's own quest log (WIKI-13, lane 8 PR P5, #734). */}
      <a className="linkish linkish--block drawer__foot" {...routed(`/campaigns/${campaignId}/wiki/quests`)}>
        The quest log
      </a>
    </>
  );
}
