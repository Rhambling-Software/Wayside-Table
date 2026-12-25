/**
 * "In the story": when a session happened in the world (#126, C7, Q184, Q185).
 *
 * The GM's form: the day it started (the picker, opening on the day the last
 * session ended, with "The next day" one press away), how much it covered in
 * hours or days, and "Ran past midnight" for hours. The range is worked out by
 * the calendar engine as they type, and the server works it out again.
 *
 * `storyPatch` and `useStoryCalendar` are shared with the post-session
 * review's one quiet row.
 */

import { useEffect, useMemo, useState } from "react";
import { Banner, Busy, Button, Check, Field, Modal, Segmented, useAsync } from "../../ui/index.js";
import { fetchCalendar } from "../../api/worldCalendar.js";
import { updateSession } from "../../api/sessions.js";
import { DateField } from "../../calendar/DatePicker.jsx";
import { CalendarError, addDays, sessionRange } from "../../calendar/engine.js";
import { safeFormat, safeRange } from "../../calendar/view.js";

const UNITS = [
  { value: "hours", label: "Hours" },
  { value: "days", label: "Days" },
];

/** The campaign's calendar: `{ definition, ... }` once loaded, null when it has none. */
export function useStoryCalendar(campaignId, enabled = true) {
  const load = useAsync(() => fetchCalendar(campaignId));
  const { run } = load;
  useEffect(() => {
    if (enabled) run();
  }, [run, enabled, campaignId]);
  return load;
}

/** The PATCH body for dating a session. A day only: precision and "about" do not apply to a session. */
export function storyPatch({ start, amount, unit, pastMidnight }) {
  return {
    world_start: { y: start.y, m: start.m, d: start.d, precision: "day", about: false },
    world_span_amount: amount,
    world_span_unit: unit,
    world_past_midnight: unit === "hours" ? Boolean(pastMidnight) : false,
  };
}

/** The range the engine makes of a start and a span, as text and as dates; null if they do not fit. */
export function storyRange(definition, { start, amount, unit, pastMidnight }) {
  if (!definition || !start) return null;
  try {
    const [from, to] = sessionRange(definition, start, amount, unit, pastMidnight);
    return { from, to, text: safeRange(definition, from, to) };
  } catch (err) {
    if (err instanceof CalendarError) return null;
    throw err;
  }
}

/** The day after the default start: "The next day". */
export function nextDay(definition, date) {
  try {
    return addDays(definition, date, 1);
  } catch (err) {
    if (err instanceof CalendarError) return null;
    throw err;
  }
}

function StoryForm({ definition, session, suggest, onClose, onSaved }) {
  const [start, setStart] = useState(session.world_start ?? session.world_default_start ?? null);
  const [amount, setAmount] = useState(session.world_span_amount ?? suggest?.amount ?? 1);
  const [unit, setUnit] = useState(session.world_span_unit ?? suggest?.unit ?? "days");
  const [pastMidnight, setPastMidnight] = useState(Boolean(session.world_past_midnight));
  const [failed, setFailed] = useState(null);
  const def = session.world_default_start;
  const wholeAmount = Number.isInteger(amount) && amount >= 1;
  const range = useMemo(
    () => (wholeAmount ? storyRange(definition, { start, amount, unit, pastMidnight }) : null),
    [definition, start, amount, unit, pastMidnight, wholeAmount],
  );

  const save = useAsync(async (patch) => {
    try {
      await updateSession(session.id, patch);
    } catch (err) {
      setFailed(err?.message ?? "Wayside Table couldn’t save the story dates.");
      return false;
    }
    await onSaved?.();
    return true;
  });

  const submit = async () => {
    setFailed(null);
    if (!start || !wholeAmount) return;
    if (await save.run(storyPatch({ start, amount, unit, pastMidnight }))) onClose();
  };
  const clear = async () => {
    setFailed(null);
    if (await save.run({ world_start: null })) onClose();
  };

  const why = !start ? "Pick the day it started." : !wholeAmount ? "Say how many hours or days it covered." : undefined;
  return (
    <Modal
      open
      onClose={onClose}
      title="In the story"
      actions={
        <>
          {session.world_start && (
            <Button variant="ghost" onClick={clear} disabled={save.busy}>
              Clear the dates
            </Button>
          )}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" busy={save.busy} why={why} onClick={submit}>
            Save the dates
          </Button>
        </>
      }
    >
      <DateField
        definition={definition}
        label="Started on"
        value={start}
        initial={def}
        onChange={(d) => d && setStart(d)}
      />
      {def && (
        <div className="row-wrap">
          <Button
            size="sm"
            onClick={() => {
              const next = nextDay(definition, def);
              if (next) setStart(next);
            }}
          >
            The next day
          </Button>
          <span className="faint">after {safeFormat(definition, def)}</span>
        </div>
      )}
      <div className="form__two">
        <Field
          label="Covered"
          type="number"
          min={1}
          step={1}
          inputMode="numeric"
          value={Number.isNaN(amount) ? "" : amount}
          onChange={(e) => setAmount(e.target.value === "" ? NaN : Number(e.target.value))}
        />
        <div className="form__row">
          <span className="form__lab" id="story-unit">
            Counted in
          </span>
          <Segmented label="Counted in" options={UNITS} value={unit} onChange={setUnit} />
        </div>
      </div>
      {unit === "hours" && (
        <Check label="Ran past midnight" checked={pastMidnight} onChange={setPastMidnight} />
      )}
      {range && (
        <p className="story__range" role="status">
          In the story: {range.text}
        </p>
      )}
      {failed && (
        <Banner kind="warn" title="Wayside Table couldn’t save the story dates">
          {failed}
        </Banner>
      )}
    </Modal>
  );
}

/** The GM's "In the story" dialog. It reads the calendar when it opens. */
export function StoryDates({ session, suggest, onClose, onSaved }) {
  const cal = useStoryCalendar(session.campaign_id);
  if (cal.status === "idle" || cal.busy) {
    return (
      <Modal open onClose={onClose} title="In the story" actions={<Button onClick={onClose}>Close</Button>}>
        <Busy>Loading the calendar…</Busy>
      </Modal>
    );
  }
  if (cal.failed || !cal.result) {
    return (
      <Modal
        open
        onClose={onClose}
        title="In the story"
        actions={
          <>
            <Button onClick={onClose}>Close</Button>
            {cal.failed && <Button onClick={cal.retry}>Try again</Button>}
          </>
        }
      >
        <Banner kind="warn" title="Wayside Table couldn’t load the calendar">
          Nothing has changed.
        </Banner>
      </Modal>
    );
  }
  return <StoryForm definition={cal.result.definition} session={session} suggest={suggest} onClose={onClose} onSaved={onSaved} />;
}
