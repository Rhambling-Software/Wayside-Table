/**
 * A recurring series (CAMP-4; #729, lane 3) — read, managed and stopped where
 * its sessions are.
 *
 * `IS-368`: a series is managed **from the Sessions list and from any session
 * it made**, and nowhere else. There is no series page, because a series is
 * not a thing anybody goes to look at; it is the reason the next two evenings
 * are already on the board. This file holds one hook and two pieces:
 *
 *   useCampaignSeries   the rules, and which session each one made
 *   SeriesManager       the card at the top of the Sessions list (the GM's)
 *   TakeOut             taking one session out of its series — the session
 *                       page's Manage, which also draws the series line
 *                       ("Made by the series · …") itself since lane 4
 *
 * **The card is the GM's alone** (`CA-152`). A player sees the sessions and
 * never the machine that makes them — and with no series at all the row hint
 * goes too, rather than leaving "every other Monday" on a list nothing recurs
 * on (D20).
 *
 * What a rule *says* is `seriesText.js`, including the reason its clock is not
 * D17's clock.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Busy,
  Button,
  Card,
  Check,
  Choices,
  Chip,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  Modal,
  Select,
  useAsync,
} from "../ui/index.js";
import {
  deactivateSeries,
  detachSeriesFromSession,
  fetchCampaignSeries,
  fetchSeriesSessions,
  updateSeries,
} from "../api/series.js";
import { focusSoon } from "../utils/focusSoon.js";
import { plainClause } from "../utils/plainError.js";
import { useMinute } from "../utils/when.js";
import {
  DURATIONS,
  durationLabel,
  endProblem,
  names,
  occurrenceName,
  reachable,
  ruleZoneLabel,
  seriesSummary,
} from "./seriesText.js";
import "./SeriesManager.css";

/**
 * Every series in a campaign, and the sessions each one made.
 *
 * Both reads are member-readable, and deliberately: the *card* is the GM's,
 * but the sessions list marks every row a series made and a player reads that
 * list. One request for the rules and one per rule for its occurrences — a
 * campaign has one series, or none.
 */
export function useCampaignSeries(campaignId) {
  const [list, setList] = useState([]);
  const [bySession, setBySession] = useState(() => new Map());
  const [unlisted, setUnlisted] = useState(() => new Set());

  const read = useAsync(async (id) => {
    const all = await fetchCampaignSeries(id);
    const rules = Array.isArray(all) ? all : [];
    const made = await Promise.all(
      rules.map((rule) =>
        fetchSeriesSessions(rule.id)
          .then((items) => [rule, Array.isArray(items) ? items : []])
          /* A rule whose occurrences would not load still draws: the row hint
             is a nicety, the card is not. It is remembered, because "it has
             made nothing" and "nobody knows" are different answers (#1680). */
          .catch(() => [rule, null]),
      ),
    );
    const map = new Map();
    for (const [rule, items] of made) {
      for (const item of items ?? []) map.set(item.id, { series: rule, occurrence: item });
    }
    setList(rules);
    setBySession(map);
    setUnlisted(new Set(made.filter(([, items]) => items === null).map(([rule]) => rule.id)));
    return rules;
  });

  const { run } = read;
  useEffect(() => {
    if (campaignId) run(campaignId);
  }, [campaignId, run]);

  const reload = useCallback(() => run(campaignId), [campaignId, run]);
  const occurrencesOf = useCallback(
    (seriesId) =>
      [...bySession.values()].filter((v) => v.series.id === seriesId).map((v) => v.occurrence),
    [bySession],
  );

  return {
    list,
    bySession,
    occurrencesOf,
    unlisted,
    reload,
    status: read.status,
    busy: read.status === "idle" || read.busy,
    failed: read.failed,
  };
}

/** Why a change to a series didn't happen, inside a longer sentence. */
const reasonFor = (err) =>
  typeof err?.status === "number" ? "something went wrong on the server" : "the server didn’t answer";

const endModeOf = (series) => (series.until_date ? "until" : series.count ? "count" : "open");

/* ── Managing one (`CA-154`) ──────────────────────────────────────────────── */

/**
 * The rule's editable half, and the question that is easy to get wrong.
 *
 * "Change which sessions?" is the distinction `scope` makes on the server:
 * `future_all` recomputes the occurrences that still match the rule and
 * deliberately leaves alone the ones a GM moved by hand. Nothing else on the
 * page can say which those are, so each choice names them.
 */
