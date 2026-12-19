/**
 * The calendar editor (Settings → Calendar, #126, design "Settings → Calendar").
 *
 * Months (add, rename, reorder, set the days); festival and leap days placed
 * "after" a month, with leap rules and an "outside the week" tick; the week;
 * moons, each with a full-moon day picked with the date picker; the era; and
 * how a date reads. A live preview draws the year the way the picker will.
 *
 * Saving asks the server what it would refuse first (`/check`, C6): a refusal
 * is shown with the list of what uses the thing; a change that moves dates in
 * the count says how many before it is saved.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { Banner, Button, Check, Field, Form, FormActions, Icon, InlineError, Modal, Section, Segmented, Select } from "../ui/index.js";
import { checkCalendar, fetchCalendarFile, loadCalendarFile, removeCalendar, saveCalendar } from "../api/worldCalendar.js";
import { DateField } from "./DatePicker.jsx";
import { CalendarPreview } from "./CalendarPreview.jsx";
import {
  fromModel,
  moonDate,
  newFestival,
  newMonth,
  newMoon,
  problems as findProblems,
  sameDefinition,
  toModel,
  withMoonDate,
} from "./editorModel.js";
import { isValid, safeFormat } from "./view.js";
import "./CalendarEditor.css";

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** Hand the browser a JSON document as a download. */
export function downloadJson(name, doc) {
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

const fileName = (name) => `${(name || "calendar").trim().replace(/[^\w-]+/g, "-").replace(/^-+|-+$/g, "") || "calendar"}.json`;

/** What a refused write lists: the dates in use that the change would break. */
export function Refusal({ campaignId, items, title = "This can’t be saved yet" }) {
  return (
    <div className="calx__refusal">
      <Banner kind="warn" title={title}>
        Move or clear these dates first.
      </Banner>
      <ul className="calx__refuse">
        {items.map((it, i) => (
          <li key={`${it.session_id ?? it.entry_id}-${i}`}>
            {it.session_id ? (
              <Link to={`/sessions/${it.session_id}`}>{it.label}</Link>
            ) : it.entry_id ? (
              <Link to={`/campaigns/${campaignId}/wiki/${it.entry_id}`}>{it.label}</Link>
            ) : (
              it.label
            )}
            {it.reason ? ` — ${it.reason}` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

/* ── the parts ────────────────────────────────────────────────────────────── */

function Months({ model, set, issues }) {
  const upd = (id, patch) => set((m) => ({ ...m, months: m.months.map((x) => (x.id === id ? { ...x, ...patch } : x)) }));
  const move = (i, by) =>
    set((m) => {
      const j = i + by;
      if (j < 0 || j >= m.months.length) return m;
      const months = [...m.months];
      [months[i], months[j]] = [months[j], months[i]];
      return { ...m, months };
    });
  const remove = (id) =>
    set((m) => {
      const months = m.months.filter((x) => x.id !== id);
      const idx = m.months.findIndex((x) => x.id === id);
      const before = idx > 0 ? m.months[idx - 1].id : null;
      // The festival days that followed it follow the month before instead.
      const extras = m.extras.map((x) => (x.after === id ? { ...x, after: before } : x));
      const moons = m.moons.map((x) => (x.entry_id === id ? { ...x, entry_id: (months[0] || {}).id } : x));
      return { ...m, months, extras, moons };
    });
  const add = () => set((m) => ({ ...m, months: [...m.months, newMonth(m)] }));
  return (
    <Section title="Months" className="calx__sec">
      <ol className="calx__list">
        {model.months.map((x, i) => {
          const label = x.name || `month ${i + 1}`;
          const bad = issues.filter((p) => p.id === x.id);
          return (
            <li key={x.id} className="calx__row">
              <span className="calx__n" aria-hidden="true">
                {i + 1}
              </span>
              <input
                className="field calx__name"
                aria-label={`Name of month ${i + 1}`}
                value={x.name}
                maxLength={60}
                aria-invalid={bad.length ? true : undefined}
                onChange={(e) => upd(x.id, { name: e.target.value })}
              />
              <input
                className="field calx__num"
                type="number"
                min={1}
                max={1000}
                aria-label={`Days in ${label}`}
                value={x.days}
                onChange={(e) => upd(x.id, { days: Number.parseInt(e.target.value, 10) || 0 })}
              />
              <span className="calx__unit" aria-hidden="true">
                days
              </span>
              <Button type="button" size="sm" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${label} up`}>
                ▲
              </Button>
              <Button type="button" size="sm" variant="ghost" disabled={i === model.months.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${label} down`}>
                ▼
              </Button>
              <Button type="button" size="sm" variant="ghost" disabled={model.months.length === 1} onClick={() => remove(x.id)} aria-label={`Remove ${label}`}>
                Remove
              </Button>
              {bad.map((p) => (
                <InlineError key={p.text}>{p.text}</InlineError>
              ))}
            </li>
          );
        })}
      </ol>
      <div className="row-wrap">
        <Button type="button" size="sm" variant="ghost" disabled={model.months.length >= 60} onClick={add}>
          <Icon name="add" /> Add a month
        </Button>
      </div>
    </Section>
  );
}

function Rules({ entry, update }) {
  const rules = entry.rules || [];
  const setRule = (i, patch) => update({ rules: rules.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  return (
    <ul className="calx__rules" aria-label={`When ${entry.name || "the leap day"} falls`}>
      {rules.map((r, i) => (
        <li key={i} className="calx__rule">
          {i === 0 ? (
            <span>Every</span>
          ) : (
            <select
              className="field calx__skip"
              aria-label={`Exception ${i}`}
              value={r.skip ? "skip" : "add"}
              onChange={(e) => setRule(i, { skip: e.target.value === "skip" })}
            >
              <option value="skip">Not on every</option>
              <option value="add">But on every</option>
            </select>
          )}
          <input
            className="field calx__num"
            type="number"
            min={1}
            aria-label={i === 0 ? "Every how many years" : `Exception ${i}: how many years`}
            value={r.every}
            onChange={(e) => setRule(i, { every: Number.parseInt(e.target.value, 10) || 0 })}
          />
          <span>years</span>
          {i > 0 && (
            <Button type="button" size="sm" variant="ghost" aria-label={`Remove exception ${i}`} onClick={() => update({ rules: rules.filter((_, j) => j !== i) })}>
              Remove
            </Button>
          )}
        </li>
      ))}
      <li>
        <Button type="button" size="sm" variant="ghost" onClick={() => update({ rules: [...rules, { every: 100, offset: 0, skip: true }] })}>
          <Icon name="add" /> Add an exception
        </Button>
      </li>
    </ul>
  );
}

function Extras({ model, set, issues }) {
  const upd = (id, patch) => set((m) => ({ ...m, extras: m.extras.map((x) => (x.id === id ? { ...x, ...patch } : x)) }));
  const afterOptions = [{ value: "", label: "the start of the year" }, ...model.months.map((m) => ({ value: m.id, label: m.name || "a month" }))];
  return (
    <Section title="Festival and leap days" className="calx__sec">
      {model.extras.length > 0 && (
        <ul className="calx__list">
          {model.extras.map((x) => {
            const bad = issues.filter((p) => p.id === x.id);
            const label = x.name || (x.kind === "leap" ? "leap day" : "festival day");
            return (
              <li key={x.id} className="calx__extra">
                <div className="calx__row">
                  <input
                    className="field calx__name"
                    aria-label={`Name of ${x.kind === "leap" ? "leap day" : "festival day"} ${x.name || ""}`.trim()}
                    value={x.name}
                    maxLength={60}
                    aria-invalid={bad.length ? true : undefined}
                    onChange={(e) => upd(x.id, { name: e.target.value })}
                  />
                  <span className="chip">{x.kind === "leap" ? "Leap day" : "Festival day"}</span>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${label}`} onClick={() => set((m) => ({ ...m, extras: m.extras.filter((y) => y.id !== x.id) }))}>
                    Remove
                  </Button>
                </div>
                <div className="calx__row">
                  <Select
                    label={`${label} comes after`}
                    value={x.after ?? ""}
                    onChange={(e) => upd(x.id, { after: e.target.value || null })}
                    options={afterOptions}
                  />
                  <Check label="Outside the week" checked={Boolean(x.outside_week)} onChange={(on) => upd(x.id, { outside_week: on })} />
                </div>
                {x.kind === "leap" && (
                  <>
                    <Rules entry={x} update={(patch) => upd(x.id, patch)} />
                    <div className="calx__row">
                      <Select
                        label={`${label} reads as a day of`}
                        value={x.reads_as_id ?? ""}
                        onChange={(e) => upd(x.id, { reads_as_id: e.target.value || null })}
                        options={[{ value: "", label: "its own name" }, ...model.months.map((m) => ({ value: m.id, label: m.name }))]}
                      />
                      {x.reads_as_id && (
                        <Field
                          label="Day"
                          type="number"
                          min={1}
                          value={x.reads_as_day}
                          onChange={(e) => upd(x.id, { reads_as_day: Number.parseInt(e.target.value, 10) || 1 })}
                        />
                      )}
                    </div>
                  </>
                )}
                {bad.map((p) => (
                  <InlineError key={p.text}>{p.text}</InlineError>
                ))}
              </li>
            );
          })}
        </ul>
      )}
      <div className="row-wrap">
        <Button type="button" size="sm" variant="ghost" onClick={() => set((m) => ({ ...m, extras: [...m.extras, newFestival(m, "festival")] }))}>
          <Icon name="add" /> Add a festival day
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => set((m) => ({ ...m, extras: [...m.extras, newFestival(m, "leap")] }))}>
          <Icon name="add" /> Add a leap day
        </Button>
      </div>
    </Section>
  );
}

function Week({ model, set, issues }) {
  const week = model.week;
  const named = Array.isArray(week.names);
  const setWeek = (patch) => set((m) => ({ ...m, week: { ...m.week, ...patch } }));
  const setLength = (n) => {
    const length = Math.max(1, Math.min(30, n));
    const names = named ? Array.from({ length }, (_, i) => week.names[i] ?? "") : null;
    setWeek({ length, names, offset: Math.min(week.offset || 0, length - 1) });
  };
  const bad = issues.filter((p) => p.id === "week");
  return (
    <Section title="The week" className="calx__sec">
      <div className="calx__row">
        <Field
          label="Days in a week"
          type="number"
          min={1}
          max={30}
          value={week.length}
          onChange={(e) => setLength(Number.parseInt(e.target.value, 10) || 1)}
        />
        <Check
          label="Give the days names"
          checked={named}
          onChange={(on) => setWeek({ names: on ? Array.from({ length: week.length }, () => "") : null })}
        />
      </div>
      {named && (
        <ol className="calx__days">
          {week.names.map((n, i) => (
            <li key={i}>
              <input
                className="field"
                aria-label={`Name of day ${i + 1} of the week`}
                value={n}
                maxLength={40}
                onChange={(e) => setWeek({ names: week.names.map((x, j) => (j === i ? e.target.value : x)) })}
              />
            </li>
          ))}
        </ol>
      )}
      <Select
        label="Year 1 begins on"
        value={String(week.offset || 0)}
        onChange={(e) => setWeek({ offset: Number(e.target.value) })}
        options={Array.from({ length: week.length }, (_, i) => ({
          value: String(i),
          label: named && week.names[i] ? week.names[i] : `Day ${i + 1}`,
        }))}
      />
      {bad.map((p) => (
        <InlineError key={p.text}>{p.text}</InlineError>
      ))}
    </Section>
  );
}

function Moons({ model, set, issues, definition }) {
  const upd = (i, patch) => set((m) => ({ ...m, moons: m.moons.map((x, j) => (j === i ? { ...x, ...patch } : x)) }));
  return (
    <Section title="Moons" className="calx__sec">
      {model.moons.length > 0 && (
        <ul className="calx__list">
          {model.moons.map((moon, i) => {
            const bad = issues.filter((p) => p.id === `moon-${i}`);
            return (
              <li key={i} className="calx__extra">
                <div className="calx__row">
                  <input
                    className="field calx__name"
                    aria-label={`Name of moon ${i + 1}`}
                    value={moon.name}
                    maxLength={60}
                    onChange={(e) => upd(i, { name: e.target.value })}
                  />
                  <input
                    className="field calx__num"
                    type="number"
                    min={0.1}
                    step="any"
                    aria-label={`Days in ${moon.name || `moon ${i + 1}`}’s cycle`}
                    value={moon.cycle_days}
                    onChange={(e) => upd(i, { cycle_days: e.target.value === "" ? "" : Number(e.target.value) })}
                  />
                  <span className="calx__unit" aria-hidden="true">
                    days a cycle
                  </span>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${moon.name || `moon ${i + 1}`}`} onClick={() => set((m) => ({ ...m, moons: m.moons.filter((_, j) => j !== i) }))}>
                    Remove
                  </Button>
                </div>
                {definition ? (
                  <DateField
                    definition={definition}
                    label={`${moon.name || `Moon ${i + 1}`} is full on`}
                    value={moonDate(model, moon)}
                    onChange={(date) => date && upd(i, withMoonDate(model, moon, date))}
                  />
                ) : null}
                {bad.map((p) => (
                  <InlineError key={p.text}>{p.text}</InlineError>
                ))}
              </li>
            );
          })}
        </ul>
      )}
      <div className="row-wrap">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={model.moons.length >= 10 || !definition}
          onClick={() => set((m) => ({ ...m, moons: [...m.moons, newMoon(m)] }))}
        >
          <Icon name="add" /> Add a moon
        </Button>
      </div>
    </Section>
  );
}

/* ── the editor ───────────────────────────────────────────────────────────── */

/**
 * `calendar` is what the campaign has now (`{definition, revision, source, today}`) or null for a
 * calendar not yet saved; `start` is the draft to begin from in that case
 * (`{definition, source, document?}`).
 */
export function CalendarEditor({ campaignId, calendar = null, start = null, onSaved, onRemoved, onDirty, onCancel }) {
  const origin = calendar ? calendar.definition : start.definition;
  const [model, setModel] = useState(() => toModel(origin));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [refusal, setRefusal] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState(null);
  const [saved, setSaved] = useState(false);

  const issues = useMemo(() => findProblems(model), [model]);
  const clean = issues.length === 0;
  const definition = useMemo(() => (clean ? fromModel(model) : null), [clean, model]);
  const dirty = clean ? !sameDefinition(origin, definition) : true;
  const isNew = !calendar;
  useEffect(() => {
    onDirty?.(dirty);
  }, [dirty, onDirty]);

  const set = useCallback((fn) => {
    setSaved(false);
    setRefusal(null);
    setModel(fn);
  }, []);

  const today = calendar?.today?.date && definition && isValid(definition, calendar.today.date) ? calendar.today.date : null;

  const doSave = async () => {
    setBusy(true);
    setError(null);
    try {
      let out;
      if (isNew && start.document) {
        out = await loadCalendarFile(campaignId, { ...start.document, definition });
      } else {
        const unchanged = sameDefinition(origin, definition);
        out = await saveCalendar(campaignId, {
          definition,
          source: isNew && unchanged && start.source ? start.source : "custom",
          expectedRevision: calendar?.revision,
        });
      }
      setConfirm(null);
      setSaved(true);
      onSaved?.(out);
    } catch (err) {
      setConfirm(null);
      if (err?.body?.blocked_by) setRefusal(err.body.blocked_by);
      else setError(err?.message ?? "Quest Board couldn’t save the calendar. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    setError(null);
    setRefusal(null);
    if (isNew) return doSave();
    setBusy(true);
    try {
      const c = await checkCalendar(campaignId, definition);
      if (!c.can_save) {
        setRefusal(c.invalid);
        setBusy(false);
        return undefined;
      }
      if (c.moved > 0) {
        setConfirm({ moved: c.moved });
        setBusy(false);
        return undefined;
      }
    } catch (err) {
      setError(err?.message ?? "Quest Board couldn’t save the calendar. Try again.");
      setBusy(false);
      return undefined;
    }
    setBusy(false);
    return doSave();
  };

  const saveFile = async () => {
    setError(null);
    try {
      const doc = await fetchCalendarFile(campaignId);
      downloadJson(fileName(definition?.name || calendar.definition.name), doc);
    } catch (err) {
      setError(err?.message ?? "Quest Board couldn’t download the calendar. Try again.");
    }
  };

  const remove = async () => {
    setRemoveError(null);
    setBusy(true);
    try {
      await removeCalendar(campaignId);
      setRemoving(false);
      onRemoved?.();
    } catch (err) {
      setRemoveError(err?.message ?? "Quest Board couldn’t remove the calendar. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="calx">
      <Form onSubmit={save} className="calx__form">
        <div className="calx__cols">
          <div className="calx__main">
            <Section first className="calx__sec">
              <Field
                label="Name"
                value={model.name}
                maxLength={100}
                onChange={(e) => set((m) => ({ ...m, name: e.target.value }))}
              />
            </Section>
            <Months model={model} set={set} issues={issues} />
            <Extras model={model} set={set} issues={issues} />
            <Week model={model} set={set} issues={issues} />
            <Moons model={model} set={set} issues={issues} definition={definition} />
            <Section title="The era" className="calx__sec">
              <div className="calx__row">
                <Field
                  label="Years are counted as"
                  value={model.era.label}
                  maxLength={30}
                  placeholder="DR"
                  onChange={(e) => set((m) => ({ ...m, era: { ...m.era, label: e.target.value } }))}
                />
                <Field
                  label="Years before year 1 are"
                  value={model.era.before_label}
                  maxLength={30}
                  placeholder="before DR"
                  onChange={(e) => set((m) => ({ ...m, era: { ...m.era, before_label: e.target.value } }))}
                />
              </div>
            </Section>
            <Section title="How a date reads" className="calx__sec">
              <Segmented
                label="How a date reads"
                value={model.format.order}
                onChange={(order) => set((m) => ({ ...m, format: { ...m.format, order } }))}
                options={[
                  { value: "dmy", label: "Day, month, year" },
                  { value: "mdy", label: "Month, day, year" },
                ]}
              />
              {definition && (
                <p className="form__hint">
                  <ExampleDate definition={definition} />
                </p>
              )}
            </Section>
          </div>
          <aside className="calx__side" aria-label="Preview">
            <Section title="Preview" first className="calx__sec">
              {definition ? (
                <CalendarPreview
                  key={`${today ? today.y : 1}`}
                  definition={definition}
                  today={today}
                  initialYear={today ? today.y : 1}
                />
              ) : (
                <p className="muted">Fix what is marked to see the year.</p>
              )}
            </Section>
          </aside>
        </div>

        {refusal && <Refusal campaignId={campaignId} items={refusal} />}
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button
            type="submit"
            variant="primary"
            busy={busy}
            why={!clean ? "Fix what is marked first." : undefined}
            disabled={!isNew && !dirty}
          >
            {isNew ? "Use this calendar" : "Save"}
          </Button>
          {isNew ? (
            <Button type="button" onClick={onCancel}>
              Cancel
            </Button>
          ) : (
            <>
              <Button type="button" disabled={!dirty} onClick={() => set(() => toModel(origin))}>
                Cancel
              </Button>
              <Button type="button" variant="ghost" disabled={dirty} onClick={saveFile} why={dirty ? "Save your changes first." : undefined}>
                Save as a file
              </Button>
              <Button type="button" variant="ghost" onClick={() => setRemoving(true)}>
                Remove the calendar
              </Button>
            </>
          )}
          {saved && !dirty && <span className="faint">Saved.</span>}
        </FormActions>
      </Form>

      <Modal
        open={Boolean(confirm)}
        onClose={() => setConfirm(null)}
        tier="confirm"
        title="Save the calendar?"
        consequence={
          confirm
            ? `${plural(confirm.moved, "date moves", "dates move")} in the story’s order. Each keeps the day it names.`
            : undefined
        }
        confirmLabel="Save"
        busy={busy}
        onConfirm={doSave}
      />
      <Modal
        open={removing}
        onClose={() => setRemoving(false)}
        tier="confirm"
        title="Remove the calendar?"
        consequence="Sessions and wiki events can’t be dated until you set one up again."
        confirmLabel="Remove it"
        confirmVariant="danger"
        busy={busy}
        onConfirm={remove}
      >
        {removeError && <InlineError>{removeError}</InlineError>}
      </Modal>
    </div>
  );
}

function ExampleDate({ definition }) {
  // The first day of year 1 is a date every calendar has.
  return <>Example: {safeFormat(definition, { y: 1, m: 0, d: 1, precision: "day", about: false })}</>;
}
