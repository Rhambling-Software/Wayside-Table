/**
 * The NPCs drawer (PR-089 to PR-101): Instant NPC, drawn from a pool warmed in
 * the background, and Voice cues for somebody already in the wiki.
 *
 * An NPC drawn here is a run of its own (#693), so it can be inserted, put on
 * the shelf or found in History like anything else. Send to Foundry (#9,
 * IS-277) sits by Conjure another, and is not drawn at all unless the
 * campaign's world is paired and can take an actor (D36).
 */

import { useEffect, useState } from "react";
import { Banner, Button, Icon } from "../../../ui/index.js";
import { createLoreEntry } from "../../../api/campaigns.js";
import { draftSheetBlock, fetchCampaignSheetDefinitions } from "../../../api/sheets.js";
import { triggerWorkbenchPrefetch } from "../../../api/workbench.js";
import { SAVE_WITH_A_BLOCK } from "../../../vocabulary.js";
import SendToFoundry, { useFoundryRead } from "../../../components/SendToFoundry.jsx";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { RunState, ToolChips } from "./bits.jsx";
import { Failed, ResultActions } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { npcPage } from "./npcPage.js";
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

/**
 * "Save as a page, with a block" (IS-432, D75; lane 11 PR 14): a new NPC
 * page, and a drafted block for the campaign's system that waits in
 * Suggested wiki updates to be checked (route #20) — nothing is written to
 * the sheet until a GM approves it. A campaign whose game has no block to
 * draft (the generic sheet) gets no button, only Save to the wiki.
 */
function SaveWithBlock({ npc }) {
  const { campaignId, routed } = usePrepTools();
  const [can, setCan] = useState(false);
  // { step: idle | busy | page_failed | draft_failed | done, entry, why }
  const [state, setState] = useState({ step: "idle", entry: null, why: null });

  useEffect(() => {
    let gone = false;
    fetchCampaignSheetDefinitions(campaignId)
      .then((defs) => !gone && setCan(Boolean(defs?.creature) && !defs?.generic))
      .catch(() => !gone && setCan(false));
    return () => {
      gone = true;
    };
  }, [campaignId]);

  const draft = async (entry) => {
    setState({ step: "busy", entry, why: null });
    try {
      await draftSheetBlock(campaignId, entry.id);
      setState({ step: "done", entry, why: null });
    } catch (err) {
      setState({ step: "draft_failed", entry, why: err?.message ?? null });
    }
  };
  const save = async () => {
    setState({ step: "busy", entry: null, why: null });
    let entry;
    try {
      entry = await createLoreEntry(campaignId, { entry_type: "npc", title: npc.name, ...npcPage(npc) });
    } catch (err) {
      setState({ step: "page_failed", entry: null, why: err?.message ?? null });
      return;
    }
    await draft(entry);
  };

  const page = state.entry ? <a {...routed(`/campaigns/${campaignId}/wiki/${state.entry.id}`)}>{state.entry.title}</a> : null;
  if (state.step === "done") {
    return (
      <p className="ins__state ins__state--line" role="status">
        <Icon name="good" /> {page} is in the wiki, and a draft of the block is waiting for you.{" "}
        <a {...routed(`/campaigns/${campaignId}/wiki/${state.entry.id}/draft`)}>Review it</a>
      </p>
    );
  }
  if (state.step === "draft_failed") {
    return (
      <Failed onRetry={() => draft(state.entry)}>
        {page} is in the wiki; Wayside Table couldn’t draft the block{state.why ? `: ${state.why.replace(/\.?\s*$/, ".")}` : "."}
      </Failed>
    );
  }
  if (state.step === "page_failed") {
    return <Failed onRetry={save}>Not saved{state.why ? `: ${state.why.replace(/\.?\s*$/, ".")}` : "."}</Failed>;
  }
  if (!can) return null;
  return (
    <Button size="sm" busy={state.step === "busy"} onClick={save}>
      {SAVE_WITH_A_BLOCK}
    </Button>
  );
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

  // Asked once for the drawer, not for each NPC drawn in it.
  const foundry = useFoundryRead(campaignId);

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
          <ResultActions runId={run.runId} what={n.name} text={npcText(n)} title={n.name} kind="npc" wikiFields={npcPage(n)}>
            <SaveWithBlock key={run.runId ?? n.name} npc={n} />
          </ResultActions>
        </>
      )}
      <div className="drawer__acts">
        {drawn && run.runId && (
          <SendToFoundry
            campaignId={campaignId}
            sourceType="generation_result"
            sourceId={run.runId}
            sourceIndex={0}
            name={n.name}
            conjured
            ready={foundry.ready}
            live={foundry.live}
          />
        )}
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
  // What the result on screen was made from. The picker can have moved on
  // since (#1752), and its name and "Append to…" must not follow them.
  const [madeFor, setMadeFor] = useState(null);
  const run = useToolRun({ campaignId, sessionId, toolId: "npc_voice", initialRun });
  const go = () => {
    if (!entry) {
      setError("Pick who the cues are for.");
      return;
    }
    setError(null);
    setMadeFor(entry);
    run.go({ entry_id: entry.id });
  };
  const cues = run.output?.cues ?? [];
  const who = madeFor?.title ?? "them";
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
            append={madeFor ? { entryId: madeFor.id, title: madeFor.title } : null}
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