function SeriesEdit({ series, occurrences, unlisted, timezone, onSaved, onCancel, onStop }) {
  const now = useMinute();
  const [time, setTime] = useState(String(series.time_of_day ?? "").slice(0, 5));
  const [duration, setDuration] = useState(series.default_duration_minutes);
  const [endMode, setEndMode] = useState(() => endModeOf(series));
  const [untilDate, setUntilDate] = useState(series.until_date ?? "");
  const [count, setCount] = useState(String(series.count ?? 12));
  const [scope, setScope] = useState("future_unmaterialized");
  const [tried, setTried] = useState(false);
  const endBox = useRef(null);
  const noEnd = endProblem(endMode, untilDate, count);
  const endError = tried ? noEnd : null;

  const save = useAsync(async () => {
    await updateSeries(series.id, {
      time_of_day: time,
      default_duration_minutes: Number(duration),
      until_date: endMode === "until" ? untilDate : null,
      count: endMode === "count" ? Number(count) : null,
      scope,
    });
    await onSaved();
  });

  const could = reachable(occurrences, now);
  const moves = could.filter((o) => !o.rescheduled);
  const kept = could.filter((o) => o.rescheduled);

  const keepAll = unlisted
    ? "The sessions it has already made stay as they are. Wayside Table couldn’t list them."
    : could.length === 0
      ? "Nothing it has already made changes."
      : `${names(could)} stay${could.length === 1 ? "s" : ""} as ${could.length === 1 ? "it is" : "they are"}.`;
  /* Both halves agree in number with what they are about: one occurrence moved
     by hand is "stays as you left it", and several are "stay as you left
     them". The sentence names them because nothing else on the page can —
     which is the whole of what this choice is for. */
  const leftAlone = kept.length
    ? ` ${names(kept)} ${kept.length === 1 ? "stays as you left it" : "stay as you left them"}.`
    : "";
  const moveSome = unlisted
    ? "The ones you changed by hand stay as you left them. Wayside Table couldn’t list which those are."
    : moves.length === 0
      ? "Nothing upcoming is left to move."
      : `${names(moves)} move${moves.length === 1 ? "s" : ""} too.${leftAlone}`;

  const lengths = DURATIONS.includes(Number(duration))
    ? DURATIONS
    : [...DURATIONS, Number(duration)].sort((a, b) => a - b);

  return (
    <Form
      className="qb-series__form"
      onSubmit={() => {
        setTried(true);
        if (noEnd) endBox.current?.focus();
        else save.run();
      }}
    >
      <FormTwo>
        <Field
          label="Time"
          type="time"
          value={time}
          onChange={(e) => setTime(e.target.value)}
          hint={
            timezone
              ? `In the campaign’s time, ${ruleZoneLabel({ ...series, time_of_day: time }, timezone) || timezone}, whatever the clocks do.`
              : "In UTC, because this campaign has no time zone."
          }
        />
        <Select
          label="How long"
          value={String(duration)}
          onChange={(e) => setDuration(Number(e.target.value))}
          options={lengths.map((m) => ({ value: String(m), label: durationLabel(m) }))}
        />
      </FormTwo>

      <Choices
        legend="Ends"
        name={`qb-series-end-${series.id}`}
        value={endMode}
        onChange={setEndMode}
        options={[
          { value: "open", title: "Never" },
          { value: "until", title: "On a date" },
          { value: "count", title: "After a number of sessions" },
        ]}
      />
      {endMode === "until" && (
        <Field
          className="qb-series__under"
          label="The last day it may fall on"
          type="date"
          value={untilDate}
          onChange={(e) => setUntilDate(e.target.value)}
          error={endError}
          ref={endBox}
        />
      )}
      {endMode === "count" && (
        <Field
          className="qb-series__under"
          label="How many sessions"
          type="number"
          min="1"
          value={count}
          onChange={(e) => setCount(e.target.value)}
          error={endError}
          ref={endBox}
        />
      )}

      <Choices
        legend="Change which sessions?"
        name={`qb-series-scope-${series.id}`}
        value={scope}
        onChange={setScope}
        options={[
          { value: "future_unmaterialized", title: "Only ones not made yet", description: keepAll },
          {
            value: "future_all",
            title: "Every upcoming one you haven’t changed by hand",
            description: moveSome,
          },
        ]}
      />

      {save.failed && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> Wayside Table didn’t save the change:{" "}
          {plainClause(save.error, reasonFor(save.error))}. The series is as it was.
        </p>
      )}

      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save changes"}
        </Button>
        {/* Cancel closes the form and asks the server for nothing: a change
            that was never saved is not a change to reload. */}
        <Button variant="ghost" onClick={onCancel} disabled={save.busy}>
          Cancel
        </Button>
        <span className="grow" />
        <Button variant="ghost" onClick={onStop} disabled={save.busy}>
          Stop the series…
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── Stopping one (`CA-155`), and taking one out (`SE-024`) ───────────────── */

/**
 * D12's middle tier: a question that says what happens. Stopping a series
 * stops it making more; the evenings it already made are on people's calendars
 * and stay there unless the GM says otherwise, which is the checkbox.
 */
function StopSeries({ series, occurrences, unlisted, onClose, onDone }) {
  const now = useMinute();
  const [alsoCancel, setAlsoCancel] = useState(false);
  const could = reachable(occurrences, now);

  const stop = useAsync(async () => {
    await deactivateSeries(series.id, alsoCancel);
    await onDone();
  });

  return (
    <Modal
      open
      onClose={onClose}
      title="Stop the series?"
      actions={
        <>
          <Button onClick={onClose} disabled={stop.busy}>
            Keep it going
          </Button>
          <Button variant="primary" busy={stop.busy} onClick={() => stop.run()}>
            {stop.busy ? "Stopping…" : "Stop the series"}
          </Button>
        </>
      }
    >
      <p>The series won’t make any more sessions. The ones it already made stay, unless you say otherwise.</p>
      {(unlisted || could.length > 0) && (
        <Check
          label={
            unlisted
              ? "Also cancel the upcoming sessions it made. Wayside Table couldn’t list them."
              : `Also cancel the upcoming sessions it made (${names(could)})`
          }
          checked={alsoCancel}
          disabled={stop.busy}
          onChange={setAlsoCancel}
        />
      )}
      {stop.failed && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> Wayside Table didn’t stop the series:{" "}
          {plainClause(stop.error, reasonFor(stop.error))}. The series is still running.
        </p>
      )}
    </Modal>
  );
}

