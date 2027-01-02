/**
 * The NPCs drawer (PR-089 to PR-101, #1858): an NPC, and a voice for somebody
 * already in the wiki. Both come from Wayside Table's own lists, so they are
 * there without AI; "Make one with AI" is the second button where AI is on.
 *
 * Each is a run of its own (#693), so it can be inserted, put on the shelf or
 * found in History like anything else. Send to Foundry (#9, IS-277) is not
 * drawn at all unless the campaign's world is paired and can take an actor (D36).
 */

import { useEffect, useState } from "react";
import { Banner, Button, Icon } from "../../../ui/index.js";
import { createLoreEntry } from "../../../api/campaigns.js";
import { draftSheetBlock, fetchCampaignSheetDefinitions } from "../../../api/sheets.js";
import { changeLine, makeNpc, makeVoice } from "../../../api/prepLists.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { SAVE_WITH_A_BLOCK } from "../../../vocabulary.js";
import SendToFoundry, { useFoundryRead } from "../../../components/SendToFoundry.jsx";
import { ArticlePicker } from "./ArticlePicker.jsx";
import { RunState, ToolChips } from "./bits.jsx";
import { Failed, ResultActions } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { npcPage } from "./npcPage.js";
import { useToolRun } from "./useToolRun.js";

export const NPC_TOOLS = [
  { id: "instant_npc", label: "NPC" },
  { id: "npc_voice", label: "Voice" },
];

