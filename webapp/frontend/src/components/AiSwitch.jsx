/**
 * The campaign's switch for AI features (#1857), at the top of Settings →
 * Recording, retention & AI. It saves by itself, after a question: turning it
 * on lets sessions be recorded, and every member is told.
 *
 * `AI_SWITCH` is the same line in the form for a new campaign.
 */

import { useState } from "react";
import { useNavigate } from "react-router";
import { setAiFeatures } from "../api/campaigns.js";
import { useCampaignAi } from "../hooks/useCampaignAi.js";
import { Banner, Button, InlineError, Modal, Toggle, useAsync } from "../ui/index.js";
import { whyNot } from "../utils/plainError.js";
import { isPath } from "./AddonNotices.jsx";
import "./AiNeeds.css";

export const AI_SWITCH = {
  label: "Use AI features",
  does: "AI records, transcribes and summarizes sessions, suggests wiki updates, and helps you write.",
};

/** Why the features can't be used although they are on: the add-on's words. */
function Reason({ campaignId }) {
  const navigate = useNavigate();
  const { writing, recording } = useCampaignAi(campaignId);
  const reason = writing ?? recording;
  if (!reason) return null;
  const { action } = reason;
  return (
    <Banner
      kind="warn"
      className="ai-needs__box"
      title={reason.title}
      actions={
        action && isPath(action.href) ? (
          <Button size="sm" variant="primary" onClick={() => navigate(action.href)}>
            {action.label}
          </Button>
        ) : undefined
      }
    >
      {reason.text}
    </Banner>
  );
}

export default function AiSwitch({ campaign, onChanged }) {
  const navigate = useNavigate();
  const on = campaign.ai_enabled;
  const [asking, setAsking] = useState(false);
  const turn = useAsync(async () => {
    try {
      await setAiFeatures(campaign.id, !on);
    } finally {
      setAsking(false);
    }
    await onChanged();
  });
  const recording = turn.failed ? turn.error?.body?.session : null;

  return (
    <>
      <Toggle
        label={AI_SWITCH.label}
        hint={on ? AI_SWITCH.does : `${AI_SWITCH.does} While this is off, nothing from this campaign goes to any AI.`}
        checked={on}
        onChange={() => {
          turn.reset();
          setAsking(true);
        }}
      />
      {recording && (
        <Banner
          kind="warn"
          className="ai-needs__box"
          title={`${recording.name} is being recorded`}
          actions={
            <Button size="sm" onClick={() => navigate(`/sessions/${recording.id}`)}>
              Open {recording.name}
            </Button>
          }
        >
          Stop the recording first, then turn off AI features.
        </Banner>
      )}
      {turn.failed && !recording && (
        <InlineError>{whyNot(turn.error, on ? "turn off AI features" : "turn on AI features")}</InlineError>
      )}
      {on && <Reason campaignId={campaign.id} />}
      <Modal
        open={asking}
        onClose={() => setAsking(false)}
        title={on ? "Turn off AI features" : "Turn on AI features"}
        tier="confirm"
        confirmLabel={on ? "Turn off AI features" : "Turn on AI features"}
        confirmVariant="primary"
        busy={turn.busy}
        onConfirm={() => turn.run()}
      >
        {on ? (
          <p>
            From now on, nobody can record, and nothing from this campaign goes to any AI. AI work that is waiting is
            canceled. The transcripts, summaries and pages you have stay.
          </p>
        ) : (
          <p>
            The GMs can then record sessions. Recordings, transcripts and wiki pages go to the AI services that Wayside
            Table uses. Wayside Table tells every member of {campaign.name}.
          </p>
        )}
      </Modal>
    </>
  );
}