/**
 * `SE-024`. It keeps its place on the calendar; it stops following the rule.
 * Exported for the session page's Manage (#730), which names the session by
 * its number (D86) — `name` — where the series editor names it by its title
 * or date.
 */
export function TakeOut({ session, name, onClose, onDone }) {
  const take = useAsync(async () => {
    await detachSeriesFromSession(session.id);
    await onDone();
  });
  return (
    <Modal
      open
      onClose={onClose}
      title={`Take ${name ?? occurrenceName(session)} out of the series?`}
      actions={
        <>
          <Button onClick={onClose} disabled={take.busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={take.busy} onClick={() => take.run()}>
            {take.busy ? "Taking it out…" : "Take it out"}
          </Button>
        </>
      }
    >
      <p>
        It stays on the calendar as it is, but the series will no longer move it, retitle it, or
        cancel it.
      </p>
      {take.failed && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> Wayside Table didn’t take it out of the series:{" "}
          {plainClause(take.error, reasonFor(take.error))}. It’s still in the series.
        </p>
      )}
    </Modal>
  );
}

/* ── The card on the Sessions list ────────────────────────────────────────── */

const manageId = (seriesId) => `series-${seriesId}-manage`;

/** One rule: what it does in a line, and the way into changing it. */
function SeriesCard({ series, occurrences, unlisted, timezone, open, onToggle, onChanged }) {
  const [stopping, setStopping] = useState(false);
  return (
    <Card className="qb-series">
      <div className="spread qb-series__head">
        <b>
          <Icon name="sessions" /> A series{" "}
          {!series.active && <Chip icon="no">Stopped</Chip>}
        </b>
        <Button id={manageId(series.id)} variant="ghost" size="sm" aria-expanded={open} onClick={onToggle}>
          {open ? "Close" : "Manage the series"}
        </Button>
      </div>
      <span className="muted qb-series__line">{seriesSummary(series, timezone)}</span>
      {open && (
        <SeriesEdit
          series={series}
          occurrences={occurrences}
          unlisted={unlisted}
          timezone={timezone}
          onSaved={async () => {
            await onChanged();
            onToggle();
          }}
          onCancel={onToggle}
          onStop={() => setStopping(true)}
        />
      )}
      {stopping && (
        <StopSeries
          series={series}
          occurrences={occurrences}
          unlisted={unlisted}
          onClose={() => setStopping(false)}
          onDone={async () => {
            setStopping(false);
            await onChanged();
            focusSoon(manageId(series.id));
          }}
        />
      )}
    </Card>
  );
}

/**
 * The GM's series, above the sessions they made (`CA-152`, `CA-153`).
 *
 * `state` is `useCampaignSeries`'s, passed in rather than fetched again: the
 * list around this card needs the same answer to mark its rows, and two reads
 * of one fact are two chances to disagree about it.
 *
 * A stopped series stays listed, marked, because its last sessions are still
 * ahead — it is only gone when there is nothing of it left on the board.
 */
export default function SeriesManager({ state, timezone, openId }) {
  /* `openId` is where it *starts* open — a session page links here with the
     card already unfolded — and not a control, or Close would not close. */
  const [open, setOpen] = useState(openId ?? null);

  if (state.busy) {
    return (
      <Card className="qb-series">
        <Busy>Loading the series…</Busy>
      </Card>
    );
  }
  /* A rule that would not load leaves the sessions alone: the list under this
     is the page, and the card is a thing on top of it. */
  if (state.failed || state.list.length === 0) return null;

  /* Saving or cancelling takes the form away, and a save draws every card
     again, so the focus goes back to the button that opened it (#1686). */
  const toggle = (id) => {
    setOpen((was) => (was === id ? null : id));
    focusSoon(manageId(id));
  };

  return (
    <>
      {state.list.map((series) => (
        <SeriesCard
          key={series.id}
          series={series}
          occurrences={state.occurrencesOf(series.id)}
          unlisted={Boolean(state.unlisted?.has(series.id))}
          timezone={timezone}
          open={open === series.id}
          onToggle={() => toggle(series.id)}
          onChanged={state.reload}
        />
      ))}
    </>
  );
}