/** A drawn NPC's words, for Copy and Save to the wiki. */
function npcText(n) {
  return [
    n.pronouns && `Pronouns: ${n.pronouns}`,
    n.occupation && `Occupation: ${n.occupation}`,
    n.want && `Wants: ${n.want}`,
    n.secret && `Hides: ${n.secret}`,
    n.look && `Looks: ${n.look}`,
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

/** A run holds its one NPC in a list; a draw answers the NPC itself. */
const npcOf = (output) => (Array.isArray(output?.npcs) ? output.npcs[0] : output) ?? {};

/** A Re-open of an old draw can hold it under `items`. */
function drawnFrom(run) {
  if (!Array.isArray(run?.output?.items)) return run;
  return { ...run, output: run.output.items[0] };
}

/**
 * The lines of a made NPC or voice, each with Change (#1858). The server changes
 * the run itself, so what is kept is what is on the page.
 */
function Lines({ campaignId, run, lines }) {
  const [busy, setBusy] = useState(null);
  const [failed, setFailed] = useState(null);
  const [said, setSaid] = useState("");
  const change = async (line) => {
    setBusy(line.field);
    setFailed(null);
    try {
      const next = await changeLine(campaignId, run.runId, line.field);
      run.patch(next.output);
      setSaid(`${line.label}: ${npcOf(next.output)[line.field]}`);
    } catch (e) {
      setFailed(e?.message || "Wayside Table couldn’t change it. Try again.");
    } finally {
      setBusy(null);
    }
  };
  return (
    <>
      <ul className="parts">
        {lines
          .filter((l) => l.value)
          .map((l) => (
            <li key={l.field}>
              <span>
                <b>{l.label}</b> {l.field === "says" ? `“${l.value}”` : l.value}
              </span>
              {run.runId && (
                <Button
                  size="sm"
                  variant="ghost"
                  busy={busy === l.field}
                  disabled={busy !== null && busy !== l.field}
                  aria-label={`Change ${l.what}`}
                  onClick={() => change(l)}
                >
                  Change
                </Button>
              )}
            </li>
          ))}
      </ul>
      {failed && (
        <p className="tfield__err" role="alert">
          {failed}
        </p>
      )}
      <span className="sr-only" role="status">
        {said}
      </span>
    </>
  );
}

/** "Make one with AI": there while the campaign's AI is on, greyed out while it can't be used. */
function WithAi({ ai, busy, onClick }) {
  if (!ai.on) return null;
  return (
    <Button size="sm" variant="ghost" disabled={busy || Boolean(ai.writing)} onClick={onClick}>
      Make one with AI
    </Button>
  );
}

function Npc({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const run = useToolRun({ campaignId, sessionId, toolId: "instant_npc", mode: "draw", initialRun: drawnFrom(initialRun) });
  const [withAi, setWithAi] = useState(false);

  // Asked once for the drawer, not for each NPC made in it.
  const foundry = useFoundryRead(campaignId);

  const make = () => {
    setWithAi(false);
    run.make(() => makeNpc(campaignId, sessionId));
  };
  const makeWithAi = () => {
    setWithAi(true);
    run.go();
  };
  const again = withAi ? makeWithAi : make;
  const n = npcOf(run.output);
  const made = run.status === "done" && n.name;
  const busy = run.status === "busy";
  return (
    <>
      {run.status === "empty" && (
        <Banner
          kind="quiet"
          title="The AI made no NPC"
          actions={
            <Button size="sm" onClick={makeWithAi}>
              Try again
            </Button>
          }
        />
      )}
      {(withAi || !busy) && <RunState run={run} onRetry={again} />}
      {made && (
        <>
          <div className="drawer__res">
            <b>{n.name}</b>
            {(n.pronouns || n.occupation) && (
              <span className="drawer__sub">{[n.pronouns, n.occupation].filter(Boolean).join(" · ")}</span>
            )}
            <Lines
              campaignId={campaignId}
              run={run}
              lines={[
                { field: "want", label: "Wants", what: "what they want", value: n.want },
                { field: "secret", label: "Hides", what: "what they hide", value: n.secret },
                { field: "look", label: "Looks", what: "how they look", value: n.look },
                { field: "voice_cue", label: "Voice", what: "their voice", value: n.voice_cue },
              ]}
            />
          </div>
          <ResultActions key={run.runId ?? n.name} runId={run.runId} what={n.name} text={npcText(n)} title={n.name} kind="npc" wikiFields={npcPage(n)}>
            {ai.on && !ai.writing && <SaveWithBlock npc={n} />}
          </ResultActions>
        </>
      )}
      <div className="drawer__acts">
        {made && run.runId && (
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
        <Button size="sm" variant="primary" busy={busy && !withAi} disabled={busy && withAi} onClick={make}>
          {made ? "Make another NPC" : "Make an NPC"}
        </Button>
        <WithAi ai={ai} busy={busy} onClick={makeWithAi} />
      </div>
    </>
  );
}

function Voice({ initialRun }) {
  const { campaignId, sessionId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const [entry, setEntry] = useState(null);
  const [error, setError] = useState(null);
  const [withAi, setWithAi] = useState(false);
  // What the result on screen was made from. The picker can have moved on
  // since (#1752), and its name and "Add to…" must not follow them.
  const [madeFor, setMadeFor] = useState(null);
  const run = useToolRun({ campaignId, sessionId, toolId: "npc_voice", initialRun });
  const start = (useAi) => {
    if (!entry) {
      setError("Pick who the voice is for.");
      return;
    }
    setError(null);
    setMadeFor(entry);
    setWithAi(useAi);
    if (useAi) run.go({ entry_id: entry.id });
    else run.make(() => makeVoice(campaignId, entry.id, sessionId));
  };
  const o = run.output ?? {};
  const cues = o.cues ?? [];
  const who = madeFor?.title ?? "them";
  const busy = run.status === "busy";
  const made = run.status === "done";
  return (
    <>
      <ArticlePicker campaignId={campaignId} label="For" value={entry} onChange={setEntry} entryType="npc" />
      {error && (
        <p className="tfield__err" role="alert">
          {error}
        </p>
      )}
      {(withAi || !busy) && <RunState run={run} onRetry={() => start(withAi)} />}
      {made && (
        <>
          <div className="drawer__res">
            {o.speech ? (
              <Lines
                campaignId={campaignId}
                run={run}
                lines={[
                  { field: "speech", label: "Speech", what: "the way of speaking", value: o.speech },
                  { field: "habit", label: "Habit", what: "the habit", value: o.habit },
                  { field: "says", label: "Says", what: "the saying", value: o.says },
                ]}
              />
            ) : (
              <ul className="plan__list">
                {cues.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            )}
          </div>
          <ResultActions
            key={run.runId}
            runId={run.runId}
            what={`The voice for ${who}`}
            text={cues.map((c) => `- ${c}`).join("\n")}
            title={`${who}: voice`}
            kind="npc"
            append={madeFor ? { entryId: madeFor.id, title: madeFor.title } : null}
          />
        </>
      )}
      <div className="drawer__acts">
        <Button size="sm" variant="primary" busy={busy && !withAi} disabled={busy && withAi} onClick={() => start(false)}>
          {made ? "Make another voice" : "Make a voice"}
        </Button>
        <WithAi ai={ai} busy={busy} onClick={() => start(true)} />
      </div>
    </>
  );
}

const TOOLS = { instant_npc: Npc, npc_voice: Voice };

export function NpcsDrawer({ tool, onTool, reopen }) {
  const Tool = TOOLS[tool] ?? Npc;
  const run = reopen?.tool_id === tool ? reopen : null;
  return (
    <>
      <ToolChips label="NPC tools" tools={NPC_TOOLS} value={tool} onChange={onTool} />
      <Tool key={`${tool}:${run?.id ?? "new"}`} initialRun={run} />
    </>
  );
}
