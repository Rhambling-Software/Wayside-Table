/**
 * The review's one quiet row about the story (#126, Q185 a): "Where in the
 * story? Started on 6 Mirtul", saved with one press, or "Other day…" for the
 * full form. Never a gate: a session with no dates is complete in every other
 * way, so the row is just here, and nothing waits on it.
 *
 * It shows only for a GM, only when the campaign has a calendar and only until
 * the session has a date. With no calendar the review says nothing (C12).
 *
 * When Foundry's clock moved at least an hour during the session (#1382, D388)
 * the same row says so instead, and offers that span: with no dates, saved from
 * the day the last session ended; with dates that say something else, "Make it"
 * Foundry's, or "Keep" ours (remembered, so it is not asked again). Wayside Table
 * never changes Foundry's clock.
 */

import { useState } from "react";
import { Button, useAsync } from "../../ui/index.js";
import { dismissFoundrySpan, updateSession } from "../../api/sessions.js";
import { safeFormat } from "../../calendar/view.js";
import { StoryDates, storyPatch, useStoryCalendar } from "./StoryDates.jsx";

/** "1 day", "2 days", "1 hour", "3 hours". */
export function spanWords(amount, unit) {
  const one = unit === "hours" ? "hour" : "day";
  return `${amount} ${amount === 1 ? one : `${one}s`}`;
}

export default function ReviewStory({ session, onSaved }) {
  const span = session.foundry_span ?? null;
  const dated = Boolean(session.world_start);
  const def = session.world_default_start;
  // Foundry's movement is offered from a start day (the day the last session
  // ended) or against dates already set; with neither it is not offered.
  const foundry = Boolean(span) && (dated || Boolean(def));
  const show = session.my_role === "gm" && session.world_calendar && (!dated || foundry);
  const cal = useStoryCalendar(session.campaign_id, show);
  const [other, setOther] = useState(false);
  const save = useAsync(async () => {
    const start = dated ? session.world_start : def;
    const patch = foundry
      ? storyPatch({ start, amount: span.amount, unit: span.unit, pastMidnight: false })
      : storyPatch({ start: def, amount: 1, unit: "days", pastMidnight: false });
    await updateSession(session.id, patch);
    await onSaved?.();
    return true;
  });
  const keep = useAsync(async () => {
    await dismissFoundrySpan(session.id);
    await onSaved?.();
    return true;
  });

  if (!show || !cal.result) return null;
  const definition = cal.result.definition;
  const failed = save.failed || keep.failed;

  if (foundry) {
    const moved = spanWords(span.amount, span.unit);
    const says = spanWords(session.world_span_amount ?? 1, session.world_span_unit ?? "days");
    return (
      <>
        <div className="rstory" role="group" aria-label="Where in the story">
          <span className="rstory__q">
            {dated
              ? `Foundry’s clock moved ${moved} during this session. This session says ${says}.`
              : `Foundry’s clock moved ${moved} during this session, from ${safeFormat(definition, def)}.`}
          </span>
          <span className="rstory__acts">
            <Button size="sm" variant="primary" busy={save.busy} onClick={() => save.run()}>
              {dated ? `Make it ${moved}` : `Save, ${moved}`}
            </Button>
            {dated ? (
              <Button size="sm" variant="ghost" busy={keep.busy} onClick={() => keep.run()}>
                {`Keep ${says}`}
              </Button>
            ) : (
              <Button size="sm" variant="ghost" onClick={() => setOther(true)}>
                Pick another day…
              </Button>
            )}
          </span>
          {failed && <span className="form__err" role="alert">That did not save. Try again.</span>}
        </div>
        {other && <StoryDates session={session} suggest={span} onClose={() => setOther(false)} onSaved={onSaved} />}
      </>
    );
  }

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
            {def ? "Pick another day…" : "Pick the day…"}
          </Button>
        </span>
        {save.failed && <span className="form__err" role="alert">That did not save. Try again.</span>}
      </div>
      {other && <StoryDates session={session} onClose={() => setOther(false)} onSaved={onSaved} />}
    </>
  );
}
