/**
 * Suggest the next beat (P5(a)): one AI tool that reads what the GM wants
 * from the session, the beats so far, the end of the last recap and the open
 * arcs and quests, and proposes ONE beat.
 *
 * It is shown with Add and Another, and nothing goes into the beats until the
 * GM presses Add — which is then the GM's own edit, saved with the sheet
 * (D40). It is in two places, as drawn: under Beats, and in the Story arcs
 * drawer.
 */

import { Button } from "../../../ui/index.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { RunState } from "./bits.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

export function NextBeat({ onAdd, compact = false }) {
  const { campaignId, sessionId, flush } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const run = useToolRun({ campaignId, sessionId, toolId: "next_beat" });

  const suggest = async () => {
    // It reads the saved sheet, so what was just typed goes first.
    await flush?.();
    run.go({ session_id: sessionId });
  };

  const beat = run.status === "done" ? (run.output?.beat ?? "").trim() : "";
  const proposing = Boolean(beat);

  if (!ai.on) return null;
  return (
    <div className={compact ? "nextbeat nextbeat--compact" : "nextbeat"}>
      {!proposing && (
        <Button size="sm" variant={compact ? "default" : "ghost"} busy={run.status === "busy"} disabled={Boolean(ai.writing)} onClick={suggest}>
          Suggest the next beat
        </Button>
      )}
      <RunState run={run} onRetry={suggest} busyWords="Thinking of one…" />
      {proposing && (
        <div className="nextbeat__offer" role="status">
          <span className="label">A next beat</span>
          <p className="nextbeat__beat">{beat}</p>
          {run.output?.why && <p className="drawer__sub">{run.output.why}</p>}
          <span className="drawer__acts">
            <Button
              size="sm"
              variant="primary"
              onClick={() => {
                onAdd(beat);
                run.patch(null);
              }}
            >
              Add
            </Button>
            <Button size="sm" onClick={suggest} busy={run.status === "busy"}>
              Another
            </Button>
          </span>
        </div>
      )}
    </div>
  );
}
