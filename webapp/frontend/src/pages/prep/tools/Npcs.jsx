/**
 * The NPCs drawer (PR-089 to PR-101): Instant NPC, drawn from a pool warmed in
 * the background, and Voice cues for somebody already in the wiki.
 *
 * An NPC drawn here is a run of its own (#693), so it can be inserted, put on
 * the shelf or found in History like anything else. Send to Foundry is not
 * here: nothing talks to Foundry until v5.0.0 (P2), and a button that cannot
 * work is not drawn (D36).
 */

import { useEffect, useState } from "react";
import { Banner, Button } from "../../../ui/index.js";
import { triggerWorkbenchPrefetch } from "../../../api/workbench.js";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { RunState, ToolChips } from "./bits.jsx";
import { ResultActions } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

export const NPC_TOOLS = [
  { id: "instant_npc", label: "Instant NPC" },
  { id: "npc_voice", label: "Voice cues" },
];

/** A drawn NPC's words, for Copy and Save to the wiki. */
function npcText(n) {
  return [
    n.pronouns && `Pronouns: ${n.pronouns}`,
    n.occupation && `Occupation: ${n.occupation}`,
    n.want && `Wants: ${n.want}`,
    n.secret && `Hides: ${n.secret}`,
    n.voice_cue && `Voice: ${n.voice_cue}`,
  ]
    .filter(Boolean)
    .join("\n");
}

/** A Re-open is the run; a draw's run holds the one NPC in its pool field. */
function drawnFrom(run) {
  if (!run?.output) return null;
  const list = run.output.npcs ?? run.output.items;
  return { ...run, output: Array.isArray(list) ? list[0] : run.output };
}

function InstantNpc({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const run = useToolRun({ campaignId, sessionId, toolId: "instant_npc", mode: "draw", initialRun: drawnFrom(initialRun) });
  // The pool warms once as the drawer opens (PR-097), so the first draw is instant.
  useEffect(() => {
    triggerWorkbenchPrefetch(campaignId, "instant_npc").catch(() => {});
  }, [campaignId]);

  const n = run.output ?? {};
  const drawn = run.status === "done" && n.name;
  return (
    <>
      {run.status === "empty" && (
        <Banner
          kind="quiet"
          title="No NPC is ready yet"
          actions={
            <Button size="sm" onClick={() => run.go()}>
              Try again
            </Button>
          }
        >
          Another is being made now.
        </Banner>
      )}
      <RunState run={run} onRetry={() => run.go()} busyWords="Conjuring…" usually="instant from the warm pool" />
      {drawn && (
        <>
          <div className="drawer__res">
            <b>{n.name}</b>
            {(n.pronouns || n.occupation) && (
              <span className="drawer__sub">{[n.pronouns, n.occupation].filter(Boolean).join(" · ")}</span>
            )}
            {n.want && (
              <p>
                <b>Wants</b> {n.want}
              </p>
            )}
            {n.secret && (
              <p>
                <b>Hides</b> {n.secret}
              </p>
            )}
            {n.voice_cue && (
              <p>
                <b>Voice</b> {n.voice_cue}
              </p>
            )}
          </div>
          <ResultActions runId={run.runId} what={n.name} text={npcText(n)} title={n.name} kind="npc" />
        </>
      )}
      <div className="drawer__acts">
        <Button
          size="sm"
          variant={drawn ? "ghost" : "primary"}
          busy={run.status === "busy"}
          onClick={() => run.go()}
        >
          {drawn ? "Conjure another" : "Conjure an NPC"}
        </Button>
      </div>
    </>
  );
}

function VoiceCues({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const [entry, setEntry] = useState(null);
  const [error, setError] = useState(null);
  const run = useToolRun({ campaignId, sessionId, toolId: "npc_voice", initialRun });
  const go = () => {
    if (!entry) {
      setError("Pick who the cues are for.");
      return;
    }
    setError(null);
    run.go({ entry_id: entry.id });
  };
  const cues = run.output?.cues ?? [];
  const who = entry?.title ?? "them";
  return (
    <>
      <ArticlePicker campaignId={campaignId} label="For" value={entry} onChange={setEntry} entryType="npc" />
      {error && (
        <p className="tfield__err" role="alert">
          {error}
        </p>
      )}
      <div className="drawer__acts">
        <Button size="sm" variant="primary" busy={run.status === "busy"} onClick={go}>
          Find their voice
        </Button>
      </div>
      <RunState run={run} onRetry={go} />
      {run.status === "done" && (
        <>
          <div className="drawer__res">
            <ul className="plan__list">
              {cues.map((c, i) => (
                <li key={i}>{c}</li>
              ))}
            </ul>
          </div>
          <ResultActions
            runId={run.runId}
            what={`Voice cues for ${who}`}
            text={cues.map((c) => `- ${c}`).join("\n")}
            title={`${who} — voice`}
            kind="npc"
            append={entry ? { entryId: entry.id, title: entry.title } : null}
          />
        </>
      )}
    </>
  );
}

const TOOLS = { instant_npc: InstantNpc, npc_voice: VoiceCues };

export function NpcsDrawer({ tool, onTool, reopen }) {
  const Tool = TOOLS[tool] ?? InstantNpc;
  const run = reopen?.tool_id === tool ? reopen : null;
  return (
    <>
      <ToolChips label="NPC tools" tools={NPC_TOOLS} value={tool} onChange={onTool} />
      <Tool key={`${tool}:${run?.id ?? "new"}`} initialRun={run} />
    </>
  );
}
