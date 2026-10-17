/**
 * The review's one quiet row about the story (#126, Q185 a): "Where in the
 * story? Started on 6 Mirtul", saved with one press, or "Other day…" for the
 * full form. Never a gate: a session with no dates is complete in every other
 * way, so the row is just here, and nothing waits on it.
 *
 * It shows only for a GM, only when the campaign has a calendar and only until
 * the session has a date. With no calendar the review says nothing (C12).
 */

import { useState } from "react";
import { Button, useAsync } from "../../ui/index.js";
import { updateSession } from "../../api/sessions.js";
import { safeFormat } from "../../calendar/view.js";
import { StoryDates, storyPatch, useStoryCalendar } from "./StoryDates.jsx";

export default function ReviewStory({ session, onSaved }) {
  const show = session.my_role === "gm" && session.world_calendar && !session.world_start;
  const cal = useStoryCalendar(session.campaign_id, show);
  const [other, setOther] = useState(false);
  const def = session.world_default_start;
  const save = useAsync(async () => {
    await updateSession(session.id, storyPatch({ start: def, amount: 1, unit: "days", pastMidnight: false }));
    await onSaved?.();
    return true;
  });

  if (!show || !cal.result) return null;
  const definition = cal.result.definition;
  return (
    <>
      <div className="rstory" role="group" aria-label="Where in the story">
        <span className="rstory__q">
          Where in the story?{def ? ` Started on ${safeFormat(definition, def)}.` : ""}
        </span>
        <span className="rstory__acts">
          {def && (
            <Button
              size="sm"
              variant="primary"
              busy={save.busy}
              aria-label={`Save, started on ${safeFormat(definition, def)}`}
              onClick={() => save.run()}
            >
              Save
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setOther(true)}>
            {def ? "Other day…" : "Pick the day…"}
          </Button>
        </span>
        {save.failed && <span className="form__err">That did not save. Try again.</span>}
      </div>
      {other && <StoryDates session={session} onClose={() => setOther(false)} onSaved={onSaved} />}
    </>
  );
}
